"""Unit coverage for lineage hardening: inlets, field lineage, schema enrichment."""

from __future__ import annotations

import unittest

from reglineage.analytics.fixtures import INPUT_URNS
from reglineage.analytics.output_schema import (
    OUTPUT_FIELD_SPECS,
    OUTPUT_SCHEMA_NAMES,
    build_field_lineage,
    output_type,
    schema_triples,
)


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


if __name__ == "__main__":
    unittest.main()
