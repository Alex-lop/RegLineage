from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import fields
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch as mock_patch

from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.monitoring import (
    BOROUGH_TOOL_ID,
    OVERALL_TOOL_ID,
    PULOCATION_TARGET,
    TAXI_BOROUGH_CANDIDATE_JOB_URN,
    TAXI_BOROUGH_JOB_URN,
    TAXI_BOROUGH_OUTPUT_URN,
    TAXI_LOOKUP_URN,
    TAXI_OVERALL_OUTPUT_URN,
    TAXI_RAW_URN,
    TAXI_REGISTERED_OUTPUT_URN,
    TAXI_REPAIR_CANDIDATE_URN,
    TAXI_REPLAY_URN,
    TAXI_ZONE_JOB_URN,
    TOOL_DEPENDENCIES,
    ZONE_TOOL_ID,
    AspectSnapshot,
    ContextPatch,
    ContextPatchService,
    ContextPatchStatus,
    DemoGovernanceMutator,
    GovernancePoller,
    GovernanceSnapshot,
    GovernanceTarget,
    InMemoryMonitoringDataHub,
    MonitoringConflict,
    MonitoringStore,
    PatchAuthorizationError,
    PatchPublicationApproval,
    PollDisposition,
    RegisteredToolDependency,
    RepairValidationEvidence,
    build_publication_manifest,
    hashed,
)
from reglineage.runtime import (
    Boundary,
    CapabilityLease,
    CapabilityRuntime,
    ChangeEffect,
    LeaseScope,
    LeaseState,
    RevalidationOutcome,
    TruthLabel,
    hashed as runtime_hashed,
)

NOW = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
FIXTURE = Path(__file__).parents[1] / "fixtures" / "governance_events" / "pulocationid.json"
EXAMPLE = Path(__file__).parents[2] / "examples" / "governance_events" / "contextpatch-publication.json"


def digest(value: object) -> str:
    return canonical_sha256(value)


def changed(record, **updates):
    values = {field.name: getattr(record, field.name) for field in fields(record)[:-1]}
    values.update(updates)
    return hashed(type(record), **values)


def snapshot(
    *,
    target: GovernanceTarget = PULOCATION_TARGET,
    version: int = 1,
    modes: tuple[str, ...] = ("ALLOW_RAW",),
    truth: TruthLabel = TruthLabel.OBSERVED,
    changes: dict[str, object] | None = None,
    drop: tuple[str, ...] = (),
    observed_at: datetime | None = None,
) -> GovernanceSnapshot:
    values = json.loads(FIXTURE.read_text())
    aspects = deepcopy(values["baseline"]["aspects"])
    aspects["schemaMetadata"]["fieldPath"] = target.field_path
    aspects["policyProperties"]["allowed_processing_modes"] = list(modes)
    for name, payload in (changes or {}).items():
        aspects[name] = payload
    records = tuple(
        AspectSnapshot(
            name=name,
            payload_json=canonical_json(payload),
            fingerprint=canonical_sha256(payload),
        )
        for name, payload in sorted(aspects.items())
        if name not in drop
    )
    return hashed(
        GovernanceSnapshot,
        target=target,
        source_version=version,
        aspects=records,
        allowed_processing_modes=modes,
        lineage_urns=(TAXI_ZONE_JOB_URN, TAXI_REGISTERED_OUTPUT_URN),
        observed_at=observed_at or NOW + timedelta(seconds=version),
        truth_label=truth,
    )


def lease(lease_id: str, tool_id: str, *, epoch: int = 1, replacement_for=None):
    zone = tool_id == ZONE_TOOL_ID
    scope = runtime_hashed(
        LeaseScope,
        datasets=(TAXI_REPLAY_URN,),
        fields=(
            (
                f"{TAXI_REPLAY_URN}#pickup_at",
                f"{TAXI_REPLAY_URN}#PULocationID",
                f"{TAXI_REPLAY_URN}#total_amount",
            )
            if zone
            else (f"{TAXI_REPLAY_URN}#pickup_at", f"{TAXI_REPLAY_URN}#total_amount")
        ),
        operations=("READ", "FILTER", "GROUP", "COUNT", "SUM") if zone else ("READ", "FILTER", "COUNT", "SUM"),
        transformations=("pickup-zone aggregation", "minimum-cohort suppression") if zone else ("overall revenue aggregation", "minimum-cohort suppression"),
        row_constraints=("historical_replay_only",),
        cohort_constraints=("aggregate_only",),
        output_class="AGGREGATE_ONLY",
        lineage_urns=(TAXI_RAW_URN, TAXI_REPLAY_URN),
    )
    values = {
        "lease_id": lease_id,
        "tool_id": tool_id,
        "tool_version": "v1",
        "purpose_id": "taxi_revenue_analysis",
        "purpose_hash": digest("purpose"),
        "jurisdiction": "US-NY",
        "scope": scope,
        "policy_hash": digest(f"policy:{epoch}"),
        "permission_hash": digest("permission"),
        "metadata_hashes": (digest(f"metadata:{epoch}"),),
        "lineage_hashes": (digest("lineage"),),
        "source_watermark": f"replay:{epoch}",
        "approval_hashes": (digest(f"plan-approval:{epoch}"),),
        "policy_epoch": epoch,
        "issued_at": NOW - timedelta(minutes=1),
        "expires_at": NOW + timedelta(days=1),
        "client_id": "demo-client",
        "client_kind": "CLAUDE_CODE",
        "replacement_for": replacement_for,
    }
    values["approval_context_hash"] = canonical_sha256(
        {
            "tool_id": values["tool_id"],
            "tool_version": values["tool_version"],
            "purpose_hash": values["purpose_hash"],
            "jurisdiction": values["jurisdiction"],
            "scope_hash": scope.scope_hash,
            "policy_hash": values["policy_hash"],
            "permission_hash": values["permission_hash"],
            "metadata_hashes": values["metadata_hashes"],
            "lineage_hashes": values["lineage_hashes"],
            "source_watermark": values["source_watermark"],
            "policy_epoch": epoch,
        }
    )
    return runtime_hashed(CapabilityLease, **values)


class PollingImpactTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.store = MonitoringStore(root / "monitor.db")
        self.runtime = CapabilityRuntime(root / "runtime.db")
        self.gateway = InMemoryMonitoringDataHub((snapshot(),), clock=lambda: NOW + timedelta(minutes=1))
        self.poller = GovernancePoller(self.store, self.gateway, TOOL_DEPENDENCIES[:2])

    def tearDown(self) -> None:
        self.runtime.close()
        self.store.close()
        self.temp.cleanup()

    def issue_pair(self):
        zone = lease("lease-zone-v1", ZONE_TOOL_ID)
        overall = lease("lease-overall-v1", OVERALL_TOOL_ID)
        self.runtime.issue_lease(zone, actor="reviewer", idempotency_key="issue:zone")
        self.runtime.issue_lease(overall, actor="reviewer", idempotency_key="issue:overall")
        return zone, overall

    def test_unused_field_change_is_observed_without_suspending_tools(self) -> None:
        target = GovernanceTarget(
            TAXI_REPLAY_URN,
            "passenger_count",
            "datahub-poll:nyc-taxi-replay:passenger_count",
            PULOCATION_TARGET.required_aspects,
        )
        baseline = snapshot(target=target)
        self.gateway.set_snapshot(baseline)
        self.poller.poll(target)
        self.issue_pair()
        self.gateway.set_snapshot(snapshot(target=target, version=2, modes=("DENY",)))

        result, delivered = self.poller.poll_and_assess(self.runtime, target)

        self.assertEqual(result.observation.disposition, PollDisposition.CHANGED_IRRELEVANT)
        self.assertIsNone(result.event)
        self.assertEqual(delivered, ())
        self.assertEqual(self.runtime.lease_status("lease-zone-v1").state, LeaseState.ACTIVE)
        self.assertEqual(self.runtime.lease_status("lease-overall-v1").state, LeaseState.ACTIVE)

    def test_ownership_only_change_is_non_enforcing(self) -> None:
        self.poller.poll()
        self.issue_pair()
        self.gateway.set_snapshot(
            snapshot(
                version=2,
                changes={"ownership": {"owners": ["urn:li:corpuser:new_owner"]}},
            )
        )

        result, _ = self.poller.poll_and_assess(self.runtime)

        self.assertEqual(result.observation.changed_aspects, ("ownership",))
        self.assertEqual(result.observation.disposition, PollDisposition.CHANGED_IRRELEVANT)
        self.assertEqual(self.runtime.lease_status("lease-zone-v1").state, LeaseState.ACTIVE)

    def test_relevant_restriction_maps_field_tool_and_downstream_lineage(self) -> None:
        self.poller.poll()
        zone, overall = self.issue_pair()
        mutator = DemoGovernanceMutator(self.store, self.gateway)
        mutation = mutator.inject_borough_only("mutation:borough", actor="external-admin", now=NOW)

        event_id = mutator.await_observation("mutation:borough", self.poller, self.runtime)

        self.assertEqual(self.gateway.read_governance_snapshot(PULOCATION_TARGET).snapshot_hash, mutation.injected_snapshot_hash)
        event = self.runtime.audit_trail(PULOCATION_TARGET.stream_id)[0]
        self.assertEqual(event.action, "CHANGE_EVENT_ASSESSED")
        status = self.runtime.lease_status(zone.lease_id)
        self.assertEqual(status.state, LeaseState.PENDING_REVALIDATION)
        self.assertEqual(self.runtime.lease_status(overall.lease_id).state, LeaseState.ACTIVE)
        assessment = next(
            pair[1][0]
            for pair in self.poller.deliver_pending(self.runtime)
        ) if self.store.pending_events() else None
        self.assertIsNone(assessment)
        observations = self.store.observations(PULOCATION_TARGET.stream_id)
        relevant = observations[-1]
        self.assertEqual(relevant.event_id, event_id)
        self.assertGreaterEqual(relevant.elapsed_ms, 0)
        pending_event = self.runtime.transitions(zone.lease_id)[-1]
        self.assertEqual(pending_event.event_id, event_id)
        self.assertIn(Boundary.DATAHUB_PUBLICATION, pending_event.blocked_boundaries)

        self.runtime.complete_revalidation(
            zone.lease_id,
            event_id,
            RevalidationOutcome.RESTRICTION_CONFIRMED,
            actor="deterministic-revalidator",
            idempotency_key="confirm:borough",
            expected_fencing_epoch=status.fencing_epoch,
            datahub_readback_verified=True,
            now=NOW + timedelta(minutes=2),
        )
        self.assertEqual(self.runtime.lease_status(zone.lease_id).state, LeaseState.SUSPENDED)
        self.assertEqual(self.runtime.lease_status(overall.lease_id).state, LeaseState.ACTIVE)

    def test_inconsistent_policy_evidence_is_ambiguous(self) -> None:
        for suffix, changed in (
            ("empty", snapshot(version=2, modes=())),
            ("conflict", snapshot(version=2, modes=("ALLOW_RAW", "DENY"))),
        ):
            with self.subTest(suffix=suffix):
                root = Path(self.temp.name)
                store = MonitoringStore(root / f"{suffix}.db")
                runtime = CapabilityRuntime(root / f"{suffix}-runtime.db")
                gateway = InMemoryMonitoringDataHub((snapshot(),))
                poller = GovernancePoller(store, gateway, TOOL_DEPENDENCIES[:2])
                try:
                    poller.poll()
                    value = lease(f"lease-{suffix}", ZONE_TOOL_ID)
                    runtime.issue_lease(value, actor="reviewer", idempotency_key=f"issue:{suffix}")
                    gateway.set_snapshot(changed)
                    result, _ = poller.poll_and_assess(runtime)
                    self.assertEqual(result.event.effect, ChangeEffect.AMBIGUOUS)
                    self.assertEqual(runtime.lease_status(value.lease_id).state, LeaseState.PENDING_REVALIDATION)
                finally:
                    runtime.close()
                    store.close()

    def test_incomplete_update_does_not_replace_complete_baseline(self) -> None:
        baseline = self.poller.poll().observation.current_snapshot_hash
        self.gateway.set_snapshot(snapshot(version=2, drop=("ownership",)))

        with self.assertRaisesRegex(ValueError, "snapshot is incomplete: ownership"):
            self.poller.poll()

        persisted = self.store.snapshot(PULOCATION_TARGET.stream_id)
        self.assertEqual(persisted.snapshot_hash, baseline)
        self.assertIn("ownership", {item.name for item in persisted.aspects})
        self.assertEqual(len(self.store.observations(PULOCATION_TARGET.stream_id)), 1)

    def test_equivalent_fresh_read_time_preserves_injection_cas(self) -> None:
        baseline = snapshot(observed_at=NOW)
        self.gateway.set_snapshot(baseline)
        self.poller.poll()
        fresh = snapshot(observed_at=NOW + timedelta(minutes=1))
        self.assertNotEqual(fresh.observed_at, baseline.observed_at)
        self.assertEqual(fresh.snapshot_hash, baseline.snapshot_hash)
        self.gateway.set_snapshot(fresh)

        mutation = DemoGovernanceMutator(self.store, self.gateway).inject_borough_only(
            "mutation:fresh-semantic-cas",
            actor="external-admin",
            now=NOW + timedelta(minutes=2),
        )

        self.assertEqual(mutation.previous_snapshot.observed_at, fresh.observed_at)
        self.assertEqual(
            self.gateway.read_governance_snapshot(PULOCATION_TARGET).allowed_processing_modes,
            ("ALLOW_TRANSFORMED: borough_only",),
        )

    def test_incomplete_baseline_is_rejected_and_inconsistent_update_is_ambiguous(self) -> None:
        self.gateway.set_snapshot(snapshot(modes=(), drop=("policyProperties",)))
        with self.assertRaisesRegex(ValueError, "Initial governance snapshot.*policyProperties"):
            self.poller.poll()
        self.assertIsNone(self.store.snapshot(PULOCATION_TARGET.stream_id))

        self.gateway.set_snapshot(snapshot())
        self.poller.poll()
        zone, overall = self.issue_pair()
        self.gateway.set_snapshot(
            snapshot(
                version=2,
                changes={
                    "policyProperties": {"allowed_processing_modes": ["DENY"]}
                },
            )
        )

        result, _ = self.poller.poll_and_assess(self.runtime)

        self.assertEqual(result.event.effect, ChangeEffect.AMBIGUOUS)
        self.assertEqual(self.runtime.lease_status(zone.lease_id).state, LeaseState.PENDING_REVALIDATION)
        self.assertEqual(self.runtime.lease_status(overall.lease_id).state, LeaseState.ACTIVE)

    def test_duplicate_out_of_order_and_restart_delivery_are_durable(self) -> None:
        self.poller.poll()
        zone, _ = self.issue_pair()
        same = snapshot(version=2)
        self.gateway.set_snapshot(same)
        self.assertEqual(self.poller.poll().observation.disposition, PollDisposition.UNCHANGED)
        self.assertEqual(self.poller.poll().observation.disposition, PollDisposition.UNCHANGED)
        self.gateway.set_snapshot(snapshot(version=1, modes=("DENY",)))
        old = self.poller.poll()
        self.assertEqual(old.observation.disposition, PollDisposition.OUT_OF_ORDER)
        self.assertEqual(self.store.snapshot(PULOCATION_TARGET.stream_id).source_version, 2)

        self.gateway.set_snapshot(snapshot(version=3, modes=("ALLOW_TRANSFORMED: borough_only",), truth=TruthLabel.INJECTED))
        result = self.poller.poll()
        self.assertIsNotNone(result.event)
        self.assertEqual(len(self.store.pending_events()), 1)
        self.store.close()
        self.store = MonitoringStore(Path(self.temp.name) / "monitor.db")
        self.poller = GovernancePoller(self.store, self.gateway, TOOL_DEPENDENCIES[:2])
        delivered = self.poller.deliver_pending(self.runtime)
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0][0].affected_fields, (PULOCATION_TARGET.identity,))
        self.assertEqual(delivered[0][0].affected_tools, (ZONE_TOOL_ID,))
        self.assertIn(TAXI_REGISTERED_OUTPUT_URN, delivered[0][0].affected_lineage_urns)
        self.assertEqual(self.runtime.lease_status(zone.lease_id).state, LeaseState.PENDING_REVALIDATION)
        self.assertEqual(self.poller.deliver_pending(self.runtime), ())

    def test_delivered_history_survives_restart_and_filters_without_mutation(self) -> None:
        self.poller.poll()
        self.issue_pair()
        self.gateway.set_snapshot(
            snapshot(
                version=2,
                modes=("ALLOW_TRANSFORMED: borough_only",),
                truth=TruthLabel.INJECTED,
            )
        )
        event = self.poller.poll().event
        self.assertIsNotNone(event)
        self.assertEqual(self.store.events(delivered=False), ((event, False),))
        self.assertEqual(self.poller.deliver_pending(self.runtime)[0][0], event)
        self.assertEqual(self.store.events(delivered=True), ((event, True),))
        self.assertEqual(self.store.events(), ((event, True),))

        self.store.close()
        self.store = MonitoringStore(Path(self.temp.name) / "monitor.db")
        self.poller = GovernancePoller(
            self.store, self.gateway, TOOL_DEPENDENCIES[:2]
        )
        self.assertEqual(self.store.events(), ((event, True),))
        self.assertEqual(self.store.pending_events(), ())

    def test_durable_event_and_observation_rows_must_match_their_payloads(self) -> None:
        self.poller.poll()
        self.gateway.set_snapshot(
            snapshot(
                version=2,
                modes=("ALLOW_TRANSFORMED: borough_only",),
                truth=TruthLabel.INJECTED,
            )
        )
        result = self.poller.poll()
        event = result.event
        self.assertIsNotNone(event)

        with self.store._transaction() as connection:
            connection.execute(
                "UPDATE monitor_events SET event_hash = ? WHERE event_id = ?",
                ("0" * 64, event.event_id),
            )
        with self.assertRaises(MonitoringConflict):
            self.store.event(event.event_id)
        with self.assertRaises(MonitoringConflict):
            self.store.events()
        with self.store._transaction() as connection:
            connection.execute(
                "UPDATE monitor_events SET event_hash = ? WHERE event_id = ?",
                (event.event_hash, event.event_id),
            )
            connection.execute(
                "UPDATE poll_observations SET observation_id = ? "
                "WHERE observation_id = ?",
                ("poll:row-payload-mismatch", result.observation.observation_id),
            )
        with self.assertRaises(MonitoringConflict):
            self.store.observations(PULOCATION_TARGET.stream_id)

    def test_two_pollers_have_one_delivery_winner_and_one_semantic_transition(self) -> None:
        self.poller.poll()
        zone, _ = self.issue_pair()
        self.gateway.set_snapshot(
            snapshot(
                version=2,
                modes=("ALLOW_TRANSFORMED: borough_only",),
                truth=TruthLabel.INJECTED,
            )
        )
        event = self.poller.poll().event
        self.assertIsNotNone(event)
        second_store = MonitoringStore(Path(self.temp.name) / "monitor.db")
        second = GovernancePoller(second_store, self.gateway, TOOL_DEPENDENCIES[:2])
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = tuple(
                    pool.map(
                        lambda poller: poller.deliver_pending(self.runtime),
                        (self.poller, second),
                    )
                )
            self.assertEqual(sum(len(item) for item in results), 1)
            self.assertTrue(self.store.event_delivered(event.event_id))
            matching = tuple(
                item
                for item in self.runtime.transitions(zone.lease_id)
                if item.event_id == event.event_id
                and item.to_state == LeaseState.PENDING_REVALIDATION
            )
            self.assertEqual(len(matching), 1)
        finally:
            second_store.close()

    def test_assessment_before_delivery_marker_retries_without_duplicate_transition(self) -> None:
        self.poller.poll()
        zone, _ = self.issue_pair()
        self.gateway.set_snapshot(
            snapshot(
                version=2,
                modes=("ALLOW_TRANSFORMED: borough_only",),
                truth=TruthLabel.INJECTED,
            )
        )
        event = self.poller.poll().event
        self.assertIsNotNone(event)
        with mock_patch.object(
            self.store,
            "mark_event_delivered",
            side_effect=RuntimeError("crash before delivery marker"),
        ):
            with self.assertRaisesRegex(RuntimeError, "delivery marker"):
                self.poller.deliver_pending(self.runtime)
        self.assertFalse(self.store.event_delivered(event.event_id))

        self.store.close()
        self.store = MonitoringStore(Path(self.temp.name) / "monitor.db")
        self.poller = GovernancePoller(
            self.store, self.gateway, TOOL_DEPENDENCIES[:2]
        )
        self.assertEqual(len(self.poller.deliver_pending(self.runtime)), 1)
        matching = tuple(
            item
            for item in self.runtime.transitions(zone.lease_id)
            if item.event_id == event.event_id
            and item.to_state == LeaseState.PENDING_REVALIDATION
        )
        self.assertEqual(len(matching), 1)

    def test_exact_non_polling_mutation_binding_requires_durable_delivery(self) -> None:
        self.poller.poll()
        self.issue_pair()
        mutator = DemoGovernanceMutator(self.store, self.gateway)
        mutation = mutator.inject_borough_only(
            "taxi-pulocation-borough-only", actor="external-admin", now=NOW
        )
        event = self.poller.poll().event
        self.assertIsNotNone(event)
        with self.assertRaises(MonitoringConflict):
            mutator.bind_observation(mutation.mutation_id, event.event_id)
        self.poller.deliver_pending(self.runtime)
        self.assertEqual(
            mutator.bind_observation(mutation.mutation_id, event.event_id),
            event.event_id,
        )

    def test_mutation_binding_rejects_substituted_previous_snapshot(self) -> None:
        self.poller.poll()
        self.issue_pair()
        mutator = DemoGovernanceMutator(self.store, self.gateway)
        mutation = mutator.inject_borough_only(
            "taxi-pulocation-borough-only", actor="external-admin", now=NOW
        )
        event = self.poller.poll().event
        self.assertIsNotNone(event)
        self.poller.deliver_pending(self.runtime)
        observation = self.store.observations(PULOCATION_TARGET.stream_id)[-1]
        substituted = changed(
            observation,
            previous_snapshot_hash=canonical_sha256("substituted-previous"),
        )
        with mock_patch.object(
            self.store, "observations", return_value=(substituted,)
        ), self.assertRaises(MonitoringConflict):
            mutator.bind_observation(mutation.mutation_id, event.event_id)
        self.assertIsNone(self.store.mutation_event(mutation.mutation_id))
        self.assertEqual(
            mutator.bind_observation(mutation.mutation_id, event.event_id),
            event.event_id,
        )

    def test_each_measured_poll_has_content_addressed_identity(self) -> None:
        with mock_patch(
            "reglineage.monitoring.service.monotonic_ns",
            side_effect=(0, 1_000_000, 2_000_000, 4_000_000, 5_000_000, 8_000_000),
        ):
            results = tuple(self.poller.poll() for _ in range(3))

        observations = self.store.observations(PULOCATION_TARGET.stream_id)
        self.assertEqual(len(observations), 3)
        self.assertEqual(tuple(item.elapsed_ms for item in observations), (1.0, 2.0, 3.0))
        self.assertEqual(
            tuple(item.observation_id for item in observations),
            tuple(item.observation.observation_id for item in results),
        )
        self.assertEqual(len({item.observation_id for item in observations}), 3)

    def test_injected_state_persists_until_observed_then_restores_exactly_and_idempotently(self) -> None:
        baseline = self.poller.poll().observation.current_snapshot_hash
        self.issue_pair()
        mutator = DemoGovernanceMutator(self.store, self.gateway)
        mutation = mutator.inject_borough_only("mutation:restore", actor="external-admin", now=NOW)
        self.assertNotEqual(mutation.injected_snapshot_hash, baseline)
        self.assertEqual(self.gateway.read_governance_snapshot(PULOCATION_TARGET).allowed_processing_modes, ("ALLOW_TRANSFORMED: borough_only",))

        event_id = mutator.await_observation("mutation:restore", self.poller, self.runtime)
        self.assertEqual(self.gateway.read_governance_snapshot(PULOCATION_TARGET).allowed_processing_modes, ("ALLOW_TRANSFORMED: borough_only",))
        restored = mutator.emergency_restore("mutation:restore", actor="outer-finally", now=NOW + timedelta(hours=1))
        duplicate = mutator.emergency_restore("mutation:restore", actor="retry", now=NOW + timedelta(hours=2))

        self.assertEqual(restored, duplicate)
        self.assertEqual(restored.observed_event_id, event_id)
        current = self.gateway.read_governance_snapshot(PULOCATION_TARGET)
        self.assertEqual(current.allowed_processing_modes, ("ALLOW_RAW",))
        self.assertEqual(current.aspect_fingerprints, mutation.previous_snapshot.aspect_fingerprints)

    def test_emergency_restore_also_recovers_failure_before_observation(self) -> None:
        self.poller.poll()
        mutator = DemoGovernanceMutator(self.store, self.gateway)
        mutator.inject_borough_only("mutation:failed-run", actor="external-admin", now=NOW)

        receipt = mutator.emergency_restore("mutation:failed-run", actor="outer-finally", now=NOW + timedelta(minutes=1))

        self.assertIsNone(receipt.observed_event_id)
        self.assertEqual(self.gateway.read_governance_snapshot(PULOCATION_TARGET).allowed_processing_modes, ("ALLOW_RAW",))

    def test_durable_intent_restores_when_final_mutation_save_fails(self) -> None:
        self.poller.poll()
        mutator = DemoGovernanceMutator(self.store, self.gateway)
        self.store.save_mutation = lambda mutation: (_ for _ in ()).throw(
            RuntimeError("injected mutation-finalization failure")
        )

        with self.assertRaisesRegex(RuntimeError, "mutation-finalization"):
            mutator.inject_borough_only("mutation:intent-only", actor="external-admin", now=NOW)

        self.assertEqual(
            self.store.mutation_intent("mutation:intent-only").previous_snapshot.allowed_processing_modes,
            ("ALLOW_RAW",),
        )
        self.assertEqual(
            self.gateway.read_governance_snapshot(PULOCATION_TARGET).allowed_processing_modes,
            ("ALLOW_TRANSFORMED: borough_only",),
        )
        self.store.close()
        self.store = MonitoringStore(Path(self.temp.name) / "monitor.db")
        restored = DemoGovernanceMutator(self.store, self.gateway).emergency_restore(
            "mutation:intent-only", actor="outer-finally", now=NOW + timedelta(minutes=1)
        )

        self.assertIsNone(restored.observed_event_id)
        self.assertEqual(
            self.gateway.read_governance_snapshot(PULOCATION_TARGET).allowed_processing_modes,
            ("ALLOW_RAW",),
        )

    def test_observation_binding_ignores_unrelated_pending_event(self) -> None:
        original = snapshot()
        self.gateway.set_snapshot(original)
        self.poller.poll()
        self.issue_pair()
        other_target = GovernanceTarget(
            dataset_urn=TAXI_REPLAY_URN,
            field_path="PULocationID",
            stream_id="datahub-poll:unrelated:PULocationID",
            required_aspects=PULOCATION_TARGET.required_aspects,
        )
        other_dependency = hashed(
            RegisteredToolDependency,
            tool_id="unrelated_registered_tool_v1",
            tool_version="v1",
            datasets=(TAXI_REPLAY_URN,),
            fields=(f"{TAXI_REPLAY_URN}#PULocationID",),
            operations=("READ",),
            lineage_urns=(TAXI_RAW_URN, TAXI_REPLAY_URN),
            enforcing_aspects=("policyProperties",),
        )
        other_poller = GovernancePoller(self.store, self.gateway, (other_dependency,))
        self.gateway.set_snapshot(snapshot(target=other_target))
        other_poller.poll(other_target)
        self.gateway.set_snapshot(
            snapshot(
                target=other_target,
                version=2,
                modes=("ALLOW_TRANSFORMED: borough_only",),
                truth=TruthLabel.INJECTED,
            )
        )
        unrelated_event = other_poller.poll(other_target).event
        self.assertIsNotNone(unrelated_event)

        self.gateway.set_snapshot(original)
        mutator = DemoGovernanceMutator(self.store, self.gateway)
        mutator.inject_borough_only("mutation:exact-observation", actor="external-admin", now=NOW)
        exact_event = self.poller.poll().event
        self.assertIsNotNone(exact_event)

        observed_event_id = mutator.await_observation(
            "mutation:exact-observation", self.poller, self.runtime
        )

        self.assertEqual(observed_event_id, exact_event.event_id)
        self.assertNotEqual(observed_event_id, unrelated_event.event_id)


def prepare_patch(
    store: MonitoringStore,
    gateway: InMemoryMonitoringDataHub,
    *,
    patch_expiry: datetime = NOW + timedelta(days=30),
    suffix: str = "v2",
    evaluation_results: tuple[tuple[str, str], ...] = (
        ("schema", "PASS"),
        ("borough_only", "PASS"),
    ),
    finish: bool = True,
):
    service = ContextPatchService(store, gateway)
    evidence = hashed(
        RepairValidationEvidence,
        evidence_id=f"repair-validation:borough-{suffix}",
        event_id=f"datahub-change:borough-{suffix}",
        repair_recipe_hash=digest(f"fixed-borough-recipe-{suffix}"),
        candidate_view_urn=TAXI_REPAIR_CANDIDATE_URN,
        candidate_view_hash=digest("candidate-view"),
        ddl_hash=digest("create view borough_revenue_candidate"),
        test_hashes=(digest("schema-test"), digest("aggregate-test")),
        snapshot_hashes=(digest("before-snapshot"), digest("injected-snapshot")),
        evaluation_results=evaluation_results,
        validator_attribution="repair-validator",
        validated_at=NOW,
    )
    service.record_repair_validation(evidence)
    repair_approval = service.approve_repair_validation(
        evidence.evidence_hash,
        reviewer="repair-reviewer",
        rationale="Fixed recipe and candidate evidence reviewed",
        approved_at=NOW + timedelta(minutes=1),
        expires_at=NOW + timedelta(days=1),
    )
    patch = hashed(
        ContextPatch,
        patch_id=f"contextpatch:nyc-taxi-borough-{suffix}",
        event_id=evidence.event_id,
        correction="Replace zone grouping with the fixed borough_only aggregation.",
        affected_datasets=(
            TAXI_REPLAY_URN,
            TAXI_LOOKUP_URN,
            TAXI_REGISTERED_OUTPUT_URN,
            TAXI_REPAIR_CANDIDATE_URN,
            TAXI_BOROUGH_OUTPUT_URN,
        ),
        affected_fields=(
            f"{TAXI_REPLAY_URN}#PULocationID",
            f"{TAXI_LOOKUP_URN}#LocationID",
            f"{TAXI_LOOKUP_URN}#Borough",
            f"{TAXI_REPAIR_CANDIDATE_URN}#borough",
            f"{TAXI_BOROUGH_OUTPUT_URN}#borough",
        ),
        affected_metrics=("trip_count", "total_revenue"),
        affected_tools=(ZONE_TOOL_ID, BOROUGH_TOOL_ID),
        purposes=("taxi_revenue_analysis",),
        jurisdictions=("US-NY",),
        evidence_hashes=(evidence.evidence_hash, digest("decision-evidence")),
        confidence=1.0,
        submitter_attribution="repair-proposer",
        owner="urn:li:corpuser:reglineage_probe_data_owner",
        effective_at=NOW,
        expires_at=patch_expiry,
        prior_behavior="Group approved aggregates by taxi zone.",
        proposed_behavior="Group approved aggregates by borough only.",
        tool_versions=((ZONE_TOOL_ID, "v1"), (BOROUGH_TOOL_ID, "v2")),
        skill_versions=(("datahub-purpose-bound-analysis", "phase3a-read-only"),),
        evaluation_results=evidence.evaluation_results,
        repair_approval_hash=repair_approval.approval_hash,
    )
    service.draft_patch(patch, actor="repair-proposer", idempotency_key=f"draft:borough-{suffix}", now=NOW + timedelta(minutes=2))
    if finish:
        service.validate_patch(patch.patch_hash, actor="patch-validator", now=NOW + timedelta(minutes=3))
        service.request_review(patch.patch_hash, actor="repair-proposer", now=NOW + timedelta(minutes=4))
    manifest = build_publication_manifest(patch, evidence, repair_approval)
    return service, patch, evidence, repair_approval, manifest


class ContextPatchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def store(self, name: str = "patch.db") -> MonitoringStore:
        return MonitoringStore(Path(self.temp.name) / name)

    def test_immutable_evidence_identities_reject_changed_content(self) -> None:
        store = self.store()
        gateway = InMemoryMonitoringDataHub((snapshot(),))
        try:
            service, patch, evidence, repair_approval, manifest = prepare_patch(store, gateway)
            for original, altered, save in (
                (
                    evidence,
                    changed(evidence, validator_attribution="different-validator"),
                    store.save_repair_evidence,
                ),
                (
                    repair_approval,
                    changed(repair_approval, reviewer_attribution="different-reviewer"),
                    store.save_repair_approval,
                ),
            ):
                save(original)
                with self.assertRaises(MonitoringConflict):
                    save(altered)

            approval = service.approve_publication(
                patch.patch_hash,
                manifest,
                reviewer="publication-reviewer",
                rationale="Exact patch and manifest reviewed",
                approved_at=NOW + timedelta(minutes=5),
                expires_at=NOW + timedelta(hours=1),
            )
            with self.assertRaises(MonitoringConflict):
                store.approve_patch(
                    changed(approval, rationale="Changed review"),
                    reason="Exact ContextPatch and publication manifest approved by a separate human boundary",
                    idempotency_key=f"approve:{approval.approval_hash}",
                )

            receipt = service.publish(
                manifest,
                approval.approval_hash,
                now=NOW + timedelta(minutes=6),
            )
            store.save_publication_receipt(receipt)
            with self.assertRaises(MonitoringConflict):
                store.save_publication_receipt(
                    changed(receipt, published_at=receipt.published_at + timedelta(seconds=1))
                )
        finally:
            store.close()

    def test_publication_approval_and_status_transition_are_atomic(self) -> None:
        store = self.store()
        gateway = InMemoryMonitoringDataHub((snapshot(),))
        try:
            _, patch, evidence, _, manifest = prepare_patch(store, gateway)
            store._conn.execute(
                """
                CREATE TRIGGER fail_approval_transition
                BEFORE INSERT ON patch_transitions
                WHEN NEW.idempotency_key LIKE 'approve:%'
                BEGIN SELECT RAISE(ABORT, 'simulated transition failure'); END
                """
            )
            approval = hashed(
                PatchPublicationApproval,
                approval_id=f"patch-publication-approval:{manifest.manifest_hash[:24]}",
                patch_hash=patch.patch_hash,
                repair_validation_hash=evidence.evidence_hash,
                publication_manifest_hash=manifest.manifest_hash,
                reviewer_attribution="publication-reviewer",
                rationale="Must roll back",
                approved_at=NOW + timedelta(minutes=5),
                expires_at=NOW + timedelta(hours=1),
            )

            with self.assertRaisesRegex(sqlite3.IntegrityError, "simulated transition failure"):
                store.approve_patch(
                    approval,
                    reason="Exact approval",
                    idempotency_key=f"approve:{approval.approval_hash}",
                )
            self.assertEqual(
                store.patch_status(patch.patch_hash),
                ContextPatchStatus.AWAITING_REVIEW,
            )
            with self.assertRaises(KeyError):
                store.publication_approval(approval.approval_hash)
        finally:
            store.close()

    def test_manifest_covers_taxi_graph_documents_schema_and_field_lineage(self) -> None:
        store = self.store()
        gateway = InMemoryMonitoringDataHub((snapshot(),))
        try:
            _, patch, evidence, repair_approval, manifest = prepare_patch(store, gateway)
            self.assertEqual(len(manifest.entities), 13)
            self.assertEqual(len(manifest.memberships), 5)
            self.assertEqual(
                {item.context_kind for item in manifest.documents},
                {"DATA_USE_POLICY", "REGULATORY_EVIDENCE", "DECISION", "REPAIR", "CONTEXT_PATCH"},
            )
            self.assertTrue(all(item.owners and item.domain for item in manifest.entities))
            self.assertTrue(all(item.schema_fields for item in manifest.entities if item.entity_type == "DATASET"))
            self.assertTrue(all(item.classifications and item.structured_properties for item in manifest.entities))
            self.assertTrue(all(item.quality_assertions for item in manifest.entities if item.entity_type == "DATASET"))
            self.assertTrue(any(item.downstream_field_urn.endswith(",borough)") for item in manifest.field_lineage))
            memberships = {item.job_urn: item for item in manifest.memberships}
            self.assertEqual(memberships[TAXI_ZONE_JOB_URN].input_urns, (TAXI_REPLAY_URN,))
            self.assertEqual(
                memberships[TAXI_BOROUGH_CANDIDATE_JOB_URN].output_urns,
                (TAXI_REPAIR_CANDIDATE_URN,),
            )
            self.assertEqual(
                memberships[TAXI_BOROUGH_JOB_URN].input_urns,
                (TAXI_REPAIR_CANDIDATE_URN,),
            )
            self.assertIn(
                (TAXI_BOROUGH_CANDIDATE_JOB_URN, TAXI_REPAIR_CANDIDATE_URN),
                manifest.dataset_lineage,
            )
            self.assertIn(
                (TAXI_BOROUGH_JOB_URN, TAXI_BOROUGH_OUTPUT_URN),
                manifest.dataset_lineage,
            )
            schemas = {item.urn: item.schema_fields for item in manifest.entities}
            self.assertEqual(
                schemas[TAXI_REGISTERED_OUTPUT_URN],
                (
                    ("pickup_zone_id", "INTEGER"),
                    ("trip_count", "BIGINT"),
                    ("total_revenue", "DECIMAL(18,2)"),
                ),
            )
            self.assertEqual(
                schemas[TAXI_REPAIR_CANDIDATE_URN],
                (
                    ("source_record_id", "BIGINT"),
                    ("pickup_at", "TIMESTAMP"),
                    ("borough", "VARCHAR"),
                    ("total_amount", "DECIMAL(18,2)"),
                ),
            )
            self.assertEqual(
                schemas[TAXI_BOROUGH_OUTPUT_URN],
                (
                    ("borough", "VARCHAR"),
                    ("trip_count", "BIGINT"),
                    ("total_revenue", "DECIMAL(18,2)"),
                ),
            )
            self.assertEqual(manifest.patch_hash, patch.patch_hash)
            self.assertEqual(manifest.repair_validation_hash, evidence.evidence_hash)
            self.assertNotEqual(repair_approval.approval_hash, manifest.manifest_hash)
            example = json.loads(EXAMPLE.read_text())
            fixture = json.loads(FIXTURE.read_text())
            self.assertEqual(
                fixture["baseline"]["aspects"]["schemaMetadata"]["nativeDataType"],
                "INTEGER",
            )
            self.assertEqual(example["truth_label"], "OBSERVED")
            self.assertEqual(example["patch_hash"], patch.patch_hash)
            self.assertEqual(example["repair_validation_hash"], evidence.evidence_hash)
            self.assertEqual(example["repair_approval_hash"], repair_approval.approval_hash)
            self.assertEqual(example["publication_manifest_hash"], manifest.manifest_hash)
            self.assertEqual(example["dataset_lineage_edge_count"], len(manifest.dataset_lineage))
            self.assertEqual(example["fine_grained_lineage_count"], len(manifest.field_lineage))
            self.assertFalse(example["changes_instruction_files"])
        finally:
            store.close()

    def test_patch_validation_rejects_failed_or_mismatched_repair_results(self) -> None:
        failed_store = self.store("failed-evaluation.db")
        try:
            service, patch, _, _, _ = prepare_patch(
                failed_store,
                InMemoryMonitoringDataHub((snapshot(),)),
                evaluation_results=(("schema", "FAIL"),),
                finish=False,
            )
            with self.assertRaisesRegex(ValueError, "match the repair evidence and all PASS"):
                service.validate_patch(
                    patch.patch_hash,
                    actor="patch-validator",
                    now=NOW + timedelta(minutes=3),
                )
        finally:
            failed_store.close()

        mismatch_store = self.store("mismatched-evaluation.db")
        try:
            service, patch, _, _, _ = prepare_patch(
                mismatch_store,
                InMemoryMonitoringDataHub((snapshot(),)),
                finish=False,
            )
            values = {
                field.name: getattr(patch, field.name)
                for field in fields(patch)
                if field.name != "patch_hash"
            }
            values.update(
                patch_id="contextpatch:nyc-taxi-borough-mismatched",
                evaluation_results=(("schema", "PASS"),),
            )
            mismatched = hashed(ContextPatch, **values)
            service.draft_patch(
                mismatched,
                actor="repair-proposer",
                idempotency_key="draft:borough-mismatched",
                now=NOW + timedelta(minutes=2),
            )
            with self.assertRaisesRegex(ValueError, "match the repair evidence and all PASS"):
                service.validate_patch(
                    mismatched.patch_hash,
                    actor="patch-validator",
                    now=NOW + timedelta(minutes=3),
                )
        finally:
            mismatch_store.close()

    def test_unapproved_or_rejected_patch_changes_nothing(self) -> None:
        store = self.store()
        gateway = InMemoryMonitoringDataHub((snapshot(),))
        try:
            service, patch, _, _, manifest = prepare_patch(store, gateway)
            with self.assertRaises(PatchAuthorizationError):
                service.publish(manifest, digest("missing"), now=NOW + timedelta(minutes=5))
            self.assertEqual(gateway.publication_calls, 0)
            service.reject_patch(patch.patch_hash, reviewer="patch-reviewer", rationale="Needs changes", now=NOW + timedelta(minutes=5))
            self.assertEqual(store.patch_status(patch.patch_hash), ContextPatchStatus.REJECTED)
            with self.assertRaises(PatchAuthorizationError):
                service.publish(manifest, digest("missing"), now=NOW + timedelta(minutes=6))
            self.assertEqual(gateway.publication_calls, 0)
        finally:
            store.close()

    def test_patch_expiry_is_terminal_without_publication(self) -> None:
        store = self.store()
        gateway = InMemoryMonitoringDataHub((snapshot(),))
        try:
            service, patch, _, _, _ = prepare_patch(store, gateway, patch_expiry=NOW + timedelta(minutes=10))
            service.expire_patch(patch.patch_hash, actor="expiry-monitor", now=NOW + timedelta(minutes=11))
            self.assertEqual(store.patch_status(patch.patch_hash), ContextPatchStatus.EXPIRED)
            self.assertEqual(gateway.publication_calls, 0)
        finally:
            store.close()

    def test_missing_and_stale_publication_approval_fail_before_write(self) -> None:
        for name, missing in (("missing", True), ("stale", False)):
            with self.subTest(name=name):
                store = self.store(f"{name}.db")
                gateway = InMemoryMonitoringDataHub((snapshot(),))
                try:
                    service, patch, _, _, manifest = prepare_patch(store, gateway)
                    approval = service.approve_publication(
                        patch.patch_hash,
                        manifest,
                        reviewer="publication-reviewer",
                        rationale="Exact patch and manifest reviewed",
                        approved_at=NOW + timedelta(minutes=5),
                        expires_at=NOW + timedelta(minutes=6),
                    )
                    selected = digest("not-recorded") if missing else approval.approval_hash
                    with self.assertRaises(PatchAuthorizationError):
                        service.publish(manifest, selected, now=NOW + timedelta(minutes=7))
                    self.assertEqual(gateway.publication_calls, 0)
                    self.assertEqual(store.patch_status(patch.patch_hash), ContextPatchStatus.APPROVED)
                finally:
                    store.close()

    def test_publication_approval_rejects_foreign_repair_evidence_binding(self) -> None:
        store = self.store()
        gateway = InMemoryMonitoringDataHub((snapshot(),))
        try:
            service, patch, _, _, manifest = prepare_patch(store, gateway)
            malformed = hashed(
                type(manifest),
                manifest_id=f"{manifest.manifest_id}:foreign",
                patch_hash=patch.patch_hash,
                repair_validation_hash=digest("foreign-repair-validation"),
                entities=manifest.entities,
                memberships=manifest.memberships,
                dataset_lineage=manifest.dataset_lineage,
                field_lineage=manifest.field_lineage,
                documents=manifest.documents,
            )

            with self.assertRaisesRegex(PatchAuthorizationError, "exact approved repair"):
                service.approve_publication(
                    patch.patch_hash,
                    malformed,
                    reviewer="publication-reviewer",
                    rationale="malformed evidence binding",
                    approved_at=NOW + timedelta(minutes=5),
                    expires_at=NOW + timedelta(hours=1),
                )

            self.assertEqual(store.patch_status(patch.patch_hash), ContextPatchStatus.AWAITING_REVIEW)
            self.assertEqual(gateway.publication_calls, 0)
        finally:
            store.close()

    def test_publication_reviewer_is_separate_from_every_prior_role(self) -> None:
        store = self.store()
        gateway = InMemoryMonitoringDataHub((snapshot(),))
        try:
            service, patch, evidence, repair_approval, manifest = prepare_patch(store, gateway)
            for reviewer in (
                patch.submitter_attribution,
                repair_approval.reviewer_attribution,
                evidence.validator_attribution,
            ):
                with self.subTest(reviewer=reviewer), self.assertRaisesRegex(
                    PatchAuthorizationError, "must differ"
                ):
                    service.approve_publication(
                        patch.patch_hash,
                        manifest,
                        reviewer=reviewer,
                        rationale="Conflicting reviewer role",
                        approved_at=NOW + timedelta(minutes=5),
                        expires_at=NOW + timedelta(hours=1),
                    )
            self.assertEqual(
                store.patch_status(patch.patch_hash),
                ContextPatchStatus.AWAITING_REVIEW,
            )
        finally:
            store.close()

    def test_partial_publication_and_readback_mismatch_never_activate(self) -> None:
        cases = (
            ("partial", {"fail_publication_after": 2}, "PUBLICATION_FAILED:RuntimeError"),
            ("mismatch", {"force_readback_mismatch": True}, "FRESH_READBACK_MISMATCH"),
        )
        for name, options, reason in cases:
            with self.subTest(name=name):
                store = self.store(f"{name}.db")
                gateway = InMemoryMonitoringDataHub((snapshot(),), **options)
                try:
                    service, patch, _, _, manifest = prepare_patch(store, gateway)
                    approval = service.approve_publication(
                        patch.patch_hash,
                        manifest,
                        reviewer="publication-reviewer",
                        rationale="Exact patch and manifest reviewed",
                        approved_at=NOW + timedelta(minutes=5),
                        expires_at=NOW + timedelta(hours=1),
                    )
                    receipt = service.publish(manifest, approval.approval_hash, now=NOW + timedelta(minutes=6))
                    self.assertFalse(receipt.verified)
                    self.assertIn(reason, receipt.failure_reasons)
                    self.assertEqual(store.patch_status(patch.patch_hash), ContextPatchStatus.APPROVED)
                    self.assertEqual(gateway.publication_calls, 1)
                    self.assertTrue(store.publication_receipts(patch.patch_hash))
                finally:
                    store.close()

    def test_verified_readback_activates_and_fresh_second_client_inherits_context(self) -> None:
        store = self.store()
        gateway = InMemoryMonitoringDataHub((snapshot(),))
        try:
            service, patch, evidence, repair_approval, manifest = prepare_patch(store, gateway)
            approval = service.approve_publication(
                patch.patch_hash,
                manifest,
                reviewer="publication-reviewer",
                rationale="Exact patch, validation evidence, and manifest reviewed",
                approved_at=NOW + timedelta(minutes=5),
                expires_at=NOW + timedelta(hours=1),
            )

            receipt = service.publish(manifest, approval.approval_hash, now=NOW + timedelta(minutes=6))

            self.assertTrue(receipt.verified)
            self.assertEqual(store.patch_status(patch.patch_hash), ContextPatchStatus.ACTIVE)
            self.assertEqual(approval.patch_hash, patch.patch_hash)
            self.assertEqual(approval.repair_validation_hash, evidence.evidence_hash)
            self.assertEqual(approval.publication_manifest_hash, manifest.manifest_hash)
            self.assertNotEqual(approval.approval_hash, repair_approval.approval_hash)
            duplicate = service.publish(manifest, approval.approval_hash, now=NOW + timedelta(minutes=7))
            self.assertEqual(duplicate, receipt)
            self.assertEqual(gateway.publication_calls, 1)
            reopened = self.store("patch.db")
            try:
                self.assertEqual(reopened.patch_status(patch.patch_hash), ContextPatchStatus.ACTIVE)
                self.assertEqual(reopened.publication_receipts(patch.patch_hash), (receipt,))
            finally:
                reopened.close()
            second_store = self.store("fresh-client.db")
            try:
                second_client = ContextPatchService(second_store, gateway)
                inherited = second_client.discover_durable_context(manifest)
                self.assertEqual(inherited["patch_hash"], patch.patch_hash)
                self.assertEqual(inherited["manifest_hash"], manifest.manifest_hash)
            finally:
                second_store.close()
        finally:
            store.close()

    def test_verified_receipt_retry_survives_expired_approval_after_activation_crash(self) -> None:
        store = self.store()
        gateway = InMemoryMonitoringDataHub((snapshot(),))
        try:
            service, patch, _, _, manifest = prepare_patch(store, gateway)
            approval = service.approve_publication(
                patch.patch_hash,
                manifest,
                reviewer="publication-reviewer",
                rationale="Exact patch and manifest reviewed",
                approved_at=NOW + timedelta(minutes=5),
                expires_at=NOW + timedelta(minutes=7),
            )
            with mock_patch.object(
                store,
                "transition_patch",
                side_effect=RuntimeError("activation crash"),
            ), self.assertRaisesRegex(RuntimeError, "activation crash"):
                service.publish(
                    manifest,
                    approval.approval_hash,
                    now=NOW + timedelta(minutes=6),
                )

            receipt = store.publication_receipts(patch.patch_hash)[0]
            self.assertTrue(receipt.verified)
            self.assertEqual(store.patch_status(patch.patch_hash), ContextPatchStatus.APPROVED)

            retried = service.publish(
                manifest,
                approval.approval_hash,
                now=NOW + timedelta(minutes=8),
            )

            self.assertEqual(retried, receipt)
            self.assertEqual(store.patch_status(patch.patch_hash), ContextPatchStatus.ACTIVE)
            self.assertEqual(gateway.publication_calls, 1)
        finally:
            store.close()

    def test_active_patch_can_only_be_superseded_by_an_active_replacement(self) -> None:
        store = self.store()
        gateway = InMemoryMonitoringDataHub((snapshot(),))
        try:
            service, old, _, _, old_manifest = prepare_patch(store, gateway, suffix="v2")
            old_approval = service.approve_publication(
                old.patch_hash,
                old_manifest,
                reviewer="publication-reviewer",
                rationale="Approve v2",
                approved_at=NOW + timedelta(minutes=5),
                expires_at=NOW + timedelta(hours=1),
            )
            service.publish(old_manifest, old_approval.approval_hash, now=NOW + timedelta(minutes=6))
            replacement_service, replacement, _, _, replacement_manifest = prepare_patch(
                store, gateway, suffix="v3"
            )
            replacement_approval = replacement_service.approve_publication(
                replacement.patch_hash,
                replacement_manifest,
                reviewer="publication-reviewer",
                rationale="Approve v3",
                approved_at=NOW + timedelta(minutes=7),
                expires_at=NOW + timedelta(hours=1),
            )
            replacement_service.publish(
                replacement_manifest,
                replacement_approval.approval_hash,
                now=NOW + timedelta(minutes=8),
            )

            service.supersede_patch(
                old.patch_hash,
                replacement_patch_hash=replacement.patch_hash,
                actor="context-owner",
                now=NOW + timedelta(minutes=9),
            )

            self.assertEqual(store.patch_status(old.patch_hash), ContextPatchStatus.SUPERSEDED)
            self.assertEqual(store.patch_status(replacement.patch_hash), ContextPatchStatus.ACTIVE)
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
