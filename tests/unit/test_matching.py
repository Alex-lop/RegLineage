from __future__ import annotations

import unittest
from datetime import date, datetime, timezone

from reglineage.config import PROJECT_ROOT
from reglineage.datahub.gateway import InMemoryDataHubGateway
from reglineage.datahub.seed import (
    CONTAINS_INFERENCES_PROPERTY_URN,
    CONTAINS_PI_PROPERTY_URN,
    CUSTOMER_EVENTS_URN,
    CUSTOMER_FEATURES_URN,
    DASHBOARD_URN,
    DELETION_TERM_URN,
    INFERENCE_TERM_URN,
    JURISDICTION_PROPERTY_URN,
    JOB_URN,
    MLMODEL_URN,
    PI_TERM_URN,
)
from reglineage.ingestion import load_obligation, load_source_manifest
from reglineage.matching import match_assets
from reglineage.models import (
    AssetSnapshot,
    CandidateStatus,
    LineageEdge,
)


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def asset(
    urn: str,
    asset_type: str,
    *,
    jurisdiction: str | None = "US-CA",
    contains_pi: str = "true",
    contains_inferences: str = "unknown",
) -> AssetSnapshot:
    properties = {
        CONTAINS_PI_PROPERTY_URN: contains_pi,
        CONTAINS_INFERENCES_PROPERTY_URN: contains_inferences,
    }
    if jurisdiction is not None:
        properties[JURISDICTION_PROPERTY_URN] = jurisdiction
    return AssetSnapshot(
        urn=urn,
        asset_type=asset_type,
        name=urn.rsplit(":", 1)[-1],
        owners=("urn:li:corpuser:reglineage_probe_owner",),
        domains=("urn:li:domain:reglineage_probe_privacy",),
        glossary_terms=(PI_TERM_URN, INFERENCE_TERM_URN, DELETION_TERM_URN),
        structured_properties=properties,
        snapshot_time=NOW,
    )


class DeterministicMatchingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = load_source_manifest(
            PROJECT_ROOT / "fixtures/phase1a/cppa_source_manifest.json"
        )
        cls.obligation = load_obligation(
            PROJECT_ROOT / "fixtures/phase1a/obligation_7613_b_1.json"
        )

    def test_expected_candidates_and_context_statuses(self) -> None:
        assets = [
            asset(CUSTOMER_EVENTS_URN, "dataset", contains_inferences="false"),
            asset(JOB_URN, "dataJob"),
            asset(
                CUSTOMER_FEATURES_URN,
                "dataset",
                contains_inferences="true",
            ),
            asset(DASHBOARD_URN, "dashboard", contains_pi="unknown"),
            asset(MLMODEL_URN, "mlModel", contains_pi="unknown"),
        ]
        edges = [
            LineageEdge(
                CUSTOMER_EVENTS_URN, JOB_URN, "DATASET_TO_DATAJOB", "fake", NOW
            ),
            LineageEdge(
                JOB_URN,
                CUSTOMER_FEATURES_URN,
                "DATAJOB_TO_DATASET",
                "fake",
                NOW,
            ),
            LineageEdge(
                CUSTOMER_FEATURES_URN,
                DASHBOARD_URN,
                "DATASET_TO_DASHBOARD",
                "fake",
                NOW,
            ),
        ]
        gateway = InMemoryDataHubGateway(assets, edges, snapshot_time=NOW)
        paths = {
            urn: path
            for urn in (JOB_URN, CUSTOMER_FEATURES_URN, DASHBOARD_URN)
            if (
                path := gateway.get_lineage_path(CUSTOMER_EVENTS_URN, urn, 3)
            )
            is not None
        }
        results = match_assets(
            self.obligation,
            self.source,
            assets,
            paths,
            as_of_date=date(2026, 1, 1),
        )
        by_urn = {item.asset_urn: item for item in results}
        self.assertEqual(
            by_urn[CUSTOMER_EVENTS_URN].status,
            CandidateStatus.MATCHED_DIRECT,
        )
        self.assertEqual(by_urn[JOB_URN].status, CandidateStatus.MATCHED_DIRECT)
        self.assertEqual(
            by_urn[CUSTOMER_FEATURES_URN].status,
            CandidateStatus.MATCHED_DOWNSTREAM,
        )
        self.assertEqual(
            by_urn[DASHBOARD_URN].status,
            CandidateStatus.UNKNOWN_REQUIRES_REVIEW,
        )
        self.assertEqual(
            by_urn[MLMODEL_URN].status,
            CandidateStatus.CONTEXT_ONLY,
        )
        self.assertIn(
            "classification:contains_inferences",
            by_urn[CUSTOMER_FEATURES_URN].rule_hits,
        )

    def test_unknown_jurisdiction_is_not_treated_as_false(self) -> None:
        unknown = asset(CUSTOMER_EVENTS_URN, "dataset", jurisdiction=None)
        result = match_assets(
            self.obligation,
            self.source,
            [unknown],
            {},
            as_of_date=date(2026, 1, 1),
        )[0]
        self.assertEqual(result.status, CandidateStatus.UNKNOWN_REQUIRES_REVIEW)
        self.assertIn("jurisdiction", result.unresolved_dimensions)


if __name__ == "__main__":
    unittest.main()
