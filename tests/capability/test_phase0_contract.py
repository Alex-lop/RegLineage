"""Small, non-production checks for the Phase 0 probe contract."""

from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from reglineage.datahub import seed

ROOT = Path(__file__).resolve().parents[2]


class CorpusContractTest(unittest.TestCase):
    def test_regulatory_source_hash_is_pinned(self) -> None:
        source = (
            ROOT
            / "evaluation"
            / "sources"
            / "cppa_delete_act_regulations_effective_2026-01-01.pdf"
        )
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        self.assertEqual(
            digest,
            "bc9c39b2b0d70abbeda23fa5c3edeee21024612ccbbccb8532821699a1bd8ec7",
        )

    def test_policy_c_version_is_pinned(self) -> None:
        policy = (
            ROOT / "evaluation" / "policies" / "policy_c_outdated_process.md"
        )
        text = policy.read_text(encoding="utf-8")
        self.assertIn("**Policy ID:** PRIV-DB-003", text)
        self.assertIn("**Version:** 1.0", text)
        self.assertIn(
            "Derived audience segments, scores, modeled attributes",
            text,
        )
        self.assertEqual(
            hashlib.sha256(policy.read_bytes()).hexdigest(),
            "e8b9b290845880a7683e927a9c2a22e0d762138322e91f4286954a0563b9dc39",
        )


class ScratchNamespaceTest(unittest.TestCase):
    def test_every_probe_entity_identifier_uses_required_prefix(self) -> None:
        for urn in seed.ALL_DEMO_URNS:
            with self.subTest(urn=urn):
                self.assertIn(seed.PREFIX, urn)

    def test_expected_demo_urns_are_deterministic(self) -> None:
        self.assertEqual(
            seed.CUSTOMER_EVENTS_URN,
            "urn:li:dataset:(urn:li:dataPlatform:snowflake,"
            "reglineage_probe_customer_events,PROD)",
        )
        self.assertEqual(
            seed.CUSTOMER_FEATURES_URN,
            "urn:li:dataset:(urn:li:dataPlatform:snowflake,"
            "reglineage_probe_customer_features,PROD)",
        )
        self.assertEqual(
            seed.JOB_URN,
            "urn:li:dataJob:(urn:li:dataFlow:(airflow,"
            "reglineage_probe_retention,PROD),"
            "reglineage_probe_delete_customer_records)",
        )


if __name__ == "__main__":
    unittest.main()
