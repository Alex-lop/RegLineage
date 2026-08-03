"""Unit coverage for lineage hardening: inlets, field lineage, schema enrichment."""

from __future__ import annotations

import unittest
from datetime import timedelta

from reglineage.analytics.fixtures import (
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    COHORT_OUTPUT_URN,
    FIXTURE_TIME,
    INPUT_URNS,
)
from reglineage.analytics.output_schema import (
    OUTPUT_FIELD_SPECS,
    OUTPUT_SCHEMA_NAMES,
    build_field_lineage,
    field_lineage_summary,
    output_type,
    schema_triples,
)
from reglineage.analytics.publication import build_approved_publication_payload
from reglineage.datahub.analytics_publisher import InMemoryAnalyticsPublisher
from tests.unit.test_analytics_phase2c import Phase2CPublicationTest


class OutputSchemaContractTest(unittest.TestCase):
    def test_output_field_specs_match_compiler_schema(self):
        self.assertEqual(OUTPUT_SCHEMA_NAMES, tuple(item.name for item in OUTPUT_FIELD_SPECS))
        for name in OUTPUT_SCHEMA_NAMES:
            self.assertTrue(output_type(name))
            self.assertIn(name, {item.name for item in OUTPUT_FIELD_SPECS})

    def test_schema_triples_include_aggregate_descriptions(self):
        triples = schema_triples()
        self.assertEqual(len(triples), 7)
        for name, native, description in triples:
            self.assertEqual(native, output_type(name))
            self.assertTrue(description)
            self.assertNotIn("email", name.lower())

    def test_field_lineage_covers_all_output_fields(self):
        mappings = build_field_lineage()
        covered: set[str] = set()
        for mapping in mappings:
            self.assertIn(mapping.upstream_dataset_urn, INPUT_URNS)
            for downstream, upstreams in mapping.column_lineage:
                covered.add(downstream)
                self.assertTrue(upstreams)
                self.assertNotIn("identity_token", " ".join(upstreams))
        self.assertTrue(
            {"plan_difficulty", "workout_frequency_band", "subscription_tier",
             "recovery_trend_band", "cohort_size", "abandonment_count",
             "week_2_abandonment_rate"}.issubset(covered)
        )


class PublicationLineageHardeningTest(Phase2CPublicationTest):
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
