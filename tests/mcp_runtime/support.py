"""Durable governed backend used only by MCP protocol acceptance tests."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping

from reglineage.canonical import canonical_sha256
from reglineage.mcp_runtime import EvidenceStatement, GovernedResponse, ToolDenied
from reglineage.runtime import (
    Boundary,
    BoundaryDenied,
    CapabilityLease,
    CapabilityRuntime,
    ChangeEffect,
    ChangeEvent,
    ChangeKind,
    LeaseScope,
    ResultCandidate,
    RevalidationOutcome,
    TruthLabel,
    hashed,
)

NOW = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
DATASET = "urn:li:dataset:(urn:li:dataPlatform:duckdb,nyc_taxi_trips,PROD)"
CONTEXT_URN = "urn:li:document:reglineage-nyc-taxi-policy-v2"
ZONE_FIELD = f"{DATASET}#PULocationID"
AMOUNT_FIELD = f"{DATASET}#total_amount"
ZONE_LINEAGE = "urn:li:dataJob:(reglineage,zone-revenue,v1)"
OVERALL_LINEAGE = "urn:li:dataJob:(reglineage,overall-revenue,v1)"


def digest(value: object) -> str:
    return canonical_sha256(value)


def _scope(zone: bool) -> LeaseScope:
    return hashed(
        LeaseScope,
        datasets=(DATASET,),
        fields=(ZONE_FIELD if zone else AMOUNT_FIELD,),
        operations=("GROUP_BY", "SUM") if zone else ("SUM",),
        transformations=("zone_lookup", "aggregate") if zone else ("aggregate",),
        row_constraints=("replay_window=approved",),
        cohort_constraints=("minimum_cohort=20",),
        output_class="AGGREGATE_ONLY",
        lineage_urns=(ZONE_LINEAGE if zone else OVERALL_LINEAGE,),
    )


def _lease(lease_id: str, zone: bool) -> CapabilityLease:
    scope = _scope(zone)
    evidence = {
        "tool_id": "nyc-taxi-zone-revenue" if zone else "nyc-taxi-overall-revenue",
        "tool_version": "1",
        "purpose_hash": digest("taxi-revenue"),
        "jurisdiction": "US-NY",
        "scope_hash": scope.scope_hash,
        "policy_hash": digest("policy:1"),
        "permission_hash": digest("permission:1"),
        "metadata_hashes": (digest("metadata:1"),),
        "lineage_hashes": (digest("lineage:1"),),
        "source_watermark": "replay-offset:1",
        "policy_epoch": 1,
    }
    return hashed(
        CapabilityLease,
        lease_id=lease_id,
        tool_id=evidence["tool_id"],
        tool_version="1",
        purpose_id="taxi-revenue",
        purpose_hash=evidence["purpose_hash"],
        jurisdiction="US-NY",
        scope=scope,
        policy_hash=evidence["policy_hash"],
        permission_hash=evidence["permission_hash"],
        metadata_hashes=evidence["metadata_hashes"],
        lineage_hashes=evidence["lineage_hashes"],
        source_watermark=evidence["source_watermark"],
        approval_hashes=(digest(f"plan-approval:{lease_id}"),),
        approval_context_hash=digest(evidence),
        policy_epoch=1,
        issued_at=NOW,
        expires_at=NOW + timedelta(days=7),
        client_id="test-terminal",
        client_kind="CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST",
        replacement_for=None,
    )


def seed_state(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS analyses (
            analysis_id TEXT PRIMARY KEY,
            registered_id TEXT NOT NULL,
            plan_hash TEXT NOT NULL,
            lease_id TEXT NOT NULL,
            state TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS results (
            result_id TEXT PRIMARY KEY,
            analysis_id TEXT NOT NULL,
            lease_id TEXT NOT NULL,
            result_hash TEXT NOT NULL,
            output_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS approval_requests (
            request_id TEXT PRIMARY KEY,
            boundary TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            bound_hash TEXT NOT NULL,
            status TEXT NOT NULL,
            approval_hash TEXT,
            idempotency_key TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY,
            lease_id TEXT NOT NULL,
            truth_label TEXT NOT NULL,
            event_hash TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS patches (
            patch_id TEXT PRIMARY KEY,
            patch_hash TEXT NOT NULL,
            status TEXT NOT NULL,
            idempotency_key TEXT UNIQUE NOT NULL
        );
        """
    )
    for analysis_id, registered, lease_id in (
        ("analysis-zone", "nyc-taxi-zone-revenue:v1", "lease-zone"),
        ("analysis-overall", "nyc-taxi-overall-revenue:v1", "lease-overall"),
    ):
        connection.execute(
            "INSERT OR IGNORE INTO analyses VALUES (?, ?, ?, ?, 'PLAN_APPROVED')",
            (analysis_id, registered, digest(f"plan:{analysis_id}"), lease_id),
        )
    connection.commit()
    connection.close()
    runtime_path = db_path.with_suffix(".capabilities.db")
    runtime = CapabilityRuntime(runtime_path)
    try:
        for lease_id, zone in (("lease-zone", True), ("lease-overall", False)):
            runtime.issue_lease(
                _lease(lease_id, zone),
                actor="human-plan-reviewer",
                idempotency_key=f"issue:{lease_id}",
            )
    finally:
        runtime.close()


def grant_human_approval(db_path: Path, request_id: str) -> str:
    approval_hash = digest(f"human:{request_id}")
    connection = sqlite3.connect(db_path)
    updated = connection.execute(
        "UPDATE approval_requests SET status = 'APPROVED', approval_hash = ? WHERE request_id = ?",
        (approval_hash, request_id),
    ).rowcount
    connection.commit()
    connection.close()
    if updated != 1:
        raise KeyError(request_id)
    return approval_hash


def inject_zone_event(db_path: Path, *, suspend: bool = False) -> None:
    runtime = CapabilityRuntime(db_path.with_suffix(".capabilities.db"))
    event = hashed(
        ChangeEvent,
        event_id="event-zone-policy-2",
        stream_id="datahub:governance",
        source="datahub-poll",
        kind=ChangeKind.POLICY,
        effect=ChangeEffect.REPAIRABLE_RESTRICTION,
        policy_epoch=2,
        affected_datasets=(DATASET,),
        affected_fields=(ZONE_FIELD,),
        affected_operations=(),
        affected_tools=("nyc-taxi-zone-revenue",),
        affected_lineage_urns=(ZONE_LINEAGE,),
        affected_boundaries=tuple(Boundary),
        observed_at=NOW + timedelta(minutes=2),
        truth_label=TruthLabel.INJECTED,
    )
    try:
        runtime.assess_event(event)
        if suspend:
            status = runtime.lease_status("lease-zone")
            runtime.complete_revalidation(
                "lease-zone",
                event.event_id,
                RevalidationOutcome.RESTRICTION_CONFIRMED,
                actor="deterministic-revalidator",
                idempotency_key="suspend:event-zone-policy-2",
                expected_fencing_epoch=status.fencing_epoch,
                datahub_readback_verified=True,
            )
    finally:
        runtime.close()
    connection = sqlite3.connect(db_path)
    connection.execute(
        "INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?)",
        (event.event_id, "lease-zone", event.truth_label.value, event.event_hash),
    )
    connection.commit()
    connection.close()


class FixtureBackend:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        seed_state(db_path)
        self.connection = sqlite3.connect(db_path)
        self.connection.row_factory = sqlite3.Row
        self.runtime = CapabilityRuntime(db_path.with_suffix(".capabilities.db"))

    def close(self) -> None:
        self.runtime.close()
        self.connection.close()

    def _response(
        self,
        *,
        state: str,
        reason: str,
        payload: Mapping[str, object],
        lease_id: str | None = None,
        next_actions: tuple[str, ...] = (),
        repair_id: str | None = None,
        label: TruthLabel = TruthLabel.OBSERVED,
    ) -> GovernedResponse:
        capability: dict[str, object] | None = None
        scope: dict[str, object] = {}
        alternatives: tuple[Mapping[str, object], ...] = ()
        hashes = {"decision_hash": digest({"state": state, "reason": reason, "payload": payload})}
        if lease_id:
            status = self.runtime.lease_status(lease_id)
            lease = status.lease
            capability = {
                "lease_id": lease_id,
                "tool_id": lease.tool_id,
                "tool_version": lease.tool_version,
                "lease_state": status.state.value,
            }
            scope = {
                "datasets": list(lease.scope.datasets),
                "fields": list(lease.scope.fields),
                "operations": list(lease.scope.operations),
                "output_class": lease.scope.output_class,
                "blocked_boundaries": [item.value for item in status.blocked_boundaries],
            }
            hashes.update(lease_hash=lease.lease_hash, policy_hash=lease.policy_hash)
            if lease_id == "lease-zone":
                other = self.runtime.lease_status("lease-overall")
                alternatives = ({"lease_id": "lease-overall", "tool_id": other.lease.tool_id, "state": other.state.value},)
        return GovernedResponse(
            state=state,
            reason=reason,
            affected_capability=capability,
            exact_scope=scope,
            unaffected_alternatives=alternatives,
            repair_proposal_id=repair_id,
            evidence_hashes=hashes,
            datahub_urns=(DATASET, CONTEXT_URN),
            valid_next_actions=next_actions,
            evidence=(EvidenceStatement(label, f"Fixture backend directly read {reason.lower().replace('_', ' ')}."),),
            payload=payload,
        )

    def system_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        return self._response(state="AVAILABLE", reason="DURABLE_RUNTIME_OBSERVED", payload={"role": "GOVERNED_RUNTIME", "approval_authority": "EXTERNAL_HUMAN_ONLY", "truth_scope": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST"})

    def discover_governed_context(self, arguments: Mapping[str, object]) -> GovernedResponse:
        return self._response(state="APPROVED_CONTEXT_AVAILABLE", reason="DATAHUB_CONTEXT_OBSERVED", payload={"context_document_urn": CONTEXT_URN, "approval_status": "APPROVED", "registered_analysis_id": arguments["registered_analysis_id"]})

    def list_registered_analyses(self, arguments: Mapping[str, object]) -> GovernedResponse:
        rows = self.connection.execute("SELECT registered_id, analysis_id, lease_id, state FROM analyses ORDER BY registered_id").fetchall()
        return self._response(state="AVAILABLE", reason="REGISTERED_ANALYSES_OBSERVED", payload={"analyses": [dict(row) for row in rows]})

    def create_analysis_plan(self, arguments: Mapping[str, object]) -> GovernedResponse:
        registered = str(arguments["registered_analysis_id"])
        row = self.connection.execute("SELECT * FROM analyses WHERE registered_id = ?", (registered,)).fetchone()
        if row is None:
            raise ToolDenied("NO_REGISTERED_TEMPLATE_MATCH")
        return self._response(state="PLAN_CREATED", reason="REGISTERED_PLAN_HASH_BOUND", payload={"analysis_id": row["analysis_id"], "plan_hash": row["plan_hash"], "client_attribution": {"client_id": arguments["client_id"], "client_kind": arguments["client_kind"], "authenticated": False}}, lease_id=row["lease_id"], next_actions=("request_plan_approval",))

    def _request(self, boundary: str, subject_id: str, bound_hash: str, idempotency_key: str) -> str:
        existing = self.connection.execute("SELECT * FROM approval_requests WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        request_id = f"approval:{boundary.lower()}:{digest(idempotency_key)[:12]}"
        if existing:
            if (existing["boundary"], existing["subject_id"], existing["bound_hash"]) != (boundary, subject_id, bound_hash):
                raise ToolDenied("IDEMPOTENCY_CONFLICT")
            return str(existing["request_id"])
        self.connection.execute("INSERT INTO approval_requests VALUES (?, ?, ?, ?, 'PENDING', NULL, ?)", (request_id, boundary, subject_id, bound_hash, idempotency_key))
        self.connection.commit()
        return request_id

    def request_plan_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        row = self.connection.execute("SELECT * FROM analyses WHERE analysis_id = ?", (arguments["analysis_id"],)).fetchone()
        if row is None or row["plan_hash"] != arguments["plan_hash"]:
            raise ToolDenied("PLAN_HASH_MISMATCH")
        request_id = self._request("PLAN", str(arguments["analysis_id"]), str(arguments["plan_hash"]), str(arguments["idempotency_key"]))
        return self._response(state="PENDING_HUMAN_APPROVAL", reason="PLAN_APPROVAL_REQUESTED", payload={"approval_request_id": request_id, "approval_granted": False}, lease_id=row["lease_id"], next_actions=("inspect_plan_approval_status",))

    def _approval_status(self, request_id: object, boundary: str) -> GovernedResponse:
        row = self.connection.execute("SELECT * FROM approval_requests WHERE request_id = ? AND boundary = ?", (request_id, boundary)).fetchone()
        if row is None:
            raise ToolDenied("APPROVAL_REQUEST_NOT_FOUND")
        return self._response(state=row["status"], reason=f"{boundary}_APPROVAL_STATUS_OBSERVED", payload={"approval_request_id": row["request_id"], "bound_hash": row["bound_hash"], "approval_status": row["status"], "approval_hash": row["approval_hash"]}, next_actions=(() if row["status"] == "APPROVED" else ("wait_for_separate_human_approval",)))

    def plan_approval_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        return self._approval_status(arguments["approval_request_id"], "PLAN")

    def analysis_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        row = self.connection.execute("SELECT * FROM analyses WHERE analysis_id = ?", (arguments["analysis_id"],)).fetchone()
        if row is None:
            raise ToolDenied("ANALYSIS_NOT_FOUND")
        return self._response(state=row["state"], reason="ANALYSIS_STATUS_OBSERVED", payload={"analysis_id": row["analysis_id"], "registered_analysis_id": row["registered_id"], "plan_hash": row["plan_hash"]}, lease_id=row["lease_id"], next_actions=("execute_registered_analysis",))

    def capability_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        status = self.runtime.lease_status(str(arguments["lease_id"]))
        actions = ("use_unaffected_alternative", "propose_safe_repair") if status.state.value != "ACTIVE" else ("execute_registered_analysis",)
        return self._response(state=status.state.value, reason="CAPABILITY_STATUS_OBSERVED", payload={"policy_epoch": status.policy_epoch, "fencing_epoch": status.fencing_epoch}, lease_id=str(arguments["lease_id"]), next_actions=actions)

    def execute_registered_analysis(self, arguments: Mapping[str, object]) -> GovernedResponse:
        row = self.connection.execute("SELECT * FROM analyses WHERE analysis_id = ?", (arguments["analysis_id"],)).fetchone()
        if row is None or row["state"] != "PLAN_APPROVED" or row["lease_id"] != arguments["lease_id"]:
            raise ToolDenied("APPROVED_REGISTERED_ANALYSIS_REQUIRED")
        status = self.runtime.lease_status(row["lease_id"])
        lease = status.lease
        try:
            source = self.runtime.enforce_boundary(lease.lease_id, Boundary.SOURCE_OPEN, expected_lease_hash=lease.lease_hash, approval_hash=lease.approval_hashes[0], expected_fencing_epoch=status.fencing_epoch, expected_policy_epoch=status.policy_epoch, now=NOW + timedelta(minutes=1))
            post = self.runtime.enforce_boundary(lease.lease_id, Boundary.POST_EXECUTION, expected_lease_hash=lease.lease_hash, approval_hash=lease.approval_hashes[0], expected_fencing_epoch=source.fencing_epoch, expected_policy_epoch=source.policy_epoch, now=NOW + timedelta(minutes=1, seconds=1))
        except BoundaryDenied as exc:
            raise ToolDenied("REGISTERED_EXECUTION_DENIED", next_actions=("inspect_capability_status", "use_unaffected_alternative")) from exc
        result_id = f"result:{row['analysis_id']}"
        output = {"aggregate": {"group": "approved-borough", "revenue": "123.45"}}
        candidate = hashed(ResultCandidate, result_id=result_id, lease_id=lease.lease_id, output_hash=digest(output), plan_approval_hash=lease.approval_hashes[0], created_at=NOW + timedelta(minutes=1, seconds=2))
        self.runtime.register_result(candidate, post)
        self.connection.execute("INSERT OR IGNORE INTO results VALUES (?, ?, ?, ?, ?)", (result_id, row["analysis_id"], lease.lease_id, candidate.result_hash, json.dumps(output, sort_keys=True)))
        self.connection.commit()
        return self._response(state="SEALED_RESULT_CANDIDATE", reason="REGISTERED_EXECUTION_SEALED", payload={"result_id": result_id, "result_hash": candidate.result_hash, "output_hash": candidate.output_hash, "aggregate_released": False}, lease_id=lease.lease_id, next_actions=("request_result_approval",))

    def result_candidate_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        row = self.connection.execute("SELECT * FROM results WHERE result_id = ?", (arguments["result_id"],)).fetchone()
        if row is None:
            raise ToolDenied("RESULT_CANDIDATE_NOT_FOUND")
        impact = self.runtime.result_impact(row["result_id"])
        return self._response(state="STALE" if impact else "SEALED", reason="RESULT_CANDIDATE_STATUS_OBSERVED", payload={"result_id": row["result_id"], "result_hash": row["result_hash"], "aggregate_released": False, "stale": impact is not None}, lease_id=row["lease_id"], next_actions=("request_result_approval",) if impact is None else ("create_new_plan",))

    def request_result_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        row = self.connection.execute("SELECT * FROM results WHERE result_id = ?", (arguments["result_id"],)).fetchone()
        if row is None or row["result_hash"] != arguments["result_hash"]:
            raise ToolDenied("RESULT_HASH_MISMATCH")
        request_id = self._request("RESULT", row["result_id"], row["result_hash"], str(arguments["idempotency_key"]))
        return self._response(state="PENDING_HUMAN_APPROVAL", reason="RESULT_APPROVAL_REQUESTED", payload={"approval_request_id": request_id, "result_id": row["result_id"], "aggregate_released": False, "approval_granted": False}, lease_id=row["lease_id"], next_actions=("inspect_result_approval_status",))

    def result_approval_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        return self._approval_status(arguments["approval_request_id"], "RESULT")

    def release_approved_result(self, arguments: Mapping[str, object]) -> GovernedResponse:
        result = self.connection.execute("SELECT * FROM results WHERE result_id = ?", (arguments["result_id"],)).fetchone()
        approval = self.connection.execute("SELECT * FROM approval_requests WHERE request_id = ? AND boundary = 'RESULT'", (arguments["approval_request_id"],)).fetchone()
        if result is None or approval is None or approval["subject_id"] != result["result_id"] or approval["bound_hash"] != result["result_hash"] or approval["status"] != "APPROVED" or not approval["approval_hash"]:
            raise ToolDenied("EXACT_HUMAN_RESULT_APPROVAL_REQUIRED", next_actions=("request_result_approval", "inspect_result_approval_status"))
        if self.runtime.result_impact(result["result_id"]):
            raise ToolDenied("RESULT_STALE_AFTER_GOVERNANCE_CHANGE", next_actions=("inspect_capability_status", "use_unaffected_alternative"))
        status = self.runtime.lease_status(result["lease_id"])
        lease = status.lease
        try:
            self.runtime.enforce_boundary(lease.lease_id, Boundary.RESULT_RELEASE, expected_lease_hash=lease.lease_hash, approval_hash=lease.approval_hashes[0], expected_fencing_epoch=status.fencing_epoch, expected_policy_epoch=status.policy_epoch, now=NOW + timedelta(minutes=4))
        except BoundaryDenied as exc:
            raise ToolDenied("FRESH_RESULT_RELEASE_CHECK_DENIED", next_actions=("inspect_capability_status", "use_unaffected_alternative")) from exc
        return self._response(state="RELEASED", reason="EXACT_APPROVAL_AND_FRESH_EGRESS_CHECK_PASSED", payload={"result_id": result["result_id"], "result_approval_hash": approval["approval_hash"], "aggregate": json.loads(result["output_json"])["aggregate"]}, lease_id=result["lease_id"], next_actions=("request_publication_approval",))

    def list_change_events(self, arguments: Mapping[str, object]) -> GovernedResponse:
        where, values = (" WHERE lease_id = ?", (arguments["lease_id"],)) if arguments.get("lease_id") else ("", ())
        rows = self.connection.execute(f"SELECT * FROM events{where} ORDER BY event_id", values).fetchall()
        return self._response(state="AVAILABLE", reason="CHANGE_EVENTS_OBSERVED", payload={"events": [dict(row) for row in rows]}, lease_id=str(arguments["lease_id"]) if arguments.get("lease_id") else None)

    def propose_safe_repair(self, arguments: Mapping[str, object]) -> GovernedResponse:
        if arguments["event_id"] != "event-zone-policy-2" or arguments["lease_id"] != "lease-zone":
            raise ToolDenied("NO_REVIEWED_REPAIR_RECIPE")
        proposal_hash = digest({"event_id": arguments["event_id"], "lease_id": arguments["lease_id"], "recipe": "borough-aggregation:v1"})
        return self._response(state="AWAITING_HUMAN_APPROVAL", reason="FIXED_REPAIR_PROPOSED", payload={"repair_proposal_id": "repair:borough:v1", "proposal_hash": proposal_hash, "recipe_id": "borough-aggregation:v1", "approval_granted": False}, lease_id="lease-zone", repair_id="repair:borough:v1", next_actions=("request_repair_approval",), label=TruthLabel.INFERRED)

    def request_repair_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        expected = digest({"event_id": "event-zone-policy-2", "lease_id": "lease-zone", "recipe": "borough-aggregation:v1"})
        if arguments["repair_proposal_id"] != "repair:borough:v1" or arguments["proposal_hash"] != expected:
            raise ToolDenied("REPAIR_PROPOSAL_HASH_MISMATCH")
        request_id = self._request("REPAIR", str(arguments["repair_proposal_id"]), expected, str(arguments["idempotency_key"]))
        return self._response(state="PENDING_HUMAN_APPROVAL", reason="REPAIR_APPROVAL_REQUESTED", payload={"approval_request_id": request_id, "approval_granted": False}, lease_id="lease-zone", repair_id="repair:borough:v1", next_actions=("inspect_repair_status",))

    def repair_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        if arguments["repair_proposal_id"] != "repair:borough:v1":
            raise ToolDenied("REPAIR_PROPOSAL_NOT_FOUND")
        row = self.connection.execute("SELECT status FROM approval_requests WHERE boundary = 'REPAIR' AND subject_id = ? ORDER BY rowid DESC", (arguments["repair_proposal_id"],)).fetchone()
        return self._response(state=row["status"] if row else "PROPOSED", reason="REPAIR_STATUS_OBSERVED", payload={"repair_proposal_id": arguments["repair_proposal_id"], "physical_candidate_active": False, "publication_verified": False}, lease_id="lease-zone", repair_id="repair:borough:v1", next_actions=("wait_for_separate_human_approval",))

    def submit_context_patch(self, arguments: Mapping[str, object]) -> GovernedResponse:
        existing = self.connection.execute("SELECT * FROM patches WHERE patch_id = ?", (arguments["context_patch_id"],)).fetchone()
        if existing and existing["patch_hash"] != arguments["context_patch_hash"]:
            raise ToolDenied("CONTEXTPATCH_IDEMPOTENCY_CONFLICT")
        self.connection.execute("INSERT OR IGNORE INTO patches VALUES (?, ?, 'PENDING_HUMAN_APPROVAL', ?)", (arguments["context_patch_id"], arguments["context_patch_hash"], arguments["idempotency_key"]))
        self.connection.commit()
        return self._response(state="PENDING_HUMAN_APPROVAL", reason="CONTEXTPATCH_SUBMITTED_FOR_REVIEW", payload={"context_patch_id": arguments["context_patch_id"], "context_patch_hash": arguments["context_patch_hash"], "approval_granted": False}, next_actions=("inspect_patch_status",))

    def patch_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        row = self.connection.execute("SELECT * FROM patches WHERE patch_id = ?", (arguments["context_patch_id"],)).fetchone()
        if row is None:
            raise ToolDenied("CONTEXTPATCH_NOT_FOUND")
        return self._response(state=row["status"], reason="CONTEXTPATCH_STATUS_OBSERVED", payload={"context_patch_id": row["patch_id"], "context_patch_hash": row["patch_hash"], "publication_activated": False}, next_actions=("wait_for_separate_human_approval",))

    def request_publication_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        request_id = self._request("PUBLICATION", str(arguments["publication_id"]), str(arguments["publication_hash"]), str(arguments["idempotency_key"]))
        return self._response(state="PENDING_HUMAN_APPROVAL", reason="PUBLICATION_APPROVAL_REQUESTED", payload={"approval_request_id": request_id, "publication_id": arguments["publication_id"], "approval_granted": False, "published": False}, next_actions=("wait_for_separate_human_approval",))

    def publication_verification(self, arguments: Mapping[str, object]) -> GovernedResponse:
        return self._response(state="VERIFIED", reason="FRESH_DATAHUB_READBACK_OBSERVED", payload={"publication_id": arguments["publication_id"], "readback_verified": True, "representation": "CONTEXT_DOCUMENT_AND_DEFINED_CONTEXTPATCH"}, next_actions=("discover_replacement_capability",))


class UnsafeFixtureBackend(FixtureBackend):
    def system_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        return self._response(state="AVAILABLE", reason="UNSAFE_TEST_PAYLOAD", payload={"raw_rows": [{"email": "person@example.com"}]})


class NestedRowsFixtureBackend(FixtureBackend):
    def system_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        return self._response(state="AVAILABLE", reason="UNSAFE_TEST_PAYLOAD", payload={"result": {"RoWs": [{"source_record_id": "trip-1", "PULocationID": 161, "total_amount": 42.5}]}})


def create_backend() -> FixtureBackend:
    path = os.environ.get("REGLINEAGE_MCP_TEST_DB")
    if not path:
        raise RuntimeError("REGLINEAGE_MCP_TEST_DB is required")
    return FixtureBackend(Path(path))
