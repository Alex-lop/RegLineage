from __future__ import annotations

import hashlib
import os
import tempfile
import time
import unittest
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from datahub.metadata.schema_classes import DatasetProfileClass

from reglineage.analytics.duckdb_engine import DuckDBAnalyticsEngine
from reglineage.analytics.execution_service import GovernedExecutionService
from reglineage.analytics.fixtures import (
    COHORT_OUTPUT_URN,
    INPUT_URNS,
    build_permission_state,
    build_purpose_contract,
    build_requested_fields,
    build_requested_joins,
)
from reglineage.analytics.models import AnalyticsState, ProcessingMode
from reglineage.analytics.policy import evaluate_policy
from reglineage.analytics.policy_contract import resolve_policy_documents
from reglineage.analytics.publication_service import AnalyticsPublicationService
from reglineage.analytics.service import AnalyticsWorkflowService
from reglineage.analytics.source_gateway import DuckDBSourceGateway, bootstrap_duckdb
from reglineage.analytics.store import AnalyticsStore
from reglineage.config import Settings
from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway
from reglineage.datahub.analytics_publisher import SDKAnalyticsPublisher
from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder
from reglineage.datahub.discovery import SDKCatalogDiscoveryGateway

REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"
KEY = hashlib.sha256(b"reglineage-phase2c-live-test-key").digest()


def _hashes(gateway: SDKAnalyticsMetadataGateway) -> tuple[str, ...]:
    identities = {
        (item.asset_urn, item.field_path) for item in build_requested_fields()
    }
    for join in build_requested_joins():
        identities.add((join.left_asset_urn, join.left_key))
        identities.add((join.right_asset_urn, join.right_key))
    passports = [gateway.get_field_passport(*identity) for identity in identities]
    if any(item is None for item in passports):
        raise AssertionError("Live governance passport missing")
    return tuple(sorted({item.metadata_snapshot_hash for item in passports}))


def _policy_resolution(catalog: SDKCatalogDiscoveryGateway, clock: datetime):
    purpose = build_purpose_contract()
    fields = build_requested_fields()
    return resolve_policy_documents(
        catalog.search_context_documents(purpose.business_question, 100),
        jurisdiction=purpose.jurisdiction,
        purpose=purpose.approved_purpose,
        requested_dataset_urns=INPUT_URNS,
        requested_fields=tuple(item.identity for item in fields),
        requested_dimensions=(
            "plan_difficulty",
            "workout_frequency_band",
            "subscription_tier",
            "recovery_trend_band",
        ),
        requested_output_class="AGGREGATE_ONLY",
        now=clock,
    )


@unittest.skipUnless(
    os.getenv("RUN_DATAHUB_INTEGRATION") == "1" and os.getenv("DATAHUB_GMS_TOKEN"),
    "Set RUN_DATAHUB_INTEGRATION=1 and DATAHUB_GMS_TOKEN for live mutations",
)
class Phase2CLiveDataHubTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.settings = Settings.from_env()
        try:
            with urllib.request.urlopen(
                f"{cls.settings.datahub_gms_url}/health", timeout=2
            ):
                pass
        except Exception as exc:
            raise unittest.SkipTest(f"Local DataHub is unavailable: {exc}") from exc
        cls.seeder = SDKAnalyticsDataHubSeeder(
            cls.settings.datahub_gms_url, cls.settings.datahub_gms_token
        )
        cls.first = cls.seeder.seed()
        cls.second = cls.seeder.seed()
        cls.metadata = SDKAnalyticsMetadataGateway(
            cls.settings.datahub_gms_url, cls.settings.datahub_gms_token
        )
        cls.catalog = SDKCatalogDiscoveryGateway(
            cls.settings.datahub_gms_url, cls.settings.datahub_gms_token
        )

    def test_seed_is_idempotent_and_every_requested_passport_reads_back(self) -> None:
        self.assertEqual(self.first.upserted_urns, self.second.upserted_urns)
        self.assertEqual(
            self.first.verified_passport_count, self.second.verified_passport_count
        )
        self.assertGreater(self.first.verified_passport_count, 0)
        self.assertEqual(self.first.synthetic_observations, ())
        self.assertTrue(self.metadata.capabilities().supports_policy_gate)
        for urn in INPUT_URNS:
            profile = self.metadata._graph.get_latest_timeseries_value(
                urn, DatasetProfileClass, {}
            )
            self.assertIsNotNone(profile)
            self.assertEqual(profile.rowCount, 55)
            self.assertTrue(profile.fieldProfiles)
            self.assertTrue(
                all(item.sampleValues is None for item in profile.fieldProfiles)
            )
        for request in build_requested_fields():
            with self.subTest(field=request.identity):
                passport = self.metadata.get_field_passport(
                    request.asset_urn, request.field_path
                )
                self.assertIsNotNone(passport)
                self.assertIn("datasetProfile", dict(passport.aspect_fingerprints))
        discovered = self.catalog.search_assets("fitness retention", 4)
        self.assertEqual(len(discovered), 4)
        self.assertTrue(all(item.schema_fields for item in discovered))
        self.assertTrue(all(item.quality_status == "PASS" for item in discovered))

    def test_live_processing_change_changes_hash_and_policy_decision(self) -> None:
        target = build_requested_fields()[0]
        original = self.metadata.get_field_passport(
            target.asset_urn, target.field_path
        )
        try:
            self.seeder.seed(
                processing_overrides={
                    (target.asset_urn, target.field_path): (ProcessingMode.DENY,)
                }
            )
            changed_gateway = SDKAnalyticsMetadataGateway(
                self.settings.datahub_gms_url, self.settings.datahub_gms_token
            )
            changed = changed_gateway.get_field_passport(
                target.asset_urn, target.field_path
            )
            self.assertNotEqual(
                original.metadata_snapshot_hash, changed.metadata_snapshot_hash
            )
            resolution = _policy_resolution(
                self.catalog, datetime.now(timezone.utc)
            )
            self.assertIsNotNone(resolution.evidence)
            gate = evaluate_policy(
                purpose=build_purpose_contract(),
                permission_state=build_permission_state(),
                requested_fields=build_requested_fields(),
                requested_joins=build_requested_joins(),
                metadata=changed_gateway,
                policy_evidence=resolution.evidence,
                evaluated_at=datetime.now(timezone.utc),
            )
            self.assertFalse(gate.approved)
        finally:
            self.seeder.seed()

    def test_full_publication_schema_lineage_document_and_search(self) -> None:
        clock = datetime.now(timezone.utc)
        purpose = build_purpose_contract()
        with tempfile.TemporaryDirectory() as directory:
            store = AnalyticsStore(Path(directory) / "phase2c-live.db")
            source_path = Path(directory) / "phase2c-source.duckdb"
            bootstrap_duckdb(source_path)
            source_gateway = DuckDBSourceGateway(source_path)
            permission = source_gateway.permission_state(observed_at=clock)
            policy_resolution = _policy_resolution(self.catalog, clock)
            self.assertIsNotNone(policy_resolution.evidence)
            policy_evidence = policy_resolution.evidence
            try:
                workflow = AnalyticsWorkflowService(store)
                run = workflow.create(purpose, now=clock)
                run, gate = workflow.evaluate(
                    run,
                    purpose=purpose,
                    permission_state=permission,
                    requested_fields=build_requested_fields(),
                    requested_joins=build_requested_joins(),
                    metadata=self.metadata,
                    policy_resolution=policy_resolution,
                    now=clock,
                )
                self.assertTrue(gate.approved, gate.rejections)
                run, plan_approval = workflow.approve_plan(
                    run,
                    gate.plan,
                    reviewer_id=REVIEWER,
                    rationale="Live Phase 2C integration plan approval.",
                    current_policy_evidence=policy_evidence,
                    now=clock,
                )
                run, manifest, result, package = GovernedExecutionService(
                    store, DuckDBAnalyticsEngine()
                ).execute(
                    run,
                    plan=gate.plan,
                    purpose=purpose,
                    permission_state=permission,
                    current_metadata_hashes=_hashes(self.metadata),
                    current_policy_evidence=policy_evidence,
                    plan_approval=plan_approval,
                    source_gateway=source_gateway,
                    metadata=self.metadata,
                    tokenization_key=KEY,
                    now=clock,
                )
                run, approval = workflow.approve_result(
                    run,
                    plan=gate.plan,
                    manifest=manifest,
                    reviewer_id=REVIEWER,
                    rationale="Live aggregate result reviewed.",
                    attestation=result.attestation,
                    compiled_query=result.compiled_query,
                    current_source_snapshots=result.attestation.source_snapshots,
                    current_policy_evidence=policy_evidence,
                    now=clock,
                )
                publisher = SDKAnalyticsPublisher(
                    self.settings.datahub_gms_url,
                    self.settings.datahub_gms_token,
                )
                run, receipt = AnalyticsPublicationService(store, publisher).publish(
                    run,
                    purpose=purpose,
                    plan=gate.plan,
                    manifest=manifest,
                    attestation=result.attestation,
                    compiled_query=result.compiled_query,
                    review_package=package,
                    result_approval=approval,
                    permission_state=permission,
                    current_metadata_hashes=_hashes(self.metadata),
                    current_policy_evidence=policy_evidence,
                    requested_by=REVIEWER,
                    idempotency_key="reglineage_probe_phase2c_live",
                    now=clock,
                )
                self.assertEqual(run.state, AnalyticsState.PUBLISHED)
                self.assertEqual(len(receipt.verified_lineage_edges), 5)
                output = publisher._client.entities.get(COHORT_OUTPUT_URN)
                schema = tuple(
                    field["fieldPath"]
                    for field in publisher._aspect(output, "schemaMetadata").get(
                        "fields", []
                    )
                )
                self.assertEqual(schema, manifest.aggregate_output_schema)
                self.assertNotIn("email", schema)
                self.assertNotIn("resting_heart_rate", schema)
                found: set[str] = set()
                for _ in range(20):
                    found = {
                        str(urn)
                        for urn in publisher._client.search.get_urns(
                            "week two abandonment governed analysis", skip_cache=True
                        )
                    }
                    if receipt.document_urn in found:
                        break
                    time.sleep(0.5)
                self.assertIn(receipt.document_urn, found)
                contexts = self.catalog.search_approved_context(
                    "week two abandonment governed analysis", 5
                )
                self.assertIn(
                    receipt.document_urn,
                    {item.document_urn for item in contexts},
                )
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
