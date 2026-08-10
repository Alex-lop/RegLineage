from __future__ import annotations

import os
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import anyio
import duckdb
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from reglineage.agent.egress import EgressBoundary, EgressViolation, screen
from reglineage.composition import RepairAwaitingApproval, TaxiSlice, create_mcp_backend
from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.integration import (
    AnalysisPlan,
    HumanApproval,
    IntegrationStore,
    hashed as integration_hashed,
)
from reglineage.mcp_backend import ComposedTerminalBackend
from reglineage.mcp_runtime.server import TOOLS
from reglineage.monitoring import AspectSnapshot, PULOCATION_TARGET
from reglineage.rehearsal import run_rehearsal
from reglineage.replay import BOROUGH_TOOL_ID, ZONE_TOOL_ID, ZONE_VERSION
from reglineage.runtime import BoundaryDenied, LeaseState
from reglineage.taxi_datahub import StrictTaxiDataHub
from tests.replay.support import FIXTURES, fixture_cache


class NorthStarVerticalSliceTest(unittest.TestCase):
    def test_orchestrator_and_mcp_expose_no_approval_mutation(self) -> None:
        self.assertFalse(hasattr(TaxiSlice, "approve_request"))
        self.assertFalse(hasattr(ComposedTerminalBackend, "approve_request"))
        self.assertFalse(any(item.handler.startswith("approve") for item in TOOLS))

    @staticmethod
    def _zone_execution(
        root: Path, *, now: datetime | None = None
    ) -> tuple[TaxiSlice, object, object, object]:
        _, info = fixture_cache(root)
        now = now or datetime(2026, 8, 9, tzinfo=timezone.utc)
        service = TaxiSlice(root / "run", stage_path=str(info["stage_path"]), clock_started_at=now)
        service.replay.start(batch_size=500_000)
        service.poller.poll()
        plan = service.create_plan(
            ZONE_TOOL_ID,
            ZONE_VERSION,
            client_id="race-client",
            client_kind="integration-test",
            now=now,
            parameters={
                "start_at": "2024-01-01T00:00:00",
                "end_at": "2024-01-01T00:05:00",
            },
        )
        request = service.request_plan_approval(plan, now=now + timedelta(milliseconds=1))
        approval = service.records.approve(
            request.request_id,
            reviewer="race-plan-reviewer",
            rationale="Approve exact fixture race plan.",
            now=now + timedelta(milliseconds=2),
        )
        lease = service.issue_plan_lease(
            plan,
            approval,
            lease_id="lease:zone:race",
            now=now + timedelta(milliseconds=3),
        )
        return service, plan, approval, lease

    @staticmethod
    def _inject(service: TaxiSlice, now: datetime) -> str:
        mutation = service.mutator.inject_borough_only(
            "taxi-pulocation-borough-only",
            actor="external-datahub-admin",
            now=now,
        )
        return service.mutator.await_observation(
            mutation.mutation_id, service.poller, service.runtime
        )

    @staticmethod
    def _complete_repair(
        service: TaxiSlice,
        lease: object,
        now: datetime,
        *,
        on_suspended=None,
    ):
        event_id = service.monitoring.mutation_event("taxi-pulocation-borough-only")
        if event_id is None:
            event_id = NorthStarVerticalSliceTest._inject(service, now)
        now = max(
            now,
            service.monitoring.event(event_id).observed_at
            + timedelta(microseconds=1),
        )
        with unittest.TestCase().assertRaises(RepairAwaitingApproval) as first:
            service.repair(
                lease, event_id=event_id, now=now, on_suspended=on_suspended
            )
        if first.exception.approval_kind != "repair":
            raise AssertionError("repair did not pause for repair approval")
        service.records.approve(
            first.exception.request_id,
            reviewer="repair-reviewer",
            rationale="Approve exact fixed borough repair proposal.",
            now=now + timedelta(seconds=4),
        )
        with unittest.TestCase().assertRaises(RepairAwaitingApproval) as second:
            service.repair(
                lease, event_id=event_id, now=now + timedelta(seconds=10)
            )
        if second.exception.approval_kind != "publication":
            raise AssertionError("repair did not pause for publication approval")
        service.records.approve(
            second.exception.request_id,
            reviewer="publication-reviewer",
            rationale="Approve exact ContextPatch and publication manifest.",
            now=now + timedelta(seconds=14),
        )
        return service.repair(
            lease, event_id=event_id, now=now + timedelta(seconds=20)
        )

    def test_complete_22_step_fixture_rehearsal_and_fresh_process(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache, _ = fixture_cache(root)
            evidence = run_rehearsal(
                cache_dir=cache,
                work_dir=root / "run",
                evidence_path=root / "evidence.json",
                manifest_path=FIXTURES / "fixture_manifest.json",
                window={
                    "start_at": "2024-01-01T00:00:00",
                    "end_at": "2024-01-01T00:05:00",
                },
            )
            self.assertEqual(evidence["status"], "PASS")
            self.assertEqual(tuple(item["step"] for item in evidence["steps"]), tuple(range(1, 23)))
            self.assertFalse(evidence["network_used"])
            self.assertIsNotNone(evidence["restoration"])
            self.assertEqual(
                evidence["steps"][1]["evidence_mode"],
                "CLIENT_NEUTRAL_IN_PROCESS_PROTOCOL_TEST",
            )
            for step in (4, 6, 12, 15, 20, 21):
                approval = evidence["steps"][step - 1]
                self.assertEqual(
                    approval["approval_process"],
                    "SEPARATE_TAXI_APPROVE_CLI_PTY",
                )
                self.assertTrue(approval["approval_precedes_authorized_action"])
            fallback = evidence["steps"][9]
            self.assertEqual(
                fallback["fallback_plan_approval_process"],
                "SEPARATE_TAXI_APPROVE_CLI_PTY",
            )
            self.assertEqual(
                fallback["fallback_result_approval_process"],
                "SEPARATE_TAXI_APPROVE_CLI_PTY",
            )
            self.assertTrue(fallback["fallback_plan_approval_precedes_authorized_action"])
            self.assertTrue(fallback["fallback_result_approval_precedes_authorized_action"])
            self.assertEqual(evidence["steps"][16]["old_state"], "SUPERSEDED")
            self.assertEqual(evidence["steps"][17]["evidence_mode"], "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST")

    def test_demo_observers_are_read_only_and_interrupt_restores_with_evidence(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache, _ = fixture_cache(root)
            evidence_path = root / "evidence.json"
            observed_steps: list[dict[str, object]] = []

            def observe(step) -> None:
                observed_steps.append(dict(step))
                step["status"] = "TAMPERED_PRESENTER_COPY"

            def capture(service: TaxiSlice, steps) -> None:
                self.assertEqual(tuple(item["step"] for item in steps), tuple(range(1, 23)))
                self.assertTrue(all(item["status"] == "PROVEN" for item in steps))
                self.assertEqual(
                    service.datahub.read_governance_snapshot(
                        PULOCATION_TARGET
                    ).allowed_processing_modes,
                    ("ALLOW_TRANSFORMED: borough_only",),
                )
                self.assertEqual(
                    service.runtime.lease_status("lease:zone:v1").state,
                    LeaseState.SUPERSEDED,
                )
                raise KeyboardInterrupt

            evidence = run_rehearsal(
                cache_dir=cache,
                work_dir=root / "run",
                evidence_path=evidence_path,
                manifest_path=FIXTURES / "fixture_manifest.json",
                window={
                    "start_at": "2024-01-01T00:00:00",
                    "end_at": "2024-01-01T00:05:00",
                },
                step_observer=observe,
                before_restore=capture,
            )
            self.assertEqual(
                [item["step"] for item in observed_steps], list(range(1, 23))
            )
            self.assertEqual(observed_steps[9]["zone_state"], "SUSPENDED")
            self.assertEqual(observed_steps[9]["overall_state"], "ACTIVE")
            self.assertEqual(observed_steps[15]["readback_status"], "VERIFIED")
            self.assertEqual(observed_steps[16]["replacement_state"], "ACTIVE")
            self.assertTrue(all(item["status"] == "PROVEN" for item in evidence["steps"]))
            self.assertNotIn("zone_state", evidence["steps"][9])
            self.assertNotIn("replacement_state", evidence["steps"][16])
            self.assertTrue(evidence["capture_interrupted"])
            self.assertIsNotNone(evidence["restoration"])
            self.assertEqual(
                evidence_path.read_text(encoding="utf-8"),
                canonical_json(evidence) + "\n",
            )
            snapshot = StrictTaxiDataHub(
                root / "run" / "datahub.sqlite"
            ).read_governance_snapshot(PULOCATION_TARGET)
            self.assertEqual(snapshot.allowed_processing_modes, ("ALLOW_RAW",))

    def test_outer_finally_restores_after_failure(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache, _ = fixture_cache(root)
            with self.assertRaisesRegex(RuntimeError, "Injected rehearsal failure"):
                run_rehearsal(
                    cache_dir=cache,
                    work_dir=root / "run",
                    evidence_path=root / "evidence.json",
                    manifest_path=FIXTURES / "fixture_manifest.json",
                    window={
                        "start_at": "2024-01-01T00:00:00",
                        "end_at": "2024-01-01T00:05:00",
                    },
                    fail_after_step=17,
                )
            snapshot = StrictTaxiDataHub(root / "run" / "datahub.sqlite").read_governance_snapshot(
                __import__("reglineage.monitoring", fromlist=["PULOCATION_TARGET"]).PULOCATION_TARGET
            )
            self.assertEqual(snapshot.allowed_processing_modes, ("ALLOW_RAW",))

    def test_event_at_each_result_egress_race_point_fails_closed(self) -> None:
        now = datetime(2026, 8, 9, tzinfo=timezone.utc)
        for race in ("during_execution", "before_result_approval", "before_release"):
            with self.subTest(race=race), TemporaryDirectory() as temporary:
                service, plan, plan_approval, lease = self._zone_execution(Path(temporary))
                try:
                    if race == "during_execution":
                        execute = service.executor.execute

                        def execute_then_change(**kwargs):
                            pending = execute(**kwargs)
                            self._inject(service, now + timedelta(seconds=1))
                            return pending

                        with patch.object(service.executor, "execute", side_effect=execute_then_change):
                            with self.assertRaises(BoundaryDenied):
                                service.execute_and_seal(
                                    plan,
                                    plan_approval,
                                    lease,
                                    execution_id="execution:race",
                                    result_id="result:race",
                                    now=now + timedelta(seconds=2),
                                )
                        continue
                    result = service.execute_and_seal(
                        plan,
                        plan_approval,
                        lease,
                        execution_id="execution:race",
                        result_id="result:race",
                        now=now + timedelta(seconds=2),
                    )
                    if race == "before_result_approval":
                        self._inject(service, now + timedelta(seconds=3))
                    request = service.request_result_approval(
                        result,
                        client_id=plan.client_id,
                        now=now + timedelta(seconds=4),
                    )
                    result_approval = service.records.approve(
                        request.request_id,
                        reviewer="race-result-reviewer",
                        rationale="Approve exact fixture race result.",
                        now=now + timedelta(seconds=5),
                    )
                    if race == "before_release":
                        self._inject(service, now + timedelta(seconds=6))
                    with self.assertRaises(BoundaryDenied):
                        service.release_result(
                            result,
                            result_approval,
                            plan_approval,
                            lease,
                            now=now + timedelta(seconds=7),
                        )
                finally:
                    try:
                        service.mutator.emergency_restore(
                            "taxi-pulocation-borough-only",
                            actor="race-finally",
                            now=now + timedelta(seconds=8),
                        )
                    except KeyError:
                        pass
                    service.close()

    def test_database_success_datahub_failure_never_activates_borough(self) -> None:
        now = datetime.now(timezone.utc)
        with TemporaryDirectory() as temporary:
            service, _, _, lease = self._zone_execution(Path(temporary), now=now)
            try:
                with patch.object(service.patches, "publish", side_effect=RuntimeError("DataHub unavailable")):
                    with self.assertRaisesRegex(RuntimeError, "DataHub unavailable"):
                        self._complete_repair(
                            service, lease, now + timedelta(seconds=10)
                        )
                discovered = {
                    (item.manifest.tool_id, item.lifecycle.value)
                    for item in service.registry.discover()
                }
                self.assertNotIn((BOROUGH_TOOL_ID, "ACTIVE"), discovered)
                self.assertEqual(service.runtime.lease_status(lease.lease_id).state, LeaseState.SUSPENDED)
            finally:
                service.mutator.emergency_restore(
                    "taxi-pulocation-borough-only",
                    actor="failure-finally",
                    now=now + timedelta(minutes=1),
                )
                service.close()

    def test_unpolled_native_governance_change_blocks_zone_boundary(self) -> None:
        now = datetime(2026, 8, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as temporary:
            service, plan, approval, lease = self._zone_execution(Path(temporary))
            try:
                service.mutator.inject_borough_only(
                    "taxi-pulocation-borough-only",
                    actor="external-datahub-admin",
                    now=now + timedelta(seconds=1),
                )
                with self.assertRaisesRegex(BoundaryDenied, "Fresh DataHub"):
                    service.execute_and_seal(
                        plan,
                        approval,
                        lease,
                        execution_id="execution:unpolled",
                        result_id="result:unpolled",
                        now=now + timedelta(seconds=2),
                    )
            finally:
                service.mutator.emergency_restore(
                    "taxi-pulocation-borough-only",
                    actor="unpolled-finally",
                    now=now + timedelta(seconds=3),
                )
                service.close()

    def test_repair_hides_zone_and_later_event_targets_borough_dependency(self) -> None:
        now = datetime.now(timezone.utc)
        with TemporaryDirectory() as temporary:
            service, _, _, zone_lease = self._zone_execution(
                Path(temporary), now=now
            )
            mutation = None
            try:
                _, _, _, borough_lease = self._complete_repair(
                    service,
                    zone_lease,
                    now + timedelta(seconds=10),
                )
                discovered = {item.manifest.tool_id for item in service.registry.discover()}
                self.assertNotIn(ZONE_TOOL_ID, discovered)
                self.assertIn(BOROUGH_TOOL_ID, discovered)
                with self.assertRaisesRegex(PermissionError, "does not authorize"):
                    service.create_plan(
                        ZONE_TOOL_ID,
                        ZONE_VERSION,
                        client_id="new-zone-client",
                        client_kind="integration-test",
                        now=now + timedelta(seconds=40),
                    )
                mutation = service.monitoring.mutation("taxi-pulocation-borough-only")
                current = service.datahub.read_governance_snapshot(PULOCATION_TARGET)
                denied = []
                for aspect in current.aspects:
                    if aspect.name != "policyProperties":
                        denied.append(aspect)
                        continue
                    payload = json.loads(aspect.payload_json)
                    payload["allowed_processing_modes"] = ["DENY"]
                    denied.append(
                        AspectSnapshot(
                            name=aspect.name,
                            payload_json=canonical_json(payload),
                            fingerprint=canonical_sha256(payload),
                        )
                    )
                service.datahub.replace_governance_aspects(
                    PULOCATION_TARGET,
                    tuple(denied),
                    expected_snapshot_hash=current.snapshot_hash,
                    allowed_processing_modes=("DENY",),
                )
                service.poller.poll_and_assess(service.runtime)
                self.assertNotEqual(
                    service.runtime.lease_status(borough_lease.lease_id).state,
                    LeaseState.ACTIVE,
                )
            finally:
                if mutation is not None:
                    current = service.datahub.read_governance_snapshot(PULOCATION_TARGET)
                    service.datahub.replace_governance_aspects(
                        PULOCATION_TARGET,
                        mutation.previous_snapshot.aspects,
                        expected_snapshot_hash=current.snapshot_hash,
                        allowed_processing_modes=mutation.previous_snapshot.allowed_processing_modes,
                    )
                service.close()

    def test_hash_valid_but_unpersisted_plan_approval_is_rejected(self) -> None:
        now = datetime(2026, 8, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, info = fixture_cache(root)
            service = TaxiSlice(root / "run", stage_path=str(info["stage_path"]), clock_started_at=now)
            try:
                service.replay.start(batch_size=500_000)
                service.poller.poll()
                plan = service.create_plan(
                    ZONE_TOOL_ID,
                    ZONE_VERSION,
                    client_id="forged-client",
                    client_kind="integration-test",
                    now=now,
                    parameters={
                        "start_at": "2024-01-01T00:00:00",
                        "end_at": "2024-01-01T00:05:00",
                    },
                )
                forged = integration_hashed(
                    HumanApproval,
                    approval_id=f"plan-approval:{plan.plan_id}:forged",
                    approval_kind="plan",
                    request_id=f"plan-request:{plan.plan_id}:forged",
                    request_hash=canonical_sha256("forged-plan-request"),
                    subject_id=plan.plan_id,
                    subject_hash=plan.plan_hash,
                    reviewer_attribution="forged-reviewer",
                    client_id=plan.client_id,
                    rationale="Hash valid but absent from the durable approval store.",
                    approved_at=now + timedelta(seconds=1),
                    channel="HUMAN_CLI",
                )
                with self.assertRaises(Exception):
                    service.issue_plan_lease(
                        plan,
                        forged,
                        lease_id="lease:forged",
                        now=now + timedelta(seconds=2),
                    )
                self.assertEqual(service.records.list("human_approval"), ())
            finally:
                service.close()

    def test_changed_window_plan_is_denied_before_execution(self) -> None:
        now = datetime(2026, 8, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as temporary:
            service, plan, approval, lease = self._zone_execution(Path(temporary))
            try:
                forged = integration_hashed(
                    AnalysisPlan,
                    plan_id=plan.plan_id,
                    tool_id=plan.tool_id,
                    tool_version=plan.tool_version,
                    manifest_hash=plan.manifest_hash,
                    parameters=(
                        ("end_at", "2024-01-01T00:10:00"),
                        ("start_at", "2024-01-01T00:00:00"),
                    ),
                    source_watermark=plan.source_watermark,
                    policy_hash=plan.policy_hash,
                    permission_hash=plan.permission_hash,
                    metadata_hashes=plan.metadata_hashes,
                    lineage_hashes=plan.lineage_hashes,
                    policy_epoch=plan.policy_epoch,
                    client_id=plan.client_id,
                    client_kind=plan.client_kind,
                    created_at=plan.created_at,
                )
                with self.assertRaisesRegex(PermissionError, "authoritative durable"):
                    service.execute_and_seal(
                        forged,
                        approval,
                        lease,
                        execution_id="execution:forged-window",
                        result_id="result:forged-window",
                        now=now + timedelta(seconds=1),
                    )
                self.assertEqual(service.records.list("pending_execution"), ())
                self.assertEqual(service.records.list("result_candidate"), ())
                exact = service.execute_and_seal(
                    plan,
                    approval,
                    lease,
                    execution_id="execution:exact-window",
                    result_id="result:exact-window",
                    now=now + timedelta(seconds=2),
                )
                self.assertEqual(exact.result_id, "result:exact-window")
            finally:
                service.close()

    def test_repair_restarts_at_both_approval_pauses_and_converges(self) -> None:
        now = datetime.now(timezone.utc)
        clock_started_at = now
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            service, _, _, zone_lease = self._zone_execution(root, now=now)
            stage = str(service.replay.stage_path)
            try:
                event_id = self._inject(service, now + timedelta(seconds=1))
                now = max(
                    now,
                    service.monitoring.event(event_id).observed_at
                    + timedelta(microseconds=1),
                )
                with self.assertRaises(RepairAwaitingApproval) as first:
                    service.repair(
                        zone_lease,
                        event_id=event_id,
                        now=now + timedelta(seconds=10),
                    )
                self.assertEqual(first.exception.approval_kind, "repair")
                with duckdb.connect(str(service.replay_db), read_only=True) as connection:
                    self.assertEqual(
                        connection.execute("SELECT COUNT(*) FROM repair_candidates").fetchone()[0],
                        0,
                    )
                self.assertEqual(service.records.list("publication_manifest"), ())
            finally:
                service.close()

            service = TaxiSlice(
                root / "run",
                stage_path=stage,
                clock_started_at=clock_started_at,
            )
            try:
                with self.assertRaises(RepairAwaitingApproval) as first_retry:
                    service.repair(
                        zone_lease,
                        event_id=event_id,
                        now=now + timedelta(seconds=30),
                    )
                self.assertEqual(first_retry.exception, first.exception)
                first_request = service.records.load(
                    "approval_request", first_retry.exception.request_id
                )
                with self.assertRaisesRegex(PermissionError, "must follow"):
                    service.records.approve(
                        first_retry.exception.request_id,
                        reviewer="backdated-repair-reviewer",
                        rationale="Must not authorize before the request exists.",
                        now=datetime.fromisoformat(str(first_request["requested_at"])),
                    )
                service.records.approve(
                    first_retry.exception.request_id,
                    reviewer="repair-reviewer",
                    rationale="Approve exact fixed borough repair proposal.",
                    now=now + timedelta(seconds=34),
                )
                with self.assertRaises(RepairAwaitingApproval) as second:
                    service.repair(
                        zone_lease,
                        event_id=event_id,
                        now=now + timedelta(seconds=40),
                    )
                self.assertEqual(second.exception.approval_kind, "publication")
                with duckdb.connect(str(service.replay_db), read_only=True) as connection:
                    self.assertEqual(
                        connection.execute(
                            "SELECT status FROM repair_candidates"
                        ).fetchall(),
                        [("QUARANTINED",)],
                    )
                self.assertNotIn(
                    BOROUGH_TOOL_ID,
                    {
                        item.manifest.tool_id
                        for item in service.registry._registry.discover()
                        if item.lifecycle.value == "ACTIVE"
                    },
                )
                with self.assertRaises(KeyError):
                    service.datahub.read_context_patch(second.exception.subject_id)
                with self.assertRaises(KeyError):
                    service.runtime.lease_status("lease:borough-registration:v2")
            finally:
                service.close()

            service = TaxiSlice(
                root / "run",
                stage_path=stage,
                clock_started_at=clock_started_at,
            )
            try:
                with self.assertRaises(RepairAwaitingApproval) as second_retry:
                    service.repair(
                        zone_lease,
                        event_id=event_id,
                        now=now + timedelta(seconds=60),
                    )
                self.assertEqual(second_retry.exception, second.exception)
                second_request = service.records.load(
                    "approval_request", second_retry.exception.request_id
                )
                with self.assertRaisesRegex(PermissionError, "must follow"):
                    service.records.approve(
                        second_retry.exception.request_id,
                        reviewer="backdated-publication-reviewer",
                        rationale="Must not publish before the request exists.",
                        now=datetime.fromisoformat(str(second_request["requested_at"])),
                    )
                service.records.approve(
                    second_retry.exception.request_id,
                    reviewer="publication-reviewer",
                    rationale="Approve exact ContextPatch and publication manifest.",
                    now=now + timedelta(seconds=64),
                )
                completed = service.repair(
                    zone_lease,
                    event_id=event_id,
                    now=now + timedelta(seconds=70),
                )
                retried = service.repair(
                    zone_lease,
                    event_id=event_id,
                    now=now + timedelta(seconds=90),
                )
                self.assertEqual(completed, retried)
                self.assertEqual(
                    service.runtime.lease_status(zone_lease.lease_id).state,
                    LeaseState.SUPERSEDED,
                )
            finally:
                service.mutator.emergency_restore(
                    "taxi-pulocation-borough-only",
                    actor="staged-repair-finally",
                    now=now + timedelta(minutes=3),
                )
                service.close()

    def test_hash_valid_but_unpersisted_result_approval_is_rejected(self) -> None:
        now = datetime(2026, 8, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as temporary:
            service, plan, plan_approval, lease = self._zone_execution(Path(temporary))
            try:
                result = service.execute_and_seal(
                    plan,
                    plan_approval,
                    lease,
                    execution_id="execution:forged-result",
                    result_id="result:forged-result",
                    now=now + timedelta(seconds=1),
                )
                forged = integration_hashed(
                    HumanApproval,
                    approval_id=f"result-approval:{result.result_id}:forged",
                    approval_kind="result",
                    request_id=f"result-request:{result.result_id}:forged",
                    request_hash=canonical_sha256("forged-result-request"),
                    subject_id=result.result_id,
                    subject_hash=result.result_hash,
                    reviewer_attribution="forged-result-reviewer",
                    client_id=plan.client_id,
                    rationale="Hash valid but absent from the durable approval store.",
                    approved_at=now + timedelta(seconds=2),
                    channel="HUMAN_CLI",
                )
                with self.assertRaises(Exception):
                    service.release_result(
                        result,
                        forged,
                        plan_approval,
                        lease,
                        now=now + timedelta(seconds=3),
                    )
                self.assertEqual(len(service.records.list("human_approval")), 1)
            finally:
                service.close()

    def test_restart_converges_after_activation_before_supersede_crash(self) -> None:
        now = datetime.now(timezone.utc)
        clock_started_at = now
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            service, _, _, zone_lease = self._zone_execution(root, now=now)
            stage = str(service.replay.stage_path)
            try:
                with patch.object(
                    service.runtime,
                    "supersede_lease",
                    side_effect=RuntimeError("crash before supersede"),
                ):
                    with self.assertRaisesRegex(RuntimeError, "crash before supersede"):
                        self._complete_repair(
                            service,
                            zone_lease,
                            now + timedelta(seconds=10),
                        )
                event_id = service.monitoring.mutation_event(
                    "taxi-pulocation-borough-only"
                )
                self.assertIsNotNone(event_id)
                now = max(
                    now,
                    service.monitoring.event(str(event_id)).observed_at
                    + timedelta(microseconds=1),
                )
                self.assertIn(
                    BOROUGH_TOOL_ID,
                    {
                        item.manifest.tool_id
                        for item in service.registry._registry.discover()
                    },
                )
                self.assertEqual(
                    service.runtime.lease_status(zone_lease.lease_id).state,
                    LeaseState.SUSPENDED,
                )
            finally:
                service.close()
            with duckdb.connect(str(root / "run" / "taxi-replay.duckdb")) as connection:
                connection.execute(
                    "INSERT INTO repair_candidates VALUES (?, ?, ?, 'QUARANTINED', ?)",
                    ["b" * 64, "c" * 64, "d" * 64, "{}"],
                )
            resumed = TaxiSlice(
                root / "run",
                stage_path=stage,
                clock_started_at=clock_started_at,
            )
            try:
                completed = resumed.repair(
                    zone_lease,
                    event_id=event_id,
                    now=now + timedelta(minutes=2),
                )
                self.assertNotEqual(completed[0].proposal_hash, "b" * 64)
                self.assertEqual(
                    resumed.runtime.lease_status(zone_lease.lease_id).state,
                    LeaseState.SUPERSEDED,
                )
            finally:
                resumed.mutator.emergency_restore(
                    "taxi-pulocation-borough-only",
                    actor="resume-finally",
                    now=now + timedelta(minutes=3),
                )
                resumed.close()

    @unittest.skipUnless(
        os.getenv("RUN_TAXI_DATAHUB_INTEGRATION") == "1",
        "Set RUN_TAXI_DATAHUB_INTEGRATION=1 for local live SDK/GMS verification",
    )
    def test_live_datahub_manifest_is_freshly_verified_before_activation(self) -> None:
        now = datetime.now(timezone.utc)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, info = fixture_cache(root)
            service = TaxiSlice(
                root / "run",
                stage_path=str(info["stage_path"]),
                clock_started_at=now,
                datahub_server=os.getenv("DATAHUB_GMS_URL", "http://127.0.0.1:8080"),
                datahub_token=os.getenv("DATAHUB_GMS_TOKEN"),
            )
            captured = []
            publish = service.datahub.publish_context_patch

            def capture(manifest):
                captured.append(manifest)
                return publish(manifest)

            try:
                service.replay.start(batch_size=500_000)
                service.poller.poll()
                plan = service.create_plan(
                    ZONE_TOOL_ID,
                    ZONE_VERSION,
                    client_id="live-datahub-client",
                    client_kind="integration-test",
                    now=now,
                    parameters={
                        "start_at": "2024-01-01T00:00:00",
                        "end_at": "2024-01-01T00:05:00",
                    },
                )
                request = service.request_plan_approval(plan, now=now + timedelta(seconds=1))
                approval = service.records.approve(
                    request.request_id,
                    reviewer="live-plan-reviewer",
                    rationale="Approve exact local live DataHub test plan.",
                    now=now + timedelta(seconds=2),
                )
                lease = service.issue_plan_lease(
                    plan,
                    approval,
                    lease_id="lease:zone:live-datahub",
                    now=now + timedelta(seconds=3),
                )
                with patch.object(service.datahub, "publish_context_patch", side_effect=capture):
                    _, _, publication, replacement = self._complete_repair(
                        service,
                        lease,
                        now + timedelta(seconds=10),
                    )
                self.assertTrue(service.datahub.verify_publication_evidence(publication))
                self.assertEqual(
                    service.runtime.lease_status(replacement.lease_id).state,
                    LeaseState.ACTIVE,
                )
                from datahub.sdk import DataHubClient

                client = DataHubClient(
                    server=os.getenv("DATAHUB_GMS_URL", "http://127.0.0.1:8080"),
                    token=os.getenv("DATAHUB_GMS_TOKEN"),
                )
                document = client.entities.get(captured[0].documents[-1].document_urn)
                document.set_text("corrupt body with unchanged hash properties")
                client.entities.update(document)
                self.assertFalse(service.datahub.verify_publication_evidence(publication))
                service.datahub.publish_context_patch(captured[0])
                self.assertTrue(service.datahub.verify_publication_evidence(publication))
            finally:
                try:
                    service.mutator.emergency_restore(
                        "taxi-pulocation-borough-only",
                        actor="live-test-finally",
                        now=now + timedelta(minutes=5),
                    )
                except KeyError:
                    pass
                service.close()

    @unittest.skipUnless(
        os.getenv("RUN_TAXI_DATAHUB_INTEGRATION") == "1",
        "Set RUN_TAXI_DATAHUB_INTEGRATION=1 for native aspect drift verification",
    )
    def test_live_native_aspect_drift_is_visible_and_cas_conflicts(self) -> None:
        from datahub.sdk import DataHubClient

        with TemporaryDirectory() as temporary:
            adapter = StrictTaxiDataHub(
                Path(temporary) / "datahub.sqlite",
                server=os.getenv("DATAHUB_GMS_URL", "http://127.0.0.1:8080"),
                token=os.getenv("DATAHUB_GMS_TOKEN"),
            )
            adapter.seed_taxi_context()
            before = adapter.read_governance_snapshot(PULOCATION_TARGET)
            client = DataHubClient(
                server=os.getenv("DATAHUB_GMS_URL", "http://127.0.0.1:8080"),
                token=os.getenv("DATAHUB_GMS_TOKEN"),
            )
            entity = client.entities.get(PULOCATION_TARGET.dataset_urn)
            try:
                entity.set_owners(
                    [
                        "urn:li:corpuser:reglineage_probe_data_owner",
                        "urn:li:corpuser:reglineage_probe_external_drift",
                    ]
                )
                client.entities.update(entity)
                changed = adapter.read_governance_snapshot(PULOCATION_TARGET)
                self.assertNotEqual(
                    dict(before.aspect_fingerprints)["ownership"],
                    dict(changed.aspect_fingerprints)["ownership"],
                )
                with self.assertRaisesRegex(Exception, "compare-and-set"):
                    adapter.replace_governance_aspects(
                        PULOCATION_TARGET,
                        before.aspects,
                        expected_snapshot_hash=before.snapshot_hash,
                        allowed_processing_modes=before.allowed_processing_modes,
                    )
            finally:
                entity = client.entities.get(PULOCATION_TARGET.dataset_urn)
                entity.set_owners(["urn:li:corpuser:reglineage_probe_data_owner"])
                client.entities.update(entity)

    @unittest.skipUnless(
        os.getenv("RUN_TAXI_DATAHUB_INTEGRATION") == "1",
        "Set RUN_TAXI_DATAHUB_INTEGRATION=1 for Settings-driven live composition",
    )
    def test_settings_live_mode_composes_sdk_gateway(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, info = fixture_cache(root)
            values = {
                "REGLINEAGE_DATAHUB_MODE": "live",
                "DATAHUB_GMS_URL": os.getenv(
                    "DATAHUB_GMS_URL", "http://127.0.0.1:8080"
                ),
                "DATAHUB_GMS_TOKEN": "reglineage_probe_test_token",
                "REGLINEAGE_TAXI_ROOT": str(root / "run"),
                "REGLINEAGE_TAXI_STAGE_PATH": str(info["stage_path"]),
            }
            with patch.dict(os.environ, values, clear=False):
                backend = create_mcp_backend()
            try:
                self.assertEqual(backend.service.datahub.server, values["DATAHUB_GMS_URL"])
                self.assertEqual(
                    backend.service.datahub.token,
                    "reglineage_probe_test_token",
                )
            finally:
                backend.service.close()

    def test_self_approval_and_direct_identifier_egress_fail_closed(self) -> None:
        with TemporaryDirectory() as temporary:
            store = IntegrationStore(Path(temporary) / "integration.sqlite")
            request = store.request_approval(
                "plan",
                "plan:self",
                "a" * 64,
                client_id="same-actor",
                now=datetime(2026, 8, 9, tzinfo=timezone.utc),
            )
            with self.assertRaisesRegex(PermissionError, "cannot approve"):
                store.approve(
                    request.request_id,
                    reviewer="same-actor",
                    rationale="self approval",
                    now=datetime(2026, 8, 9, tzinfo=timezone.utc),
                )
        capability = __import__("reglineage.analytics.models", fromlist=["Capability"]).Capability.PUBLISH
        boundary = EgressBoundary.closed(capability)
        for value in ("123-45-6789", "(415) 555-1212"):
            with self.assertRaises(EgressViolation):
                screen({"value": value}, boundary)

    def test_datahub_readback_rejects_actual_graph_and_body_corruption(self) -> None:
        class Aspect:
            def __init__(self, value):
                self.value = value

            def to_obj(self):
                return self.value

        class Entity:
            def __init__(self, **aspects):
                self._aspects = {name: Aspect(value) for name, value in aspects.items()}

        expected = {
            "entity_type": "DATASET",
            "owners": ["urn:li:corpuser:owner"],
            "domain": "urn:li:domain:taxi",
            "classifications": ["urn:li:tag:historical"],
            "quality_assertions": [["schema_complete", "PASS"]],
            "structured_properties": [["truth_label", "HISTORICAL"]],
            "schema_fields": [["PULocationID", "INTEGER"]],
        }
        structured = {
            "properties": [
                {
                    "propertyUrn": StrictTaxiDataHub._property_urn("schema_complete"),
                    "values": [{"string": "PASS"}],
                },
                {
                    "propertyUrn": StrictTaxiDataHub._property_urn("truth_label"),
                    "values": [{"string": "HISTORICAL"}],
                },
            ]
        }
        wrong_schema = Entity(
            ownership={"owners": [{"owner": "urn:li:corpuser:owner"}]},
            domains={"domains": ["urn:li:domain:taxi"]},
            globalTags={"tags": [{"tag": "urn:li:tag:historical"}]},
            structuredProperties=structured,
            schemaMetadata={"fields": []},
            datasetProperties={"customProperties": {"reglineage_entity_hash": "a" * 64}},
        )
        with self.assertRaisesRegex(RuntimeError, "schema"):
            StrictTaxiDataHub._verify_entity_shape(wrong_schema, expected)

        wrong_job = Entity(
            dataJobInputOutput={
                "inputDatasets": ["urn:li:dataset:(urn:li:dataPlatform:duckdb,wrong,PROD)"],
                "outputDatasets": ["urn:li:dataset:(urn:li:dataPlatform:duckdb,out,PROD)"],
            }
        )
        with self.assertRaisesRegex(RuntimeError, "inlets/outlets"):
            StrictTaxiDataHub._verify_membership(
                wrong_job,
                {"input_urns": ["expected-in"], "output_urns": ["expected-out"]},
            )

        wrong_lineage = Entity(
            upstreamLineage={
                "fineGrainedLineages": [
                    {
                        "upstreams": ["upstream"],
                        "downstreams": ["downstream"],
                        "transformOperation": "wrong",
                    }
                ]
            }
        )
        with self.assertRaisesRegex(RuntimeError, "lineage mapping"):
            StrictTaxiDataHub._verify_field_lineage(
                wrong_lineage,
                {
                    "upstream_field_urn": "upstream",
                    "downstream_field_urn": "downstream",
                    "transformation": "sum",
                },
            )

        wrong_document = Entity(
            documentInfo={
                "title": "Expected",
                "status": {"state": "PUBLISHED"},
                "contents": {"text": "corrupt"},
                "relatedAssets": [{"asset": "asset"}],
                "customProperties": {
                    "reglineage_show_in_global_context": "true",
                    "binding": "expected",
                },
            }
        )
        with self.assertRaisesRegex(RuntimeError, "body"):
            StrictTaxiDataHub._verify_document(
                wrong_document,
                {
                    "title": "Expected",
                    "body_json": "exact",
                    "related_urns": ["asset"],
                    "custom_properties": [["binding", "expected"]],
                },
            )

    def test_official_sdk_stdio_initializes_and_lists_exact_tools(self) -> None:
        async def exercise(root: Path, stage: str) -> None:
            environment = dict(os.environ)
            environment.update(
                REGLINEAGE_TAXI_ROOT=str(root),
                REGLINEAGE_TAXI_STAGE_PATH=stage,
            )
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "reglineage", "mcp"],
                env=environment,
                cwd=Path.cwd(),
            )
            async with stdio_client(parameters) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    initialized = await session.initialize()
                    self.assertIn("registered, versioned tools only", initialized.instructions)
                    tools = await session.list_tools()
                    self.assertEqual(len(tools.tools), 21)
                    release = next(item for item in tools.tools if item.name == "reglineage.release_approved_result")
                    self.assertFalse(release.annotations.read_only_hint)
                    self.assertFalse(release.annotations.idempotent_hint)
                    resources = await session.list_resources()
                    self.assertEqual(len(resources.resources), 3)

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, info = fixture_cache(root)
            anyio.run(exercise, root / "mcp-run", str(info["stage_path"]))


if __name__ == "__main__":
    unittest.main()
