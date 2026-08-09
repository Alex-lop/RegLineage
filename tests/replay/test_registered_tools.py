from __future__ import annotations

import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

import duckdb

from reglineage.replay import (
    OVERALL_TOOL_ID,
    OVERALL_VERSION,
    ZONE_TOOL_ID,
    ZONE_VERSION,
    RegisteredToolExecutor,
    RegisteredExecutionError,
    ResultApprovalEvidence,
    RegistryError,
    TaxiReplay,
    ToolLifecycle,
    ToolRegistry,
    borough_candidate_manifest,
    overall_tool_manifest,
    zone_tool_manifest,
)
from reglineage.canonical import canonical_json
from reglineage.replay.models import hashed as replay_hashed
from reglineage.replay.registry import compile_registered
from reglineage.runtime import (
    Boundary,
    BoundaryDenied,
    BoundaryGrant,
    CapabilityRuntime,
    LeaseState,
)
from tests.replay.support import NOW, WINDOW, fixture_cache, lease_for, pickup_zone_event


class RegisteredToolsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _, info = fixture_cache(self.root)
        self.replay = TaxiReplay(self.root / "replay.duckdb", info["stage_path"])
        self.replay_status = self.replay.start(batch_size=100)
        self.runtime = CapabilityRuntime(self.root / "runtime.sqlite")
        self.executor = RegisteredToolExecutor(self.replay.db_path, self.runtime)

    def tearDown(self) -> None:
        self.runtime.close()
        self.tmp.cleanup()

    def _issue_and_open(self, tool, lease_id):
        lease, plan_hash = lease_for(
            tool, self.replay_status.source_watermark, lease_id=lease_id
        )
        status = self.runtime.issue_lease(
            lease, actor="test", idempotency_key=f"issue:{lease_id}"
        )
        grant = self.runtime.enforce_boundary(
            lease.lease_id,
            Boundary.SOURCE_OPEN,
            expected_lease_hash=lease.lease_hash,
            approval_hash=plan_hash,
            expected_fencing_epoch=status.fencing_epoch,
            expected_policy_epoch=status.policy_epoch,
            now=NOW,
        )
        return lease, plan_hash, grant

    def test_manifests_bind_exact_fields_and_keep_borough_candidate_inactive(self) -> None:
        zone = zone_tool_manifest()
        overall = overall_tool_manifest()
        candidate = borough_candidate_manifest()
        self.assertIn("PULocationID", {field.field_name for field in zone.fields})
        self.assertNotIn("PULocationID", {field.field_name for field in overall.fields})
        self.assertNotIn("PULocationID", " ".join(overall.lease_scope.fields))
        self.assertEqual(candidate.lifecycle, ToolLifecycle.CANDIDATE)
        discovered = ToolRegistry(self.replay.db_path).discover()
        self.assertEqual({tool.key for tool in discovered}, {(ZONE_TOOL_ID, ZONE_VERSION), (OVERALL_TOOL_ID, OVERALL_VERSION)})
        self.assertTrue(all(tool.lifecycle == ToolLifecycle.ACTIVE for tool in discovered))
        with self.assertRaisesRegex(RegistryError, "quarantined"):
            ToolRegistry(self.replay.db_path).resolve(*candidate.key)

    def test_invalid_parameters_and_unregistered_tool_are_denied(self) -> None:
        with self.assertRaises(RegistryError):
            compile_registered(zone_tool_manifest(), {"start_at": "2024-01-01"})
        with self.assertRaises(RegistryError):
            compile_registered(
                zone_tool_manifest(),
                {**WINDOW, "sql": "SELECT * FROM taxi_trips_replayed"},
            )
        with self.assertRaises(RegistryError):
            ToolRegistry(self.replay.db_path).resolve("arbitrary_sql", "v1")

    def test_registered_execution_quarantines_suppressed_aggregate_then_seals(self) -> None:
        lease, plan_hash, source_grant = self._issue_and_open(
            zone_tool_manifest(), "zone-lease"
        )
        pending = self.executor.execute(
            execution_id="zone-execution",
            tool_id=ZONE_TOOL_ID,
            version=ZONE_VERSION,
            parameters=WINDOW,
            lease=lease,
            plan_approval_hash=plan_hash,
            source_grant=source_grant,
            created_at=NOW,
        )
        self.assertFalse(hasattr(pending, "output"))
        self.assertEqual(pending.suppressed_group_count, 1)
        connection = duckdb.connect(str(self.replay.db_path), read_only=True)
        try:
            state, output = connection.execute(
                "SELECT state, output_json FROM quarantined_results "
                "WHERE execution_id = 'zone-execution'"
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(state, "PENDING_POST_CHECK")
        rows = json.loads(output)
        self.assertNotIn(236, {row["pickup_zone_id"] for row in rows})
        self.assertEqual(
            set(rows[0]), {"pickup_zone_id", "trip_count", "total_revenue"}
        )
        post = self.runtime.enforce_boundary(
            lease.lease_id,
            Boundary.POST_EXECUTION,
            expected_lease_hash=lease.lease_hash,
            approval_hash=plan_hash,
            expected_fencing_epoch=source_grant.fencing_epoch,
            expected_policy_epoch=source_grant.policy_epoch,
            now=NOW,
        )
        result = self.executor.seal(
            pending,
            result_id="zone-result",
            lease=lease,
            post_execution_grant=post,
            created_at=NOW,
        )
        self.runtime.register_result(result, post)
        self.assertEqual(result.output_hash, pending.output_hash)
        approval = replay_hashed(
            ResultApprovalEvidence,
            approval_id="result-approval",
            result_id=result.result_id,
            result_hash=result.result_hash,
            reviewer_id="urn:li:corpuser:result-reviewer",
            rationale="Approve the exact sealed aggregate",
            approved_at=NOW + timedelta(seconds=1),
        )
        release_grant = self.runtime.enforce_boundary(
            lease.lease_id,
            Boundary.RESULT_RELEASE,
            expected_lease_hash=lease.lease_hash,
            approval_hash=plan_hash,
            expected_fencing_epoch=post.fencing_epoch,
            expected_policy_epoch=post.policy_epoch,
            now=NOW + timedelta(seconds=2),
        )
        wrong = replay_hashed(
            ResultApprovalEvidence,
            approval_id="wrong-result-approval",
            result_id=result.result_id,
            result_hash="0" * 64,
            reviewer_id="urn:li:corpuser:result-reviewer",
            rationale="Wrong result",
            approved_at=NOW + timedelta(seconds=1),
        )
        with self.assertRaises(RegisteredExecutionError):
            self.executor.release(
                result,
                lease=lease,
                result_approval=wrong,
                result_release_grant=release_grant,
            )
        connection = duckdb.connect(str(self.replay.db_path))
        try:
            connection.execute(
                "UPDATE quarantined_results SET output_json = ? WHERE result_id = ?",
                [canonical_json(({"direct_identifier": "SECRET"},)), result.result_id],
            )
        finally:
            connection.close()
        with self.assertRaisesRegex(RegisteredExecutionError, "content hash"):
            self.executor.release(
                result,
                lease=lease,
                result_approval=approval,
                result_release_grant=release_grant,
            )
        connection = duckdb.connect(str(self.replay.db_path))
        try:
            connection.execute(
                "UPDATE quarantined_results SET output_json = ? WHERE result_id = ?",
                [canonical_json(tuple(rows)), result.result_id],
            )
        finally:
            connection.close()
        released = self.executor.release(
            result,
            lease=lease,
            result_approval=approval,
            result_release_grant=release_grant,
        )
        self.assertEqual(released.result_approval_hash, approval.approval_hash)
        self.assertNotIn("236", repr(released.output))

    def test_forged_preexecution_and_stale_release_grants_fail_closed(self) -> None:
        lease, plan_hash, source_grant = self._issue_and_open(
            zone_tool_manifest(), "temporal-zone"
        )
        forged = BoundaryGrant(
            lease_id=lease.lease_id,
            lease_hash=lease.lease_hash,
            approval_hash=plan_hash,
            boundary=Boundary.SOURCE_OPEN,
            policy_epoch=source_grant.policy_epoch,
            fencing_epoch=source_grant.fencing_epoch,
            checked_at=NOW + timedelta(microseconds=1),
        )
        with self.assertRaisesRegex(RegisteredExecutionError, "Invalid SOURCE_OPEN"):
            self.executor.execute(
                execution_id="forged-source",
                tool_id=ZONE_TOOL_ID,
                version=ZONE_VERSION,
                parameters=WINDOW,
                lease=lease,
                plan_approval_hash=plan_hash,
                source_grant=forged,
                created_at=NOW,
            )
        pre_post = self.runtime.enforce_boundary(
            lease.lease_id,
            Boundary.POST_EXECUTION,
            expected_lease_hash=lease.lease_hash,
            approval_hash=plan_hash,
            expected_fencing_epoch=source_grant.fencing_epoch,
            expected_policy_epoch=source_grant.policy_epoch,
            now=NOW,
        )
        pending = self.executor.execute(
            execution_id="temporal-execution",
            tool_id=ZONE_TOOL_ID,
            version=ZONE_VERSION,
            parameters=WINDOW,
            lease=lease,
            plan_approval_hash=plan_hash,
            source_grant=source_grant,
            created_at=NOW + timedelta(seconds=1),
        )
        with self.assertRaisesRegex(RegisteredExecutionError, "predates"):
            self.executor.seal(
                pending,
                result_id="temporal-result",
                lease=lease,
                post_execution_grant=pre_post,
                created_at=NOW + timedelta(seconds=2),
            )
        post = self.runtime.enforce_boundary(
            lease.lease_id,
            Boundary.POST_EXECUTION,
            expected_lease_hash=lease.lease_hash,
            approval_hash=plan_hash,
            expected_fencing_epoch=source_grant.fencing_epoch,
            expected_policy_epoch=source_grant.policy_epoch,
            now=NOW + timedelta(seconds=2),
        )
        result = self.executor.seal(
            pending,
            result_id="temporal-result",
            lease=lease,
            post_execution_grant=post,
            created_at=NOW + timedelta(seconds=2),
        )
        self.runtime.register_result(result, post)
        early_approval = replay_hashed(
            ResultApprovalEvidence,
            approval_id="early-result-approval",
            result_id=result.result_id,
            result_hash=result.result_hash,
            reviewer_id="reviewer",
            rationale="too early",
            approved_at=NOW + timedelta(seconds=1),
        )
        release_grant = self.runtime.enforce_boundary(
            lease.lease_id,
            Boundary.RESULT_RELEASE,
            expected_lease_hash=lease.lease_hash,
            approval_hash=plan_hash,
            expected_fencing_epoch=post.fencing_epoch,
            expected_policy_epoch=post.policy_epoch,
            now=NOW + timedelta(seconds=4),
        )
        with self.assertRaises(RegisteredExecutionError):
            self.executor.release(
                result,
                lease=lease,
                result_approval=early_approval,
                result_release_grant=release_grant,
            )
        approval = replay_hashed(
            ResultApprovalEvidence,
            approval_id="current-result-approval",
            result_id=result.result_id,
            result_hash=result.result_hash,
            reviewer_id="reviewer",
            rationale="current",
            approved_at=NOW + timedelta(seconds=3),
        )
        self.runtime.assess_event(pickup_zone_event(event_id="release-race"))
        with self.assertRaisesRegex(RegisteredExecutionError, "Invalid RESULT_RELEASE"):
            self.executor.release(
                result,
                lease=lease,
                result_approval=approval,
                result_release_grant=release_grant,
            )

    def test_execution_rejects_a_lease_for_an_old_replay_watermark(self) -> None:
        self.replay.reset()
        partial = self.replay.start(batch_size=7, max_batches=1)
        lease, plan_hash = lease_for(
            zone_tool_manifest(), partial.source_watermark, lease_id="stale-watermark"
        )
        issued = self.runtime.issue_lease(
            lease, actor="test", idempotency_key="issue:stale-watermark"
        )
        source_grant = self.runtime.enforce_boundary(
            lease.lease_id,
            Boundary.SOURCE_OPEN,
            expected_lease_hash=lease.lease_hash,
            approval_hash=plan_hash,
            expected_fencing_epoch=issued.fencing_epoch,
            expected_policy_epoch=issued.policy_epoch,
            now=NOW,
        )
        self.assertEqual(lease.source_watermark, partial.source_watermark)
        self.replay.resume(batch_size=100)
        with self.assertRaisesRegex(RegisteredExecutionError, "watermark"):
            self.executor.execute(
                execution_id="stale-watermark",
                tool_id=ZONE_TOOL_ID,
                version=ZONE_VERSION,
                parameters=WINDOW,
                lease=lease,
                plan_approval_hash=plan_hash,
                source_grant=source_grant,
                created_at=NOW,
            )

    def test_event_after_computation_blocks_sealing_but_overall_fallback_executes(self) -> None:
        zone_lease, zone_plan, zone_grant = self._issue_and_open(
            zone_tool_manifest(), "zone-lease"
        )
        overall_lease, overall_plan, overall_grant = self._issue_and_open(
            overall_tool_manifest(), "overall-lease"
        )
        self.executor.execute(
            execution_id="zone-race",
            tool_id=ZONE_TOOL_ID,
            version=ZONE_VERSION,
            parameters=WINDOW,
            lease=zone_lease,
            plan_approval_hash=zone_plan,
            source_grant=zone_grant,
            created_at=NOW,
        )
        assessments = self.runtime.assess_event(pickup_zone_event())
        self.assertTrue(next(item for item in assessments if item.lease_id == "zone-lease").relevant)
        self.assertFalse(next(item for item in assessments if item.lease_id == "overall-lease").relevant)
        self.assertEqual(self.runtime.lease_status("zone-lease").state, LeaseState.PENDING_REVALIDATION)
        self.assertEqual(self.runtime.lease_status("overall-lease").state, LeaseState.ACTIVE)
        with self.assertRaises(BoundaryDenied):
            self.runtime.enforce_boundary(
                zone_lease.lease_id,
                Boundary.POST_EXECUTION,
                expected_lease_hash=zone_lease.lease_hash,
                approval_hash=zone_plan,
                expected_fencing_epoch=zone_grant.fencing_epoch,
                expected_policy_epoch=zone_grant.policy_epoch,
                now=NOW,
            )
        fallback = self.executor.execute(
            execution_id="overall-fallback",
            tool_id=OVERALL_TOOL_ID,
            version=OVERALL_VERSION,
            parameters=WINDOW,
            lease=overall_lease,
            plan_approval_hash=overall_plan,
            source_grant=overall_grant,
            created_at=NOW,
        )
        self.assertEqual(fallback.emitted_group_count, 1)
        self.assertEqual(fallback.suppressed_group_count, 0)


if __name__ == "__main__":
    unittest.main()
