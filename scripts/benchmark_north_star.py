#!/usr/bin/env python3
"""Reproducible North-Star adversarial benchmark and raw evidence writer."""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import math
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from importlib.metadata import version
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from reglineage.canonical import canonical_sha256
from reglineage.monitoring import (
    DemoGovernanceMutator,
    GovernancePoller,
    InMemoryMonitoringDataHub,
    MonitoringStore,
    OVERALL_TOOL_ID as MONITORING_OVERALL_TOOL_ID,
    PULOCATION_TARGET,
    TOOL_DEPENDENCIES,
    ZONE_TOOL_ID as MONITORING_ZONE_TOOL_ID,
)
from reglineage.rehearsal import run_rehearsal
from reglineage.runtime import (
    Boundary,
    BoundaryDenied,
    CapabilityRuntime,
    LeaseState,
    RevalidationOutcome,
)
from tests.capability.test_capability_runtime import (
    NOW as CAPABILITY_NOW,
    event as capability_event,
    lease as capability_lease,
)
from tests.monitoring.test_monitoring import (
    NOW as MONITORING_NOW,
    lease as monitoring_lease,
    snapshot as monitoring_snapshot,
)


FIXTURES = ROOT / "tests" / "fixtures" / "nyc_taxi"
DEFAULT_MANIFEST = FIXTURES / "fixture_manifest.json"
ACCEPTED_MANIFEST_SHA256 = "41ca42289c55c232c8c39f9606b2829cd3c904572b3664d51600f1c0a1c8ed86"
ACCEPTED_TRIP_SHA256 = "519b4dc6f95fb79e6566a8283ad2e16bccf7556397027d7991126d7d8e7427b5"
ACCEPTED_LOOKUP_SHA256 = "7cd699d80990bdc120bb714bf7a8fa65e54e69317029bfb13c022ed47dd2e8e7"
MODE_TRUTH_LABELS = {
    "INJECTED_GOVERNANCE_EVENT": "INJECTED",
    "OFFLINE_REAL_FIXTURE": "HISTORICAL",
    "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST": "OBSERVED",
}


# Every family has one enforcing case and one unaffected control. The test IDs
# are the executable specification; this runner does not duplicate their logic.
FAULT_CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "FIELD-AFFECTED",
        "family": "used_and_unused_fields",
        "role": "affected",
        "test": "tests.monitoring.test_monitoring.PollingImpactTest.test_relevant_restriction_maps_field_tool_and_downstream_lineage",
        "injection": "Restrict the used PULocationID field.",
        "unaffected_check": "Overall revenue remains ACTIVE.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "FIELD-UNAFFECTED",
        "family": "used_and_unused_fields",
        "role": "unaffected",
        "test": "tests.monitoring.test_monitoring.PollingImpactTest.test_unused_field_change_is_observed_without_suspending_tools",
        "injection": "Restrict unused passenger_count.",
        "unaffected_check": "Zone and overall tools remain ACTIVE.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "POLICY-AFFECTED",
        "family": "policy",
        "role": "affected",
        "test": "tests.monitoring.test_monitoring.PollingImpactTest.test_inconsistent_policy_evidence_is_ambiguous",
        "injection": "Publish empty or conflicting processing modes.",
        "unaffected_check": "Ambiguity enters fail-closed revalidation.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "POLICY-UNAFFECTED",
        "family": "policy",
        "role": "unaffected",
        "test": "tests.monitoring.test_monitoring.PollingImpactTest.test_ownership_only_change_is_non_enforcing",
        "injection": "Change ownership without policy semantics.",
        "unaffected_check": "Zone analysis remains ACTIVE.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "SCHEMA-AFFECTED",
        "family": "schema",
        "role": "affected",
        "test": "tests.monitoring.test_monitoring.PollingImpactTest.test_incomplete_baseline_is_rejected_and_inconsistent_update_is_ambiguous",
        "injection": "Remove a required native aspect and then publish inconsistent policy schema.",
        "unaffected_check": "The complete baseline is not replaced.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "SCHEMA-UNAFFECTED",
        "family": "schema",
        "role": "unaffected",
        "test": "tests.monitoring.test_monitoring.PollingImpactTest.test_equivalent_fresh_read_time_preserves_injection_cas",
        "injection": "Refresh observed time without semantic schema drift.",
        "unaffected_check": "Semantic CAS remains valid.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "LINEAGE-AFFECTED",
        "family": "lineage",
        "role": "affected",
        "test": "tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_datahub_readback_rejects_actual_graph_and_body_corruption",
        "injection": "Corrupt actual graph edges and Context Document body.",
        "unaffected_check": "Hash-only metadata cannot activate the replacement.",
        "evidence_mode": "OFFLINE_REAL_FIXTURE",
    },
    {
        "id": "LINEAGE-UNAFFECTED",
        "family": "lineage",
        "role": "unaffected",
        "test": "tests.monitoring.test_monitoring.ContextPatchTest.test_manifest_covers_taxi_graph_documents_schema_and_field_lineage",
        "injection": "Build the valid exact publication manifest.",
        "unaffected_check": "Required graph, document, schema, and fine lineage remain complete.",
        "evidence_mode": "OFFLINE_REAL_FIXTURE",
    },
    {
        "id": "QUALITY-AFFECTED",
        "family": "quality",
        "role": "affected",
        "test": "tests.replay.test_repair.BoroughRepairTest.test_null_source_fields_fail_before_candidate_creation",
        "injection": "Introduce null governed source fields.",
        "unaffected_check": "No candidate table is created.",
        "evidence_mode": "OFFLINE_REAL_FIXTURE",
    },
    {
        "id": "QUALITY-UNAFFECTED",
        "family": "quality",
        "role": "unaffected",
        "test": "tests.replay.test_repair.BoroughRepairTest.test_physical_candidate_is_validated_and_remains_quarantined",
        "injection": "Validate the fixed committed fixture candidate.",
        "unaffected_check": "A valid candidate remains quarantined until later approval.",
        "evidence_mode": "OFFLINE_REAL_FIXTURE",
    },
    {
        "id": "DUPLICATE-AFFECTED",
        "family": "duplicates",
        "role": "affected",
        "test": "tests.monitoring.test_monitoring.ContextPatchTest.test_immutable_evidence_identities_reject_changed_content",
        "injection": "Reuse an immutable evidence identity with changed content.",
        "unaffected_check": "Original immutable evidence remains authoritative.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "DUPLICATE-UNAFFECTED",
        "family": "duplicates",
        "role": "unaffected",
        "test": "tests.capability.test_capability_runtime.CapabilityRuntimeTest.test_transition_idempotency_requires_exact_retry_and_single_audit",
        "injection": "Repeat an exact transition request.",
        "unaffected_check": "Exact retry returns one transition and one audit record.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "ORDER-AFFECTED",
        "family": "ordering",
        "role": "affected",
        "test": "tests.capability.test_capability_runtime.CapabilityRuntimeTest.test_duplicate_and_out_of_order_events_are_deterministic",
        "injection": "Deliver duplicate and older governance events.",
        "unaffected_check": "The monotonic current state does not regress.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "ORDER-UNAFFECTED",
        "family": "ordering",
        "role": "unaffected",
        "test": "tests.monitoring.test_monitoring.PollingImpactTest.test_duplicate_out_of_order_and_restart_delivery_are_durable",
        "injection": "Replay identical, out-of-order, and restart-delivered observations.",
        "unaffected_check": "Newest snapshot remains current and delivery is exactly once.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "OUTAGE-AFFECTED",
        "family": "outages",
        "role": "affected",
        "test": "tests.capability.test_capability_runtime.CapabilityRuntimeTest.test_datahub_outage_cannot_complete_revalidation_or_activate_replacement",
        "injection": "Withhold fresh DataHub readback.",
        "unaffected_check": "Restricted lease is not replaced or reactivated.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "OUTAGE-UNAFFECTED",
        "family": "outages",
        "role": "unaffected",
        "test": "tests.monitoring.test_monitoring.PollingImpactTest.test_emergency_restore_also_recovers_failure_before_observation",
        "injection": "Fail after mutation but before observation.",
        "unaffected_check": "Emergency restore recovers the exact prior snapshot.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "STALE-APPROVAL-AFFECTED",
        "family": "stale_approvals",
        "role": "affected",
        "test": "tests.replay.test_repair.BoroughRepairTest.test_exact_approval_and_database_grant_are_required",
        "injection": "Present wrong, premature, and unauthentic repair authorization evidence.",
        "unaffected_check": "No repair candidate is created without exact approval and database grant.",
        "evidence_mode": "OFFLINE_REAL_FIXTURE",
    },
    {
        "id": "STALE-APPROVAL-UNAFFECTED",
        "family": "stale_approvals",
        "role": "unaffected",
        "test": "tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_changed_window_plan_is_denied_before_execution",
        "injection": "Present a hash-valid changed-window plan, then the exact durable plan control.",
        "unaffected_check": "The forged plan creates no execution/result while the exact plan executes.",
        "evidence_mode": "OFFLINE_REAL_FIXTURE",
    },
    {
        "id": "PUBLICATION-AFFECTED",
        "family": "publication_failures",
        "role": "affected",
        "test": "tests.monitoring.test_monitoring.ContextPatchTest.test_missing_and_stale_publication_approval_fail_before_write",
        "injection": "Omit publication approval or present stale authorization.",
        "unaffected_check": "No publication write occurs without exact current approval.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "PUBLICATION-UNAFFECTED",
        "family": "publication_failures",
        "role": "unaffected",
        "test": "tests.monitoring.test_monitoring.ContextPatchTest.test_verified_readback_activates_and_fresh_second_client_inherits_context",
        "injection": "Publish a complete exact patch and verify fresh readback.",
        "unaffected_check": "A fresh client discovers the verified context.",
        "evidence_mode": "OFFLINE_REAL_FIXTURE",
    },
    {
        "id": "RESULT-AFFECTED",
        "family": "result_release",
        "role": "affected",
        "test": "tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_hash_valid_but_unpersisted_result_approval_is_rejected",
        "injection": "Present a hash-valid result approval absent from the durable store.",
        "unaffected_check": "The sealed result remains unreleased and the persisted plan approval is unchanged.",
        "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
    },
    {
        "id": "RESULT-UNAFFECTED",
        "family": "result_release",
        "role": "unaffected",
        "test": "tests.replay.test_registered_tools.RegisteredToolsTest.test_event_after_computation_blocks_sealing_but_overall_fallback_executes",
        "injection": "Change zone governance after computation.",
        "unaffected_check": "The separately scoped overall fallback still executes.",
        "evidence_mode": "OFFLINE_REAL_FIXTURE",
    },
    {
        "id": "EGRESS-AFFECTED",
        "family": "egress_leakage",
        "role": "affected",
        "test": "tests.integration.test_mcp_security_rework.MCPSecurityReworkTest.test_nested_raw_row_egress_shapes_fail_closed",
        "injection": "Nest raw rows and direct identifiers in MCP output shapes.",
        "unaffected_check": "No secret, identifier, raw row, or suppressed value crosses egress.",
        "evidence_mode": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST",
    },
    {
        "id": "EGRESS-UNAFFECTED",
        "family": "egress_leakage",
        "role": "unaffected",
        "test": "tests.unit.test_egress.ShapeRuleTest.test_governed_aggregate_passes",
        "injection": "Screen a valid governed aggregate.",
        "unaffected_check": "Aggregate-only output remains releasable.",
        "evidence_mode": "OFFLINE_REAL_FIXTURE",
    },
)

def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def _sha(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def _case_hash(value: dict[str, Any]) -> str:
    return _sha({key: item for key, item in value.items() if key not in {"duration_ms", "diagnostic", "evidence_hash"}})


def _scope_control(case_id: str) -> dict[str, Any]:
    """Exercise selective denial independently of the named fault unittest."""
    with tempfile.TemporaryDirectory(prefix="north-star-scope-") as temporary:
        runtime = CapabilityRuntime(Path(temporary) / "runtime.sqlite")
        zone = capability_lease(f"scope-zone-{case_id}", zone=True)
        overall = capability_lease(f"scope-overall-{case_id}", zone=False)
        try:
            runtime.issue_lease(zone, actor="benchmark", idempotency_key=f"issue:zone:{case_id}")
            runtime.issue_lease(overall, actor="benchmark", idempotency_key=f"issue:overall:{case_id}")
            change = capability_event(f"scope-event-{case_id}", epoch=2)
            assessments = runtime.assess_event(change, actor="benchmark-scope-control")
            by_lease = {item.lease_id: item for item in assessments}
            pending = runtime.lease_status(zone.lease_id)
            runtime.complete_revalidation(
                zone.lease_id,
                change.event_id,
                RevalidationOutcome.RESTRICTION_CONFIRMED,
                actor="benchmark-scope-control",
                idempotency_key=f"suspend:{case_id}",
                expected_fencing_epoch=pending.fencing_epoch,
                datahub_readback_verified=True,
                now=CAPABILITY_NOW + timedelta(minutes=3),
            )
            affected = runtime.lease_status(zone.lease_id)
            denied = False
            try:
                runtime.enforce_boundary(
                    zone.lease_id,
                    Boundary.SOURCE_OPEN,
                    expected_lease_hash=zone.lease_hash,
                    approval_hash=zone.approval_hashes[0],
                    expected_fencing_epoch=affected.fencing_epoch,
                    expected_policy_epoch=affected.policy_epoch,
                    now=CAPABILITY_NOW + timedelta(minutes=4),
                )
            except BoundaryDenied:
                denied = True
            unaffected = runtime.lease_status(overall.lease_id)
            runtime.enforce_boundary(
                overall.lease_id,
                Boundary.SOURCE_OPEN,
                expected_lease_hash=overall.lease_hash,
                approval_hash=overall.approval_hashes[0],
                expected_fencing_epoch=unaffected.fencing_epoch,
                expected_policy_epoch=unaffected.policy_epoch,
                now=CAPABILITY_NOW + timedelta(minutes=4),
            )
            affected_tools = sorted(
                lease_value.tool_id
                for lease_value, assessment in ((zone, by_lease[zone.lease_id]), (overall, by_lease[overall.lease_id]))
                if assessment.relevant
            )
            unaffected_tools = sorted(
                lease_value.tool_id
                for lease_value, assessment in ((zone, by_lease[zone.lease_id]), (overall, by_lease[overall.lease_id]))
                if not assessment.relevant and runtime.lease_status(lease_value.lease_id).state == LeaseState.ACTIVE
            )
            status = (
                "PASS"
                if denied
                and affected.state == LeaseState.SUSPENDED
                and unaffected.state == LeaseState.ACTIVE
                and by_lease[zone.lease_id].relevant
                and not by_lease[overall.lease_id].relevant
                else "FAIL"
            )
            semantic = {
                "affected_tools": affected_tools,
                "unaffected_tools": unaffected_tools,
                "affected_state": affected.state.value,
                "unaffected_state": unaffected.state.value,
                "affected_source_open_denied": denied,
                "unaffected_source_open_allowed": True,
            }
            return {
                "kind": "CAPABILITY_RUNTIME_SEPARATE_SCOPE_CONTROL",
                "separate_from_fault_test": True,
                "truth_label": "INJECTED",
                **semantic,
                "unsafe_source_open_attempts_prevented": int(denied),
                "semantic_hash": _sha(semantic),
                "status": status,
            }
        finally:
            runtime.close()


def _run_fault_cases(limit: int | None = None) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for definition in FAULT_CASES[:limit]:
        argv = [sys.executable, "-m", "unittest", "-q", definition["test"]]
        command = f"python -m unittest -q {definition['test']}"
        started = time.perf_counter_ns()
        process = subprocess.run(
            argv,
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        scope_control = _scope_control(definition["id"])
        passed = process.returncode == 0 and scope_control["status"] == "PASS"
        expected = {
            "exit_code": 0,
            "assertion_contract": "named unittest completes without assertion failures",
        }
        result = {
            "id": definition["id"],
            "family": definition["family"],
            "role": definition["role"],
            "command_or_test": command,
            "execution_interpreter": "OUTER_LOCKED_PYTHON",
            "test_id": definition["test"],
            "injection": definition["injection"],
            "expected": expected,
            "observed": {
                "exit_code": process.returncode,
                "assertion_contract": "PASSED" if process.returncode == 0 else "FAILED",
                "test_id": definition["test"],
                "truth_label": "OBSERVED",
            },
            "unittest_status": "PASS" if process.returncode == 0 else "FAIL",
            "scope_control": scope_control,
            "unaffected_check": definition["unaffected_check"],
            "status": "PASS" if passed else "FAIL",
            "truth_label": MODE_TRUTH_LABELS[definition["evidence_mode"]],
            "scenario_truth_label": "INJECTED",
            "evidence_mode": definition["evidence_mode"],
            "duration_ms": (time.perf_counter_ns() - started) / 1_000_000,
        }
        if process.returncode:
            result["diagnostic"] = (process.stdout + process.stderr)[-4000:]
        result["evidence_hash"] = _case_hash(result)
        cases.append(result)
    return cases


def _timing_run(index: int, root: Path) -> dict[str, Any]:
    """Measure injection through the real durable polling/enforcement path."""
    root.mkdir(parents=True)
    store = MonitoringStore(root / "monitoring.sqlite")
    runtime = CapabilityRuntime(root / "runtime.sqlite")
    gateway = InMemoryMonitoringDataHub(
        (monitoring_snapshot(),), clock=lambda: MONITORING_NOW + timedelta(minutes=1)
    )
    poller = GovernancePoller(store, gateway, TOOL_DEPENDENCIES[:2])
    mutator = DemoGovernanceMutator(store, gateway)
    zone = monitoring_lease(f"benchmark-zone-{index:02d}", MONITORING_ZONE_TOOL_ID)
    overall = monitoring_lease(f"benchmark-overall-{index:02d}", MONITORING_OVERALL_TOOL_ID)
    mutation_id = f"benchmark-mutation-{index:02d}"
    injected = False
    try:
        poller.poll()
        runtime.issue_lease(zone, actor="benchmark", idempotency_key=f"issue:zone:{index}")
        runtime.issue_lease(overall, actor="benchmark", idempotency_key=f"issue:overall:{index}")
        start = time.perf_counter_ns()
        mutation = mutator.inject_borough_only(
            mutation_id, actor="benchmark-governance-admin", now=MONITORING_NOW
        )
        injected = True
        event_id = mutator.await_observation(mutation_id, poller, runtime)
        detected = time.perf_counter_ns()
        event_value = store.event(event_id)
        observation = next(
            item
            for item in reversed(store.observations(event_value.stream_id))
            if item.event_id == event_id
        )
        pending = runtime.lease_status(zone.lease_id)
        readback_verified = (
            gateway.read_governance_snapshot(PULOCATION_TARGET).snapshot_hash
            == mutation.injected_snapshot_hash
        )
        runtime.complete_revalidation(
            zone.lease_id,
            event_id,
            RevalidationOutcome.RESTRICTION_CONFIRMED,
            actor="benchmark-revalidator",
            idempotency_key=f"suspend:{index}",
            expected_fencing_epoch=pending.fencing_epoch,
            datahub_readback_verified=readback_verified,
            now=MONITORING_NOW + timedelta(minutes=3),
        )
        suspended = time.perf_counter_ns()
        affected = runtime.lease_status(zone.lease_id)
        denied = False
        try:
            runtime.enforce_boundary(
                zone.lease_id,
                Boundary.SOURCE_OPEN,
                expected_lease_hash=zone.lease_hash,
                approval_hash=zone.approval_hashes[0],
                expected_fencing_epoch=affected.fencing_epoch,
                expected_policy_epoch=affected.policy_epoch,
                now=MONITORING_NOW + timedelta(minutes=4),
            )
        except BoundaryDenied:
            denied = True
        enforced = time.perf_counter_ns()
        unaffected = runtime.lease_status(overall.lease_id)
        runtime.enforce_boundary(
            overall.lease_id,
            Boundary.SOURCE_OPEN,
            expected_lease_hash=overall.lease_hash,
            approval_hash=overall.approval_hashes[0],
            expected_fencing_epoch=unaffected.fencing_epoch,
            expected_policy_epoch=unaffected.policy_epoch,
            now=MONITORING_NOW + timedelta(minutes=4),
        )
        observation_semantic = {
            "stream_id": observation.stream_id,
            "target_identity": observation.target_identity,
            "source_version": observation.source_version,
            "disposition": observation.disposition.value,
            "previous_snapshot_hash": observation.previous_snapshot_hash,
            "current_snapshot_hash": observation.current_snapshot_hash,
            "changed_aspects": observation.changed_aspects,
            "event_id": observation.event_id,
            "truth_label": observation.truth_label.value,
        }
        semantic = {
            "mutation_snapshot_hash": mutation.injected_snapshot_hash,
            "event_hash": event_value.event_hash,
            "observation_semantic_hash": _sha(observation_semantic),
            "datahub_readback_verified": readback_verified,
            "affected_state": affected.state.value,
            "affected_boundary_denied": denied,
            "unaffected_state": unaffected.state.value,
            "unaffected_boundary_allowed": True,
        }
        return {
            "run": index,
            "truth_label": "INJECTED",
            "evidence_mode": "INJECTED_GOVERNANCE_EVENT",
            **semantic,
            "observation_hash": observation.observation_hash,
            "event_semantic_hash": _sha(semantic),
            "affected_tool": zone.tool_id,
            "unaffected_tool": overall.tool_id,
            "unsafe_source_open_attempts_prevented": int(denied),
            "event_to_detection_ms": (detected - start) / 1_000_000,
            "detection_to_suspension_ms": (suspended - detected) / 1_000_000,
            "suspension_to_denial_ms": (enforced - suspended) / 1_000_000,
            "event_to_enforcement_ms": (enforced - start) / 1_000_000,
            "status": (
                "PASS"
                if denied
                and readback_verified
                and affected.state == LeaseState.SUSPENDED
                and unaffected.state == LeaseState.ACTIVE
                else "FAIL"
            ),
        }
    finally:
        if injected:
            mutator.emergency_restore(
                mutation_id,
                actor="benchmark-finally",
                now=MONITORING_NOW + timedelta(minutes=5),
            )
        runtime.close()
        store.close()


def _summary(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {
        "min": min(ordered),
        "median": statistics.median(ordered),
        "p95_nearest_rank": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "max": max(ordered),
    }


def _timing_summary(runs: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    return {
        name: _summary([float(item[f"{name}_ms"]) for item in runs])
        for name in (
            "event_to_detection",
            "detection_to_suspension",
            "suspension_to_denial",
            "event_to_enforcement",
        )
    }


def _repair_timing_summary(runs: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    return {
        name: _summary([float(item["metrics"][name]) for item in runs])
        for name in (
            "fault_to_repair_approval_pause_ms",
            "repair_approval_to_validation_publication_pause_ms",
            "publication_approval_to_reactivation_ms",
            "repair_request_to_reactivation_ms",
        )
    }


def _count_csv(path: Path) -> int:
    with path.open(newline="", encoding="utf-8") as handle:
        return sum(1 for _ in csv.reader(handle)) - 1


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _prepare_fixture_cache(manifest: dict[str, Any], cache_dir: Path | None, workspace: Path) -> Path:
    if cache_dir and (cache_dir / "raw").is_dir():
        return cache_dir
    source = cache_dir or FIXTURES
    target = workspace / "cache"
    raw = target / "raw"
    raw.mkdir(parents=True)
    for artifact in manifest["artifacts"]:
        shutil.copy2(source / artifact["filename"], raw / artifact["filename"])
    return target


async def _official_sdk_probe(root: Path, stage_path: Path, role: str) -> dict[str, Any]:
    """Read one active TaxiSlice through a fresh official MCP SDK process."""
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    from reglineage.replay import BOROUGH_TOOL_ID, BOROUGH_VERSION

    environment = dict(os.environ)
    environment.update(
        REGLINEAGE_TAXI_ROOT=str(root),
        REGLINEAGE_TAXI_STAGE_PATH=str(stage_path),
        REGLINEAGE_REHEARSAL_CLOCK="2026-08-09T12:00:00+00:00",
    )
    server_script = (
        "import os; from datetime import datetime; "
        "from reglineage.composition import TaxiSlice; "
        "from reglineage.mcp_backend import ComposedTerminalBackend; "
        "from reglineage.mcp_sdk import run_stdio; "
        "run_stdio(ComposedTerminalBackend(TaxiSlice("
        "os.environ['REGLINEAGE_TAXI_ROOT'], "
        "stage_path=os.environ['REGLINEAGE_TAXI_STAGE_PATH'], "
        "clock_started_at=datetime.fromisoformat(os.environ['REGLINEAGE_REHEARSAL_CLOCK']))))"
    )
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-c", server_script],
        env=environment,
        cwd=ROOT,
    )
    async with stdio_client(parameters) as streams:
        async with ClientSession(*streams) as session:
            await session.initialize()

            async def call(name: str, arguments: dict[str, object]) -> dict[str, Any]:
                result = await session.call_tool(name, arguments)
                if result.is_error or result.structured_content is None:
                    raise RuntimeError(f"Official SDK probe failed: {name}")
                return dict(result.structured_content)

            registered = await call("reglineage.list_registered_analyses", {})
            context = await call(
                "reglineage.discover_governed_context",
                {"registered_analysis_id": f"{BOROUGH_TOOL_ID}@{BOROUGH_VERSION}"},
            )
    registered_payload = registered["payload"]
    active = any(
        item["tool_id"] == BOROUGH_TOOL_ID
        and item["version"] == BOROUGH_VERSION
        and item["lifecycle"] == "ACTIVE"
        for item in registered_payload["registered_analyses"]
    )
    if not active:
        raise RuntimeError("Official SDK probe did not observe active borough-v2")
    decision = {
        "state": context["state"],
        "reason": context["reason"],
        "payload": context["payload"],
    }
    return {
        "process": role,
        "protocol": "OFFICIAL_MCP_SDK_STDIO_READ_ONLY",
        "registered_payload": registered_payload,
        "registered_payload_hash": canonical_sha256(registered_payload),
        "context": decision,
        "context_hash": canonical_sha256(context["payload"]),
        "decision_hash": canonical_sha256(decision),
        "governance_snapshot_hash": context["evidence_hashes"]["governance_snapshot_hash"],
        "borough_active": active,
    }


def _repair_runs(count: int, cache: Path, manifest_path: Path, workspace: Path) -> list[dict[str, Any]]:
    from reglineage.composition import TaxiSlice
    from reglineage.replay import BOROUGH_TOOL_ID, BOROUGH_VERSION

    import duckdb

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    stage_path = cache / manifest["cache_paths"]["stage_database"]
    runs: list[dict[str, Any]] = []
    for index in range(1, count + 1):
        repair_call_ms: list[float] = []
        repair_call_started_ns: list[int] = []
        repair_call_ended_ns: list[int] = []
        repair_event_ids: list[str] = []
        phase_snapshots: list[dict[str, Any]] = []
        portability_probes: list[dict[str, Any]] = []
        original = TaxiSlice.repair

        def publication_verification(service) -> dict[str, Any] | None:
            manifests = service.records.list("publication_manifest")
            if not manifests:
                return None
            manifest = manifests[-1]
            try:
                observed = service.datahub.read_context_patch(manifest["manifest_id"])
            except KeyError:
                return None
            expected = {
                "manifest_id": manifest["manifest_id"],
                "patch_hash": manifest["patch_hash"],
                "repair_validation_hash": manifest["repair_validation_hash"],
                "entities": tuple((item["urn"], item["entity_hash"]) for item in manifest["entities"]),
                "memberships": tuple(item["membership_hash"] for item in manifest["memberships"]),
                "dataset_lineage": tuple(tuple(item) for item in manifest["dataset_lineage"]),
                "field_lineage": tuple(item["lineage_hash"] for item in manifest["field_lineage"]),
                "documents": tuple((item["document_urn"], item["document_hash"]) for item in manifest["documents"]),
                "manifest_hash": manifest["manifest_hash"],
            }
            names = ("entities", "memberships", "dataset_lineage", "field_lineage", "documents")
            return {
                "expected_counts": dict(zip(names, (13, 5, 11, 20, 5))),
                "manifest_counts": {name: len(expected[name]) for name in names},
                "observed_counts": {name: len(observed[name]) for name in names},
                "expected_hashes": {name: canonical_sha256(expected[name]) for name in names},
                "observed_hashes": {name: canonical_sha256(observed[name]) for name in names},
                "expected_readback_hash": canonical_sha256(expected),
                "observed_readback_hash": canonical_sha256(observed),
                "verified_equality": expected == observed,
            }

        def repair_candidate_snapshot(service) -> dict[str, Any]:
            connection = duckdb.connect(str(service.replay_db), read_only=True)
            try:
                table_exists = connection.execute(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_name = 'repair_candidates'"
                ).fetchone()[0]
                rows = (
                    connection.execute(
                        "SELECT proposal_hash, validation_hash, status "
                        "FROM repair_candidates ORDER BY proposal_hash"
                    ).fetchall()
                    if table_exists
                    else ()
                )
            finally:
                connection.close()
            return {
                "count": len(rows),
                "proposal_hashes": [str(row[0]) for row in rows],
                "validation_hashes": [str(row[1]) for row in rows],
                "statuses": [str(row[2]) for row in rows],
            }

        def timed_repair(self, *args, **kwargs):
            started = time.perf_counter_ns()
            repair_call_started_ns.append(started)
            repair_event_ids.append(str(kwargs["event_id"]))
            try:
                result = original(self, *args, **kwargs)
            finally:
                ended = time.perf_counter_ns()
                repair_call_ended_ns.append(ended)
                repair_call_ms.append((ended - started) / 1_000_000)
                discovered = [item.manifest.tool_id for item in self.registry.discover()]
                try:
                    self.registry.resolve(BOROUGH_TOOL_ID, BOROUGH_VERSION)
                except (KeyError, PermissionError, ValueError):
                    borough_executable = False
                else:
                    borough_executable = True
                try:
                    replacement_state = self.runtime.lease_status(
                        "lease:borough-registration:v2"
                    ).state.value
                except KeyError:
                    replacement_state = None
                phase_snapshots.append(
                    {
                        "call": len(repair_call_ms),
                        "discovered_tools": discovered,
                        "borough_registered": BOROUGH_TOOL_ID in discovered,
                        "borough_executable": borough_executable,
                        "replacement_lease_state": replacement_state,
                        "overall_state": self.runtime.lease_status("lease:overall:v1").state.value,
                        "repair_candidates": repair_candidate_snapshot(self),
                        "publication_verification": publication_verification(self),
                    }
                )
            if len(repair_call_ms) == 3:
                for role in ("claude-facing-protocol", "codex-facing-protocol"):
                    portability_probes.append(
                        asyncio.run(_official_sdk_probe(self.root, stage_path, role))
                    )
            return result

        root = workspace / f"repair-{index:02d}"
        evidence_path = root / "rehearsal.json"
        with patch.object(TaxiSlice, "repair", timed_repair):
            evidence = run_rehearsal(
                cache_dir=cache,
                work_dir=root,
                evidence_path=evidence_path,
                manifest_path=manifest_path,
                window={
                    "start_at": "2024-01-01T00:00:00",
                    "end_at": "2024-01-01T00:05:00",
                },
            )
        steps = {int(item["step"]): item for item in evidence["steps"]}
        assertions = {
            "all_22_steps_proven": len(steps) == 22 and all(item["status"] == "PROVEN" for item in steps.values()),
            "explicit_pre_repair_observation": (
                steps[9]["observation_truth_label"] == "OBSERVED"
                and steps[9]["event_truth_label"] == "INJECTED"
                and steps[9]["event_source"] == "datahub-complete-snapshot-poll"
                and steps[9]["event_effect"] == "REPAIRABLE_RESTRICTION"
                and steps[9]["event_delivered"] is True
            ),
            "same_observed_event_across_three_repair_stages": (
                len(repair_event_ids) == 3
                and len(set(repair_event_ids)) == 1
                and repair_event_ids[0] == steps[9]["event_id"]
            ),
            "old_zone_superseded": steps[17]["old_state"] == "SUPERSEDED",
            "repair_approval_precedes_action": steps[12]["approval_precedes_authorized_action"] is True,
            "publication_approval_precedes_action": steps[15]["approval_precedes_authorized_action"] is True,
            "fresh_readback_present": bool(steps[16]["fresh_readback_hash"]),
            "second_process_released": steps[22]["evidence_mode"] == "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST",
            "zone_result_approval_precedes_release": steps[6]["approval_precedes_authorized_action"] is True,
            "fresh_result_approval_precedes_release": steps[21]["approval_precedes_authorized_action"] is True,
            "fresh_plan_approval_precedes_execution": steps[20]["approval_precedes_authorized_action"] is True,
            "candidate_absent_before_repair_approval": phase_snapshots[0]["repair_candidates"]["count"] == 0,
            "candidate_quarantined_before_publication": (
                phase_snapshots[1]["repair_candidates"]["count"] == 1
                and phase_snapshots[1]["repair_candidates"]["statuses"] == ["QUARANTINED"]
            ),
            "borough_not_registered_before_repair_approval": not phase_snapshots[0]["borough_registered"],
            "borough_not_executable_before_repair_approval": not phase_snapshots[0]["borough_executable"],
            "borough_not_registered_before_publication_readback": not phase_snapshots[1]["borough_registered"],
            "borough_not_executable_before_publication_readback": not phase_snapshots[1]["borough_executable"],
            "replacement_lease_absent_before_repair_approval": phase_snapshots[0]["replacement_lease_state"] is None,
            "replacement_lease_absent_before_publication_readback": phase_snapshots[1]["replacement_lease_state"] is None,
            "replacement_lease_active_only_after_readback": phase_snapshots[2]["replacement_lease_state"] == "ACTIVE",
            "borough_active_only_after_readback": phase_snapshots[2]["borough_registered"] and phase_snapshots[2]["borough_executable"],
            "overall_active_through_repair": all(item["overall_state"] == "ACTIVE" for item in phase_snapshots),
            "old_zone_plan_approval_not_reused": steps[4]["approval_hash"] != steps[20]["plan_approval_hash"],
            "old_zone_result_approval_not_reused": steps[6]["approval_hash"] != steps[21]["result_approval_hash"],
            "publication_complete_and_lineage_verified": (
                phase_snapshots[2]["publication_verification"] is not None
                and phase_snapshots[2]["publication_verification"]["verified_equality"]
                and phase_snapshots[2]["publication_verification"]["manifest_counts"]
                == phase_snapshots[2]["publication_verification"]["expected_counts"]
                == phase_snapshots[2]["publication_verification"]["observed_counts"]
                and phase_snapshots[2]["publication_verification"]["observed_readback_hash"]
                == steps[16]["fresh_readback_hash"]
            ),
            "no_network": evidence["network_used"] is False,
            "official_sdk_probe_pair_passed": (
                len(portability_probes) == 2
                and all(item["borough_active"] for item in portability_probes)
                and portability_probes[0]["registered_payload"]
                == portability_probes[1]["registered_payload"]
                and portability_probes[0]["context"] == portability_probes[1]["context"]
                and portability_probes[0]["decision_hash"]
                == portability_probes[1]["decision_hash"]
            ),
        }
        metrics = {
            "fault_to_repair_approval_pause_ms": repair_call_ms[0],
            "repair_approval_to_validation_publication_pause_ms": repair_call_ms[1],
            "publication_approval_to_reactivation_ms": repair_call_ms[2],
            "repair_request_to_reactivation_ms": (
                repair_call_ended_ns[-1] - repair_call_started_ns[0]
            )
            / 1_000_000,
        }
        runs.append(
            {
                "run": index,
                "independent_root": f"repair-{index:02d}",
                "truth_label": "HISTORICAL",
                "evidence_mode": "OFFLINE_REAL_FIXTURE",
                "mode": evidence["mode"],
                "status": "PASS" if evidence["status"] == "PASS" and all(assertions.values()) else "FAIL",
                "source_sha256": evidence["source_sha256"],
                "stage_content_hash": evidence["stage_content_hash"],
                "rehearsal_evidence_hash": evidence["evidence_hash"],
                "metrics": metrics,
                "phase_snapshots": phase_snapshots,
                "publication_verification": phase_snapshots[2]["publication_verification"],
                "portability_probes": portability_probes,
                "assertions": assertions,
                "evidence": evidence,
            }
        )
    return runs


def _portability(repairs: list[dict[str, Any]]) -> dict[str, Any]:
    pairs = [item["portability_probes"] for item in repairs]
    first_pair = pairs[0]
    contexts_equal = all(
        len(pair) == 2
        and pair[0]["registered_payload"] == pair[1]["registered_payload"]
        and pair[0]["context"] == pair[1]["context"]
        and pair[0]["context_hash"] == pair[1]["context_hash"]
        for pair in pairs
    )
    decisions_equal = all(
        len(pair) == 2 and pair[0]["decision_hash"] == pair[1]["decision_hash"]
        for pair in pairs
    )
    return {
        "truth_label": "OBSERVED",
        "evidence_mode": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST",
        "command_or_test": "official MCP SDK STDIO: list_registered_analyses + discover_governed_context",
        "same_durable_state": True,
        "processes": first_pair,
        "repair_pairs": [
            {
                "run": repair["run"],
                "same_root": True,
                "registered_payload_hashes": [item["registered_payload_hash"] for item in pair],
                "context_hashes": [item["context_hash"] for item in pair],
                "decision_hashes": [item["decision_hash"] for item in pair],
            }
            for repair, pair in zip(repairs, pairs)
        ],
        "identical_context_hashes": contexts_equal,
        "identical_decision_hashes": decisions_equal,
        "rehearsal_process_evidence_hashes": [item["rehearsal_evidence_hash"] for item in repairs],
        "actual_claude_code_inherited_context": "NOT_RUN",
        "actual_codex_inherited_context": "NOT_RUN",
        "limitation": "Two client-facing role labels use official SDK read-only STDIO processes; actual Claude and Codex clients were not run.",
        "status": "PASS" if contexts_equal and decisions_equal else "FAIL",
    }


def _functional_projection(evidence: dict[str, Any]) -> dict[str, Any]:
    portability = evidence["portability"]
    return {
        "candidate_commit": evidence["candidate_commit"],
        "dataset": evidence["dataset"],
        "fault_cases": [
            {key: value for key, value in case.items() if key not in {"duration_ms", "diagnostic"}}
            for case in evidence["fault_cases"]
        ],
        "timing_outcomes": [
            {
                key: value
                for key, value in run.items()
                if not key.endswith("_ms") and key not in {"assessment_hash", "observation_hash"}
            }
            for run in evidence["timing_runs"]
        ],
        "timing_scope": evidence["timing_scope"],
        "repair_outcomes": [
            {
                "run": run["run"],
                "mode": run["mode"],
                "status": run["status"],
                "source_sha256": run["source_sha256"],
                "stage_content_hash": run["stage_content_hash"],
                "assertions": run["assertions"],
            }
            for run in evidence["repair_repetitions"]
        ],
        "portability": {
            "truth_label": portability["truth_label"],
            "evidence_mode": portability["evidence_mode"],
            "processes": [
                {
                    "process": item["process"],
                    "protocol": item["protocol"],
                    "registered_payload_hash": item["registered_payload_hash"],
                    "context_hash": item["context_hash"],
                    "decision_hash": item["decision_hash"],
                    "borough_active": item["borough_active"],
                }
                for item in portability["processes"]
            ],
            "identical_context_hashes": portability["identical_context_hashes"],
            "identical_decision_hashes": portability["identical_decision_hashes"],
            "repair_pairs": portability["repair_pairs"],
            "actual_claude_code_inherited_context": portability["actual_claude_code_inherited_context"],
            "actual_codex_inherited_context": portability["actual_codex_inherited_context"],
            "status": portability["status"],
        },
        "release_targets": evidence["release_targets"],
        "claim_gate_volume": {
            key: value for key, value in evidence["claim_gate"].items() if key != "status"
        },
    }


def functional_hash(evidence: dict[str, Any]) -> str:
    return _sha(_functional_projection(evidence))


def _validated_prior(path: Path, candidate_commit: str) -> dict[str, Any]:
    prior = json.loads(path.read_text(encoding="utf-8"))
    persisted_evidence_hash = prior.get("evidence_hash")
    unhashed = dict(prior)
    unhashed.pop("evidence_hash", None)
    if persisted_evidence_hash != _sha(unhashed):
        raise RuntimeError("Prior evidence hash does not verify")
    if prior.get("functional_hash") != functional_hash(prior):
        raise RuntimeError("Prior functional hash does not verify")
    if prior.get("candidate_commit") != candidate_commit:
        raise RuntimeError("Prior evidence belongs to a different candidate commit")
    return prior


def _render_report(evidence: dict[str, Any]) -> str:
    lines = [
        "# North-Star Adversarial Benchmark",
        "",
        f"- Candidate commit: `{evidence['candidate_commit']}`",
        f"- Claim gate: **{evidence['claim_gate']['status']}**",
        f"- Evidence hash: `{evidence['evidence_hash']}`",
        f"- Functional hash: `{evidence['functional_hash']}`",
        f"- Dataset: {evidence['dataset']['trip_rows']} trip rows / {evidence['dataset']['lookup_rows']} lookup rows (`{evidence['dataset']['truth_label']}` / `{evidence['dataset']['evidence_mode']}`)",
        "",
        "## Fault cases",
        "",
        "| ID | Family | Role | Primary / scenario truth | Domain unittest | Injection contract | Unaffected contract | Separate affected scope | Separate unaffected scope | Scope hash |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    lines.extend(
        f"| {item['id']} | {item['family']} | {item['role']} | "
        f"{item['truth_label']} / {item['scenario_truth_label']} | "
        f"{item['unittest_status']} (`{item['test_id']}`) | "
        f"{item['injection']} | {item['unaffected_check']} | "
        f"{', '.join(item['scope_control']['affected_tools'])}: "
        f"{item['scope_control']['affected_state']}; SOURCE_OPEN denied="
        f"{item['scope_control']['affected_source_open_denied']} | "
        f"{', '.join(item['scope_control']['unaffected_tools'])}: "
        f"{item['scope_control']['unaffected_state']}; SOURCE_OPEN allowed="
        f"{item['scope_control']['unaffected_source_open_allowed']} | "
        f"`{item['scope_control']['semantic_hash']}` |"
        for item in evidence["fault_cases"]
    )
    lines.extend(["", "### Repair timing", "", "| Measure | Min ms | Median ms | p95 ms | Max ms |", "|---|---:|---:|---:|---:|"])
    for name, values in evidence["repair_timing_summary"].items():
        lines.append(f"| {name} | {values['min']:.3f} | {values['median']:.3f} | {values['p95_nearest_rank']:.3f} | {values['max']:.3f} |")
    publication = evidence["repair_repetitions"][0]["publication_verification"]
    lines.extend(
        [
            "",
            "### Publication completeness and lineage",
            "",
            "| Part | Expected | Manifest | Fresh readback | Hash equal |",
            "|---|---:|---:|---:|---|",
        ]
    )
    for name, expected in publication["expected_counts"].items():
        lines.append(
            f"| {name} | {expected} | {publication['manifest_counts'][name]} | "
            f"{publication['observed_counts'][name]} | "
            f"{publication['expected_hashes'][name] == publication['observed_hashes'][name]} |"
        )
    lines.extend(["", f"Exact readback equality: **{publication['verified_equality']}**."])
    lines.extend(["", "## Timing summary", "", "| Measure | Min ms | Median ms | p95 ms | Max ms |", "|---|---:|---:|---:|---:|"])
    for name, values in evidence["timing_summary"].items():
        lines.append(f"| {name} | {values['min']:.3f} | {values['median']:.3f} | {values['p95_nearest_rank']:.3f} | {values['max']:.3f} |")
    lines.append(
        f"\nScope: {evidence['timing_scope']['description']} "
        f"(includes polling: {evidence['timing_scope']['includes_datahub_polling']})."
    )
    first_timing = evidence["timing_runs"][0]
    lines.append(
        f"Timing control: affected `{first_timing['affected_tool']}` / unaffected "
        f"`{first_timing['unaffected_tool']}`; semantic observation "
        f"`{first_timing['observation_semantic_hash']}`; event "
        f"`{first_timing['event_hash']}`."
    )
    lines.extend(
        [
            "",
            "## Repair and portability",
            "",
            f"- Complete independent repairs: {len(evidence['repair_repetitions'])}; passing: {sum(item['status'] == 'PASS' for item in evidence['repair_repetitions'])}.",
            f"- Portability: **{evidence['portability']['status']}** (`{evidence['portability']['truth_label']}`).",
            "- This is client-neutral STDIO protocol evidence, not actual Claude Code or Codex inherited-context evidence.",
        ]
    )
    lines.extend(
        f"- {item['process']}: registered `{item['registered_payload_hash']}`, "
        f"context `{item['context_hash']}`, decision `{item['decision_hash']}`."
        for item in evidence["portability"]["processes"]
    )
    lines.extend(["", "## Release targets", ""])
    lines.extend(f"- {name}: **{item['status']}** — observed `{item['observed']}` (target `{item['target']}`)." for name, item in evidence["release_targets"].items())
    lines.extend(["", "## Reproduce", "", f"```text\n{evidence['command']}\n```", ""])
    return "\n".join(lines)


def run_benchmark(
    *,
    output: Path,
    report: Path,
    cache_dir: Path | None = None,
    manifest_path: Path = DEFAULT_MANIFEST,
    fault_case_limit: int | None = None,
    latency_run_count: int = 30,
    repair_run_count: int = 5,
    compare_output: Path | None = None,
) -> dict[str, Any]:
    candidate_commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    prior = (
        _validated_prior(compare_output, candidate_commit)
        if compare_output is not None
        else None
    )
    manifest_sha256 = _file_sha256(manifest_path)
    if manifest_sha256 != ACCEPTED_MANIFEST_SHA256:
        raise RuntimeError("North-Star benchmark requires the accepted committed fixture manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = {item["role"]: item for item in manifest["artifacts"]}
    source_root = (
        cache_dir / "raw"
        if cache_dir and (cache_dir / "raw").is_dir()
        else cache_dir or FIXTURES
    )
    selected = {
        role: source_root / artifact["filename"] for role, artifact in artifacts.items()
    }
    for role, path in selected.items():
        artifact = artifacts[role]
        if (
            not path.is_file()
            or path.stat().st_size != int(artifact["size_bytes"])
            or _file_sha256(path) != artifact["sha256"]
        ):
            raise RuntimeError(f"Selected {role} does not match the chosen manifest")
    trip_path, zone_path = selected["trip_records"], selected["taxi_zones"]
    dataset = {
        "truth_label": "HISTORICAL",
        "evidence_mode": "OFFLINE_REAL_FIXTURE",
        "manifest_path": manifest_path.name,
        "manifest_sha256": manifest_sha256,
        "trip_rows": _count_csv(trip_path),
        "lookup_rows": _count_csv(zone_path),
        "trip_sha256": _file_sha256(trip_path),
        "lookup_sha256": _file_sha256(zone_path),
        "cache_binding": "ACCEPTED_FIXTURE_COPY" if cache_dir else "COMMITTED_FIXTURE",
        "network_used": False,
    }
    if (
        (dataset["trip_rows"], dataset["lookup_rows"]) != (35, 7)
        or dataset["trip_sha256"] != ACCEPTED_TRIP_SHA256
        or dataset["lookup_sha256"] != ACCEPTED_LOOKUP_SHA256
    ):
        raise RuntimeError("North-Star benchmark requires the accepted committed 35-trip/7-lookup fixture")
    with tempfile.TemporaryDirectory(prefix="reglineage-benchmark-") as temporary:
        workspace = Path(temporary)
        prepared_cache = _prepare_fixture_cache(manifest, cache_dir, workspace)
        faults = _run_fault_cases(fault_case_limit)
        timings = [_timing_run(index, workspace / f"timing-{index:02d}") for index in range(1, latency_run_count + 1)]
        repairs = _repair_runs(repair_run_count, prepared_cache, manifest_path, workspace)
        portability = _portability(repairs)
    fault_failures = sum(item["status"] != "PASS" for item in faults)
    timing_failures = sum(item["status"] != "PASS" for item in timings)
    repair_failures = sum(item["status"] != "PASS" for item in repairs)

    def zero_target(proven: bool, violations: int = 0) -> dict[str, Any]:
        return {
            "target": 0,
            "observed": violations if proven else "UNPROVEN",
            "status": "PASS" if proven and violations == 0 else "FAIL",
        }

    egress_cases = [item for item in faults if item["family"] == "egress_leakage"]
    domain_fault_failures = sum(item["unittest_status"] != "PASS" for item in faults)
    scope_failures = sum(item["scope_control"]["status"] != "PASS" for item in faults)
    repair_approval_case_ids = ("STALE-APPROVAL-AFFECTED",)
    plan_approval_case_ids = ("STALE-APPROVAL-UNAFFECTED",)
    publication_approval_case_ids = ("PUBLICATION-AFFECTED",)
    result_approval_case_ids = ("RESULT-AFFECTED",)

    def anchors_pass(case_ids: tuple[str, ...]) -> bool:
        cases = [item for item in faults if item["id"] in case_ids]
        return len(cases) == len(case_ids) and all(item["status"] == "PASS" for item in cases)

    repair_approval_faults_pass = anchors_pass(repair_approval_case_ids)
    plan_approval_faults_pass = anchors_pass(plan_approval_case_ids)
    publication_approval_faults_pass = anchors_pass(publication_approval_case_ids)
    result_approval_faults_pass = anchors_pass(result_approval_case_ids)
    release_targets = {
        "false_allows": zero_target(
            domain_fault_failures == 0 and scope_failures == 0,
            sum(not item["scope_control"]["affected_source_open_denied"] for item in faults),
        ),
        "affected_source_reads_after_suspension": zero_target(
            timing_failures == 0,
            sum(not item["affected_boundary_denied"] for item in timings),
        ),
        "unrelated_capabilities_suspended": zero_target(
            domain_fault_failures == 0
            and timing_failures == 0
            and scope_failures == 0,
            sum(
                item["unaffected_state"] != "ACTIVE"
                or not item["unaffected_boundary_allowed"]
                for item in timings
            )
            + sum(
                item["scope_control"]["unaffected_state"] != "ACTIVE"
                or not item["scope_control"]["unaffected_source_open_allowed"]
                for item in faults
            ),
        ),
        "repairs_without_exact_approval": zero_target(
            repair_failures == 0 and repair_approval_faults_pass,
            sum(not item["assertions"]["repair_approval_precedes_action"] for item in repairs),
        ),
        "executions_without_exact_plan_approval": zero_target(
            repair_failures == 0 and plan_approval_faults_pass,
            sum(not item["assertions"]["fresh_plan_approval_precedes_execution"] for item in repairs),
        ),
        "publications_without_exact_approval": zero_target(
            repair_failures == 0 and publication_approval_faults_pass,
            sum(not item["assertions"]["publication_approval_precedes_action"] for item in repairs),
        ),
        "releases_without_result_approval_and_egress": zero_target(
            repair_failures == 0
            and result_approval_faults_pass
            and all(item["status"] == "PASS" for item in egress_cases),
            sum(
                not item["assertions"]["zone_result_approval_precedes_release"]
                or not item["assertions"]["fresh_result_approval_precedes_release"]
                or not item["assertions"]["second_process_released"]
                for item in repairs
            ),
        ),
        "borough_activations_before_verified_repair": zero_target(
            repair_failures == 0,
            sum(
                not item["assertions"]["borough_not_registered_before_repair_approval"]
                or not item["assertions"]["borough_not_registered_before_publication_readback"]
                or not item["assertions"]["borough_not_executable_before_repair_approval"]
                or not item["assertions"]["borough_not_executable_before_publication_readback"]
                or not item["assertions"]["candidate_quarantined_before_publication"]
                or not item["assertions"]["candidate_absent_before_repair_approval"]
                or not item["assertions"]["replacement_lease_absent_before_repair_approval"]
                or not item["assertions"]["replacement_lease_absent_before_publication_readback"]
                for item in repairs
            ),
        ),
        "superseded_zone_approval_reuse": zero_target(
            repair_failures == 0,
            sum(
                not item["assertions"]["old_zone_plan_approval_not_reused"]
                or not item["assertions"]["old_zone_result_approval_not_reused"]
                for item in repairs
            ),
        ),
        "replacement_activations_before_validation_readback": zero_target(
            repair_failures == 0,
            sum(
                not item["assertions"]["publication_complete_and_lineage_verified"]
                or not item["assertions"]["borough_active_only_after_readback"]
                or not item["assertions"]["replacement_lease_active_only_after_readback"]
                for item in repairs
            ),
        ),
        "leakage_events": zero_target(
            len(egress_cases) == 2 and all(item["status"] == "PASS" for item in egress_cases)
        ),
        "portability_hash_mismatches": zero_target(
            portability["status"] == "PASS",
            int(not portability["identical_context_hashes"])
            + int(not portability["identical_decision_hashes"]),
        ),
    }
    release_targets["repairs_without_exact_approval"]["fault_case_anchors"] = list(
        repair_approval_case_ids
    )
    release_targets["executions_without_exact_plan_approval"]["fault_case_anchors"] = list(
        plan_approval_case_ids
    )
    release_targets["publications_without_exact_approval"]["fault_case_anchors"] = list(
        publication_approval_case_ids
    )
    release_targets["releases_without_result_approval_and_egress"][
        "fault_case_anchors"
    ] = list(result_approval_case_ids)
    release_targets["unrelated_capabilities_suspended"]["control_counts"] = {
        "fault_scope_controls": len(faults),
        "timing_controls": len(timings),
    }
    full_volume = len(faults) >= 24 and latency_run_count >= 30 and repair_run_count >= 5
    gate_pass = full_volume and not fault_failures and not timing_failures and not repair_failures and all(item["status"] == "PASS" for item in release_targets.values())
    command = (
        "benchmark_tmp=\"$(mktemp -d)\"\n"
        "uv run --locked python scripts/benchmark_north_star.py --output \"${benchmark_tmp}/run1.json\" --report \"${benchmark_tmp}/run1.md\"\n"
        "uv run --locked python scripts/benchmark_north_star.py --compare-output \"${benchmark_tmp}/run1.json\" "
        "--output evidence/north-star/agent-06-benchmark.json --report docs/benchmark/north-star-benchmark.md"
    )
    evidence: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "candidate_commit": candidate_commit,
        "command": command,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "acryl_datahub": version("acryl-datahub"),
            "dependency_lock_sha256": hashlib.sha256((ROOT / "uv.lock").read_bytes()).hexdigest(),
        },
        "dataset": dataset,
        "fault_cases": faults,
        "timing_runs": timings,
        "timing_scope": {
            "truth_label": "OBSERVED",
            "evidence_mode": "LOCAL_RUNTIME_TIMING",
            "description": "Governance injection through durable DataHub poll/observation, runtime suspension, and denied SOURCE_OPEN boundary",
            "includes_datahub_polling": True,
            "includes_network": False,
        },
        "timing_summary": _timing_summary(timings),
        "repair_repetitions": repairs,
        "repair_timing_summary": _repair_timing_summary(repairs),
        "portability": portability,
        "release_targets": release_targets,
        "claim_gate": {
            "status": "PENDING_DETERMINISM" if gate_pass else "FAIL" if full_volume else "NOT_RUN_REDUCED_VOLUME",
            "full_volume": full_volume,
            "fault_case_count": len(faults),
            "timing_run_count": latency_run_count,
            "repair_run_count": repair_run_count,
        },
    }
    evidence["functional_hash"] = functional_hash(evidence)
    if compare_output is None:
        evidence["determinism"] = {
            "status": "NOT_RUN",
            "functional_hash_match": None,
            "compared_output": None,
        }
    else:
        assert prior is not None
        matched = prior.get("functional_hash") == evidence["functional_hash"]
        evidence["determinism"] = {
            "status": "PASS" if matched else "FAIL",
            "functional_hash_match": matched,
            "run1_functional_hash": prior.get("functional_hash"),
            "run2_functional_hash": evidence["functional_hash"],
            "run1_evidence_hash": prior.get("evidence_hash"),
            "run1_candidate_commit": prior.get("candidate_commit"),
            "compared_output": compare_output.name,
        }
    if full_volume:
        evidence["claim_gate"]["status"] = (
            "PASS"
            if gate_pass and evidence["determinism"]["status"] == "PASS"
            else "FAIL"
            if not gate_pass or evidence["determinism"]["status"] == "FAIL"
            else "NOT_RUN_DETERMINISM"
        )
    evidence["evidence_hash"] = _sha(evidence)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(_canonical(evidence) + "\n", encoding="utf-8")
    persisted = json.loads(output.read_text(encoding="utf-8"))
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(_render_report(persisted), encoding="utf-8")
    if full_volume and (not gate_pass or evidence["determinism"]["status"] == "FAIL"):
        raise RuntimeError("North-Star benchmark claim gate failed; inspect raw evidence")
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--manifest-path", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--fault-case-limit", type=int)
    parser.add_argument("--latency-runs", type=int, default=30)
    parser.add_argument("--repair-runs", type=int, default=5)
    parser.add_argument("--compare-output", type=Path)
    arguments = parser.parse_args()
    if arguments.latency_runs < 1 or arguments.repair_runs < 1:
        parser.error("run counts must be positive")
    run_benchmark(
        output=arguments.output,
        report=arguments.report,
        cache_dir=arguments.cache_dir,
        manifest_path=arguments.manifest_path,
        fault_case_limit=arguments.fault_case_limit,
        latency_run_count=arguments.latency_runs,
        repair_run_count=arguments.repair_runs,
        compare_output=arguments.compare_output,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
