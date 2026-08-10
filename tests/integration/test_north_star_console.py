from __future__ import annotations

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import duckdb
from fastapi.testclient import TestClient

from reglineage.agent.web import create_app
from reglineage.canonical import canonical_sha256
from reglineage.composition import RepairAwaitingApproval, TaxiSlice
from reglineage.config import Settings
from reglineage.integration import IntegrationStore
from reglineage.monitoring import PublicationReceipt, hashed as monitoring_hashed
from reglineage.north_star_console import NorthStarConsole
from reglineage.replay import (
    OVERALL_TOOL_ID,
    OVERALL_VERSION,
    ZONE_TOOL_ID,
    ZONE_VERSION,
)
from reglineage.runtime import LeaseState
from tests.replay.support import fixture_cache


class _LegacyStub:
    def close(self) -> None:
        pass

    def system_status(self):
        return {"mode": "test"}


class NorthStarConsoleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        _, info = fixture_cache(root)
        self.now = datetime.now(timezone.utc) - timedelta(minutes=5)
        self.service = TaxiSlice(
            root / "run",
            stage_path=str(info["stage_path"]),
            clock_started_at=self.now,
        )
        self.service.replay.start(batch_size=500_000)
        self.service.poller.poll()
        self.zone = self._lease(ZONE_TOOL_ID, ZONE_VERSION, "zone")
        self.overall = self._lease(OVERALL_TOOL_ID, OVERALL_VERSION, "overall")
        mutation = self.service.mutator.inject_borough_only(
            "taxi-pulocation-borough-only",
            actor="external-datahub-admin",
            now=self.now + timedelta(milliseconds=4),
        )
        self.event_id = self.service.mutator.await_observation(
            mutation.mutation_id, self.service.poller, self.service.runtime
        )
        self.repair_now = max(
            datetime.now(timezone.utc),
            self.service.monitoring.event(self.event_id).observed_at
            + timedelta(microseconds=1),
        )

    def tearDown(self) -> None:
        self.service.close()
        self.temporary.cleanup()

    def _lease(self, tool_id: str, version: str, suffix: str):
        plan = self.service.create_plan(
            tool_id,
            version,
            client_id=f"{suffix}-client",
            client_kind="integration-test",
            now=self.now,
            parameters={
                "start_at": "2024-01-01T00:00:00",
                "end_at": "2024-01-01T00:05:00",
            },
        )
        request = self.service.request_plan_approval(
            plan, now=self.now + timedelta(milliseconds=1)
        )
        approval = self.service.records.approve(
            request.request_id,
            reviewer=f"{suffix}-reviewer",
            rationale=f"Approve exact {suffix} plan.",
            now=self.now + timedelta(milliseconds=2),
        )
        return self.service.issue_plan_lease(
            plan,
            approval,
            lease_id=f"lease:{suffix}:v1",
            now=self.now + timedelta(milliseconds=3),
        )

    def _stage_repair(self):
        with self.assertRaises(RepairAwaitingApproval) as caught:
            self.service.repair(
                self.zone,
                event_id=self.event_id,
                now=self.repair_now,
            )
        self.assertEqual(caught.exception.approval_kind, "repair")
        return caught.exception

    def _stage_publication(self):
        repair = self._stage_repair()
        approval = self.service.records.approve(
            repair.request_id,
            reviewer="repair-reviewer",
            rationale="Approve exact fixed repair.",
            now=self.repair_now + timedelta(seconds=2),
        )
        with self.assertRaises(RepairAwaitingApproval) as caught:
            self.service.repair(
                self.zone,
                event_id=self.event_id,
                now=approval.approved_at + timedelta(seconds=1),
            )
        self.assertEqual(caught.exception.approval_kind, "publication")
        return caught.exception

    def test_server_projects_selective_state_and_records_only_browser_approval(self):
        pending = self._stage_repair()
        console = NorthStarConsole(self.service)
        before = console.state()
        self.assertEqual(before["status"], "READY")
        self.assertEqual(before["views"]["change"]["affected_lease"]["state"], "SUSPENDED")
        self.assertEqual(before["views"]["change"]["unrelated_lease"]["state"], "ACTIVE")
        self.assertEqual(
            before["views"]["repair"]["state"],
            "AWAITING_LOCAL_DEMO_APPROVAL",
        )
        after = console.decide(
            str(before["views"]["repair"]["review"]["request_id"]),
            str(before["views"]["repair"]["review"]["request_hash"]),
            "approve",
            "browser-reviewer",
            "Approve the exact bound repair.",
        )
        approval = self.service.records.approval(pending.subject_id, "repair")
        self.assertEqual(approval.channel, "LOCAL_DEMO_BROWSER_UNAUTHENTICATED")
        self.assertEqual(
            after["views"]["repair"]["state"],
            "APPROVED_AWAITING_TERMINAL_RESUME",
        )
        self.assertIsNone(after["views"]["repair"]["replacement"])
        self.assertEqual(
            self.service.runtime.lease_status("lease:zone:v1").state,
            LeaseState.SUSPENDED,
        )

    def test_projection_exposes_coherent_modes_clients_chronology_and_gates(self):
        self._stage_repair()
        console = NorthStarConsole(self.service)
        state = console.state()
        self.assertEqual(state["readiness"]["status"], "READY")
        self.assertEqual(
            {item["name"] for item in state["readiness"]["checks"]},
            {
                "integration.sqlite",
                "runtime.sqlite",
                "monitoring.sqlite",
                "taxi-replay.duckdb",
                "datahub.sqlite",
                "configured stage",
                "coherent store root",
                "integration.sqlite schema",
                "runtime.sqlite schema",
                "monitoring.sqlite schema",
                "datahub.sqlite schema",
                "stage/replay identity",
            },
        )
        self.assertEqual(
            state["modes"],
            {
                "refresh_mode": "LOCAL_CONSOLE_POLLING",
                "datahub_mode": "STRICT_LOCAL_SEMANTIC_ADAPTER",
                "evidence_mode": "DURABLE_STRICT_LOCAL_EVIDENCE",
            },
        )
        session = state["views"]["session"]
        self.assertEqual(session["analysis_client_attribution"]["client_id"], "zone-client")
        self.assertEqual(
            session["repair_orchestrator_attribution"]["client_id"],
            "repair-orchestrator",
        )
        self.assertEqual(session["dataset"]["source_truth"], "HISTORICAL")
        self.assertEqual(session["dataset"]["emission_truth"], "LIVE_REPLAYED")
        change = state["views"]["change"]
        self.assertEqual(change["summary"], "zone-v1 SUSPENDED · overall-v1 ACTIVE")
        self.assertEqual(change["selective_stop"]["affected"]["state"], "SUSPENDED")
        self.assertEqual(change["selective_stop"]["unrelated"]["state"], "ACTIVE")
        self.assertEqual(
            tuple(item["label"] for item in change["chronology"]),
            ("OBSERVED", "DELIVERED", "BOUND"),
        )
        self.assertTrue(all(item["state"] == "COMPLETE" for item in change["chronology"]))
        self.assertEqual(change["current_governance"]["label"], "RESTRICTED_CURRENT")
        repair = state["views"]["repair"]
        self.assertEqual(
            tuple(item["state"] for item in repair["gates"]),
            ("BOUND", "PENDING", "NOT_REACHED", "NOT_REACHED", "NOT_RUN", "NOT_ACTIVE"),
        )
        self.assertEqual(repair["review"]["copy"]["approve_label"], "Approve repair")
        self.assertEqual(state["next_terminal_action"]["kind"], "BROWSER_REVIEW")
        self.assertIsNone(state["next_terminal_action"]["command"])
        self.assertEqual(console.state()["revision"], state["revision"])

    def test_publication_copy_and_post_decision_terminal_action_use_full_event_id(self):
        publication = self._stage_publication()
        console = NorthStarConsole(self.service)
        before = console.state()
        review = before["views"]["repair"]["review"]
        self.assertEqual(review["approval_kind"], "publication")
        self.assertEqual(review["copy"]["title"], "Review the exact publication binding")
        self.assertEqual(review["copy"]["approve_label"], "Approve publication")
        after = console.decide(
            str(review["request_id"]),
            str(review["request_hash"]),
            "approve",
            "browser-publication-reviewer",
            "Approve the exact publication binding.",
        )
        action = after["next_terminal_action"]
        self.assertEqual(action["kind"], "TERMINAL_RESUME")
        self.assertEqual(
            action["command"],
            "uv run --locked python -m reglineage taxi-repair "
            f"lease:zone:v1 --event-id {self.event_id}",
        )
        approval = self.service.records.approval(publication.subject_id, "publication")
        self.service.repair(
            self.zone,
            event_id=self.event_id,
            now=approval.approved_at + timedelta(seconds=1),
        )
        completed = console.state()
        self.assertEqual(completed["views"]["repair"]["state"], "ACTIVE")
        self.assertEqual(
            completed["views"]["change"]["selective_stop"]["affected"]["state"],
            "SUSPENDED",
        )
        self.assertEqual(
            completed["views"]["change"]["selective_stop"]["current_affected_state"],
            "SUPERSEDED",
        )
        self.assertEqual(
            completed["views"]["evidence"]["publication"]["readback_status"],
            "VERIFIED",
        )

    def test_restored_current_state_does_not_replace_historical_restriction(self):
        self._stage_repair()
        console = NorthStarConsole(self.service)
        restricted = console.state()["views"]["change"]
        injected_hash = restricted["observed_restriction"]["snapshot_hash"]
        self.assertEqual(restricted["current_governance"]["label"], "RESTRICTED_CURRENT")
        receipt = self.service.mutator.emergency_restore(
            "taxi-pulocation-borough-only",
            actor="test-restorer",
            now=datetime.now(timezone.utc),
        )
        restored = console.state()["views"]["change"]
        self.assertEqual(restored["observed_restriction"]["snapshot_hash"], injected_hash)
        self.assertFalse(restored["observed_restriction"]["current"])
        self.assertEqual(restored["current_governance"]["label"], "RESTORED_CURRENT")
        self.assertEqual(restored["restoration"]["state"], "VERIFIED")
        self.assertEqual(restored["restoration"]["receipt_hash"], receipt.receipt_hash)

    def test_missing_datahub_store_fails_closed_with_exact_preparation(self):
        self.service.datahub.path.unlink()
        state = NorthStarConsole(self.service).state()
        self.assertEqual(state["status"], "INCOHERENT")
        datahub = next(
            item for item in state["readiness"]["checks"]
            if item["name"] == "datahub.sqlite"
        )
        self.assertEqual(datahub["status"], "MISSING")
        self.assertIn("python -m reglineage demo", state["preparation"]["command"])
        self.assertEqual(state["views"]["repair"]["state"], "NOT_AVAILABLE")

    def test_existing_empty_datahub_store_is_not_silently_seeded(self):
        self.service.datahub.path.unlink()
        self.service.datahub.path.touch()
        settings = Settings(
            taxi_root=self.service.root,
            taxi_stage_path=self.service.replay.stage_path,
        )
        with patch(
            "reglineage.north_star_console.Settings.from_env",
            return_value=settings,
        ):
            console = NorthStarConsole.from_settings()
        state = console.state()
        self.assertEqual(state["status"], "UNCONFIGURED")
        self.assertEqual(state["readiness"]["status"], "INCOHERENT")
        datahub = next(
            item for item in state["readiness"]["checks"]
            if item["name"] == "datahub.sqlite schema"
        )
        self.assertEqual(datahub["status"], "MISMATCH")
        self.assertEqual(self.service.datahub.path.stat().st_size, 0)

    def test_stage_replay_identity_mismatch_fails_closed(self):
        with duckdb.connect(str(self.service.replay.stage_path)) as connection:
            connection.execute(
                "UPDATE cache_metadata SET manifest_hash = ? WHERE singleton",
                ["0" * 64],
            )
        state = NorthStarConsole(self.service).state()
        self.assertEqual(state["status"], "INCOHERENT")
        binding = next(
            item for item in state["readiness"]["checks"]
            if item["name"] == "stage/replay identity"
        )
        self.assertEqual(binding["status"], "MISMATCH")

    def test_rejection_is_append_only_and_terminal_resume_stays_paused(self):
        pending = self._stage_repair()
        console = NorthStarConsole(self.service)
        review = console.state()["views"]["repair"]["review"]
        state = console.decide(
            str(review["request_id"]),
            str(review["request_hash"]),
            "reject",
            "browser-reviewer",
            "The exact repair requires changes.",
        )
        self.assertEqual(state["views"]["repair"]["state"], "REJECTED")
        self.assertIsNone(state["views"]["repair"]["replacement"])
        with self.assertRaises(RepairAwaitingApproval):
            self.service.repair(
                self.zone,
                event_id=self.event_id,
                now=datetime.now(timezone.utc),
            )
        self.assertEqual(
            self.service.runtime.lease_status("lease:zone:v1").state,
            LeaseState.SUSPENDED,
        )
        with self.assertRaises(PermissionError):
            self.service.records.approve(
                pending.request_id,
                reviewer="other-reviewer",
                rationale="Attempt reversal.",
                now=datetime.now(timezone.utc),
                channel="LOCAL_DEMO_BROWSER_UNAUTHENTICATED",
            )

    def test_failed_readback_is_incomplete_without_replacement(self):
        publication = self._stage_publication()
        manifest = self.service.records.load(
            "publication_manifest", publication.subject_id
        )
        receipt = monitoring_hashed(
            PublicationReceipt,
            receipt_id="failed-console-readback",
            patch_hash=str(manifest["patch_hash"]),
            repair_validation_hash=str(manifest["repair_validation_hash"]),
            publication_manifest_hash=str(manifest["manifest_hash"]),
            publication_approval_hash=canonical_sha256("failed-publication-approval"),
            readback_fingerprint=None,
            verified=False,
            failure_reasons=("DATAHUB_READBACK_FAILED",),
            published_at=datetime.now(timezone.utc),
        )
        self.service.monitoring.save_publication_receipt(receipt)
        state = NorthStarConsole(self.service).state()
        self.assertEqual(state["views"]["repair"]["state"], "REPAIR_INCOMPLETE")
        self.assertIsNone(state["views"]["repair"]["replacement"])
        self.assertEqual(
            state["views"]["evidence"]["publication"]["readback_status"],
            "FAILED",
        )

    def test_post_rejects_stale_review_and_ignores_unrelated_latest_request(self):
        pending = self._stage_repair()
        console = NorthStarConsole(self.service)
        reviewed = console.state()["views"]["repair"]["review"]
        self.service.records.request_approval(
            "repair",
            "unrelated-subject",
            canonical_sha256("unrelated-subject"),
            client_id="unrelated-client",
            now=datetime.now(timezone.utc),
        )
        self.assertEqual(
            console.state()["views"]["repair"]["review"]["request_id"],
            pending.request_id,
        )
        approval = self.service.records.approve(
            pending.request_id,
            reviewer="repair-reviewer",
            rationale="Approve exact fixed repair.",
            now=datetime.now(timezone.utc),
        )
        with self.assertRaises(RepairAwaitingApproval):
            self.service.repair(
                self.zone,
                event_id=self.event_id,
                now=approval.approved_at + timedelta(seconds=1),
            )
        with self.assertRaisesRegex(PermissionError, "stale or foreign"):
            console.decide(
                str(reviewed["request_id"]),
                str(reviewed["request_hash"]),
                "reject",
                "browser-reviewer",
                "Reject stale review.",
            )

    def test_alternate_request_approval_cannot_authorize_default_repair_request(self):
        pending = self._stage_repair()
        alternate = self.service.records.request_approval(
            "repair",
            pending.subject_id,
            pending.subject_hash,
            client_id="repair-orchestrator",
            now=datetime.now(timezone.utc),
            idempotency_key="alternate",
        )
        approval = self.service.records.approve(
            alternate.request_id,
            reviewer="repair-reviewer",
            rationale="Approve alternate request.",
            now=datetime.now(timezone.utc) + timedelta(milliseconds=1),
        )
        self.assertEqual(approval.request_id, alternate.request_id)
        with self.assertRaisesRegex(
            PermissionError, "does not bind the (displayed request|current durable subject)"
        ):
            NorthStarConsole(self.service).state()
        with self.assertRaisesRegex(PermissionError, "exact durable request"):
            self.service.repair(
                self.zone,
                event_id=self.event_id,
                now=approval.approved_at + timedelta(seconds=1),
            )

    def test_api_and_static_surface_are_secondary_and_safety_bounded(self):
        self._stage_repair()
        with TestClient(
            create_app(_LegacyStub(), NorthStarConsole(self.service))
        ) as client:
            state = client.get("/api/north-star/console")
            self.assertEqual(state.status_code, 200, state.text)
            review = state.json()["views"]["repair"]["review"]
            response = client.post(
                "/api/north-star/decision",
                json={
                    "request_id": review["request_id"],
                    "request_hash": review["request_hash"],
                    "decision": "reject",
                    "reviewer": "browser-reviewer",
                    "rationale": "Reject exact repair.",
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
            page = client.get("/").text
            script = client.get("/static/app.js").text
            css = client.get("/static/app.css").text
        for view in ("Session", "Change", "Repair", "Evidence"):
            self.assertIn(f">{view}<", page)
        self.assertIn("Local demo approval gate", page)
        self.assertIn("identity is not authenticated", page)
        self.assertIn('role="tablist"', page)
        self.assertIn('aria-live="polite"', page)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("body.presenter", css)
        self.assertIn("@media (max-width: 720px)", css)
        self.assertIn("/api/north-star/decision", script)
        for prohibited in ("chat", "sql editor", "simulate-governance", "fake auth"):
            self.assertNotIn(prohibited, (page + script).lower())


class IntegrationDecisionContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.store = IntegrationStore(Path(self.temporary.name) / "records.sqlite")
        self.now = datetime.now(timezone.utc) - timedelta(seconds=2)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _request(self, key: str | None = None):
        return self.store.request_approval(
            "repair",
            "repair:subject",
            canonical_sha256("subject"),
            client_id="repair-client",
            now=self.now,
            idempotency_key=key,
        )

    def test_rejection_binds_request_and_blocks_new_request_bypass(self):
        request = self._request()
        rejection = self.store.reject(
            request.request_id,
            reviewer="reviewer",
            rationale="Reject exact subject.",
            now=self.now + timedelta(seconds=1),
            channel="LOCAL_DEMO_BROWSER_UNAUTHENTICATED",
        )
        self.assertEqual(rejection.request_hash, request.request_hash)
        self.assertEqual(
            self.store.reject(
                request.request_id,
                reviewer="reviewer",
                rationale="Reject exact subject.",
                now=self.now + timedelta(seconds=1),
                channel="LOCAL_DEMO_BROWSER_UNAUTHENTICATED",
            ),
            rejection,
        )
        with self.assertRaises(ValueError):
            self.store.reject(
                request.request_id,
                reviewer="reviewer",
                rationale="Changed retry.",
                now=self.now + timedelta(seconds=1),
                channel="LOCAL_DEMO_BROWSER_UNAUTHENTICATED",
            )
        second = self._request("second")
        with self.assertRaises(PermissionError):
            self.store.approve(
                second.request_id,
                reviewer="reviewer",
                rationale="Bypass rejection.",
                now=self.now + timedelta(seconds=1),
            )

    def test_decisions_are_mutually_exclusive_and_self_decision_is_denied(self):
        request = self._request()
        for method in (self.store.approve, self.store.reject):
            with self.subTest(method=method.__name__), self.assertRaises(PermissionError):
                method(
                    request.request_id,
                    reviewer="repair-client",
                    rationale="Self decision.",
                    now=self.now + timedelta(seconds=1),
                )
        self.store.approve(
            request.request_id,
            reviewer="reviewer",
            rationale="Approve exact subject.",
            now=self.now + timedelta(seconds=1),
        )
        with self.assertRaises(PermissionError):
            self.store.reject(
                request.request_id,
                reviewer="reviewer",
                rationale="Attempt reversal.",
                now=self.now + timedelta(seconds=1),
            )

    def test_unconfigured_console_never_substitutes_recorded_evidence(self):
        state = NorthStarConsole(None, reason="No staged runtime").state()
        self.assertEqual(state["status"], "UNCONFIGURED")
        self.assertEqual(state["views"]["session"]["state"], "NOT_AVAILABLE")
        self.assertEqual(state["views"]["repair"]["state"], "NOT_AVAILABLE")
        self.assertIsNone(state["views"]["repair"]["replacement"])
        self.assertTrue(
            all(
                item["status"] == "RECORDED_LOCAL_EVIDENCE"
                for item in state["views"]["evidence"]["recorded_artifacts"]
            )
        )

    def test_two_store_race_persists_exactly_one_opposite_decision(self):
        request = self._request()
        first = IntegrationStore(self.store.path)
        second = IntegrationStore(self.store.path)
        barrier = Barrier(2)

        def decide(store, approve):
            barrier.wait()
            method = store.approve if approve else store.reject
            return method(
                request.request_id,
                reviewer=f"{'approve' if approve else 'reject'}-reviewer",
                rationale=f"{'Approve' if approve else 'Reject'} exact request.",
                now=self.now + timedelta(seconds=1),
                channel="LOCAL_DEMO_BROWSER_UNAUTHENTICATED",
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = (
                pool.submit(decide, first, True),
                pool.submit(decide, second, False),
            )
            outcomes = []
            for future in futures:
                try:
                    outcomes.append(future.result())
                except PermissionError as exc:
                    outcomes.append(exc)
        self.assertEqual(sum(not isinstance(item, Exception) for item in outcomes), 1)
        self.assertEqual(sum(isinstance(item, PermissionError) for item in outcomes), 1)
        reopened = IntegrationStore(self.store.path)
        self.assertEqual(
            len(reopened.list("human_approval"))
            + len(reopened.list("human_rejection")),
            1,
        )


if __name__ == "__main__":
    unittest.main()
