from __future__ import annotations

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from reglineage.mcp_runtime.server import TOOLS, _screen
from reglineage.composition import RepairAwaitingApproval, TaxiSlice
from reglineage.mcp_backend import ComposedTerminalBackend
from reglineage.replay import OVERALL_TOOL_ID, OVERALL_VERSION, ZONE_TOOL_ID, ZONE_VERSION
from tests.replay.support import fixture_cache


class MCPSecurityReworkTest(unittest.TestCase):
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

    def test_nested_raw_row_egress_shapes_fail_closed(self) -> None:
        for payload in (
            {"rows": []},
            {"payload": {"rows": [{"source_record_id": 1}]}},
            {"payload": [{"RoWs": [{"PULocationID": 2, "total_amount": "1.00"}]}]},
        ):
            with self.subTest(payload=payload), self.assertRaises(PermissionError):
                _screen(payload)

    def test_delivered_event_remains_visible_in_mcp_durable_history(self) -> None:
        start = datetime(2026, 8, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, info = fixture_cache(root)
            service = TaxiSlice(
                root / "run", stage_path=info["stage_path"], clock_started_at=start
            )
            try:
                service.replay.start(batch_size=500_000)
                service.poller.poll()
                plan = service.create_plan(
                    ZONE_TOOL_ID,
                    ZONE_VERSION,
                    client_id="mcp-history",
                    client_kind="test",
                    now=start,
                )
                request = service.request_plan_approval(
                    plan, now=start + timedelta(milliseconds=1)
                )
                approval = service.records.approve(
                    request.request_id,
                    reviewer="mcp-history-reviewer",
                    rationale="Approve exact MCP history lease.",
                    now=start + timedelta(milliseconds=2),
                )
                lease = service.issue_plan_lease(
                    plan,
                    approval,
                    lease_id="lease:mcp-history",
                    now=start + timedelta(milliseconds=3),
                )
                event_id = self._inject(service, start + timedelta(seconds=1))
                first = ComposedTerminalBackend(service).list_change_events(
                    {"lease_id": lease.lease_id}
                )
                self.assertEqual(first.payload["event_ids"], (event_id,))
                event = first.payload["events"][0]
                self.assertTrue(event["delivered"])
                self.assertEqual(event["truth_label"], "INJECTED")
                self.assertEqual(event["source"], "datahub-complete-snapshot-poll")
            finally:
                service.close()
            reopened = TaxiSlice(
                root / "run", stage_path=info["stage_path"], clock_started_at=start
            )
            try:
                history = ComposedTerminalBackend(reopened).list_change_events({})
                self.assertEqual(history.payload["event_ids"], (event_id,))
                self.assertTrue(history.payload["events"][0]["delivered"])
            finally:
                reopened.close()

    def test_mcp_observes_staged_approvals_but_cannot_grant_them(self) -> None:
        start = datetime.now(timezone.utc)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, info = fixture_cache(root)
            service = TaxiSlice(
                root / "run", stage_path=info["stage_path"], clock_started_at=start
            )
            try:
                service.replay.start(batch_size=500_000)
                service.poller.poll()
                plan = service.create_plan(
                    ZONE_TOOL_ID,
                    ZONE_VERSION,
                    client_id="mcp-stage-seed",
                    client_kind="test",
                    now=start,
                )
                request = service.request_plan_approval(
                    plan, now=start + timedelta(seconds=1)
                )
                approval = service.records.approve(
                    request.request_id,
                    reviewer="mcp-stage-plan-reviewer",
                    rationale="Approve exact staged MCP seed plan.",
                    now=start + timedelta(seconds=2),
                )
                lease = service.issue_plan_lease(
                    plan,
                    approval,
                    lease_id="lease:mcp-stage-seed",
                    now=start + timedelta(seconds=3),
                )
                event_id = self._inject(service, start + timedelta(seconds=4))
                start = max(
                    start,
                    service.monitoring.event(event_id).observed_at
                    + timedelta(microseconds=1),
                )
                with self.assertRaises(RepairAwaitingApproval) as repair_wait:
                    service.repair(
                        lease,
                        event_id=event_id,
                        now=start + timedelta(seconds=10),
                    )
                backend = ComposedTerminalBackend(service)
                backend.propose_safe_repair(
                    {"event_id": event_id, "lease_id": lease.lease_id}
                )
                repair_args = {
                    "repair_proposal_id": repair_wait.exception.subject_id,
                    "proposal_hash": service.records.load(
                        "repair_proposal", repair_wait.exception.subject_id
                    )["proposal_hash"],
                    "idempotency_key": "mcp-stage-repair-request",
                }
                self.assertEqual(
                    backend.request_repair_approval(repair_args).state,
                    "AWAITING_HUMAN_APPROVAL",
                )
                self.assertEqual(
                    backend.repair_status(
                        {"repair_proposal_id": repair_wait.exception.subject_id}
                    ).state,
                    "AWAITING_HUMAN_APPROVAL",
                )
                self.assertEqual(service.records.list("human_approval")[-1]["approval_kind"], "plan")
                service.records.approve(
                    repair_wait.exception.request_id,
                    reviewer="mcp-stage-repair-reviewer",
                    rationale="Approve exact staged repair.",
                    now=start + timedelta(seconds=12),
                )
                self.assertEqual(
                    backend.repair_status(
                        {"repair_proposal_id": repair_wait.exception.subject_id}
                    ).state,
                    "APPROVED",
                )
                with self.assertRaises(RepairAwaitingApproval) as publication_wait:
                    service.repair(
                        lease,
                        event_id=event_id,
                        now=start + timedelta(seconds=20),
                    )
                self.assertEqual(
                    backend.repair_status(
                        {"repair_proposal_id": repair_wait.exception.subject_id}
                    ).state,
                    "AWAITING_PUBLICATION_APPROVAL",
                )
                publication_args = {
                    "publication_id": publication_wait.exception.subject_id,
                    "publication_hash": publication_wait.exception.subject_hash,
                    "idempotency_key": "mcp-stage-publication-request",
                }
                self.assertEqual(
                    backend.request_publication_approval(publication_args).state,
                    "AWAITING_HUMAN_APPROVAL",
                )
                service.records.approve(
                    publication_wait.exception.request_id,
                    reviewer="mcp-stage-publication-reviewer",
                    rationale="Approve exact staged publication.",
                    now=start + timedelta(seconds=22),
                )
                self.assertEqual(
                    backend.repair_status(
                        {"repair_proposal_id": repair_wait.exception.subject_id}
                    ).state,
                    "PUBLICATION_APPROVED",
                )
                self.assertFalse(hasattr(backend, "approve_request"))
            finally:
                service.mutator.emergency_restore(
                    "taxi-pulocation-borough-only",
                    actor="mcp-stage-finally",
                    now=start + timedelta(minutes=1),
                )
                service.close()

    def test_official_sdk_exercises_all_21_and_denies_unknown_ids(self) -> None:
        bad_hash = "a" * 64
        calls = {
            "reglineage.system_status": {},
            "reglineage.discover_governed_context": {"registered_analysis_id": "missing@v1"},
            "reglineage.list_registered_analyses": {},
            "reglineage.create_analysis_plan": {
                "registered_analysis_id": "missing@v1",
                "client_id": "security-test",
                "client_kind": "test",
            },
            "reglineage.request_plan_approval": {
                "analysis_id": "missing",
                "plan_hash": bad_hash,
                "idempotency_key": "missing-plan",
            },
            "reglineage.plan_approval_status": {"approval_request_id": "missing"},
            "reglineage.analysis_status": {"analysis_id": "missing"},
            "reglineage.capability_status": {"lease_id": "missing"},
            "reglineage.execute_registered_analysis": {
                "analysis_id": "missing",
                "lease_id": "missing",
                "idempotency_key": "missing-execution",
            },
            "reglineage.result_candidate_status": {"result_id": "missing"},
            "reglineage.request_result_approval": {
                "result_id": "missing",
                "result_hash": bad_hash,
                "idempotency_key": "missing-result",
            },
            "reglineage.result_approval_status": {"approval_request_id": "missing"},
            "reglineage.release_approved_result": {
                "result_id": "missing",
                "approval_request_id": "missing",
            },
            "reglineage.list_change_events": {"lease_id": "missing"},
            "reglineage.propose_safe_repair": {"event_id": "missing", "lease_id": "missing"},
            "reglineage.request_repair_approval": {
                "repair_proposal_id": "missing",
                "proposal_hash": bad_hash,
                "idempotency_key": "missing-repair",
            },
            "reglineage.repair_status": {"repair_proposal_id": "missing"},
            "reglineage.submit_context_patch": {
                "context_patch_id": "missing",
                "context_patch_hash": bad_hash,
                "idempotency_key": "missing-patch",
            },
            "reglineage.patch_status": {"context_patch_id": "missing"},
            "reglineage.request_publication_approval": {
                "publication_id": "missing",
                "publication_hash": bad_hash,
                "idempotency_key": "missing-publication",
            },
            "reglineage.publication_verification": {"publication_id": "missing"},
        }
        self.assertEqual(set(calls), {item.name for item in TOOLS})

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
            async with stdio_client(parameters) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    for name, arguments in calls.items():
                        result = await session.call_tool(name, arguments)
                        if name in {
                            "reglineage.system_status",
                            "reglineage.list_registered_analyses",
                        }:
                            self.assertFalse(result.is_error, name)
                        else:
                            self.assertTrue(result.is_error, name)
                            reason = result.structured_content["reason"]
                            self.assertNotIn(reason, {"DURABLE", "VERIFIED_OR_NOT_FOUND"})

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, info = fixture_cache(root)
            anyio.run(exercise, root / "mcp", str(info["stage_path"]))

    def test_official_sdk_exact_bindings_and_all_idempotent_mutation_retries(self) -> None:
        start = datetime.now(timezone.utc)
        clock_started_at = datetime(2026, 8, 9, tzinfo=timezone.utc)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, info = fixture_cache(root)
            service = TaxiSlice(
                root / "run",
                stage_path=info["stage_path"],
                clock_started_at=clock_started_at,
            )
            try:
                service.replay.start(batch_size=500_000)
                service.poller.poll()
                seed_plan = service.create_plan(
                    ZONE_TOOL_ID,
                    ZONE_VERSION,
                    client_id="repair-seed",
                    client_kind="test",
                    now=start + timedelta(seconds=1),
                )
                seed_request = service.request_plan_approval(
                    seed_plan, now=start + timedelta(seconds=2)
                )
                seed_approval = service.records.approve(
                    seed_request.request_id,
                    reviewer="seed-reviewer",
                    rationale="Approve the exact repair seed plan.",
                    now=start + timedelta(seconds=3),
                )
                seed_lease = service.issue_plan_lease(
                    seed_plan,
                    seed_approval,
                    lease_id="lease:repair-seed",
                    now=start + timedelta(seconds=4),
                )
                event_id = self._inject(service, start + timedelta(seconds=5))
                start = max(
                    start,
                    service.monitoring.event(event_id).observed_at
                    + timedelta(microseconds=1),
                )
                with self.assertRaises(RepairAwaitingApproval) as repair_pending:
                    service.repair(
                        seed_lease,
                        event_id=event_id,
                        now=start + timedelta(seconds=20),
                    )
                service.records.approve(
                    repair_pending.exception.request_id,
                    reviewer="repair-reviewer",
                    rationale="Approve exact fixed borough repair proposal.",
                    now=start + timedelta(seconds=24),
                )
                with self.assertRaises(RepairAwaitingApproval) as publication_pending:
                    service.repair(
                        seed_lease,
                        event_id=event_id,
                        now=start + timedelta(seconds=30),
                    )
                service.records.approve(
                    publication_pending.exception.request_id,
                    reviewer="publication-reviewer",
                    rationale="Approve exact ContextPatch and publication manifest.",
                    now=start + timedelta(seconds=34),
                )
                proposal, _, _, replacement = service.repair(
                    seed_lease,
                    event_id=event_id,
                    now=start + timedelta(seconds=40),
                )
                publication_request = next(
                    item
                    for item in service.records.list("approval_request")
                    if item["approval_kind"] == "publication"
                )
                readback = service.datahub.read_context_patch(
                    str(publication_request["subject_id"])
                )
                patch = service.monitoring.patch(str(readback["patch_hash"]))

                async def exercise() -> None:
                    environment = dict(os.environ)
                    environment.update(
                        REGLINEAGE_TAXI_ROOT=str(root / "run"),
                        REGLINEAGE_TAXI_STAGE_PATH=str(info["stage_path"]),
                    )
                    parameters = StdioServerParameters(
                        command=sys.executable,
                        args=["-m", "reglineage", "mcp"],
                        env=environment,
                        cwd=Path.cwd(),
                    )
                    async with stdio_client(parameters) as streams:
                        async with ClientSession(*streams) as session:
                            await session.initialize()

                            async def call(name: str, arguments: dict[str, object]):
                                return await session.call_tool(name, arguments)

                            plan_args = {
                                "registered_analysis_id": f"{OVERALL_TOOL_ID}@{OVERALL_VERSION}",
                                "client_id": "retry-client",
                                "client_kind": "test",
                            }
                            first = await call("reglineage.create_analysis_plan", plan_args)
                            repeated = await call("reglineage.create_analysis_plan", plan_args)
                            self.assertEqual(first.structured_content, repeated.structured_content)
                            analysis_id = first.structured_content["payload"]["analysis_id"]
                            plan_hash = first.structured_content["payload"]["plan_hash"]

                            plan_request_args = {
                                "analysis_id": analysis_id,
                                "plan_hash": plan_hash,
                                "idempotency_key": "retry-plan",
                            }
                            requested = await call(
                                "reglineage.request_plan_approval", plan_request_args
                            )
                            self.assertEqual(
                                requested.structured_content,
                                (
                                    await call(
                                        "reglineage.request_plan_approval", plan_request_args
                                    )
                                ).structured_content,
                            )
                            conflict = await call(
                                "reglineage.request_plan_approval",
                                {**plan_request_args, "plan_hash": "b" * 64},
                            )
                            self.assertEqual(
                                conflict.structured_content["reason"], "IDEMPOTENCY_KEY_REUSED"
                            )
                            service.records.approve(
                                requested.structured_content["payload"]["approval_request_id"],
                                reviewer="external-plan-reviewer",
                                rationale="Approve exact retry plan.",
                                now=datetime.now(timezone.utc),
                            )

                            execution_args = {
                                "analysis_id": analysis_id,
                                "lease_id": "lease:retry-analysis",
                                "idempotency_key": "retry-execution",
                            }
                            executed = await call(
                                "reglineage.execute_registered_analysis", execution_args
                            )
                            self.assertEqual(
                                executed.structured_content,
                                (
                                    await call(
                                        "reglineage.execute_registered_analysis", execution_args
                                    )
                                ).structured_content,
                            )
                            execution_conflict = await call(
                                "reglineage.execute_registered_analysis",
                                {**execution_args, "lease_id": replacement.lease_id},
                            )
                            self.assertEqual(
                                execution_conflict.structured_content["reason"],
                                "IDEMPOTENCY_KEY_REUSED",
                            )
                            foreign = await call(
                                "reglineage.execute_registered_analysis",
                                {
                                    **execution_args,
                                    "lease_id": replacement.lease_id,
                                    "idempotency_key": "foreign-execution",
                                },
                            )
                            self.assertEqual(foreign.structured_content["reason"], "FOREIGN_LEASE")
                            result_id = executed.structured_content["payload"]["result_id"]
                            result_hash = executed.structured_content["evidence_hashes"]["result_hash"]

                            result_request_args = {
                                "result_id": result_id,
                                "result_hash": result_hash,
                                "idempotency_key": "retry-result",
                            }
                            result_request = await call(
                                "reglineage.request_result_approval", result_request_args
                            )
                            self.assertEqual(
                                result_request.structured_content,
                                (
                                    await call(
                                        "reglineage.request_result_approval", result_request_args
                                    )
                                ).structured_content,
                            )
                            result_conflict = await call(
                                "reglineage.request_result_approval",
                                {**result_request_args, "result_hash": "c" * 64},
                            )
                            self.assertEqual(
                                result_conflict.structured_content["reason"],
                                "IDEMPOTENCY_KEY_REUSED",
                            )
                            foreign_status = await call(
                                "reglineage.result_approval_status",
                                {
                                    "approval_request_id": requested.structured_content["payload"][
                                        "approval_request_id"
                                    ]
                                },
                            )
                            self.assertEqual(
                                foreign_status.structured_content["reason"],
                                "FOREIGN_APPROVAL_REQUEST",
                            )

                            repair_args = {
                                "event_id": proposal.event_id,
                                "lease_id": seed_lease.lease_id,
                            }
                            proposed = await call("reglineage.propose_safe_repair", repair_args)
                            self.assertEqual(
                                proposed.structured_content,
                                (await call("reglineage.propose_safe_repair", repair_args)).structured_content,
                            )
                            foreign_repair = await call(
                                "reglineage.propose_safe_repair",
                                {"event_id": proposal.event_id, "lease_id": replacement.lease_id},
                            )
                            self.assertEqual(
                                foreign_repair.structured_content["reason"], "FOREIGN_EVENT_LEASE"
                            )

                            repair_request_args = {
                                "repair_proposal_id": proposal.proposal_id,
                                "proposal_hash": proposal.proposal_hash,
                                "idempotency_key": "retry-repair",
                            }
                            repair_request = await call(
                                "reglineage.request_repair_approval", repair_request_args
                            )
                            self.assertEqual(
                                repair_request.structured_content,
                                (
                                    await call(
                                        "reglineage.request_repair_approval", repair_request_args
                                    )
                                ).structured_content,
                            )
                            repair_conflict = await call(
                                "reglineage.request_repair_approval",
                                {**repair_request_args, "proposal_hash": "d" * 64},
                            )
                            self.assertEqual(
                                repair_conflict.structured_content["reason"],
                                "IDEMPOTENCY_KEY_REUSED",
                            )

                            patch_args = {
                                "context_patch_id": patch.patch_id,
                                "context_patch_hash": patch.patch_hash,
                                "idempotency_key": "retry-patch",
                            }
                            submitted = await call("reglineage.submit_context_patch", patch_args)
                            self.assertEqual(
                                submitted.structured_content,
                                (await call("reglineage.submit_context_patch", patch_args)).structured_content,
                            )
                            patch_conflict = await call(
                                "reglineage.submit_context_patch",
                                {**patch_args, "context_patch_id": "contextpatch:changed"},
                            )
                            self.assertEqual(
                                patch_conflict.structured_content["reason"],
                                "IDEMPOTENCY_KEY_REUSED",
                            )
                            foreign_patch = await call(
                                "reglineage.submit_context_patch",
                                {
                                    **patch_args,
                                    "context_patch_id": "contextpatch:foreign",
                                    "idempotency_key": "foreign-patch",
                                },
                            )
                            self.assertEqual(
                                foreign_patch.structured_content["reason"], "FOREIGN_CONTEXTPATCH"
                            )

                            publication_args = {
                                "publication_id": publication_request["subject_id"],
                                "publication_hash": publication_request["subject_hash"],
                                "idempotency_key": "retry-publication",
                            }
                            publication = await call(
                                "reglineage.request_publication_approval", publication_args
                            )
                            self.assertEqual(
                                publication.structured_content,
                                (
                                    await call(
                                        "reglineage.request_publication_approval", publication_args
                                    )
                                ).structured_content,
                            )
                            publication_conflict = await call(
                                "reglineage.request_publication_approval",
                                {**publication_args, "publication_hash": "e" * 64},
                            )
                            self.assertEqual(
                                publication_conflict.structured_content["reason"],
                                "IDEMPOTENCY_KEY_REUSED",
                            )
                            foreign_publication = await call(
                                "reglineage.request_publication_approval",
                                {
                                    **publication_args,
                                    "publication_hash": "e" * 64,
                                    "idempotency_key": "foreign-publication",
                                },
                            )
                            self.assertEqual(
                                foreign_publication.structured_content["reason"],
                                "FOREIGN_PUBLICATION",
                            )
                            verified = await call(
                                "reglineage.publication_verification",
                                {"publication_id": publication_request["subject_id"]},
                            )
                            self.assertEqual(verified.structured_content["state"], "VERIFIED")

                anyio.run(exercise)
            finally:
                service.close()


if __name__ == "__main__":
    unittest.main()
