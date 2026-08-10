"""SQLite durability for polling, mutation recovery, and ContextPatch evidence."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from reglineage.canonical import canonical_json
from reglineage.runtime import ChangeEffect, ChangeEvent, ChangeKind, TruthLabel

from .models import (
    AspectSnapshot,
    ContextPatch,
    ContextPatchStatus,
    GovernanceMutation,
    GovernanceMutationIntent,
    GovernanceSnapshot,
    GovernanceTarget,
    PatchPublicationApproval,
    PatchTransition,
    PollDisposition,
    PollObservation,
    PublicationReceipt,
    RepairValidationApproval,
    RepairValidationEvidence,
    RestorationReceipt,
    hashed,
)

_SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS monitor_snapshots (
    stream_id TEXT PRIMARY KEY, source_version INTEGER NOT NULL,
    snapshot_hash TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS poll_observations (
    observation_id TEXT PRIMARY KEY, stream_id TEXT NOT NULL,
    observation_hash TEXT NOT NULL UNIQUE, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS monitor_events (
    event_id TEXT PRIMARY KEY, event_hash TEXT NOT NULL UNIQUE,
    delivered INTEGER NOT NULL DEFAULT 0, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS governance_mutation_intents (
    mutation_id TEXT PRIMARY KEY, intent_hash TEXT NOT NULL UNIQUE,
    target_identity TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS governance_mutations (
    mutation_id TEXT PRIMARY KEY, mutation_hash TEXT NOT NULL UNIQUE,
    target_identity TEXT NOT NULL, payload_json TEXT NOT NULL,
    FOREIGN KEY (mutation_id) REFERENCES governance_mutation_intents(mutation_id)
);
CREATE TABLE IF NOT EXISTS mutation_observations (
    mutation_id TEXT PRIMARY KEY, event_id TEXT NOT NULL,
    FOREIGN KEY (mutation_id) REFERENCES governance_mutation_intents(mutation_id)
);
CREATE TABLE IF NOT EXISTS restoration_receipts (
    mutation_id TEXT PRIMARY KEY, receipt_hash TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL,
    FOREIGN KEY (mutation_id) REFERENCES governance_mutation_intents(mutation_id)
);
CREATE TABLE IF NOT EXISTS repair_evidence (
    evidence_hash TEXT PRIMARY KEY, evidence_id TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS repair_approvals (
    approval_hash TEXT PRIMARY KEY, approval_id TEXT NOT NULL UNIQUE,
    repair_validation_hash TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS context_patches (
    patch_hash TEXT PRIMARY KEY, patch_id TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS patch_transitions (
    transition_id TEXT PRIMARY KEY, patch_hash TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE, transition_hash TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL,
    FOREIGN KEY (patch_hash) REFERENCES context_patches(patch_hash)
);
CREATE TABLE IF NOT EXISTS publication_approvals (
    approval_hash TEXT PRIMARY KEY, approval_id TEXT NOT NULL UNIQUE,
    patch_hash TEXT NOT NULL, payload_json TEXT NOT NULL,
    FOREIGN KEY (patch_hash) REFERENCES context_patches(patch_hash)
);
CREATE TABLE IF NOT EXISTS publication_receipts (
    receipt_hash TEXT PRIMARY KEY, receipt_id TEXT NOT NULL UNIQUE,
    patch_hash TEXT NOT NULL, publication_manifest_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    FOREIGN KEY (patch_hash) REFERENCES context_patches(patch_hash)
);
"""


class MonitoringConflict(RuntimeError):
    pass


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _target(value: dict[str, object]) -> GovernanceTarget:
    return GovernanceTarget(
        dataset_urn=str(value["dataset_urn"]),
        field_path=str(value["field_path"]),
        stream_id=str(value["stream_id"]),
        required_aspects=tuple(value["required_aspects"]),
    )


def _snapshot(value: dict[str, object]) -> GovernanceSnapshot:
    return GovernanceSnapshot(
        target=_target(value["target"]),
        source_version=int(value["source_version"]),
        aspects=tuple(AspectSnapshot(**item) for item in value["aspects"]),
        allowed_processing_modes=tuple(value["allowed_processing_modes"]),
        lineage_urns=tuple(value["lineage_urns"]),
        observed_at=_dt(str(value["observed_at"])),
        truth_label=TruthLabel(value["truth_label"]),
        snapshot_hash=str(value["snapshot_hash"]),
    )


def _event(value: dict[str, object]) -> ChangeEvent:
    from reglineage.runtime import Boundary

    return ChangeEvent(
        event_id=str(value["event_id"]),
        stream_id=str(value["stream_id"]),
        source=str(value["source"]),
        kind=ChangeKind(value["kind"]),
        effect=ChangeEffect(value["effect"]),
        policy_epoch=int(value["policy_epoch"]),
        affected_datasets=tuple(value["affected_datasets"]),
        affected_fields=tuple(value["affected_fields"]),
        affected_operations=tuple(value["affected_operations"]),
        affected_tools=tuple(value["affected_tools"]),
        affected_lineage_urns=tuple(value["affected_lineage_urns"]),
        affected_boundaries=tuple(Boundary(item) for item in value["affected_boundaries"]),
        observed_at=_dt(str(value["observed_at"])),
        truth_label=TruthLabel(value["truth_label"]),
        event_hash=str(value["event_hash"]),
    )


def _observation(value: dict[str, object]) -> PollObservation:
    return PollObservation(
        observation_id=str(value["observation_id"]),
        stream_id=str(value["stream_id"]),
        target_identity=str(value["target_identity"]),
        source_version=int(value["source_version"]),
        disposition=PollDisposition(value["disposition"]),
        previous_snapshot_hash=value.get("previous_snapshot_hash"),
        current_snapshot_hash=str(value["current_snapshot_hash"]),
        changed_aspects=tuple(value["changed_aspects"]),
        event_id=value.get("event_id"),
        truth_label=TruthLabel(value["truth_label"]),
        observed_at=_dt(str(value["observed_at"])),
        elapsed_ms=float(value["elapsed_ms"]),
        observation_hash=str(value["observation_hash"]),
    )


def _validated_event_row(row: sqlite3.Row) -> ChangeEvent:
    event = _event(json.loads(row["payload_json"]))
    if row["event_id"] != event.event_id or row["event_hash"] != event.event_hash:
        raise MonitoringConflict("Durable event row differs from its payload")
    return event


def _validated_observation_row(row: sqlite3.Row) -> PollObservation:
    observation = _observation(json.loads(row["payload_json"]))
    if (
        row["observation_id"] != observation.observation_id
        or row["stream_id"] != observation.stream_id
        or row["observation_hash"] != observation.observation_hash
    ):
        raise MonitoringConflict("Durable observation row differs from its payload")
    return observation


def _mutation(value: dict[str, object]) -> GovernanceMutation:
    return GovernanceMutation(
        mutation_id=str(value["mutation_id"]),
        target_identity=str(value["target_identity"]),
        previous_snapshot=_snapshot(value["previous_snapshot"]),
        injected_snapshot_hash=str(value["injected_snapshot_hash"]),
        actor_attribution=str(value["actor_attribution"]),
        injected_at=_dt(str(value["injected_at"])),
        truth_label=TruthLabel(value["truth_label"]),
        mutation_hash=str(value["mutation_hash"]),
    )


def _mutation_intent(value: dict[str, object]) -> GovernanceMutationIntent:
    return GovernanceMutationIntent(
        mutation_id=str(value["mutation_id"]),
        target_identity=str(value["target_identity"]),
        previous_snapshot=_snapshot(value["previous_snapshot"]),
        actor_attribution=str(value["actor_attribution"]),
        created_at=_dt(str(value["created_at"])),
        intent_hash=str(value["intent_hash"]),
    )


def _restore(value: dict[str, object]) -> RestorationReceipt:
    return RestorationReceipt(
        restoration_id=str(value["restoration_id"]),
        mutation_id=str(value["mutation_id"]),
        restored_snapshot_hash=str(value["restored_snapshot_hash"]),
        observed_event_id=value.get("observed_event_id"),
        actor_attribution=str(value["actor_attribution"]),
        restored_at=_dt(str(value["restored_at"])),
        receipt_hash=str(value["receipt_hash"]),
    )


def _repair_evidence(value: dict[str, object]) -> RepairValidationEvidence:
    return RepairValidationEvidence(
        evidence_id=str(value["evidence_id"]),
        event_id=str(value["event_id"]),
        repair_recipe_hash=str(value["repair_recipe_hash"]),
        candidate_view_urn=str(value["candidate_view_urn"]),
        candidate_view_hash=str(value["candidate_view_hash"]),
        ddl_hash=str(value["ddl_hash"]),
        test_hashes=tuple(value["test_hashes"]),
        snapshot_hashes=tuple(value["snapshot_hashes"]),
        evaluation_results=tuple(tuple(item) for item in value["evaluation_results"]),
        validator_attribution=str(value["validator_attribution"]),
        validated_at=_dt(str(value["validated_at"])),
        evidence_hash=str(value["evidence_hash"]),
    )


def _repair_approval(value: dict[str, object]) -> RepairValidationApproval:
    return RepairValidationApproval(
        approval_id=str(value["approval_id"]),
        event_id=str(value["event_id"]),
        repair_validation_hash=str(value["repair_validation_hash"]),
        reviewer_attribution=str(value["reviewer_attribution"]),
        rationale=str(value["rationale"]),
        approved_at=_dt(str(value["approved_at"])),
        expires_at=_dt(str(value["expires_at"])),
        approval_hash=str(value["approval_hash"]),
    )


def _patch(value: dict[str, object]) -> ContextPatch:
    return ContextPatch(
        patch_id=str(value["patch_id"]),
        event_id=str(value["event_id"]),
        correction=str(value["correction"]),
        affected_datasets=tuple(value["affected_datasets"]),
        affected_fields=tuple(value["affected_fields"]),
        affected_metrics=tuple(value["affected_metrics"]),
        affected_tools=tuple(value["affected_tools"]),
        purposes=tuple(value["purposes"]),
        jurisdictions=tuple(value["jurisdictions"]),
        evidence_hashes=tuple(value["evidence_hashes"]),
        confidence=float(value["confidence"]),
        submitter_attribution=str(value["submitter_attribution"]),
        owner=str(value["owner"]),
        effective_at=_dt(str(value["effective_at"])),
        expires_at=_dt(str(value["expires_at"])),
        prior_behavior=str(value["prior_behavior"]),
        proposed_behavior=str(value["proposed_behavior"]),
        tool_versions=tuple(tuple(item) for item in value["tool_versions"]),
        skill_versions=tuple(tuple(item) for item in value["skill_versions"]),
        evaluation_results=tuple(tuple(item) for item in value["evaluation_results"]),
        repair_approval_hash=str(value["repair_approval_hash"]),
        patch_hash=str(value["patch_hash"]),
    )


def _transition(value: dict[str, object]) -> PatchTransition:
    return PatchTransition(
        transition_id=str(value["transition_id"]),
        patch_hash=str(value["patch_hash"]),
        from_status=None if value["from_status"] is None else ContextPatchStatus(value["from_status"]),
        to_status=ContextPatchStatus(value["to_status"]),
        reason=str(value["reason"]),
        actor_attribution=str(value["actor_attribution"]),
        idempotency_key=str(value["idempotency_key"]),
        occurred_at=_dt(str(value["occurred_at"])),
        previous_transition_hash=value.get("previous_transition_hash"),
        transition_hash=str(value["transition_hash"]),
    )


def _publication_approval(value: dict[str, object]) -> PatchPublicationApproval:
    return PatchPublicationApproval(
        approval_id=str(value["approval_id"]),
        patch_hash=str(value["patch_hash"]),
        repair_validation_hash=str(value["repair_validation_hash"]),
        publication_manifest_hash=str(value["publication_manifest_hash"]),
        reviewer_attribution=str(value["reviewer_attribution"]),
        rationale=str(value["rationale"]),
        approved_at=_dt(str(value["approved_at"])),
        expires_at=_dt(str(value["expires_at"])),
        approval_hash=str(value["approval_hash"]),
    )


def _publication_receipt(value: dict[str, object]) -> PublicationReceipt:
    return PublicationReceipt(
        receipt_id=str(value["receipt_id"]),
        patch_hash=str(value["patch_hash"]),
        repair_validation_hash=str(value["repair_validation_hash"]),
        publication_manifest_hash=str(value["publication_manifest_hash"]),
        publication_approval_hash=str(value["publication_approval_hash"]),
        readback_fingerprint=value.get("readback_fingerprint"),
        verified=bool(value["verified"]),
        failure_reasons=tuple(value["failure_reasons"]),
        published_at=_dt(str(value["published_at"])),
        receipt_hash=str(value["receipt_hash"]),
    )


_ALLOWED = {
    ContextPatchStatus.DRAFT: {ContextPatchStatus.VALIDATED, ContextPatchStatus.REJECTED, ContextPatchStatus.EXPIRED},
    ContextPatchStatus.VALIDATED: {ContextPatchStatus.AWAITING_REVIEW, ContextPatchStatus.REJECTED, ContextPatchStatus.EXPIRED},
    ContextPatchStatus.AWAITING_REVIEW: {ContextPatchStatus.APPROVED, ContextPatchStatus.REJECTED, ContextPatchStatus.EXPIRED},
    ContextPatchStatus.APPROVED: {ContextPatchStatus.ACTIVE, ContextPatchStatus.EXPIRED},
    ContextPatchStatus.ACTIVE: {ContextPatchStatus.SUPERSEDED, ContextPatchStatus.EXPIRED},
    ContextPatchStatus.REJECTED: set(),
    ContextPatchStatus.SUPERSEDED: set(),
    ContextPatchStatus.EXPIRED: set(),
}


class MonitoringStore:
    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None, check_same_thread=False)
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

    def snapshot(self, stream_id: str) -> GovernanceSnapshot | None:
        with self._lock:
            row = self._conn.execute("SELECT payload_json FROM monitor_snapshots WHERE stream_id = ?", (stream_id,)).fetchone()
            return None if row is None else _snapshot(json.loads(row["payload_json"]))

    def record_poll(
        self,
        snapshot: GovernanceSnapshot,
        observation: PollObservation,
        event: ChangeEvent | None,
        *,
        advance_snapshot: bool,
    ) -> None:
        with self._transaction() as conn:
            existing_observation = conn.execute(
                "SELECT observation_hash FROM poll_observations WHERE observation_id = ?",
                (observation.observation_id,),
            ).fetchone()
            if (
                existing_observation is not None
                and existing_observation["observation_hash"] != observation.observation_hash
            ):
                raise MonitoringConflict("Poll observation identity reused with changed content")
            conn.execute(
                "INSERT OR IGNORE INTO poll_observations VALUES (?, ?, ?, ?)",
                (observation.observation_id, observation.stream_id, observation.observation_hash, canonical_json(observation)),
            )
            if event is not None:
                existing = conn.execute("SELECT event_hash FROM monitor_events WHERE event_id = ?", (event.event_id,)).fetchone()
                if existing is not None and existing["event_hash"] != event.event_hash:
                    raise MonitoringConflict("Event identity reused with changed content")
                conn.execute(
                    "INSERT OR IGNORE INTO monitor_events (event_id, event_hash, payload_json) VALUES (?, ?, ?)",
                    (event.event_id, event.event_hash, canonical_json(event)),
                )
            if advance_snapshot:
                conn.execute(
                    "INSERT INTO monitor_snapshots VALUES (?, ?, ?, ?) ON CONFLICT(stream_id) DO UPDATE SET source_version=excluded.source_version, snapshot_hash=excluded.snapshot_hash, payload_json=excluded.payload_json",
                    (snapshot.target.stream_id, snapshot.source_version, snapshot.snapshot_hash, canonical_json(snapshot)),
                )

    def events(
        self, *, delivered: bool | None = None
    ) -> tuple[tuple[ChangeEvent, bool], ...]:
        with self._lock:
            where = "" if delivered is None else " WHERE delivered = ?"
            parameters = () if delivered is None else (int(delivered),)
            rows = self._conn.execute(
                "SELECT event_id, event_hash, payload_json, delivered FROM monitor_events"
                + where
                + " ORDER BY rowid",
                parameters,
            ).fetchall()
            return tuple(
                (_validated_event_row(row), bool(row["delivered"]))
                for row in rows
            )

    def pending_events(self) -> tuple[ChangeEvent, ...]:
        return tuple(event for event, _ in self.events(delivered=False))

    def event(self, event_id: str) -> ChangeEvent:
        with self._lock:
            row = self._conn.execute(
                "SELECT event_id, event_hash, payload_json FROM monitor_events "
                "WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            if row is None:
                raise KeyError(event_id)
            return _validated_event_row(row)

    def event_delivered(self, event_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT delivered FROM monitor_events WHERE event_id = ?", (event_id,)
            ).fetchone()
            if row is None:
                raise KeyError(event_id)
            return bool(row["delivered"])

    def mark_event_delivered(self, event_id: str) -> bool:
        with self._transaction() as conn:
            if conn.execute(
                "SELECT 1 FROM monitor_events WHERE event_id = ?", (event_id,)
            ).fetchone() is None:
                raise KeyError(event_id)
            return conn.execute(
                "UPDATE monitor_events SET delivered = 1 "
                "WHERE event_id = ? AND delivered = 0",
                (event_id,),
            ).rowcount == 1

    def observations(self, stream_id: str) -> tuple[PollObservation, ...]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT observation_id, stream_id, observation_hash, payload_json "
                "FROM poll_observations WHERE stream_id = ? ORDER BY rowid",
                (stream_id,),
            ).fetchall()
            return tuple(_validated_observation_row(row) for row in rows)

    def save_mutation_intent(self, intent: GovernanceMutationIntent) -> None:
        with self._transaction() as conn:
            row = conn.execute(
                "SELECT payload_json FROM governance_mutation_intents WHERE mutation_id = ?",
                (intent.mutation_id,),
            ).fetchone()
            if row is not None:
                if _mutation_intent(json.loads(row["payload_json"])) != intent:
                    raise MonitoringConflict("Mutation intent identity reused with changed content")
                return
            conn.execute(
                "INSERT INTO governance_mutation_intents VALUES (?, ?, ?, ?)",
                (
                    intent.mutation_id,
                    intent.intent_hash,
                    intent.target_identity,
                    canonical_json(intent),
                ),
            )

    def mutation_intent(self, mutation_id: str) -> GovernanceMutationIntent:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM governance_mutation_intents WHERE mutation_id = ?",
                (mutation_id,),
            ).fetchone()
            if row is None:
                raise KeyError(mutation_id)
            return _mutation_intent(json.loads(row["payload_json"]))

    def save_mutation(self, mutation: GovernanceMutation) -> None:
        with self._transaction() as conn:
            intent_row = conn.execute(
                "SELECT payload_json FROM governance_mutation_intents WHERE mutation_id = ?",
                (mutation.mutation_id,),
            ).fetchone()
            if intent_row is None:
                raise MonitoringConflict("Mutation finalization requires a durable recovery intent")
            intent = _mutation_intent(json.loads(intent_row["payload_json"]))
            if (
                intent.target_identity != mutation.target_identity
                or intent.previous_snapshot != mutation.previous_snapshot
                or intent.actor_attribution != mutation.actor_attribution
            ):
                raise MonitoringConflict("Mutation differs from its durable recovery intent")
            row = conn.execute("SELECT payload_json FROM governance_mutations WHERE mutation_id = ?", (mutation.mutation_id,)).fetchone()
            if row is not None:
                if _mutation(json.loads(row["payload_json"])) != mutation:
                    raise MonitoringConflict("Mutation identity reused with changed content")
                return
            conn.execute(
                "INSERT INTO governance_mutations VALUES (?, ?, ?, ?)",
                (mutation.mutation_id, mutation.mutation_hash, mutation.target_identity, canonical_json(mutation)),
            )

    def mutation(self, mutation_id: str) -> GovernanceMutation:
        with self._lock:
            row = self._conn.execute("SELECT payload_json FROM governance_mutations WHERE mutation_id = ?", (mutation_id,)).fetchone()
            if row is None:
                raise KeyError(mutation_id)
            return _mutation(json.loads(row["payload_json"]))

    def mark_mutation_observed(self, mutation_id: str, event_id: str) -> None:
        with self._transaction() as conn:
            row = conn.execute("SELECT event_id FROM mutation_observations WHERE mutation_id = ?", (mutation_id,)).fetchone()
            if row is not None and row["event_id"] != event_id:
                raise MonitoringConflict("Mutation observation changed")
            conn.execute("INSERT OR IGNORE INTO mutation_observations VALUES (?, ?)", (mutation_id, event_id))

    def mutation_event(self, mutation_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT event_id FROM mutation_observations WHERE mutation_id = ?", (mutation_id,)).fetchone()
            return None if row is None else str(row["event_id"])

    def restoration(self, mutation_id: str) -> RestorationReceipt | None:
        with self._lock:
            row = self._conn.execute("SELECT payload_json FROM restoration_receipts WHERE mutation_id = ?", (mutation_id,)).fetchone()
            return None if row is None else _restore(json.loads(row["payload_json"]))

    def save_restoration(self, receipt: RestorationReceipt) -> None:
        with self._transaction() as conn:
            prior = conn.execute("SELECT payload_json FROM restoration_receipts WHERE mutation_id = ?", (receipt.mutation_id,)).fetchone()
            if prior is not None:
                if _restore(json.loads(prior["payload_json"])) != receipt:
                    raise MonitoringConflict("Restoration retry changed immutable evidence")
                return
            conn.execute("INSERT INTO restoration_receipts VALUES (?, ?, ?)", (receipt.mutation_id, receipt.receipt_hash, canonical_json(receipt)))

    def save_repair_evidence(self, evidence: RepairValidationEvidence) -> None:
        with self._transaction() as conn:
            row = conn.execute(
                "SELECT payload_json FROM repair_evidence WHERE evidence_id = ?",
                (evidence.evidence_id,),
            ).fetchone()
            if row is not None:
                if _repair_evidence(json.loads(row["payload_json"])) != evidence:
                    raise MonitoringConflict("Repair evidence identity reused with changed content")
                return
            conn.execute(
                "INSERT INTO repair_evidence VALUES (?, ?, ?)",
                (evidence.evidence_hash, evidence.evidence_id, canonical_json(evidence)),
            )

    def repair_evidence(self, evidence_hash: str) -> RepairValidationEvidence:
        with self._lock:
            row = self._conn.execute("SELECT payload_json FROM repair_evidence WHERE evidence_hash = ?", (evidence_hash,)).fetchone()
            if row is None:
                raise KeyError(evidence_hash)
            return _repair_evidence(json.loads(row["payload_json"]))

    def save_repair_approval(self, approval: RepairValidationApproval) -> None:
        with self._transaction() as conn:
            row = conn.execute(
                "SELECT payload_json FROM repair_approvals WHERE approval_id = ?",
                (approval.approval_id,),
            ).fetchone()
            if row is not None:
                if _repair_approval(json.loads(row["payload_json"])) != approval:
                    raise MonitoringConflict("Repair approval identity reused with changed content")
                return
            conn.execute(
                "INSERT INTO repair_approvals VALUES (?, ?, ?, ?)",
                (
                    approval.approval_hash,
                    approval.approval_id,
                    approval.repair_validation_hash,
                    canonical_json(approval),
                ),
            )

    def repair_approval(self, approval_hash: str) -> RepairValidationApproval:
        with self._lock:
            row = self._conn.execute("SELECT payload_json FROM repair_approvals WHERE approval_hash = ?", (approval_hash,)).fetchone()
            if row is None:
                raise KeyError(approval_hash)
            return _repair_approval(json.loads(row["payload_json"]))

    def save_patch(self, patch: ContextPatch, *, actor: str, idempotency_key: str, now: datetime) -> PatchTransition:
        with self._transaction() as conn:
            row = conn.execute("SELECT payload_json FROM context_patches WHERE patch_id = ?", (patch.patch_id,)).fetchone()
            if row is not None and _patch(json.loads(row["payload_json"])) != patch:
                raise MonitoringConflict("ContextPatch identity reused with changed content")
            conn.execute("INSERT OR IGNORE INTO context_patches VALUES (?, ?, ?)", (patch.patch_hash, patch.patch_id, canonical_json(patch)))
            prior = conn.execute("SELECT payload_json FROM patch_transitions WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
            if prior is not None:
                transition = _transition(json.loads(prior["payload_json"]))
                if transition.patch_hash != patch.patch_hash:
                    raise MonitoringConflict("Draft idempotency key changed ContextPatch")
                return transition
            if conn.execute("SELECT 1 FROM patch_transitions WHERE patch_hash = ?", (patch.patch_hash,)).fetchone():
                raise MonitoringConflict("ContextPatch already has a different initial transition")
            transition = hashed(
                PatchTransition,
                transition_id=f"patch-transition:{idempotency_key}",
                patch_hash=patch.patch_hash,
                from_status=None,
                to_status=ContextPatchStatus.DRAFT,
                reason="Immutable ContextPatch drafted",
                actor_attribution=actor,
                idempotency_key=idempotency_key,
                occurred_at=now,
                previous_transition_hash=None,
            )
            conn.execute(
                "INSERT INTO patch_transitions VALUES (?, ?, ?, ?, ?)",
                (
                    transition.transition_id,
                    patch.patch_hash,
                    idempotency_key,
                    transition.transition_hash,
                    canonical_json(transition),
                ),
            )
            return transition

    def patch(self, patch_hash: str) -> ContextPatch:
        with self._lock:
            row = self._conn.execute("SELECT payload_json FROM context_patches WHERE patch_hash = ?", (patch_hash,)).fetchone()
            if row is None:
                raise KeyError(patch_hash)
            return _patch(json.loads(row["payload_json"]))

    def patch_transitions(self, patch_hash: str) -> tuple[PatchTransition, ...]:
        with self._lock:
            rows = self._conn.execute("SELECT payload_json FROM patch_transitions WHERE patch_hash = ? ORDER BY rowid", (patch_hash,)).fetchall()
            transitions = tuple(_transition(json.loads(row["payload_json"])) for row in rows)
            previous = None
            for item in transitions:
                if item.from_status != (None if previous is None else previous.to_status):
                    raise MonitoringConflict("ContextPatch transition state chain is broken")
                if item.previous_transition_hash != (None if previous is None else previous.transition_hash):
                    raise MonitoringConflict("ContextPatch transition hash chain is broken")
                previous = item
            return transitions

    def patch_status(self, patch_hash: str) -> ContextPatchStatus:
        transitions = self.patch_transitions(patch_hash)
        if not transitions:
            raise MonitoringConflict("ContextPatch has no initial transition")
        return transitions[-1].to_status

    def transition_patch(
        self,
        patch_hash: str,
        target: ContextPatchStatus,
        *,
        reason: str,
        actor: str,
        idempotency_key: str,
        now: datetime,
    ) -> PatchTransition:
        with self._transaction() as conn:
            return self._transition_patch(
                conn,
                patch_hash,
                target,
                reason=reason,
                actor=actor,
                idempotency_key=idempotency_key,
                now=now,
            )

    @staticmethod
    def _transition_patch(
        conn: sqlite3.Connection,
        patch_hash: str,
        target: ContextPatchStatus,
        *,
        reason: str,
        actor: str,
        idempotency_key: str,
        now: datetime,
    ) -> PatchTransition:
        prior_row = conn.execute(
            "SELECT payload_json FROM patch_transitions WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if prior_row is not None:
            prior = _transition(json.loads(prior_row["payload_json"]))
            if (prior.patch_hash, prior.to_status, prior.reason) != (
                patch_hash,
                target,
                reason,
            ):
                raise MonitoringConflict("Patch transition idempotency key changed content")
            return prior
        row = conn.execute(
            "SELECT payload_json FROM patch_transitions WHERE patch_hash = ? ORDER BY rowid DESC LIMIT 1",
            (patch_hash,),
        ).fetchone()
        previous = None if row is None else _transition(json.loads(row["payload_json"]))
        current = None if previous is None else previous.to_status
        if current is None:
            if target != ContextPatchStatus.DRAFT:
                raise MonitoringConflict("ContextPatch must begin DRAFT")
        elif target not in _ALLOWED[current]:
            raise MonitoringConflict(
                f"Invalid ContextPatch transition: {current.value} -> {target.value}"
            )
        if previous is not None and now < previous.occurred_at:
            raise MonitoringConflict("ContextPatch transition time moved backward")
        transition = hashed(
            PatchTransition,
            transition_id=f"patch-transition:{idempotency_key}",
            patch_hash=patch_hash,
            from_status=current,
            to_status=target,
            reason=reason,
            actor_attribution=actor,
            idempotency_key=idempotency_key,
            occurred_at=now,
            previous_transition_hash=None
            if previous is None
            else previous.transition_hash,
        )
        conn.execute(
            "INSERT INTO patch_transitions VALUES (?, ?, ?, ?, ?)",
            (
                transition.transition_id,
                patch_hash,
                idempotency_key,
                transition.transition_hash,
                canonical_json(transition),
            ),
        )
        return transition

    def approve_patch(
        self,
        approval: PatchPublicationApproval,
        *,
        reason: str,
        idempotency_key: str,
    ) -> PatchTransition:
        with self._transaction() as conn:
            approval_row = conn.execute(
                "SELECT payload_json FROM publication_approvals WHERE approval_id = ?",
                (approval.approval_id,),
            ).fetchone()
            if approval_row is not None:
                if _publication_approval(json.loads(approval_row["payload_json"])) != approval:
                    raise MonitoringConflict("Publication approval identity reused with changed content")
            transition_row = conn.execute(
                "SELECT payload_json FROM patch_transitions WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if transition_row is not None:
                transition = _transition(json.loads(transition_row["payload_json"]))
                if (
                    transition.patch_hash,
                    transition.to_status,
                    transition.reason,
                ) != (
                    approval.patch_hash,
                    ContextPatchStatus.APPROVED,
                    reason,
                ) or approval_row is None:
                    raise MonitoringConflict("Patch approval idempotency key changed content")
                return transition
            row = conn.execute(
                "SELECT payload_json FROM patch_transitions WHERE patch_hash = ? ORDER BY rowid DESC LIMIT 1",
                (approval.patch_hash,),
            ).fetchone()
            previous = None if row is None else _transition(json.loads(row["payload_json"]))
            if previous is None or previous.to_status != ContextPatchStatus.AWAITING_REVIEW:
                raise MonitoringConflict("ContextPatch is not awaiting review")
            if approval.approved_at < previous.occurred_at:
                raise MonitoringConflict("ContextPatch transition time moved backward")
            if approval_row is None:
                conn.execute(
                    "INSERT INTO publication_approvals VALUES (?, ?, ?, ?)",
                    (
                        approval.approval_hash,
                        approval.approval_id,
                        approval.patch_hash,
                        canonical_json(approval),
                    ),
                )
            transition = hashed(
                PatchTransition,
                transition_id=f"patch-transition:{idempotency_key}",
                patch_hash=approval.patch_hash,
                from_status=previous.to_status,
                to_status=ContextPatchStatus.APPROVED,
                reason=reason,
                actor_attribution=approval.reviewer_attribution,
                idempotency_key=idempotency_key,
                occurred_at=approval.approved_at,
                previous_transition_hash=previous.transition_hash,
            )
            conn.execute(
                "INSERT INTO patch_transitions VALUES (?, ?, ?, ?, ?)",
                (
                    transition.transition_id,
                    approval.patch_hash,
                    idempotency_key,
                    transition.transition_hash,
                    canonical_json(transition),
                ),
            )
            return transition

    def publication_approval(self, approval_hash: str) -> PatchPublicationApproval:
        with self._lock:
            row = self._conn.execute("SELECT payload_json FROM publication_approvals WHERE approval_hash = ?", (approval_hash,)).fetchone()
            if row is None:
                raise KeyError(approval_hash)
            return _publication_approval(json.loads(row["payload_json"]))

    def save_publication_receipt(self, receipt: PublicationReceipt) -> None:
        with self._transaction() as conn:
            row = conn.execute(
                "SELECT payload_json FROM publication_receipts WHERE receipt_id = ?",
                (receipt.receipt_id,),
            ).fetchone()
            if row is not None:
                if _publication_receipt(json.loads(row["payload_json"])) != receipt:
                    raise MonitoringConflict("Publication receipt identity reused with changed content")
                return
            conn.execute(
                "INSERT INTO publication_receipts VALUES (?, ?, ?, ?, ?)",
                (
                    receipt.receipt_hash,
                    receipt.receipt_id,
                    receipt.patch_hash,
                    receipt.publication_manifest_hash,
                    canonical_json(receipt),
                ),
            )

    def publication_receipts(self, patch_hash: str) -> tuple[PublicationReceipt, ...]:
        with self._lock:
            rows = self._conn.execute("SELECT payload_json FROM publication_receipts WHERE patch_hash = ? ORDER BY rowid", (patch_hash,)).fetchall()
            return tuple(_publication_receipt(json.loads(row["payload_json"])) for row in rows)
