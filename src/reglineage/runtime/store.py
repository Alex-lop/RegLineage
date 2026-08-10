"""Transaction-safe SQLite store and enforcement service for capability leases."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from uuid import uuid4

from reglineage.canonical import canonical_data, canonical_sha256
from reglineage.runtime.models import (
    AuditEvidence,
    Boundary,
    BoundaryGrant,
    CapabilityLease,
    CapabilityTransition,
    ChangeEffect,
    ChangeEvent,
    ChangeKind,
    ImpactAssessment,
    LeaseScope,
    LeaseState,
    LeaseStatus,
    ResultCandidate,
    ResultImpact,
    RevalidationOutcome,
    TruthLabel,
    hashed,
)


class RuntimeContractError(RuntimeError):
    pass


class BoundaryDenied(PermissionError):
    pass


class ConcurrencyConflict(RuntimeContractError):
    pass


class IdempotencyConflict(RuntimeContractError):
    pass


_SCHEMA = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS capability_leases (
    lease_id TEXT PRIMARY KEY,
    lease_hash TEXT NOT NULL UNIQUE,
    replacement_for TEXT,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS capability_transitions (
    transition_id TEXT PRIMARY KEY,
    lease_id TEXT NOT NULL,
    fencing_epoch INTEGER NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    transition_hash TEXT NOT NULL UNIQUE,
    occurred_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    UNIQUE (lease_id, fencing_epoch),
    FOREIGN KEY (lease_id) REFERENCES capability_leases(lease_id)
);
CREATE INDEX IF NOT EXISTS idx_runtime_transition_lease
    ON capability_transitions (lease_id, fencing_epoch);
CREATE TABLE IF NOT EXISTS change_events (
    event_id TEXT PRIMARY KEY,
    event_hash TEXT NOT NULL UNIQUE,
    semantic_key TEXT NOT NULL UNIQUE,
    stream_id TEXT NOT NULL,
    policy_epoch INTEGER NOT NULL,
    observed_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runtime_event_stream
    ON change_events (stream_id, policy_epoch);
CREATE TABLE IF NOT EXISTS impact_assessments (
    assessment_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    lease_id TEXT NOT NULL,
    assessment_hash TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL,
    UNIQUE (event_id, lease_id),
    FOREIGN KEY (event_id) REFERENCES change_events(event_id),
    FOREIGN KEY (lease_id) REFERENCES capability_leases(lease_id)
);
CREATE TABLE IF NOT EXISTS result_candidates (
    result_id TEXT PRIMARY KEY,
    lease_id TEXT NOT NULL,
    result_hash TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL,
    FOREIGN KEY (lease_id) REFERENCES capability_leases(lease_id)
);
CREATE TABLE IF NOT EXISTS result_impacts (
    impact_id TEXT PRIMARY KEY,
    result_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    impact_hash TEXT NOT NULL UNIQUE,
    occurred_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    UNIQUE (result_id, event_id),
    FOREIGN KEY (result_id) REFERENCES result_candidates(result_id)
);
CREATE TABLE IF NOT EXISTS runtime_audit (
    audit_id TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL,
    audit_hash TEXT NOT NULL UNIQUE,
    occurred_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runtime_audit_subject
    ON runtime_audit (subject_id, occurred_at);
"""

_ALLOWED: dict[LeaseState, frozenset[LeaseState]] = {
    LeaseState.ACTIVE: frozenset(
        {
            LeaseState.PENDING_REVALIDATION,
            LeaseState.SUSPENDED,
            LeaseState.SUPERSEDED,
            LeaseState.REVOKED,
            LeaseState.EXPIRED,
        }
    ),
    LeaseState.PENDING_REVALIDATION: frozenset(
        {
            LeaseState.PENDING_REVALIDATION,
            LeaseState.SUSPENDED,
            LeaseState.SUPERSEDED,
            LeaseState.REVOKED,
            LeaseState.EXPIRED,
        }
    ),
    LeaseState.SUSPENDED: frozenset(
        {LeaseState.SUPERSEDED, LeaseState.REVOKED, LeaseState.EXPIRED}
    ),
    LeaseState.SUPERSEDED: frozenset(),
    LeaseState.REVOKED: frozenset(),
    LeaseState.EXPIRED: frozenset(),
}

_TERMINAL_AUDIT_STATES: dict[str, frozenset[LeaseState]] = {
    "LEASE_EXPIRED": frozenset({LeaseState.EXPIRED}),
    "LEASE_SUSPENDED": frozenset({LeaseState.SUSPENDED}),
    "LEASE_SUPERSEDED": frozenset({LeaseState.SUPERSEDED}),
    "REVALIDATION_COMPLETED": frozenset(
        {LeaseState.SUSPENDED, LeaseState.SUPERSEDED, LeaseState.REVOKED}
    ),
}


def _json(value: object) -> str:
    return json.dumps(canonical_data(value), separators=(",", ":"), sort_keys=True)


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else ""))


def _scope(value: dict[str, object]) -> LeaseScope:
    return LeaseScope(
        datasets=tuple(value["datasets"]),
        fields=tuple(value["fields"]),
        operations=tuple(value["operations"]),
        transformations=tuple(value["transformations"]),
        row_constraints=tuple(value["row_constraints"]),
        cohort_constraints=tuple(value["cohort_constraints"]),
        output_class=str(value["output_class"]),
        lineage_urns=tuple(value["lineage_urns"]),
        scope_hash=str(value["scope_hash"]),
    )


def _lease(payload: str) -> CapabilityLease:
    value = json.loads(payload)
    return CapabilityLease(
        lease_id=value["lease_id"],
        tool_id=value["tool_id"],
        tool_version=value["tool_version"],
        purpose_id=value["purpose_id"],
        purpose_hash=value["purpose_hash"],
        jurisdiction=value["jurisdiction"],
        scope=_scope(value["scope"]),
        policy_hash=value["policy_hash"],
        permission_hash=value["permission_hash"],
        metadata_hashes=tuple(value["metadata_hashes"]),
        lineage_hashes=tuple(value["lineage_hashes"]),
        source_watermark=value["source_watermark"],
        approval_hashes=tuple(value["approval_hashes"]),
        approval_context_hash=value["approval_context_hash"],
        policy_epoch=int(value["policy_epoch"]),
        issued_at=_time(value["issued_at"]),
        expires_at=_time(value["expires_at"]),
        client_id=value["client_id"],
        client_kind=value["client_kind"],
        replacement_for=value.get("replacement_for"),
        lease_hash=value["lease_hash"],
    )


def _event(payload: str) -> ChangeEvent:
    value = json.loads(payload)
    return ChangeEvent(
        event_id=value["event_id"],
        stream_id=value["stream_id"],
        source=value["source"],
        kind=ChangeKind(value["kind"]),
        effect=ChangeEffect(value["effect"]),
        policy_epoch=int(value["policy_epoch"]),
        affected_datasets=tuple(value["affected_datasets"]),
        affected_fields=tuple(value["affected_fields"]),
        affected_operations=tuple(value["affected_operations"]),
        affected_tools=tuple(value["affected_tools"]),
        affected_lineage_urns=tuple(value["affected_lineage_urns"]),
        affected_boundaries=tuple(Boundary(item) for item in value["affected_boundaries"]),
        observed_at=_time(value["observed_at"]),
        truth_label=TruthLabel(value["truth_label"]),
        event_hash=value["event_hash"],
    )


def _validated_event_row(row: sqlite3.Row) -> ChangeEvent:
    event = _event(row["payload_json"])
    if (
        row["event_id"] != event.event_id
        or row["event_hash"] != event.event_hash
        or row["stream_id"] != event.stream_id
        or int(row["policy_epoch"]) != event.policy_epoch
        or _time(row["observed_at"]) != event.observed_at
    ):
        raise RuntimeContractError(
            "Durable accepted event row differs from its payload"
        )
    return event


def _assessment(payload: str) -> ImpactAssessment:
    value = json.loads(payload)
    return ImpactAssessment(
        assessment_id=value["assessment_id"],
        event_id=value["event_id"],
        lease_id=value["lease_id"],
        relevant=bool(value["relevant"]),
        out_of_order=bool(value["out_of_order"]),
        intersecting_datasets=tuple(value["intersecting_datasets"]),
        intersecting_fields=tuple(value["intersecting_fields"]),
        intersecting_operations=tuple(value["intersecting_operations"]),
        intersecting_tools=tuple(value["intersecting_tools"]),
        intersecting_lineage_urns=tuple(value["intersecting_lineage_urns"]),
        blocked_boundaries=tuple(Boundary(item) for item in value["blocked_boundaries"]),
        reason=value["reason"],
        assessed_at=_time(value["assessed_at"]),
        assessment_hash=value["assessment_hash"],
    )


def _transition(payload: str) -> CapabilityTransition:
    value = json.loads(payload)
    return CapabilityTransition(
        transition_id=value["transition_id"],
        lease_id=value["lease_id"],
        from_state=None if value["from_state"] is None else LeaseState(value["from_state"]),
        to_state=LeaseState(value["to_state"]),
        reason=value["reason"],
        event_id=value.get("event_id"),
        replacement_lease_id=value.get("replacement_lease_id"),
        blocked_boundaries=tuple(Boundary(item) for item in value["blocked_boundaries"]),
        policy_epoch=int(value["policy_epoch"]),
        fencing_epoch=int(value["fencing_epoch"]),
        idempotency_key=value["idempotency_key"],
        occurred_at=_time(value["occurred_at"]),
        previous_transition_hash=value.get("previous_transition_hash"),
        transition_hash=value["transition_hash"],
    )


def _result(payload: str) -> ResultCandidate:
    value = json.loads(payload)
    return ResultCandidate(
        result_id=value["result_id"],
        lease_id=value["lease_id"],
        output_hash=value["output_hash"],
        plan_approval_hash=value["plan_approval_hash"],
        created_at=_time(value["created_at"]),
        result_hash=value["result_hash"],
    )


def _result_impact(payload: str) -> ResultImpact:
    value = json.loads(payload)
    return ResultImpact(
        impact_id=value["impact_id"],
        result_id=value["result_id"],
        event_id=value["event_id"],
        stale=bool(value["stale"]),
        publishable=bool(value["publishable"]),
        reason=value["reason"],
        idempotency_key=value["idempotency_key"],
        occurred_at=_time(value["occurred_at"]),
        impact_hash=value["impact_hash"],
    )


def _audit(payload: str) -> AuditEvidence:
    value = json.loads(payload)
    return AuditEvidence(
        audit_id=value["audit_id"],
        subject_id=value["subject_id"],
        action=value["action"],
        actor=value["actor"],
        input_hash=value.get("input_hash"),
        output_hash=value.get("output_hash"),
        detail=value["detail"],
        occurred_at=_time(value["occurred_at"]),
        previous_audit_hash=value.get("previous_audit_hash"),
        audit_hash=value["audit_hash"],
    )


class CapabilityRuntime:
    """One narrow runtime API; callers retain conversation and tool execution."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path), timeout=30, isolation_level=None, check_same_thread=False
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 30000")
        self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except Exception:
                self._conn.rollback()
                raise
            else:
                self._conn.commit()

    def issue_lease(
        self,
        lease: CapabilityLease,
        *,
        actor: str,
        idempotency_key: str,
        publication_verified: bool = False,
    ) -> LeaseStatus:
        if lease.replacement_for and not publication_verified:
            raise BoundaryDenied(
                "Replacement lease requires verified DataHub publication and fresh readback"
            )
        with self._transaction() as conn:
            existing = conn.execute(
                "SELECT payload_json FROM capability_leases WHERE lease_id = ?",
                (lease.lease_id,),
            ).fetchone()
            if existing:
                prior = _lease(existing["payload_json"])
                if prior.lease_hash != lease.lease_hash:
                    raise IdempotencyConflict("Lease identity reused with changed content")
                return self._status(conn, lease.lease_id)
            newer_events = conn.execute(
                "SELECT event_id, event_hash, stream_id, policy_epoch, observed_at, "
                "payload_json FROM change_events WHERE policy_epoch > ? "
                "ORDER BY policy_epoch",
                (lease.policy_epoch,),
            ).fetchall()
            for row in newer_events:
                accepted_event = _validated_event_row(row)
                if self._build_assessment(lease, accepted_event, False).relevant:
                    raise BoundaryDenied(
                        "Lease policy epoch is stale for an accepted relevant event"
                    )
            if lease.replacement_for:
                previous = self._status(conn, lease.replacement_for)
                if previous.state not in {
                    LeaseState.PENDING_REVALIDATION,
                    LeaseState.SUSPENDED,
                }:
                    raise RuntimeContractError("Only a restricted lease may be replaced")
                if lease.policy_epoch < previous.policy_epoch:
                    raise BoundaryDenied("Replacement uses a stale policy epoch")
            conn.execute(
                "INSERT INTO capability_leases VALUES (?, ?, ?, ?)",
                (lease.lease_id, lease.lease_hash, lease.replacement_for, _json(lease)),
            )
            transition = self._append_transition(
                conn,
                lease_id=lease.lease_id,
                target=LeaseState.ACTIVE,
                reason="Immutable capability lease issued",
                event_id=None,
                replacement_lease_id=None,
                blocked_boundaries=(),
                policy_epoch=lease.policy_epoch,
                idempotency_key=idempotency_key,
                now=lease.issued_at,
                expected_state=None,
                expected_fencing_epoch=None,
            )
            self._append_audit(
                conn,
                subject_id=lease.lease_id,
                action="LEASE_ISSUED",
                actor=actor,
                input_hash=lease.approval_context_hash,
                output_hash=transition.transition_hash,
                detail=f"client attribution={lease.client_kind}:{lease.client_id}; not authenticated identity",
                now=lease.issued_at,
            )
            return self._status(conn, lease.lease_id)

    def lease_status(self, lease_id: str) -> LeaseStatus:
        with self._lock:
            return self._status(self._conn, lease_id)

    def accepted_event(self, event_id: str) -> ChangeEvent:
        with self._lock:
            row = self._conn.execute(
                "SELECT event_id, event_hash, stream_id, policy_epoch, "
                "observed_at, payload_json FROM change_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            if row is None:
                raise KeyError(event_id)
            return _validated_event_row(row)

    def assess_event(
        self, event: ChangeEvent, *, actor: str = "change-monitor"
    ) -> tuple[ImpactAssessment, ...]:
        semantic_key = canonical_sha256(
            {
                field: getattr(event, field)
                for field in (
                    "stream_id",
                    "source",
                    "kind",
                    "effect",
                    "policy_epoch",
                    "affected_datasets",
                    "affected_fields",
                    "affected_operations",
                    "affected_tools",
                    "affected_lineage_urns",
                    "affected_boundaries",
                    "truth_label",
                )
            }
        )
        with self._transaction() as conn:
            duplicate = conn.execute(
                "SELECT event_id, event_hash FROM change_events WHERE event_id = ? OR semantic_key = ?",
                (event.event_id, semantic_key),
            ).fetchone()
            if duplicate:
                if duplicate["event_id"] == event.event_id and duplicate["event_hash"] != event.event_hash:
                    raise IdempotencyConflict("Event identity reused with changed content")
                return self._assessments(conn, duplicate["event_id"])
            watermark = conn.execute(
                "SELECT MAX(policy_epoch) AS epoch FROM change_events WHERE stream_id = ?",
                (event.stream_id,),
            ).fetchone()["epoch"]
            out_of_order = watermark is not None and event.policy_epoch <= int(watermark)
            conn.execute(
                "INSERT INTO change_events VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    event.event_id,
                    event.event_hash,
                    semantic_key,
                    event.stream_id,
                    event.policy_epoch,
                    canonical_data(event.observed_at),
                    _json(event),
                ),
            )
            # ponytail: linear lease scan; add indexed scope tables when measured
            # event-assessment latency requires it.
            rows = conn.execute(
                "SELECT payload_json FROM capability_leases ORDER BY lease_id"
            ).fetchall()
            assessments: list[ImpactAssessment] = []
            for row in rows:
                lease = _lease(row["payload_json"])
                assessment = self._build_assessment(lease, event, out_of_order)
                conn.execute(
                    "INSERT INTO impact_assessments VALUES (?, ?, ?, ?, ?)",
                    (
                        assessment.assessment_id,
                        assessment.event_id,
                        assessment.lease_id,
                        assessment.assessment_hash,
                        _json(assessment),
                    ),
                )
                assessments.append(assessment)
                if assessment.relevant:
                    status = self._status(conn, lease.lease_id)
                    if status.state in {LeaseState.ACTIVE, LeaseState.PENDING_REVALIDATION}:
                        boundaries = tuple(
                            sorted(
                                set(status.blocked_boundaries)
                                | set(assessment.blocked_boundaries),
                                key=lambda item: item.value,
                            )
                        )
                        self._append_transition(
                            conn,
                            lease_id=lease.lease_id,
                            target=LeaseState.PENDING_REVALIDATION,
                            reason=assessment.reason,
                            event_id=event.event_id,
                            replacement_lease_id=None,
                            blocked_boundaries=boundaries,
                            policy_epoch=max(status.policy_epoch, event.policy_epoch),
                            idempotency_key=f"event:{event.event_hash}:{lease.lease_id}",
                            now=event.observed_at,
                            expected_state=status.state,
                            expected_fencing_epoch=status.fencing_epoch,
                        )
                        for result_row in conn.execute(
                            "SELECT payload_json FROM result_candidates WHERE lease_id = ?",
                            (lease.lease_id,),
                        ).fetchall():
                            self._mark_result_stale(
                                conn,
                                _result(result_row["payload_json"]).result_id,
                                event.event_id,
                                assessment.reason,
                                f"event:{event.event_hash}:{_result(result_row['payload_json']).result_id}",
                                event.observed_at,
                            )
            self._append_audit(
                conn,
                subject_id=event.stream_id,
                action="CHANGE_EVENT_ASSESSED",
                actor=actor,
                input_hash=event.event_hash,
                output_hash=canonical_sha256(tuple(item.assessment_hash for item in assessments)),
                detail=(
                    "Out-of-order event was already covered by the stream watermark"
                    if out_of_order
                    else f"Assessed {len(assessments)} immutable leases"
                ),
                now=event.observed_at,
            )
            return tuple(assessments)

    def complete_revalidation(
        self,
        lease_id: str,
        event_id: str,
        outcome: RevalidationOutcome,
        *,
        actor: str,
        idempotency_key: str,
        expected_fencing_epoch: int,
        datahub_readback_verified: bool,
        replacement_lease_id: str | None = None,
        now: datetime | None = None,
    ) -> CapabilityTransition:
        if not datahub_readback_verified:
            raise BoundaryDenied("DataHub is unavailable or fresh readback was not verified")
        clock = now or datetime.now(timezone.utc)
        with self._transaction() as conn:
            status = self._status(conn, lease_id)
            prior_row = conn.execute(
                "SELECT payload_json FROM capability_transitions WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if prior_row:
                prior = _transition(prior_row["payload_json"])
                if prior.lease_id != lease_id or prior.event_id != event_id:
                    raise IdempotencyConflict(
                        "Transition idempotency key reused with changed content"
                    )
            assessment_row = conn.execute(
                "SELECT payload_json FROM impact_assessments WHERE event_id = ? AND lease_id = ?",
                (event_id, lease_id),
            ).fetchone()
            if not assessment_row or not _assessment(assessment_row["payload_json"]).relevant:
                raise RuntimeContractError("Revalidation requires a relevant accepted event")
            event_row = conn.execute(
                "SELECT event_id, event_hash, stream_id, policy_epoch, observed_at, "
                "payload_json FROM change_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            event = _validated_event_row(event_row)
            target = LeaseState.REVOKED if (
                event.effect.hard_denial
                or outcome == RevalidationOutcome.HARD_DENIAL_CONFIRMED
            ) else LeaseState.SUSPENDED
            if outcome == RevalidationOutcome.SAFE_REPLACEMENT_VERIFIED:
                target = LeaseState.SUPERSEDED
            reason = f"Revalidation completed: {outcome.value}"
            prior = self._idempotent_transition(
                conn,
                lease_id=lease_id,
                target=target,
                reason=reason,
                event_id=event_id,
                replacement_lease_id=replacement_lease_id,
                blocked_boundaries=tuple(Boundary),
                policy_epoch=status.policy_epoch,
                idempotency_key=idempotency_key,
            )
            if prior:
                return prior
            if outcome == RevalidationOutcome.SAFE_REPLACEMENT_VERIFIED:
                if not replacement_lease_id:
                    raise RuntimeContractError("Safe replacement outcome requires a replacement lease")
                replacement = self._status(conn, replacement_lease_id)
                if replacement.lease.replacement_for != lease_id or replacement.state != LeaseState.ACTIVE:
                    raise RuntimeContractError("Replacement lease is not active and bound to the old lease")
            transition = self._append_transition(
                conn,
                lease_id=lease_id,
                target=target,
                reason=reason,
                event_id=event_id,
                replacement_lease_id=replacement_lease_id,
                blocked_boundaries=tuple(Boundary),
                policy_epoch=status.policy_epoch,
                idempotency_key=idempotency_key,
                now=clock,
                expected_state=LeaseState.PENDING_REVALIDATION,
                expected_fencing_epoch=expected_fencing_epoch,
            )
            self._append_audit(
                conn,
                subject_id=lease_id,
                action="REVALIDATION_COMPLETED",
                actor=actor,
                input_hash=event.event_hash,
                output_hash=transition.transition_hash,
                detail=outcome.value,
                now=clock,
            )
            return transition

    def suspend_scope(
        self,
        lease_id: str,
        *,
        reason: str,
        actor: str,
        idempotency_key: str,
        expected_fencing_epoch: int,
        now: datetime | None = None,
    ) -> CapabilityTransition:
        clock = now or datetime.now(timezone.utc)
        with self._transaction() as conn:
            status = self._status(conn, lease_id)
            prior = self._idempotent_transition(
                conn,
                lease_id=lease_id,
                target=LeaseState.SUSPENDED,
                reason=reason,
                event_id=None,
                replacement_lease_id=None,
                blocked_boundaries=tuple(Boundary),
                policy_epoch=status.policy_epoch,
                idempotency_key=idempotency_key,
            )
            if prior:
                return prior
            transition = self._append_transition(
                conn,
                lease_id=lease_id,
                target=LeaseState.SUSPENDED,
                reason=reason,
                event_id=None,
                replacement_lease_id=None,
                blocked_boundaries=tuple(Boundary),
                policy_epoch=status.policy_epoch,
                idempotency_key=idempotency_key,
                now=clock,
                expected_state=status.state,
                expected_fencing_epoch=expected_fencing_epoch,
            )
            self._append_audit(
                conn,
                subject_id=lease_id,
                action="LEASE_SUSPENDED",
                actor=actor,
                input_hash=None,
                output_hash=transition.transition_hash,
                detail=reason,
                now=clock,
            )
            return transition

    def supersede_lease(
        self,
        lease_id: str,
        replacement_lease_id: str,
        *,
        actor: str,
        idempotency_key: str,
        expected_fencing_epoch: int,
        datahub_readback_verified: bool,
        now: datetime | None = None,
    ) -> CapabilityTransition:
        if not datahub_readback_verified:
            raise BoundaryDenied("Replacement activation requires verified DataHub readback")
        clock = now or datetime.now(timezone.utc)
        with self._transaction() as conn:
            status = self._status(conn, lease_id)
            prior = self._idempotent_transition(
                conn,
                lease_id=lease_id,
                target=LeaseState.SUPERSEDED,
                reason="Verified replacement lease activated",
                event_id=None,
                replacement_lease_id=replacement_lease_id,
                blocked_boundaries=tuple(Boundary),
                policy_epoch=status.policy_epoch,
                idempotency_key=idempotency_key,
            )
            if prior:
                return prior
            replacement = self._status(conn, replacement_lease_id)
            if replacement.lease.replacement_for != lease_id or replacement.state != LeaseState.ACTIVE:
                raise RuntimeContractError("Replacement is not an active successor")
            transition = self._append_transition(
                conn,
                lease_id=lease_id,
                target=LeaseState.SUPERSEDED,
                reason="Verified replacement lease activated",
                event_id=None,
                replacement_lease_id=replacement_lease_id,
                blocked_boundaries=tuple(Boundary),
                policy_epoch=status.policy_epoch,
                idempotency_key=idempotency_key,
                now=clock,
                expected_state=status.state,
                expected_fencing_epoch=expected_fencing_epoch,
            )
            self._append_audit(
                conn,
                subject_id=lease_id,
                action="LEASE_SUPERSEDED",
                actor=actor,
                input_hash=replacement.lease.lease_hash,
                output_hash=transition.transition_hash,
                detail="Old lease remains terminal; it is never revived",
                now=clock,
            )
            return transition

    def enforce_boundary(
        self,
        lease_id: str,
        boundary: Boundary,
        *,
        expected_lease_hash: str,
        approval_hash: str,
        expected_fencing_epoch: int,
        expected_policy_epoch: int,
        now: datetime | None = None,
    ) -> BoundaryGrant:
        clock = now or datetime.now(timezone.utc)
        with self._transaction() as conn:
            status = self._status(conn, lease_id)
            if clock >= status.lease.expires_at and status.state not in {
                LeaseState.EXPIRED,
                LeaseState.REVOKED,
                LeaseState.SUPERSEDED,
            }:
                transition = self._append_transition(
                    conn,
                    lease_id=lease_id,
                    target=LeaseState.EXPIRED,
                    reason="Lease expiry reached",
                    event_id=None,
                    replacement_lease_id=None,
                    blocked_boundaries=tuple(Boundary),
                    policy_epoch=status.policy_epoch,
                    idempotency_key=f"expiry:{lease_id}:{status.lease.expires_at.isoformat()}",
                    now=clock,
                    expected_state=status.state,
                    expected_fencing_epoch=status.fencing_epoch,
                )
                self._append_audit(
                    conn,
                    subject_id=lease_id,
                    action="LEASE_EXPIRED",
                    actor="capability-runtime",
                    input_hash=status.lease.lease_hash,
                    output_hash=transition.transition_hash,
                    detail="Lease expiry reached",
                    now=clock,
                )
        with self._transaction() as conn:
            status = self._status(conn, lease_id)
            if expected_lease_hash != status.lease.lease_hash:
                raise BoundaryDenied("Lease hash mismatch")
            if approval_hash not in status.lease.approval_hashes:
                raise BoundaryDenied("Approval is stale or not bound to this lease")
            if status.state != LeaseState.ACTIVE and not (
                status.state == LeaseState.PENDING_REVALIDATION
                and boundary not in status.blocked_boundaries
            ):
                raise BoundaryDenied(f"{boundary.value} denied while lease is {status.state.value}")
            if expected_fencing_epoch != status.fencing_epoch:
                raise BoundaryDenied("Lease fencing epoch changed during the operation")
            if expected_policy_epoch != status.policy_epoch:
                raise BoundaryDenied("Monotonic policy epoch changed")
            grant = BoundaryGrant(
                lease_id=lease_id,
                lease_hash=status.lease.lease_hash,
                approval_hash=approval_hash,
                boundary=boundary,
                policy_epoch=status.policy_epoch,
                fencing_epoch=status.fencing_epoch,
                checked_at=clock,
            )
            self._append_audit(
                conn,
                subject_id=lease_id,
                action=f"BOUNDARY_{boundary.value}",
                actor="capability-runtime",
                input_hash=approval_hash,
                output_hash=canonical_sha256(grant),
                detail="Boundary allowed after lease, approval, policy, and fencing checks",
                now=clock,
            )
            return grant

    def register_result(self, result: ResultCandidate, grant: BoundaryGrant) -> None:
        if result.lease_id != grant.lease_id or grant.boundary != Boundary.POST_EXECUTION:
            raise BoundaryDenied("Result sealing requires a matching post-execution grant")
        if result.plan_approval_hash != grant.approval_hash:
            raise BoundaryDenied("Result candidate plan approval was not checked at the boundary")
        with self._transaction() as conn:
            status = self._status(conn, result.lease_id)
            if (
                status.state != LeaseState.ACTIVE
                or status.fencing_epoch != grant.fencing_epoch
                or status.policy_epoch != grant.policy_epoch
                or status.lease.lease_hash != grant.lease_hash
            ):
                raise BoundaryDenied("Lease changed before result candidate was sealed")
            if grant.approval_hash not in status.lease.approval_hashes:
                raise BoundaryDenied("Boundary grant approval is not bound to the lease")
            existing = conn.execute(
                "SELECT payload_json FROM result_candidates WHERE result_id = ?",
                (result.result_id,),
            ).fetchone()
            if existing:
                if _result(existing["payload_json"]).result_hash != result.result_hash:
                    raise IdempotencyConflict("Result identity reused with changed content")
                return
            conn.execute(
                "INSERT INTO result_candidates VALUES (?, ?, ?, ?)",
                (result.result_id, result.lease_id, result.result_hash, _json(result)),
            )
            self._append_audit(
                conn,
                subject_id=result.lease_id,
                action="RESULT_CANDIDATE_SEALED",
                actor="registered-tool-runtime",
                input_hash=result.output_hash,
                output_hash=result.result_hash,
                detail="Immutable result candidate; release remains separately gated",
                now=result.created_at,
            )

    def mark_result_stale(
        self,
        result_id: str,
        event_id: str,
        *,
        reason: str,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> ResultImpact:
        with self._transaction() as conn:
            return self._mark_result_stale(
                conn,
                result_id,
                event_id,
                reason,
                idempotency_key,
                now or datetime.now(timezone.utc),
            )

    def result_impact(self, result_id: str) -> ResultImpact | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM result_impacts WHERE result_id = ? ORDER BY rowid DESC LIMIT 1",
                (result_id,),
            ).fetchone()
            return None if row is None else _result_impact(row["payload_json"])

    def audit_trail(self, subject_id: str) -> tuple[AuditEvidence, ...]:
        with self._lock:
            return self._validated_audit(self._conn, subject_id)

    def transitions(self, lease_id: str) -> tuple[CapabilityTransition, ...]:
        with self._lock:
            return self._validated_transitions(self._conn, lease_id)

    @staticmethod
    def _validated_transitions(
        conn: sqlite3.Connection, lease_id: str
    ) -> tuple[CapabilityTransition, ...]:
        rows = conn.execute(
            "SELECT * FROM capability_transitions WHERE lease_id = ? ORDER BY fencing_epoch",
            (lease_id,),
        ).fetchall()
        transitions: list[CapabilityTransition] = []
        for row in rows:
            item = _transition(row["payload_json"])
            if (
                row["transition_id"] != item.transition_id
                or row["lease_id"] != item.lease_id
                or int(row["fencing_epoch"]) != item.fencing_epoch
                or row["idempotency_key"] != item.idempotency_key
                or row["transition_hash"] != item.transition_hash
                or _time(row["occurred_at"]) != item.occurred_at
            ):
                raise RuntimeContractError("Transition storage record is inconsistent")
            transitions.append(item)
        previous: CapabilityTransition | None = None
        for expected_fence, item in enumerate(transitions):
            if item.lease_id != lease_id or item.fencing_epoch != expected_fence:
                raise RuntimeContractError("Transition fencing chain is incomplete")
            if item.from_state != (None if previous is None else previous.to_state):
                raise RuntimeContractError("Transition state chain is broken")
            if item.previous_transition_hash != (
                None if previous is None else previous.transition_hash
            ):
                raise RuntimeContractError("Transition hash chain is broken")
            if previous is not None:
                if item.to_state not in _ALLOWED[previous.to_state]:
                    raise RuntimeContractError("Transition state chain is invalid")
                if item.policy_epoch < previous.policy_epoch:
                    raise RuntimeContractError("Transition policy epoch regressed")
            elif item.to_state != LeaseState.ACTIVE:
                raise RuntimeContractError("Lease transition chain does not begin ACTIVE")
            previous = item
        return tuple(transitions)

    @staticmethod
    def _validated_audit(
        conn: sqlite3.Connection, subject_id: str
    ) -> tuple[AuditEvidence, ...]:
        rows = conn.execute(
            "SELECT payload_json FROM runtime_audit WHERE subject_id = ? ORDER BY rowid",
            (subject_id,),
        ).fetchall()
        trail = tuple(_audit(row["payload_json"]) for row in rows)
        previous = None
        for item in trail:
            if item.previous_audit_hash != previous:
                raise RuntimeContractError("Audit hash chain is broken")
            previous = item.audit_hash
        return trail

    def _status(self, conn: sqlite3.Connection, lease_id: str) -> LeaseStatus:
        lease_row = conn.execute(
            "SELECT payload_json FROM capability_leases WHERE lease_id = ?", (lease_id,)
        ).fetchone()
        if not lease_row:
            raise KeyError(lease_id)
        lease = _lease(lease_row["payload_json"])
        transitions = self._validated_transitions(conn, lease_id)
        if not transitions:
            raise RuntimeContractError("Lease has no initial transition")
        if transitions[0].policy_epoch != lease.policy_epoch:
            raise RuntimeContractError("Initial transition policy epoch does not match lease")
        by_hash = {item.transition_hash: item for item in transitions}
        audited_terminal_hashes: set[str] = set()
        for evidence in self._validated_audit(conn, lease_id):
            allowed_states = _TERMINAL_AUDIT_STATES.get(evidence.action)
            if allowed_states is None:
                continue
            terminal = by_hash.get(evidence.output_hash)
            if terminal is None or terminal.to_state not in allowed_states:
                raise RuntimeContractError(
                    "Terminal transition audit does not match reconstructed state"
                )
            audited_terminal_hashes.add(terminal.transition_hash)
        for item in transitions:
            if (
                any(item.to_state in states for states in _TERMINAL_AUDIT_STATES.values())
                and item.transition_hash not in audited_terminal_hashes
            ):
                raise RuntimeContractError("Terminal transition is missing audit evidence")
        transition = transitions[-1]
        return LeaseStatus(
            lease=lease,
            state=transition.to_state,
            policy_epoch=transition.policy_epoch,
            fencing_epoch=transition.fencing_epoch,
            blocked_boundaries=transition.blocked_boundaries,
            last_transition_hash=transition.transition_hash,
        )

    def _append_transition(
        self,
        conn: sqlite3.Connection,
        *,
        lease_id: str,
        target: LeaseState,
        reason: str,
        event_id: str | None,
        replacement_lease_id: str | None,
        blocked_boundaries: tuple[Boundary, ...],
        policy_epoch: int,
        idempotency_key: str,
        now: datetime,
        expected_state: LeaseState | None,
        expected_fencing_epoch: int | None,
    ) -> CapabilityTransition:
        prior = self._idempotent_transition(
            conn,
            lease_id=lease_id,
            target=target,
            reason=reason,
            event_id=event_id,
            replacement_lease_id=replacement_lease_id,
            blocked_boundaries=blocked_boundaries,
            policy_epoch=policy_epoch,
            idempotency_key=idempotency_key,
        )
        if prior:
            return prior
        row = conn.execute(
            "SELECT payload_json FROM capability_transitions WHERE lease_id = ? ORDER BY fencing_epoch DESC LIMIT 1",
            (lease_id,),
        ).fetchone()
        previous = None if row is None else _transition(row["payload_json"])
        current_state = None if previous is None else previous.to_state
        current_fence = -1 if previous is None else previous.fencing_epoch
        if expected_state != current_state or (
            expected_fencing_epoch is not None and expected_fencing_epoch != current_fence
        ):
            raise ConcurrencyConflict("Lease state or fencing epoch changed")
        if current_state is not None and target not in _ALLOWED[current_state]:
            raise RuntimeContractError(
                f"Invalid lease transition: {current_state.value} -> {target.value}"
            )
        transition = hashed(
            CapabilityTransition,
            transition_id=f"transition:{uuid4().hex[:16]}",
            lease_id=lease_id,
            from_state=current_state,
            to_state=target,
            reason=reason,
            event_id=event_id,
            replacement_lease_id=replacement_lease_id,
            blocked_boundaries=blocked_boundaries,
            policy_epoch=policy_epoch,
            fencing_epoch=current_fence + 1,
            idempotency_key=idempotency_key,
            occurred_at=now,
            previous_transition_hash=None if previous is None else previous.transition_hash,
        )
        conn.execute(
            "INSERT INTO capability_transitions VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                transition.transition_id,
                transition.lease_id,
                transition.fencing_epoch,
                transition.idempotency_key,
                transition.transition_hash,
                canonical_data(transition.occurred_at),
                _json(transition),
            ),
        )
        return transition

    @staticmethod
    def _idempotent_transition(
        conn: sqlite3.Connection,
        *,
        lease_id: str,
        target: LeaseState,
        reason: str,
        event_id: str | None,
        replacement_lease_id: str | None,
        blocked_boundaries: tuple[Boundary, ...],
        policy_epoch: int,
        idempotency_key: str,
    ) -> CapabilityTransition | None:
        row = conn.execute(
            "SELECT payload_json FROM capability_transitions WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if row:
            prior = _transition(row["payload_json"])
            if (
                prior.lease_id != lease_id
                or prior.to_state != target
                or prior.reason != reason
                or prior.event_id != event_id
                or prior.replacement_lease_id != replacement_lease_id
                or prior.blocked_boundaries != blocked_boundaries
                or prior.policy_epoch != policy_epoch
            ):
                raise IdempotencyConflict("Transition idempotency key reused with changed content")
            return prior
        return None

    @staticmethod
    def _build_assessment(
        lease: CapabilityLease, event: ChangeEvent, out_of_order: bool
    ) -> ImpactAssessment:
        scope = lease.scope
        datasets = tuple(sorted(set(scope.datasets) & set(event.affected_datasets)))
        fields = tuple(sorted(set(scope.fields) & set(event.affected_fields)))
        operations = tuple(sorted(set(scope.operations) & set(event.affected_operations)))
        tools = (lease.tool_id,) if not event.affected_tools or lease.tool_id in event.affected_tools else ()
        lineage = tuple(sorted(set(scope.lineage_urns) & set(event.affected_lineage_urns)))
        relevant = bool(datasets) and bool(tools)
        for requested, intersecting in (
            (event.affected_fields, fields),
            (event.affected_operations, operations),
            (event.affected_lineage_urns, lineage),
        ):
            if requested and not intersecting:
                relevant = False
        if out_of_order:
            relevant = False
            reason = "OUT_OF_ORDER_ALREADY_COVERED_BY_STREAM_WATERMARK"
        elif relevant:
            reason = "RELEVANT_SCOPE_INTERSECTION_REQUIRES_REVALIDATION"
        else:
            reason = "IRRELEVANT_NO_EXACT_SCOPE_INTERSECTION"
        return hashed(
            ImpactAssessment,
            assessment_id=f"impact:{uuid4().hex[:16]}",
            event_id=event.event_id,
            lease_id=lease.lease_id,
            relevant=relevant,
            out_of_order=out_of_order,
            intersecting_datasets=datasets,
            intersecting_fields=fields,
            intersecting_operations=operations,
            intersecting_tools=tools,
            intersecting_lineage_urns=lineage,
            blocked_boundaries=event.affected_boundaries if relevant else (),
            reason=reason,
            assessed_at=event.observed_at,
        )

    @staticmethod
    def _assessments(
        conn: sqlite3.Connection, event_id: str
    ) -> tuple[ImpactAssessment, ...]:
        rows = conn.execute(
            "SELECT payload_json FROM impact_assessments WHERE event_id = ? ORDER BY lease_id",
            (event_id,),
        ).fetchall()
        return tuple(_assessment(row["payload_json"]) for row in rows)

    def _mark_result_stale(
        self,
        conn: sqlite3.Connection,
        result_id: str,
        event_id: str,
        reason: str,
        idempotency_key: str,
        now: datetime,
    ) -> ResultImpact:
        row = conn.execute(
            "SELECT payload_json FROM result_impacts WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if row:
            prior = _result_impact(row["payload_json"])
            if (
                prior.result_id != result_id
                or prior.event_id != event_id
                or prior.reason != reason
            ):
                raise IdempotencyConflict(
                    "Result-impact idempotency key reused with changed content"
                )
            return prior
        row = conn.execute(
            "SELECT payload_json FROM result_impacts WHERE result_id = ? AND event_id = ?",
            (result_id, event_id),
        ).fetchone()
        if row:
            prior = _result_impact(row["payload_json"])
            if prior.reason != reason:
                raise IdempotencyConflict(
                    "Result-impact retry reused immutable identity with changed content"
                )
            return prior
        if not conn.execute(
            "SELECT 1 FROM result_candidates WHERE result_id = ?", (result_id,)
        ).fetchone():
            raise KeyError(result_id)
        if not conn.execute("SELECT 1 FROM change_events WHERE event_id = ?", (event_id,)).fetchone():
            raise KeyError(event_id)
        impact = hashed(
            ResultImpact,
            impact_id=f"result-impact:{uuid4().hex[:16]}",
            result_id=result_id,
            event_id=event_id,
            stale=True,
            publishable=False,
            reason=reason,
            idempotency_key=idempotency_key,
            occurred_at=now,
        )
        conn.execute(
            "INSERT INTO result_impacts VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                impact.impact_id,
                impact.result_id,
                impact.event_id,
                impact.idempotency_key,
                impact.impact_hash,
                canonical_data(impact.occurred_at),
                _json(impact),
            ),
        )
        return impact

    @staticmethod
    def _append_audit(
        conn: sqlite3.Connection,
        *,
        subject_id: str,
        action: str,
        actor: str,
        input_hash: str | None,
        output_hash: str | None,
        detail: str,
        now: datetime,
    ) -> AuditEvidence:
        row = conn.execute(
            "SELECT payload_json FROM runtime_audit WHERE subject_id = ? ORDER BY rowid DESC LIMIT 1",
            (subject_id,),
        ).fetchone()
        previous = None if row is None else _audit(row["payload_json"]).audit_hash
        evidence = hashed(
            AuditEvidence,
            audit_id=f"audit:{uuid4().hex[:16]}",
            subject_id=subject_id,
            action=action,
            actor=actor,
            input_hash=input_hash,
            output_hash=output_hash,
            detail=detail,
            occurred_at=now,
            previous_audit_hash=previous,
        )
        conn.execute(
            "INSERT INTO runtime_audit VALUES (?, ?, ?, ?, ?)",
            (
                evidence.audit_id,
                evidence.subject_id,
                evidence.audit_hash,
                canonical_data(evidence.occurred_at),
                _json(evidence),
            ),
        )
        return evidence
