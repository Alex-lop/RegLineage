from __future__ import annotations

import unittest
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timezone

from reglineage.models import AssetSnapshot, RegulatoryObligation


class ModelValidationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.obligation = RegulatoryObligation(
            obligation_id="obl-1",
            subject="data_broker",
            action="delete",
            object="consumer_personal_information",
            included_scope=("inferences",),
            trigger="matched_identifier",
            jurisdiction="US-CA",
            effective_date=date(2026, 1, 1),
            modality="must",
            qualifications=("preserve_exemptions",),
            source_evidence_ids=("evidence-1",),
            schema_version="1.0",
        )

    def test_invalid_modality_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            replace(self.obligation, modality="probably")

    def test_missing_evidence_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            replace(self.obligation, source_evidence_ids=())

    def test_missing_qualifications_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            replace(self.obligation, qualifications=())

    def test_records_and_nested_asset_properties_are_immutable(self) -> None:
        asset = AssetSnapshot(
            urn="urn:li:dataset:(urn:li:dataPlatform:test,x,PROD)",
            asset_type="dataset",
            name="x",
            owners=(),
            domains=(),
            glossary_terms=(),
            structured_properties={"jurisdiction": "US-CA"},
            snapshot_time=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        with self.assertRaises(FrozenInstanceError):
            asset.name = "changed"  # type: ignore[misc]
        with self.assertRaises(TypeError):
            asset.structured_properties["jurisdiction"] = "US-NY"  # type: ignore[index]


if __name__ == "__main__":
    unittest.main()
