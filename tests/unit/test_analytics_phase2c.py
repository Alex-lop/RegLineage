from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from dataclasses import fields
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

from reglineage.analytics.duckdb_engine import DuckDBAnalyticsEngine
from reglineage.analytics.execution_service import GovernedExecutionService
from reglineage.analytics.fixtures import (
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    COHORT_OUTPUT_URN,
    FIXTURE_TIME,
    INPUT_URNS,
    build_metadata_gateway,
    build_passports,
    build_permission_state,
    build_policy_resolution,
    build_purpose_contract,
    build_requested_fields,
    build_requested_joins,
)
from reglineage.analytics.models import (
    AnalysisManifest,
    AnalyticsState,
    DataUsePassport,
    ProcessingMode,
    with_canonical_hash,
)
from reglineage.analytics.output_schema import build_field_lineage, field_lineage_summary
from reglineage.analytics.publication import (
    AnalyticsPublicationError,
    AnalyticsPublicationPayload,
    build_approved_publication_payload,
    make_publication_request,
)
from reglineage.analytics.publication_service import AnalyticsPublicationService
from reglineage.analytics.service import AnalyticsWorkflowService
from reglineage.analytics.store import AnalyticsStore
from reglineage.analytics.synthetic_data import (
    RAW_BIOMETRIC_SENTINEL,
    RAW_EMAIL_SENTINEL,
    build_synthetic_sources,
    source_snapshots,
)
from reglineage.canonical import canonical_data, canonical_json, canonical_sha256
from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway
from reglineage.datahub.analytics_publisher import (
    InMemoryAnalyticsPublisher,
    SDKAnalyticsPublisher,
)
from reglineage.datahub.publisher import IdempotencyConflictError

REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"
TEST_KEY = hashlib.sha256(b"reglineage-phase-2c-unit-key").digest()


class _Entity:
    def __init__(self, aspects: dict[str, object]) -> None:
        self._aspects = aspects


class _Entities:
    def __init__(self, values: dict[str, object]) -> None:
        self.values = values

    def get(self, urn: str):
        return self.values.get(str(urn))


class _Client:
    def __init__(
        self, values: dict[str, object], profiles: dict[str, dict[str, object]]
    ) -> None:
        self.entities = _Entities(values)
        self._graph = _Graph(profiles)


class _Graph:
    def __init__(self, profiles: dict[str, dict[str, object]]) -> None:
        self.profiles = profiles

    def get_latest_timeseries_value(self, urn: str, _aspect, _filters):
        return self.profiles.get(urn)


def _governance(passport: DataUsePassport) -> dict[str, object]:
    return {
        "data_category": passport.data_category,
        "sensitivity": passport.sensitivity,
        "permitted_purposes": list(passport.permitted_purposes),
        "prohibited_purposes": list(passport.prohibited_purposes),
        "allowed_processing_modes": [item.value for item in passport.allowed_processing_modes],
        "required_permissions": [item.value for item in passport.required_permissions],
        "jurisdictions": list(passport.jurisdictions),
        "retention_expires_at": canonical_data(passport.retention_expires_at),
        "allowed_join_targets": list(passport.allowed_join_targets),
        "required_reviewers": list(passport.required_reviewers),
        "provenance": list(passport.provenance),
        "source_system": passport.source_system,
    }


def _live_gateway(
    *,
    changes: dict[tuple[str, str], dict[str, object]] | None = None,
) -> SDKAnalyticsMetadataGateway:
    changes = changes or {}
    grouped: dict[str, list[dict[str, object]]] = {}
    passports = {
        (item.asset_urn, item.field_path): item for item in build_passports()
    }
    required = {
        (item.asset_urn, item.field_path) for item in build_requested_fields()
    }
    for join in build_requested_joins():
        required.update(
            {
                (join.left_asset_urn, join.left_key),
                (join.right_asset_urn, join.right_key),
            }
        )
    owners_by_asset: dict[str, tuple[str, ...]] = {}
    domains_by_asset: dict[str, tuple[str, ...]] = {}
    profile_fields: dict[str, list[dict[str, object]]] = {}
    profile_timestamps: dict[str, int] = {}
    dropped_profiles: set[str] = set()
    for identity in sorted(required):
        passport = passports[identity]
        change = changes.get(identity, {})
        governance = _governance(passport)
        governance.update(change.get("governance", {}))
        classifications = tuple(
            change.get("classifications", passport.classifications)
        )
        tag_classifications = tuple(change.get("tags", classifications))
        term_classification = str(change.get("term", classifications[0]))
        grouped.setdefault(passport.asset_urn, []).append(
            {
                "fieldPath": passport.field_path,
                "nativeDataType": change.get("native_type", passport.schema_field_type),
                "globalTags": {
                    "tags": [
                        {"tag": f"urn:li:tag:reglineage_probe_{item}"}
                        for item in tag_classifications
                    ]
                },
                "glossaryTerms": {
                    "terms": [
                        {
                            "urn": (
                                "urn:li:glossaryTerm:reglineage_probe_"
                                f"{term_classification}"
                            )
                        }
                    ]
                },
                "jsonProps": json.dumps({"reglineage": governance}),
            }
        )
        owners_by_asset.setdefault(passport.asset_urn, passport.owners)
        if "owners" in change:
            owners_by_asset[passport.asset_urn] = tuple(change["owners"])
        domains_by_asset.setdefault(passport.asset_urn, passport.domains)
        profile_fields.setdefault(passport.asset_urn, []).append(
            {
                "fieldPath": passport.field_path,
                "nullCount": 0,
                "nullProportion": change.get(
                    "profile_null_proportion", 1.0 - passport.quality_score
                ),
            }
        )
        profile_timestamps[passport.asset_urn] = int(
            change.get("profile_timestamp", FIXTURE_TIME.timestamp() * 1000)
        )
        if change.get("drop_profile"):
            dropped_profiles.add(passport.asset_urn)
    entities = {
        asset: _Entity(
            {
                "schemaMetadata": {"fields": schema},
                "ownership": {
                    "owners": [{"owner": owner} for owner in owners_by_asset[asset]]
                },
                "domains": {"domains": list(domains_by_asset[asset])},
            }
        )
        for asset, schema in grouped.items()
    }
    profiles = {
        asset: {
            "timestampMillis": profile_timestamps[asset],
            "messageId": f"test:{asset}",
            "rowCount": 55,
            "columnCount": len(fields),
            "fieldProfiles": fields,
        }
        for asset, fields in profile_fields.items()
        if asset not in dropped_profiles
    }
    return SDKAnalyticsMetadataGateway(client=_Client(entities, profiles))


class LiveMetadataGatewayTest(unittest.TestCase):
    def test_live_metadata_matches_fixture_policy_semantics_and_is_stable(self):
        purpose = build_purpose_contract()
        permission = build_permission_state()
        from reglineage.analytics.policy import evaluate_policy

        live = evaluate_policy(
            purpose=purpose,
            permission_state=permission,
            requested_fields=build_requested_fields(),
            requested_joins=build_requested_joins(),
            metadata=_live_gateway(),
            evaluated_at=FIXTURE_TIME,
        )
        fixture = evaluate_policy(
            purpose=purpose,
            permission_state=permission,
            requested_fields=build_requested_fields(),
            requested_joins=build_requested_joins(),
            metadata=build_metadata_gateway(),
            evaluated_at=FIXTURE_TIME,
        )
        self.assertTrue(live.approved)
        self.assertEqual(
            tuple(item.mode for item in live.field_decisions),
            tuple(item.mode for item in fixture.field_decisions),
        )
        passport = _live_gateway().get_field_passport(
            build_requested_fields()[0].asset_urn,
            build_requested_fields()[0].field_path,
        )
        again = _live_gateway().get_field_passport(passport.asset_urn, passport.field_path)
        self.assertEqual(passport.metadata_snapshot_hash, again.metadata_snapshot_hash)
        self.assertEqual(
            _live_gateway().capabilities().field_property_mode,
            "live-datahub-jsonprops-compat",
        )

    def test_missing_or_partial_governance_fails_closed(self):
        identity = (
            build_requested_fields()[0].asset_urn,
            build_requested_fields()[0].field_path,
        )
        gateway = _live_gateway(
            changes={identity: {"profile_null_proportion": "malformed"}}
        )
        self.assertIsNone(gateway.get_field_passport(*identity))

    def test_governance_controls_change_passport_hash(self):
        identity = (
            build_requested_fields()[0].asset_urn,
            build_requested_fields()[0].field_path,
        )
        original = _live_gateway().get_field_passport(*identity)
        changes = (
            {"tags": (*original.classifications, "changed_tag")},
            {"term": "changed_term"},
            {"governance": {"allowed_processing_modes": [ProcessingMode.DENY.value]}},
            {"governance": {"allowed_join_targets": []}},
            {"owners": ("urn:li:corpuser:changed_owner",)},
            {"governance": {"required_reviewers": []}},
            {
                "governance": {
                    "retention_expires_at": canonical_data(
                        original.retention_expires_at - timedelta(days=1)
                    )
                }
            },
        )
        for change in changes:
            with self.subTest(change=change):
                changed = _live_gateway(changes={identity: change}).get_field_passport(
                    *identity
                )
                self.assertIsNotNone(changed)
                self.assertNotEqual(
                    original.metadata_snapshot_hash, changed.metadata_snapshot_hash
                )

    def test_aspect_fingerprints_identify_the_changed_serving_component(self):
        identity = (
            build_requested_fields()[0].asset_urn,
            build_requested_fields()[0].field_path,
        )
        original = _live_gateway().get_field_passport(*identity)
        cases = (
            ({"native_type": "TEXT"}, "schemaMetadata"),
            ({"owners": ("urn:li:corpuser:changed_owner",)}, "ownership"),
            ({"tags": (*original.classifications, "changed_tag")}, "classification"),
            (
                {"governance": {"allowed_processing_modes": ["DENY"]}},
                "policyProperties",
            ),
            ({"profile_null_proportion": 0.25}, "datasetProfile"),
        )
        before = dict(original.aspect_fingerprints)
        for change, expected in cases:
            with self.subTest(expected=expected):
                changed = _live_gateway(changes={identity: change}).get_field_passport(
                    *identity
                )
                differing = {
                    name
                    for name, value in changed.aspect_fingerprints
                    if before.get(name) != value
                }
                self.assertEqual(differing, {expected})

    def test_native_profiles_are_required_and_staleness_blocks_policy(self):
        identity = (
            build_requested_fields()[0].asset_urn,
            build_requested_fields()[0].field_path,
        )
        self.assertIsNone(
            _live_gateway(changes={identity: {"drop_profile": True}})
            .get_field_passport(*identity)
        )
        from reglineage.analytics.policy import evaluate_policy

        gate = evaluate_policy(
            purpose=build_purpose_contract(),
            permission_state=build_permission_state(),
            requested_fields=build_requested_fields(),
            requested_joins=build_requested_joins(),
            metadata=_live_gateway(),
            evaluated_at=FIXTURE_TIME + timedelta(days=8),
        )
        self.assertFalse(gate.approved)
        self.assertIn(
            "PROFILE_STALE",
            {
                code.value
                for decision in gate.field_decisions
                for code in decision.reason_codes
            },
        )


class SDKPublisherReadBackTest(unittest.TestCase):
    def _document(self, *, status: object = "PUBLISHED", visible: object = None):
        info: dict[str, object] = {
            "title": "governed result",
            "contents": {"text": "aggregate only"},
        }
        if status is not None:
            info["status"] = status
        aspects: dict[str, object] = {"documentInfo": info}
        if visible is not None:
            aspects["documentSettings"] = {"showInGlobalContext": visible}
        document_urn = "urn:li:document:readback-test"
        entities = {
            ANALYTICS_FLOW_URN: _Entity({}),
            ANALYTICS_JOB_URN: _Entity({}),
            COHORT_OUTPUT_URN: _Entity({"schemaMetadata": {"fields": []}}),
            document_urn: _Entity(aspects),
        }
        publisher = SDKAnalyticsPublisher(
            "http://unused",
            client=SimpleNamespace(entities=_Entities(entities)),
        )
        return publisher._read_back(document_urn, ())["document"]  # noqa: SLF001

    def test_sdk_document_visibility_and_status_read_back_fail_closed(self):
        self.assertIs(self._document()["show_in_global_context"], True)
        self.assertIs(
            self._document(visible=False)["show_in_global_context"], False
        )
        self.assertEqual(self._document(status=None)["status"], "")


class Phase2CPublicationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AnalyticsStore(Path(self.tmp.name) / "phase2c.db")
        self.workflow = AnalyticsWorkflowService(self.store)
        self.purpose = build_purpose_contract()
        self.permission = build_permission_state()
        self.sources = build_synthetic_sources()
        self.policy_resolution = build_policy_resolution()
        run = self.workflow.create(self.purpose, now=FIXTURE_TIME)
        run, gate = self.workflow.evaluate(
            run,
            purpose=self.purpose,
            permission_state=self.permission,
            requested_fields=build_requested_fields(),
            requested_joins=build_requested_joins(),
            metadata=build_metadata_gateway(),
            policy_resolution=self.policy_resolution,
            now=FIXTURE_TIME,
        )
        self.plan = gate.plan
        run, self.plan_approval = self.workflow.approve_plan(
            run,
            self.plan,
            reviewer_id=REVIEWER,
            rationale="Controlled Phase 2C execution.",
            current_policy_evidence=self.plan.policy_evidence,
            now=FIXTURE_TIME,
        )
        run, self.manifest, result, self.package = GovernedExecutionService(
            self.store, DuckDBAnalyticsEngine()
        ).execute(
            run,
            plan=self.plan,
            purpose=self.purpose,
            permission_state=self.permission,
            current_metadata_hashes=self.plan.metadata_snapshot_hashes,
            current_policy_evidence=self.plan.policy_evidence,
            plan_approval=self.plan_approval,
            sources=self.sources,
            tokenization_key=TEST_KEY,
            approved_source_snapshots=source_snapshots(self.sources),
            now=FIXTURE_TIME + timedelta(hours=1),
        )
        self.awaiting_run = run
        self.attestation = result.attestation
        self.compiled = result.compiled_query
        self.approved_run, self.result_approval = self.workflow.approve_result(
            run,
            plan=self.plan,
            manifest=self.manifest,
            reviewer_id=REVIEWER,
            rationale="Approved safe aggregate result.",
            current_policy_evidence=self.plan.policy_evidence,
            attestation=self.attestation,
            compiled_query=self.compiled,
            current_source_snapshots=self.attestation.source_snapshots,
            now=FIXTURE_TIME + timedelta(hours=2),
        )

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def publish(self, publisher=None, **overrides):
        values = {
            "purpose": self.purpose,
            "plan": self.plan,
            "manifest": self.manifest,
            "attestation": self.attestation,
            "compiled_query": self.compiled,
            "review_package": self.package,
            "result_approval": self.result_approval,
            "permission_state": self.permission,
            "current_metadata_hashes": self.plan.metadata_snapshot_hashes,
            "current_policy_evidence": self.plan.policy_evidence,
            "requested_by": REVIEWER,
            "idempotency_key": "phase2c-unit-1",
            "now": FIXTURE_TIME + timedelta(hours=3),
        }
        values.update(overrides)
        publisher = publisher or InMemoryAnalyticsPublisher()
        return AnalyticsPublicationService(self.store, publisher).publish(
            self.approved_run, **values
        )

    def test_approved_result_publishes_verified_graph_and_document(self):
        publisher = InMemoryAnalyticsPublisher()
        run, receipt = self.publish(publisher)
        self.assertEqual(run.state, AnalyticsState.PUBLISHED)
        self.assertEqual(len(receipt.verified_lineage_edges), 5)
        document = publisher.documents[receipt.document_urn]
        self.assertIn("Week two abandonment governed analysis", document["text"])
        self.assertIn(self.result_approval.approval_hash, document["text"])
        self.assertIn("policy_decision_hashes", document["text"])
        self.assertEqual(
            document["custom_properties"]["metadata_evidence_hash"],
            canonical_sha256(self.plan.metadata_snapshot_hashes),
        )
        self.assertEqual(
            publisher.entities[self.attestation.output_asset_urn]["schema"],
            self.manifest.aggregate_output_schema,
        )
        self.assertFalse(
            {"email", "resting_heart_rate"}.intersection(
                publisher.entities[self.attestation.output_asset_urn]["schema"]
            )
        )
        self.assertEqual(
            publisher.search_documents("week two abandonment governed analysis"),
            (receipt.document_urn,),
        )

    def test_publication_requires_result_approval(self):
        with self.assertRaisesRegex(AnalyticsPublicationError, "RESULT_APPROVED"):
            AnalyticsPublicationService(
                self.store, InMemoryAnalyticsPublisher()
            ).publish(
                self.awaiting_run,
                purpose=self.purpose,
                plan=self.plan,
                manifest=self.manifest,
                attestation=self.attestation,
                compiled_query=self.compiled,
                review_package=self.package,
                result_approval=self.result_approval,
                permission_state=self.permission,
                current_metadata_hashes=self.plan.metadata_snapshot_hashes,
                current_policy_evidence=self.plan.policy_evidence,
                requested_by=REVIEWER,
                idempotency_key="unapproved",
                now=FIXTURE_TIME + timedelta(hours=3),
            )

    def test_metadata_drift_invalidates_result_approval(self):
        with self.assertRaisesRegex(AnalyticsPublicationError, "metadata drift"):
            self.publish(
                current_metadata_hashes=(
                    *self.plan.metadata_snapshot_hashes,
                    "f" * 64,
                )
            )
        persisted = self.store.load_payload(
            "analytics_runs", "analysis_id", self.approved_run.analysis_id
        )
        self.assertEqual(persisted["state"], AnalyticsState.APPROVAL_INVALIDATED.value)

    def test_changed_manifest_is_rejected(self):
        values = {
            item.name: getattr(self.manifest, item.name)
            for item in fields(self.manifest)
            if item.name != "manifest_hash"
        }
        values["query_hash"] = "f" * 64
        changed = with_canonical_hash(AnalysisManifest, **values)
        with self.assertRaises(AnalyticsPublicationError):
            self.publish(manifest=changed)

    def test_duplicate_is_idempotent(self):
        publisher = InMemoryAnalyticsPublisher()
        _, first = self.publish(publisher)
        _, second = self.publish(publisher)
        self.assertFalse(first.was_duplicate)
        self.assertTrue(second.was_duplicate)
        self.assertEqual(first.document_urn, second.document_urn)

    def test_idempotency_key_with_changed_content_conflicts(self):
        payload = build_approved_publication_payload(
            run=self.approved_run,
            purpose=self.purpose,
            plan=self.plan,
            manifest=self.manifest,
            attestation=self.attestation,
            compiled_query=self.compiled,
            review_package=self.package,
            result_approval=self.result_approval,
            permission_state=self.permission,
            current_metadata_hashes=self.plan.metadata_snapshot_hashes,
            current_policy_evidence=self.plan.policy_evidence,
            current_source_snapshots=self.attestation.source_snapshots,
            now=FIXTURE_TIME + timedelta(hours=3),
        )
        document_urn = "urn:li:document:reglineage_probe_idempotency_test"
        request = make_publication_request(
            request_id="request:first",
            analysis_id=self.approved_run.analysis_id,
            analysis_version=1,
            manifest_hash=self.manifest.manifest_hash,
            result_approval_hash=self.result_approval.approval_hash,
            payload_hash=payload.payload_hash,
            target_urns=(*payload.related_asset_urns, document_urn),
            idempotency_key="conflict-key",
            requested_by=REVIEWER,
            requested_at=FIXTURE_TIME + timedelta(hours=3),
        )
        publisher = InMemoryAnalyticsPublisher()
        publisher.publish_analytics_graph(request, payload)
        changed_values = {
            item.name: getattr(payload, item.name)
            for item in fields(payload)
            if item.name != "payload_hash"
        }
        changed_values["recommendation"] = "Changed approved recommendation"
        changed = AnalyticsPublicationPayload(
            **changed_values,
            payload_hash=canonical_sha256(changed_values),
        )
        changed_request = make_publication_request(
            request_id="request:changed",
            analysis_id=self.approved_run.analysis_id,
            analysis_version=1,
            manifest_hash=self.manifest.manifest_hash,
            result_approval_hash=self.result_approval.approval_hash,
            payload_hash=changed.payload_hash,
            target_urns=(*changed.related_asset_urns, document_urn),
            idempotency_key="conflict-key",
            requested_by=REVIEWER,
            requested_at=FIXTURE_TIME + timedelta(hours=4),
        )
        with self.assertRaises(IdempotencyConflictError):
            publisher.publish_analytics_graph(changed_request, changed)

    def test_read_back_mismatch_fails_publication(self):
        with self.assertRaisesRegex(RuntimeError, "schema mismatch"):
            self.publish(InMemoryAnalyticsPublisher(force_read_back_mismatch=True))
        persisted = self.store.load_payload(
            "analytics_runs", "analysis_id", self.approved_run.analysis_id
        )
        self.assertEqual(persisted["state"], AnalyticsState.PUBLICATION_FAILED.value)

    def test_publication_surfaces_contain_no_raw_sentinels(self):
        publisher = InMemoryAnalyticsPublisher()
        run, receipt = self.publish(publisher)
        surfaces = canonical_json(
            {
                "document": publisher.documents[receipt.document_urn],
                "audit": self.store.list_audit(run.analysis_id),
                "request_and_receipt": self.store.latest_publication(run.analysis_id),
            }
        )
        self.assertNotIn(RAW_EMAIL_SENTINEL, surfaces)
        self.assertNotIn(str(RAW_BIOMETRIC_SENTINEL), surfaces)
        self.assertNotIn("identity_token", surfaces)

    def test_payload_exposes_source_inlets_and_field_lineage(self):
        payload = build_approved_publication_payload(
            run=self.approved_run,
            purpose=self.purpose,
            plan=self.plan,
            manifest=self.manifest,
            attestation=self.attestation,
            compiled_query=self.compiled,
            review_package=self.package,
            result_approval=self.result_approval,
            permission_state=self.permission,
            current_metadata_hashes=self.plan.metadata_snapshot_hashes,
            current_policy_evidence=self.plan.policy_evidence,
            current_source_snapshots=self.attestation.source_snapshots,
            now=FIXTURE_TIME + timedelta(hours=3),
        )
        self.assertEqual(payload.source_dataset_urns, tuple(sorted(INPUT_URNS)))
        self.assertEqual(
            payload.related_asset_urns,
            (
                *tuple(sorted(INPUT_URNS)),
                ANALYTICS_FLOW_URN,
                ANALYTICS_JOB_URN,
                COHORT_OUTPUT_URN,
            ),
        )
        self.assertEqual(len(payload.governed_lineage), 5)
        self.assertEqual(len(payload.field_lineage), 4)
        self.assertIn("linkage_key", payload.transformation_sql)
        self.assertNotIn("identity_token", payload.transformation_sql)

    def test_publisher_records_explicit_job_inlets_and_field_lineage(self):
        publisher = InMemoryAnalyticsPublisher()
        _, receipt = self.publish(publisher)
        job = publisher.entities[ANALYTICS_JOB_URN]
        self.assertEqual(set(job["inlets"]), set(INPUT_URNS))
        self.assertEqual(job["outlets"], (COHORT_OUTPUT_URN,))
        self.assertEqual(len(publisher.field_lineage), 4)
        output = publisher.entities[COHORT_OUTPUT_URN]
        self.assertEqual(output["output_class"], "AGGREGATE_ONLY")
        self.assertTrue(output["schema_descriptions"])
        graph = publisher.read_published_graph(receipt.document_urn)
        self.assertEqual(set(graph["job_inlets"]), set(INPUT_URNS))
        self.assertEqual(
            graph["field_lineage"], field_lineage_summary(build_field_lineage())
        )


if __name__ == "__main__":
    unittest.main()
