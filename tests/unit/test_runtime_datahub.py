from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from reglineage.analytics.fixtures import (
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    COHORT_OUTPUT_URN,
    CUSTOMER_PROFILES_URN,
    INPUT_URNS,
    build_metadata_gateway,
)
from reglineage.analytics.models import CAPABILITY_ORDER, ProcessingMode
from reglineage.analytics.output_schema import (
    OUTPUT_SCHEMA_NAMES,
    OUTPUT_SCHEMA_TYPES,
    build_field_lineage,
    column_lineage_dict,
)
from reglineage.canonical import canonical_json
from reglineage.config import Settings
from reglineage.datahub.analytics_publisher import InMemoryAnalyticsPublisher
from reglineage.datahub.publisher import IdempotencyConflictError
from reglineage.runtime.datahub import (
    CorrectionPublicationError,
    InMemoryCorrectionPublisher,
    InMemoryRegisteredRepairControl,
    REGISTERED_ALLOW_POLICY_PROPERTIES_HASH,
    REGISTERED_DENY_POLICY_PROPERTIES_HASH,
    REGISTERED_TARGET,
    RepairBoundaryError,
    SDKRegisteredRepairControl,
)
from reglineage.runtime.models import (
    GovernanceSnapshot,
    OperationScope,
    RepairApplication,
    ScopedCapability,
    with_runtime_hash,
)

NOW = datetime(2026, 8, 9, 12, tzinfo=timezone.utc)
A = "a" * 64
B = "b" * 64
C = "c" * 64
D = "d" * 64
E = "e" * 64


def governance(
    *,
    allowed: bool,
    field_mode: str = "fixture",
    analysis_id: str = "analytics:registered",
    metadata_hash: str | None = None,
    observed_at: datetime | None = None,
) -> GovernanceSnapshot:
    policy_hash = (
        REGISTERED_ALLOW_POLICY_PROPERTIES_HASH
        if allowed
        else REGISTERED_DENY_POLICY_PROPERTIES_HASH
    )
    resolved_metadata_hash = metadata_hash or (A if allowed else D)
    return with_runtime_hash(
        GovernanceSnapshot,
        snapshot_id=f"governance:{'approved' if allowed else 'denied'}",
        analysis_id=analysis_id,
        policy_evidence_hash=B,
        policy_resolution_set_fingerprint=C,
        metadata_snapshot_hashes=((REGISTERED_TARGET, resolved_metadata_hash),),
        source_snapshot_hashes=tuple(
            sorted((urn, E) for urn in INPUT_URNS)
        ),
        target=REGISTERED_TARGET,
        policy_properties_hash=policy_hash,
        field_property_mode=field_mode,
        control_value=("ALLOW_TOKENIZED",) if allowed else ("DENY",),
        observed_at=(
            observed_at
            if observed_at is not None
            else NOW if allowed else NOW + timedelta(minutes=1)
        ),
    )


def application(
    approved: GovernanceSnapshot,
    *,
    marker: str = "submitted-operator-label",
) -> RepairApplication:
    return with_runtime_hash(
        RepairApplication,
        application_id=f"application:{marker}",
        analysis_id=approved.analysis_id,
        proposal_hash=A,
        approval_hash=B,
        target=REGISTERED_TARGET,
        expected_before_policy_properties_hash=(
            REGISTERED_DENY_POLICY_PROPERTIES_HASH
        ),
        expected_after_policy_properties_hash=(
            REGISTERED_ALLOW_POLICY_PROPERTIES_HASH
        ),
        resulting_governance_snapshot_hash=approved.snapshot_hash,
        original_session_id="session:original",
        original_analysis_id=approved.analysis_id,
        replacement_session_id="session:replacement",
        replacement_analysis_id="analytics:replacement",
        replacement_plan_hash=A,
        replacement_state="PLAN_APPROVED",
        verified=True,
        applied_by_label=marker,
        identity_authenticated=False,
        applied_at=NOW + timedelta(minutes=2),
    )


def capability(
    approved: GovernanceSnapshot,
    *,
    marker: str = "submitted-agent-label",
    result_approved: bool = True,
) -> ScopedCapability:
    return with_runtime_hash(
        ScopedCapability,
        capability_id=f"capability:{marker}",
        session_id="session:replacement",
        analysis_id="analytics:replacement",
        template_id="fitness_week_2_abandonment",
        plan_hash=A,
        plan_approval_hash=B,
        manifest_hash=D if result_approved else None,
        attestation_hash=E if result_approved else None,
        result_approval_hash=C if result_approved else None,
        governance_snapshot_hash=approved.snapshot_hash,
        scopes=tuple(
            OperationScope(
                item,
                ("aggregate_output",),
                (),
                (("aggregate_output", A),),
            )
            for item in CAPABILITY_ORDER
        ),
        client_label=marker,
        identity_authenticated=False,
        predecessor_capability_hash=D,
        issued_at=NOW + timedelta(minutes=3),
        expires_at=NOW + timedelta(hours=1),
    )


def graph() -> InMemoryAnalyticsPublisher:
    publisher = InMemoryAnalyticsPublisher()
    publisher.entities[ANALYTICS_FLOW_URN] = {"type": "dataFlow"}
    publisher.entities[ANALYTICS_JOB_URN] = {
        "type": "dataJob",
        "inlets": INPUT_URNS,
        "outlets": (COHORT_OUTPUT_URN,),
    }
    publisher.entities[COHORT_OUTPUT_URN] = {
        "type": "dataset",
        "schema": OUTPUT_SCHEMA_NAMES,
        "schema_types": OUTPUT_SCHEMA_TYPES,
    }
    publisher.lineage.update(
        (*((urn, ANALYTICS_JOB_URN) for urn in INPUT_URNS),
         (ANALYTICS_JOB_URN, COHORT_OUTPUT_URN))
    )
    for mapping in build_field_lineage():
        publisher.field_lineage[mapping.upstream_dataset_urn] = (
            column_lineage_dict(mapping)
        )
    return publisher


class RegisteredRepairControlTest(unittest.TestCase):
    def test_precondition_and_toctou_fail_without_mutation(self) -> None:
        approved, denied = governance(allowed=True), governance(allowed=False)
        control = InMemoryRegisteredRepairControl(approved, denied)
        with self.assertRaisesRegex(RepairBoundaryError, "precondition"):
            control.restore(
                target=REGISTERED_TARGET,
                expected_policy_properties_hash=E,
                replacement_value=("ALLOW_TOKENIZED",),
                observed_at=NOW + timedelta(minutes=2),
            )
        self.assertEqual(control.mutation_targets, [])

        class DriftingControl(InMemoryRegisteredRepairControl):
            reads = 0

            def _read_control(self):
                state = super()._read_control()
                self.reads += 1
                return replace(state, policy_hash=E) if self.reads == 2 else state

        drifting = DriftingControl(approved, denied)
        with self.assertRaisesRegex(RepairBoundaryError, "precondition"):
            drifting.restore(
                target=REGISTERED_TARGET,
                expected_policy_properties_hash=(
                    REGISTERED_DENY_POLICY_PROPERTIES_HASH
                ),
                replacement_value=("ALLOW_TOKENIZED",),
                observed_at=NOW + timedelta(minutes=2),
            )
        self.assertEqual(drifting.mutation_targets, [])

    def test_only_exact_registered_target_and_value_are_restored(self) -> None:
        approved, denied = governance(allowed=True), governance(allowed=False)
        control = InMemoryRegisteredRepairControl(approved, denied)
        for target, value in (
            (f"{CUSTOMER_PROFILES_URN}#age", ("ALLOW_TOKENIZED",)),
            (REGISTERED_TARGET, ("ALLOW_RAW",)),
        ):
            with self.subTest(target=target, value=value), self.assertRaises(
                RepairBoundaryError
            ):
                control.restore(
                    target=target,
                    expected_policy_properties_hash=(
                        REGISTERED_DENY_POLICY_PROPERTIES_HASH
                    ),
                    replacement_value=value,
                    observed_at=NOW + timedelta(minutes=2),
                )
        control.restore(
            target=REGISTERED_TARGET,
            expected_policy_properties_hash=(
                REGISTERED_DENY_POLICY_PROPERTIES_HASH
            ),
            replacement_value=("ALLOW_TOKENIZED",),
            observed_at=NOW + timedelta(minutes=2),
        )
        after = control.read(
            target=REGISTERED_TARGET,
            observed_at=NOW + timedelta(minutes=3),
        )
        self.assertEqual(
            control.mutation_targets,
            [(CUSTOMER_PROFILES_URN, "email")],
        )
        self.assertEqual(
            after.policy_properties_hash,
            REGISTERED_ALLOW_POLICY_PROPERTIES_HASH,
        )
        self.assertEqual(after.control_value, ("ALLOW_TOKENIZED",))
        self.assertEqual(after.field_property_mode, approved.field_property_mode)
        self.assertEqual(
            dict(after.metadata_snapshot_hashes)[REGISTERED_TARGET], A
        )

    def test_fixture_gateway_uses_the_normalized_registered_policy_hash(self) -> None:
        metadata = build_metadata_gateway()
        asset, field = REGISTERED_TARGET.rsplit("#", 1)
        allowed = metadata.get_field_passport(asset, field)
        self.assertIsNotNone(allowed)
        assert allowed is not None
        approved = governance(
            allowed=True, metadata_hash=allowed.metadata_snapshot_hash
        )
        denied_passport = metadata.set_processing_modes(
            asset, field, (ProcessingMode.DENY,)
        )
        denied = governance(
            allowed=False, metadata_hash=denied_passport.metadata_snapshot_hash
        )

        control = InMemoryRegisteredRepairControl(
            approved, denied, metadata=metadata
        )
        control.restore(
            target=REGISTERED_TARGET,
            expected_policy_properties_hash=(
                REGISTERED_DENY_POLICY_PROPERTIES_HASH
            ),
            replacement_value=("ALLOW_TOKENIZED",),
            observed_at=NOW + timedelta(minutes=2),
        )
        after = control.read(
            target=REGISTERED_TARGET,
            observed_at=NOW + timedelta(minutes=3),
        )
        self.assertEqual(
            after.policy_properties_hash,
            REGISTERED_ALLOW_POLICY_PROPERTIES_HASH,
        )
        self.assertEqual(
            dict(after.metadata_snapshot_hashes)[REGISTERED_TARGET],
            dict(approved.metadata_snapshot_hashes)[REGISTERED_TARGET],
        )

    def test_sdk_guard_and_exact_single_field_assignment(self) -> None:
        field_mode = "live-datahub-structured-properties"
        approved = governance(allowed=True, field_mode=field_mode)

        class Metadata:
            modes = ("DENY",)
            policy_hash = REGISTERED_DENY_POLICY_PROPERTIES_HASH
            metadata_hash = D

            def get_field_passport(self, asset_urn, field_path):
                modes = tuple(
                    ProcessingMode(item) for item in self.modes
                )
                return SimpleNamespace(
                    allowed_processing_modes=modes,
                    aspect_fingerprints=(
                        ("policyProperties", self.policy_hash),
                    ),
                    metadata_snapshot_hash=self.metadata_hash,
                )

            def capabilities(self):
                return SimpleNamespace(field_property_mode=field_mode)

        class Seeder:
            def __init__(self, metadata):
                self.metadata = metadata
                self.calls = []

            def _emit_field_property_assignments(self, passports, overrides):
                self.calls.append((passports, overrides))
                self.metadata.modes = ("ALLOW_TOKENIZED",)
                self.metadata.policy_hash = (
                    REGISTERED_ALLOW_POLICY_PROPERTIES_HASH
                )
                self.metadata.metadata_hash = A

        metadata = Metadata()
        seeder = Seeder(metadata)
        settings = Settings(
            datahub_gms_url="http://127.0.0.1:8080",
            datahub_mode="live",
            live_demo_mutations_enabled=True,
        )
        control = SDKRegisteredRepairControl(
            settings,
            approved,
            metadata=metadata,
            seeder=seeder,
            read_attempts=1,
            read_delay_seconds=0,
        )
        control.restore(
            target=REGISTERED_TARGET,
            expected_policy_properties_hash=(
                REGISTERED_DENY_POLICY_PROPERTIES_HASH
            ),
            replacement_value=("ALLOW_TOKENIZED",),
            observed_at=NOW + timedelta(minutes=2),
        )
        passports, overrides = seeder.calls[0]
        self.assertEqual(len(passports), 1)
        self.assertEqual(
            tuple(overrides), ((CUSTOMER_PROFILES_URN, "email"),)
        )
        self.assertEqual(
            tuple(item.value for item in next(iter(overrides.values()))),
            ("ALLOW_TOKENIZED",),
        )

        for unsafe in (
            Settings(datahub_mode="synthetic", live_demo_mutations_enabled=True),
            Settings(
                datahub_gms_url="https://datahub.example",
                datahub_mode="live",
                live_demo_mutations_enabled=True,
            ),
            Settings(datahub_mode="live", live_demo_mutations_enabled=False),
        ):
            with self.subTest(unsafe=unsafe), self.assertRaises(
                RepairBoundaryError
            ):
                SDKRegisteredRepairControl(
                    unsafe,
                    approved,
                    metadata=metadata,
                    seeder=seeder,
                )


class CorrectionPublisherTest(unittest.TestCase):
    def setUp(self) -> None:
        self.approved = governance(
            allowed=True,
            observed_at=NOW + timedelta(minutes=2),
        )
        self.application = application(self.approved)
        self.corrected = governance(
            allowed=True,
            analysis_id="analytics:replacement",
            observed_at=NOW + timedelta(minutes=2, seconds=30),
        )
        self.capability = capability(self.corrected)
        self.graph = graph()
        self.publisher = InMemoryCorrectionPublisher(self.graph)
        self.published_at = NOW + timedelta(minutes=4)

    def publish(self, **overrides):
        return self.publisher.publish_correction(
            overrides.get("application", self.application),
            overrides.get("capability", self.capability),
            overrides.get("governance", self.corrected),
            idempotency_key=overrides.get("idempotency_key", "correction-key"),
            published_at=self.published_at,
        )

    def test_publishes_only_document_and_freshly_verifies_registered_graph(self) -> None:
        before = set(self.graph.entities)
        receipt = self.publish()
        self.assertTrue(receipt.verified)
        self.assertEqual(receipt.analysis_id, self.corrected.analysis_id)
        self.assertEqual(receipt.application_hash, self.application.application_hash)
        self.assertEqual(receipt.capability_hash, self.capability.capability_hash)
        self.assertEqual(
            self.application.replacement_analysis_id,
            self.capability.analysis_id,
        )
        self.assertEqual(
            self.application.replacement_session_id,
            self.capability.session_id,
        )
        self.assertEqual(
            self.application.replacement_plan_hash,
            self.capability.plan_hash,
        )
        self.assertEqual(len(receipt.verified_lineage_edges), 5)
        self.assertEqual(
            self.publisher.verify_for_inheritance(receipt),
            receipt.read_back_fingerprint,
        )
        self.assertEqual(set(self.graph.entities) - before, {receipt.document_urn})
        document = self.graph.documents[receipt.document_urn]
        self.assertEqual(
            document["custom_properties"]["reglineage_context_kind"],
            "APPROVED_CORRECTION",
        )
        self.assertEqual(
            document["custom_properties"]["reglineage_approval_status"],
            "APPROVED",
        )

    def test_missing_edge_and_missing_anchor_fail_closed(self) -> None:
        self.graph.lineage.remove((INPUT_URNS[0], ANALYTICS_JOB_URN))
        with self.assertRaises(CorrectionPublicationError):
            self.publish()

        self.graph = graph()
        self.publisher = InMemoryCorrectionPublisher(self.graph)
        receipt = self.publish()
        del self.graph.documents[receipt.document_urn]["custom_properties"][
            "application_hash"
        ]
        with self.assertRaises(CorrectionPublicationError):
            self.publisher.verify_for_inheritance(receipt)

    def test_missing_publication_status_or_global_visibility_fails_closed(self) -> None:
        receipt = self.publish()
        document = self.graph.documents[receipt.document_urn]
        del document["status"]
        with self.assertRaises(CorrectionPublicationError):
            self.publisher.verify_for_inheritance(receipt)
        document["status"] = "PUBLISHED"
        del document["show_in_global_context"]
        with self.assertRaises(CorrectionPublicationError):
            self.publisher.verify_for_inheritance(receipt)

        self.graph.documents[receipt.document_urn]["custom_properties"][
            "application_hash"
        ] = self.application.application_hash
        self.graph.documents[receipt.document_urn]["show_in_global_context"] = False
        with self.assertRaises(CorrectionPublicationError):
            self.publisher.verify_for_inheritance(receipt)

    def test_duplicate_is_freshly_verified_and_changed_payload_conflicts(self) -> None:
        first = self.publish()
        expected_payload_hash = self.publisher.correction_payload_hash(
            self.application,
            self.capability,
            self.corrected,
            published_at=first.published_at,
        )
        self.published_at = NOW + timedelta(hours=2)
        second = self.publish()
        self.assertFalse(first.was_duplicate)
        self.assertTrue(second.was_duplicate)
        self.assertEqual(first.document_urn, second.document_urn)
        self.assertEqual(first.idempotency_key, "correction-key")
        self.assertEqual(first.payload_hash, expected_payload_hash)
        changed = capability(self.corrected, marker="different-agent")
        with self.assertRaises(IdempotencyConflictError):
            self.publish(capability=changed)

    def test_distinct_idempotency_keys_preserve_both_verified_documents(self) -> None:
        first = self.publish(idempotency_key="correction-one")
        self.published_at += timedelta(seconds=1)
        second = self.publish(idempotency_key="correction-two")
        self.assertNotEqual(first.document_urn, second.document_urn)
        self.assertEqual(
            self.publisher.verify_for_inheritance(first),
            first.read_back_fingerprint,
        )
        self.assertEqual(
            self.publisher.verify_for_inheritance(second),
            second.read_back_fingerprint,
        )

    def test_independent_result_gate_and_safe_payload(self) -> None:
        with self.assertRaisesRegex(
            CorrectionPublicationError, "fresh corrected governance"
        ):
            self.publish(capability=capability(self.approved))
        with self.assertRaisesRegex(
            CorrectionPublicationError, "timestamps"
        ):
            stale = governance(
                allowed=True,
                analysis_id="analytics:replacement",
            )
            self.publish(governance=stale, capability=capability(stale))
        with self.assertRaisesRegex(ValueError, "opaque safe token"):
            self.publish(idempotency_key="person@example.test /private/data")
        with self.assertRaisesRegex(CorrectionPublicationError, "result gate"):
            self.publish(
                capability=capability(self.corrected, result_approved=False)
            )

        marker = (
            "sentinel.raw.email@example.test /tmp/private.duckdb "
            "SELECT identity_token FROM raw_rows"
        )
        receipt = self.publish(
            application=application(self.approved, marker=marker),
            capability=capability(self.corrected, marker=marker),
            idempotency_key="safe-key",
        )
        surfaces = canonical_json(
            {
                "document": self.graph.documents[receipt.document_urn],
                "receipt": receipt,
            }
        )
        self.assertNotIn(marker, surfaces)
        for forbidden in (
            "sentinel.raw.email@example.test",
            "/tmp/private.duckdb",
            "SELECT identity_token",
            "raw_rows",
        ):
            self.assertNotIn(forbidden, surfaces)
        self.assertIn("SYNTHETIC", surfaces)
        self.assertNotIn("LIVE", surfaces)


if __name__ == "__main__":
    unittest.main()
