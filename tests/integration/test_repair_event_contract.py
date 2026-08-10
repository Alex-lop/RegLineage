from __future__ import annotations

import sqlite3
import unittest
from contextlib import ExitStack
from dataclasses import fields
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import duckdb

from reglineage.canonical import canonical_data, canonical_json, canonical_sha256
from reglineage.composition import RepairAwaitingApproval, TaxiSlice
from reglineage.monitoring import PollDisposition, hashed as monitoring_hashed
from reglineage.replay import OVERALL_TOOL_ID, OVERALL_VERSION, ZONE_TOOL_ID, ZONE_VERSION
from reglineage.replay.registry import PERSISTED_BOROUGH_RELATION
from reglineage.runtime import LeaseState, TruthLabel
from reglineage.runtime import ChangeEffect, ChangeKind, hashed as runtime_hashed
from tests.replay.support import fixture_cache


NOW = datetime(2026, 8, 9, 12, tzinfo=timezone.utc)
MUTATION_ID = "taxi-pulocation-borough-only"


class RepairEventContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = TemporaryDirectory()
        root = Path(self.temporary.name)
        _, info = fixture_cache(root)
        self.run_root = root / "run"
        self.stage_path = str(info["stage_path"])
        self.now = datetime.now(timezone.utc) - timedelta(minutes=1)
        self.service = TaxiSlice(
            self.run_root, stage_path=self.stage_path, clock_started_at=NOW
        )
        self.service.replay.start(batch_size=500_000)
        self.service.poller.poll()
        self.zone = self._lease(ZONE_TOOL_ID, ZONE_VERSION, "zone")
        self.overall = self._lease(OVERALL_TOOL_ID, OVERALL_VERSION, "overall")

    def tearDown(self) -> None:
        self.service.close()
        self.temporary.cleanup()

    def _lease(self, tool_id: str, version: str, suffix: str):
        plan = self.service.create_plan(
            tool_id,
            version,
            client_id=f"{suffix}-event-contract",
            client_kind="integration-test",
            now=self.now,
        )
        request = self.service.request_plan_approval(
            plan, now=self.now + timedelta(milliseconds=1)
        )
        approval = self.service.records.approve(
            request.request_id,
            reviewer=f"{suffix}-reviewer",
            rationale=f"Approve exact {suffix} event-contract plan.",
            now=self.now + timedelta(milliseconds=2),
        )
        return self.service.issue_plan_lease(
            plan,
            approval,
            lease_id=f"lease:{suffix}:event-contract",
            now=self.now + timedelta(milliseconds=3),
        )

    def _inject(self, *, deliver: bool = True) -> str:
        mutation = self.service.mutator.inject_borough_only(
            MUTATION_ID,
            actor="external-datahub-admin",
            now=self.now + timedelta(seconds=1),
        )
        result = self.service.poller.poll()
        self.assertIsNotNone(result.event)
        event_id = result.event.event_id
        if deliver:
            self.service.poller.deliver_pending(self.service.runtime)
            self.service.mutator.bind_observation(mutation.mutation_id, event_id)
        self.now = max(
            datetime.now(timezone.utc),
            self.service.monitoring.event(event_id).observed_at
            + timedelta(microseconds=1),
        )
        return event_id

    def _rewrite_monitoring_event_time(
        self, event_id: str, observed_at: datetime
    ):
        event = self.service.monitoring.event(event_id)
        observation = next(
            item
            for item in self.service.monitoring.observations(event.stream_id)
            if item.event_id == event_id
        )
        event_values = {
            field.name: getattr(event, field.name)
            for field in fields(event)
            if field.name != "event_hash"
        }
        changed_event = runtime_hashed(
            type(event), **(event_values | {"observed_at": observed_at})
        )
        observation_values = {
            field.name: getattr(observation, field.name)
            for field in fields(observation)
            if field.name not in {"observation_id", "observation_hash"}
        } | {"observed_at": observed_at}
        changed_observation = monitoring_hashed(
            type(observation),
            observation_id="poll:"
            + canonical_sha256(observation_values)[:24],
            **observation_values,
        )
        with self.service.monitoring._transaction() as connection:
            connection.execute(
                "UPDATE monitor_events SET event_hash = ?, payload_json = ? "
                "WHERE event_id = ?",
                (
                    changed_event.event_hash,
                    canonical_json(changed_event),
                    event_id,
                ),
            )
            connection.execute(
                "UPDATE poll_observations SET observation_id = ?, "
                "observation_hash = ?, payload_json = ? WHERE observation_id = ?",
                (
                    changed_observation.observation_id,
                    changed_observation.observation_hash,
                    canonical_json(changed_observation),
                    observation.observation_id,
                ),
            )
        return changed_event, changed_observation

    def _assert_repair_unstarted(self) -> None:
        self.assertEqual(
            self.service.runtime.lease_status(self.zone.lease_id).state,
            LeaseState.PENDING_REVALIDATION,
        )
        self.assertEqual(
            self.service.runtime.lease_status(self.overall.lease_id).state,
            LeaseState.ACTIVE,
        )
        self.assertEqual(self.service.records.list("repair_event_binding"), ())
        self.assertEqual(self.service.records.list("repair_proposal"), ())
        self.assertFalse(
            any(
                item["approval_kind"] == "repair"
                for item in self.service.records.list("approval_request")
            )
        )
        with duckdb.connect(str(self.service.replay_db), read_only=True) as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM repair_candidates"
                ).fetchone()[0],
                0,
            )

    def _stage_repair(self):
        event_id = self._inject()
        with self.assertRaises(RepairAwaitingApproval) as caught:
            self.service.repair(
                self.zone, event_id=event_id, now=self.now + timedelta(seconds=10)
            )
        self.assertEqual(caught.exception.approval_kind, "repair")
        return event_id, caught.exception

    def test_supported_repair_requires_event_and_pre_event_failure_persists_nothing(self) -> None:
        with self.assertRaises(TypeError):
            self.service.repair(self.zone, now=self.now)  # type: ignore[call-arg]
        with self.assertRaises(KeyError):
            self.service.repair(self.zone, event_id="unknown-event", now=self.now)
        for kind in ("repair_event_binding", "repair_proposal"):
            self.assertEqual(self.service.records.list(kind), ())
        self.assertFalse(
            any(
                item["approval_kind"] == "repair"
                for item in self.service.records.list("approval_request")
            )
        )
        with duckdb.connect(str(self.service.replay_db), read_only=True) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM repair_candidates").fetchone()[0],
                0,
            )

    def test_injected_unobserved_and_observed_undelivered_fail_before_proposal(self) -> None:
        self.service.mutator.inject_borough_only(
            MUTATION_ID,
            actor="external-datahub-admin",
            now=self.now + timedelta(seconds=1),
        )
        with self.assertRaises(KeyError):
            self.service.repair(self.zone, event_id="not-observed", now=self.now)
        result = self.service.poller.poll()
        self.assertIsNotNone(result.event)
        self.now = max(
            datetime.now(timezone.utc),
            result.event.observed_at + timedelta(microseconds=1),
        )
        with self.assertRaises(PermissionError):
            self.service.repair(
                self.zone, event_id=result.event.event_id, now=self.now
            )
        self.assertEqual(self.service.records.list("repair_event_binding"), ())
        self.assertEqual(self.service.runtime.lease_status(self.zone.lease_id).state, LeaseState.ACTIVE)

    def test_valid_truth_split_reaches_combined_binding_approval_pause(self) -> None:
        event_id, pending = self._stage_repair()
        event = self.service.monitoring.event(event_id)
        observation = next(
            item
            for item in self.service.monitoring.observations(event.stream_id)
            if item.event_id == event_id
        )
        binding = self.service.records.load(
            "repair_event_binding", pending.subject_id
        )
        request = self.service.records.load("approval_request", pending.request_id)
        self.assertEqual(event.truth_label, TruthLabel.INJECTED)
        self.assertEqual(observation.truth_label, TruthLabel.OBSERVED)
        self.assertTrue(self.service.monitoring.event_delivered(event_id))
        self.assertEqual(request["subject_id"], binding["binding_id"])
        self.assertEqual(request["subject_hash"], binding["binding_hash"])
        self.assertNotEqual(binding["binding_hash"], binding["proposal_hash"])
        self.assertEqual(
            self.service.runtime.lease_status(self.zone.lease_id).state,
            LeaseState.SUSPENDED,
        )
        self.assertEqual(
            self.service.runtime.lease_status(self.overall.lease_id).state,
            LeaseState.ACTIVE,
        )

    def test_repair_is_consumption_only_after_external_binding(self) -> None:
        event_id = self._inject()
        methods = (
            (self.service.mutator, "inject_borough_only"),
            (self.service.mutator, "await_observation"),
            (self.service.mutator, "bind_observation"),
            (self.service.poller, "poll"),
            (self.service.poller, "poll_and_assess"),
            (self.service.poller, "deliver_pending"),
        )
        with ExitStack() as stack:
            for owner, name in methods:
                stack.enter_context(
                    patch.object(owner, name, side_effect=AssertionError(name))
                )
            with self.assertRaises(RepairAwaitingApproval) as caught:
                self.service.repair(
                    self.zone,
                    event_id=event_id,
                    now=self.now + timedelta(seconds=10),
                )
        self.assertEqual(caught.exception.approval_kind, "repair")

    def test_wrong_lease_and_fresh_readback_mismatch_fail_closed(self) -> None:
        event_id = self._inject()
        with self.assertRaises(PermissionError):
            self.service.repair(
                self.overall,
                event_id=event_id,
                now=self.now + timedelta(seconds=10),
            )
        self.service.mutator.emergency_restore(
            MUTATION_ID,
            actor="failure-cleanup",
            now=self.now + timedelta(seconds=11),
        )
        with self.assertRaises(PermissionError):
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=self.now + timedelta(seconds=12),
            )
        self.assertEqual(self.service.records.list("repair_event_binding"), ())

    def test_wrong_dataset_field_effect_and_source_fail_before_proposal(self) -> None:
        event_id = self._inject()
        event = self.service.monitoring.event(event_id)
        base = {
            field.name: getattr(event, field.name)
            for field in fields(event)
            if field.name != "event_hash"
        }
        for name, change in (
            ("dataset", {"affected_datasets": ("urn:li:dataset:foreign",)}),
            ("field", {"affected_fields": (event.affected_fields[0] + ":wrong",)}),
            ("effect", {"effect": ChangeEffect.EXPLICIT_PROHIBITION}),
            ("source", {"source": "foreign-source"}),
        ):
            with self.subTest(name=name):
                substituted = runtime_hashed(type(event), **(base | change))
                with self.service.monitoring._transaction() as connection:
                    connection.execute(
                        "UPDATE monitor_events SET event_hash = ?, payload_json = ? "
                        "WHERE event_id = ?",
                        (
                            substituted.event_hash,
                            canonical_json(substituted),
                            event_id,
                        ),
                    )
                with self.assertRaises(PermissionError):
                    self.service.repair(
                        self.zone,
                        event_id=event_id,
                        now=self.now + timedelta(seconds=10),
                    )
                self.assertEqual(self.service.records.list("repair_proposal"), ())
        with self.service.monitoring._transaction() as connection:
            connection.execute(
                "UPDATE monitor_events SET event_hash = ?, payload_json = ? WHERE event_id = ?",
                (event.event_hash, canonical_json(event), event_id),
            )

    def test_repair_rejects_semantically_changed_durable_event_or_observation_before_suspension(self) -> None:
        event_id = self._inject()
        event = self.service.monitoring.event(event_id)
        observation = next(
            item
            for item in self.service.monitoring.observations(event.stream_id)
            if item.event_id == event_id
        )

        event_values = {
            field.name: getattr(event, field.name)
            for field in fields(event)
            if field.name != "event_hash"
        }
        changed_event = runtime_hashed(
            type(event), **(event_values | {"kind": ChangeKind.SCHEMA})
        )
        with self.service.monitoring._transaction() as connection:
            connection.execute(
                "UPDATE monitor_events SET event_hash = ?, payload_json = ? "
                "WHERE event_id = ?",
                (changed_event.event_hash, canonical_json(changed_event), event_id),
            )
        with self.assertRaises(PermissionError):
            self.service.repair(self.zone, event_id=event_id, now=self.now)
        with self.service.monitoring._transaction() as connection:
            connection.execute(
                "UPDATE monitor_events SET event_hash = ?, payload_json = ? "
                "WHERE event_id = ?",
                (event.event_hash, canonical_json(event), event_id),
            )

        observation_values = {
            field.name: getattr(observation, field.name)
            for field in fields(observation)
            if field.name != "observation_hash"
        }
        changed_observation = monitoring_hashed(
            type(observation),
            **(
                observation_values
                | {"disposition": PollDisposition.CHANGED_IRRELEVANT}
            ),
        )
        with self.service.monitoring._transaction() as connection:
            connection.execute(
                "UPDATE poll_observations SET observation_hash = ?, payload_json = ? "
                "WHERE observation_id = ?",
                (
                    changed_observation.observation_hash,
                    canonical_json(changed_observation),
                    observation.observation_id,
                ),
            )
        with self.assertRaises(PermissionError):
            self.service.repair(self.zone, event_id=event_id, now=self.now)

        self.assertEqual(
            self.service.runtime.lease_status(self.zone.lease_id).state,
            LeaseState.PENDING_REVALIDATION,
        )
        self.assertEqual(self.service.records.list("repair_event_binding"), ())
        self.assertEqual(self.service.records.list("repair_proposal"), ())
        self.assertFalse(
            any(
                item["approval_kind"] == "repair"
                for item in self.service.records.list("approval_request")
            )
        )
        with duckdb.connect(str(self.service.replay_db), read_only=True) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM repair_candidates").fetchone()[0],
                0,
            )

    def test_repair_requires_event_observation_before_proposal_approval_and_candidate(self) -> None:
        event_id = self._inject()
        event = self.service.monitoring.event(event_id)
        with self.assertRaisesRegex(PermissionError, "must follow"):
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=event.observed_at,
            )
        self.assertEqual(
            self.service.runtime.lease_status(self.zone.lease_id).state,
            LeaseState.PENDING_REVALIDATION,
        )
        self.assertEqual(self.service.records.list("repair_event_binding"), ())
        self.assertEqual(self.service.records.list("repair_proposal"), ())
        self.assertFalse(
            any(
                item["approval_kind"] == "repair"
                for item in self.service.records.list("approval_request")
            )
        )
        with duckdb.connect(str(self.service.replay_db), read_only=True) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM repair_candidates").fetchone()[0],
                0,
            )

    def test_repair_rejects_monitoring_runtime_event_divergence_before_suspension(self) -> None:
        event_id = self._inject()
        runtime_event = self.service.runtime.accepted_event(event_id)
        monitoring_time = runtime_event.observed_at - timedelta(seconds=2)
        monitoring_event, observation = self._rewrite_monitoring_event_time(
            event_id, monitoring_time
        )
        repair_now = monitoring_time + timedelta(seconds=1)
        self.assertEqual(monitoring_event.observed_at, observation.observed_at)
        self.assertLess(repair_now, runtime_event.observed_at)

        with self.assertRaises(PermissionError):
            self.service.repair(self.zone, event_id=event_id, now=repair_now)

        self._assert_repair_unstarted()

    def test_repair_time_must_follow_authoritative_runtime_observation(self) -> None:
        event_id = self._inject()
        original = self.service.runtime.accepted_event(event_id)
        authoritative_time = original.observed_at + timedelta(seconds=2)
        authoritative_event, _ = self._rewrite_monitoring_event_time(
            event_id, authoritative_time
        )
        with sqlite3.connect(self.service.runtime.db_path) as connection:
            connection.execute(
                "UPDATE change_events SET event_hash = ?, observed_at = ?, "
                "payload_json = ? WHERE event_id = ?",
                (
                    authoritative_event.event_hash,
                    canonical_data(authoritative_time),
                    canonical_json(authoritative_event),
                    event_id,
                ),
            )
        repair_now = original.observed_at + timedelta(seconds=1)
        self.assertEqual(
            self.service.runtime.accepted_event(event_id), authoritative_event
        )
        self.assertLess(repair_now, authoritative_time)

        with self.assertRaisesRegex(PermissionError, "must follow"):
            self.service.repair(self.zone, event_id=event_id, now=repair_now)

        self._assert_repair_unstarted()

    def test_later_snapshot_makes_original_event_stale(self) -> None:
        event_id = self._inject()
        self.service.mutator.emergency_restore(
            MUTATION_ID,
            actor="restore-before-later-poll",
            now=self.now + timedelta(seconds=2),
        )
        self.service.poller.poll_and_assess(self.service.runtime)
        with self.assertRaises(PermissionError):
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=self.now + timedelta(seconds=10),
            )
        self.assertEqual(self.service.records.list("repair_proposal"), ())

    def test_different_event_cannot_hijack_existing_binding(self) -> None:
        event_id, _ = self._stage_repair()
        original = self.service.records.list("repair_event_binding")
        self.service.mutator.emergency_restore(
            MUTATION_ID,
            actor="restore-for-substitution",
            now=self.now + timedelta(seconds=11),
        )
        result, _ = self.service.poller.poll_and_assess(self.service.runtime)
        self.assertIsNotNone(result.event)
        self.assertNotEqual(result.event.event_id, event_id)
        with self.assertRaises(PermissionError):
            self.service.repair(
                self.zone,
                event_id=result.event.event_id,
                now=self.now + timedelta(seconds=12),
            )
        self.assertEqual(self.service.records.list("repair_event_binding"), original)

    def test_existing_event_binding_cannot_suspend_a_second_zone_lease(self) -> None:
        second = self._lease(ZONE_TOOL_ID, ZONE_VERSION, "zone-second")
        event_id, _ = self._stage_repair()
        self.assertEqual(
            self.service.runtime.lease_status(second.lease_id).state,
            LeaseState.PENDING_REVALIDATION,
        )
        before = self.service.records.list("repair_event_binding")
        with self.assertRaises(PermissionError):
            self.service.repair(
                second,
                event_id=event_id,
                now=self.now + timedelta(seconds=11),
            )
        self.assertEqual(
            self.service.runtime.lease_status(second.lease_id).state,
            LeaseState.PENDING_REVALIDATION,
        )
        self.assertEqual(self.service.records.list("repair_event_binding"), before)

    def test_restart_recovers_proposal_save_after_exact_binding_checkpoint(self) -> None:
        event_id = self._inject()
        save = self.service.records.save

        def fail_proposal(kind, value, **kwargs):
            if kind == "repair_proposal":
                raise RuntimeError("fault after binding checkpoint")
            return save(kind, value, **kwargs)

        with patch.object(self.service.records, "save", side_effect=fail_proposal):
            with self.assertRaisesRegex(RuntimeError, "binding checkpoint"):
                self.service.repair(
                    self.zone,
                    event_id=event_id,
                    now=self.now + timedelta(seconds=10),
                )
        binding = self.service.records.list("repair_event_binding")
        self.assertEqual(len(binding), 1)
        self.assertEqual(self.service.records.list("repair_proposal"), ())
        suspensions = tuple(
            item
            for item in self.service.runtime.transitions(self.zone.lease_id)
            if item.to_state == LeaseState.SUSPENDED
        )
        self.assertEqual(len(suspensions), 1)

        self.service.close()
        self.service = TaxiSlice(
            self.run_root,
            stage_path=self.stage_path,
            clock_started_at=NOW,
        )
        with self.assertRaises(RepairAwaitingApproval) as pending:
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=self.now + timedelta(seconds=11),
            )
        self.assertEqual(pending.exception.approval_kind, "repair")
        self.assertEqual(self.service.records.list("repair_event_binding"), binding)
        self.assertEqual(len(self.service.records.list("repair_proposal")), 1)
        suspensions = tuple(
            item
            for item in self.service.runtime.transitions(self.zone.lease_id)
            if item.to_state == LeaseState.SUSPENDED
        )
        self.assertEqual(len(suspensions), 1)

    def test_unused_repair_approval_rejects_exact_expiry_before_candidate(self) -> None:
        event_id, pending = self._stage_repair()
        approval = self.service.records.approve(
            pending.request_id,
            reviewer="repair-reviewer",
            rationale="Approve the exact combined repair binding.",
            now=self.now + timedelta(seconds=11),
        )
        with self.assertRaisesRegex(PermissionError, "expired"):
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=approval.approved_at + timedelta(hours=1),
            )
        with self.assertRaises(KeyError):
            self.service.runtime.lease_status("lease:borough-repair:v1")
        with duckdb.connect(str(self.service.replay_db), read_only=True) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM repair_candidates").fetchone()[0],
                0,
            )

    def test_existing_candidate_resumes_after_repair_approval_expiry_without_rewrite(self) -> None:
        event_id, pending = self._stage_repair()
        approval = self.service.records.approve(
            pending.request_id,
            reviewer="repair-reviewer",
            rationale="Approve the exact combined repair binding.",
            now=self.now + timedelta(seconds=11),
        )
        with self.assertRaises(RepairAwaitingApproval) as publication:
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=approval.approved_at + timedelta(seconds=1),
            )
        self.assertEqual(publication.exception.approval_kind, "publication")
        with patch(
            "reglineage.composition.create_borough_candidate",
            side_effect=AssertionError("candidate rewrite"),
        ):
            with self.assertRaises(RepairAwaitingApproval) as retried:
                self.service.repair(
                    self.zone,
                    event_id=event_id,
                    now=approval.approved_at + timedelta(hours=2),
                )
        self.assertEqual(retried.exception, publication.exception)

    def test_unused_publication_approval_rejects_exact_expiry_before_write(self) -> None:
        event_id, pending = self._stage_repair()
        repair_approval = self.service.records.approve(
            pending.request_id,
            reviewer="repair-reviewer",
            rationale="Approve the exact combined repair binding.",
            now=self.now + timedelta(seconds=11),
        )
        with self.assertRaises(RepairAwaitingApproval) as publication:
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=repair_approval.approved_at + timedelta(seconds=1),
            )
        approval = self.service.records.approve(
            publication.exception.request_id,
            reviewer="publication-reviewer",
            rationale="Approve exact ContextPatch publication.",
            now=self.now + timedelta(seconds=20),
        )
        with self.assertRaisesRegex(PermissionError, "expired"):
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=approval.approved_at + timedelta(hours=1),
            )
        with self.assertRaises(KeyError):
            self.service.runtime.lease_status("lease:borough-publication:v1")
        self.assertEqual(
            self.service.monitoring.publication_receipts(
                self.service.records.list("publication_manifest")[-1]["patch_hash"]
            ),
            (),
        )
        with self.assertRaises(KeyError):
            self.service.runtime.lease_status("lease:borough-registration:v2")

    def test_existing_candidate_physical_drift_fails_before_publication(self) -> None:
        event_id, pending = self._stage_repair()
        approval = self.service.records.approve(
            pending.request_id,
            reviewer="repair-reviewer",
            rationale="Approve the exact combined repair binding.",
            now=self.now + timedelta(seconds=11),
        )
        with self.assertRaises(RepairAwaitingApproval):
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=approval.approved_at + timedelta(seconds=1),
            )
        with duckdb.connect(str(self.service.replay_db)) as connection:
            connection.execute(
                f"UPDATE {PERSISTED_BOROUGH_RELATION} SET borough = 'Tampered' "
                "WHERE source_record_id = (SELECT MIN(source_record_id) "
                f"FROM {PERSISTED_BOROUGH_RELATION})"
            )
        with self.assertRaises(PermissionError):
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=approval.approved_at + timedelta(minutes=2),
            )
        manifest = self.service.records.list("publication_manifest")[-1]
        self.assertEqual(
            self.service.monitoring.publication_receipts(str(manifest["patch_hash"])),
            (),
        )
        with self.assertRaises(KeyError):
            self.service.runtime.lease_status("lease:borough-registration:v2")

    def test_verified_publication_resumes_after_expiry_without_second_write(self) -> None:
        event_id, pending = self._stage_repair()
        repair_approval = self.service.records.approve(
            pending.request_id,
            reviewer="repair-reviewer",
            rationale="Approve the exact combined repair binding.",
            now=self.now + timedelta(seconds=11),
        )
        with self.assertRaises(RepairAwaitingApproval) as publication:
            self.service.repair(
                self.zone,
                event_id=event_id,
                now=repair_approval.approved_at + timedelta(seconds=1),
            )
        publication_approval = self.service.records.approve(
            publication.exception.request_id,
            reviewer="publication-reviewer",
            rationale="Approve exact ContextPatch publication.",
            now=self.now + timedelta(seconds=20),
        )
        publish = self.service.patches.publish

        def publish_then_crash(*args, **kwargs):
            publish(*args, **kwargs)
            raise RuntimeError("crash after verified publication")

        with patch.object(self.service.patches, "publish", side_effect=publish_then_crash):
            with self.assertRaisesRegex(RuntimeError, "verified publication"):
                self.service.repair(
                    self.zone,
                    event_id=event_id,
                    now=publication_approval.approved_at + timedelta(seconds=1),
                )
        publication_audits = tuple(
            item
            for item in self.service.runtime.audit_trail(
                "lease:borough-publication:v1"
            )
            if item.action == "BOUNDARY_DATAHUB_PUBLICATION"
        )
        self.assertEqual(len(publication_audits), 1)
        with patch.object(
            self.service.patches,
            "publish",
            side_effect=AssertionError("publication rewrite"),
        ):
            completed = self.service.repair(
                self.zone,
                event_id=event_id,
                now=publication_approval.approved_at + timedelta(hours=2),
            )
        self.assertEqual(completed[3].replacement_for, self.zone.lease_id)
        self.assertEqual(
            tuple(
                item
                for item in self.service.runtime.audit_trail(
                    "lease:borough-publication:v1"
                )
                if item.action == "BOUNDARY_DATAHUB_PUBLICATION"
            ),
            publication_audits,
        )
        self.assertEqual(
            self.service.runtime.lease_status(self.zone.lease_id).state,
            LeaseState.SUPERSEDED,
        )


if __name__ == "__main__":
    unittest.main()
