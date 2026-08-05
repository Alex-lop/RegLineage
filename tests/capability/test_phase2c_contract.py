from __future__ import annotations

import inspect
import unittest

from datahub.ingestion.graph.client import DataHubGraph
from datahub.metadata.schema_classes import DatasetProfileClass, SchemaFieldClass
from datahub.sdk.document import Document

from reglineage.analytics.fixtures import INPUT_URNS
from reglineage.datahub.analytics_gateway import AnalyticsMetadataCapabilities
from reglineage.datahub.analytics_seed import SOURCE_SCHEMA


class Phase2CCapabilityContractTest(unittest.TestCase):
    def test_pinned_sdk_exposes_jsonprops_and_searchable_documents(self) -> None:
        self.assertIn("jsonProps", inspect.signature(SchemaFieldClass).parameters)
        parameters = inspect.signature(Document.create_document).parameters
        self.assertIn("show_in_global_context", parameters)
        self.assertTrue(parameters["show_in_global_context"].default)
        self.assertIn("related_assets", parameters)
        self.assertIn("custom_properties", parameters)

    def test_seed_covers_exactly_four_source_datasets(self) -> None:
        self.assertEqual(set(SOURCE_SCHEMA), set(INPUT_URNS))
        self.assertEqual(len(SOURCE_SCHEMA), 4)

    def test_pinned_sdk_exposes_native_timeseries_profiles(self) -> None:
        self.assertTrue(callable(DataHubGraph.get_latest_timeseries_value))
        self.assertEqual(DatasetProfileClass.ASPECT_NAME, "datasetProfile")
        self.assertEqual(
            DatasetProfileClass.RECORD_SCHEMA.props["Aspect"]["type"], "timeseries"
        )

    def test_domain_is_required_for_policy_capability(self) -> None:
        capability = AnalyticsMetadataCapabilities(
            schema_fields=True,
            field_tags=True,
            field_glossary_terms=True,
            field_structured_properties=True,
            ownership=True,
            domain=False,
            lineage=True,
            quality_freshness=True,
            provenance=True,
            source="capability-test",
        )
        self.assertFalse(capability.supports_policy_gate)


if __name__ == "__main__":
    unittest.main()
