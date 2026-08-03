from __future__ import annotations

import os
import unittest
import urllib.request
from datetime import date

from reglineage.config import PROJECT_ROOT, Settings
from reglineage.datahub.sdk_gateway import SDKDataHubGateway
from reglineage.datahub.seed import (
    CUSTOMER_EVENTS_URN,
    CUSTOMER_FEATURES_URN,
    DASHBOARD_URN,
    DEMO_ASSET_URNS,
    JOB_URN,
)
from reglineage.ingestion import load_obligation, load_source_manifest
from reglineage.matching import match_assets
from reglineage.models import CandidateStatus
from reglineage.validation import validate_graph_path


@unittest.skipUnless(
    os.getenv("RUN_DATAHUB_INTEGRATION") == "1" and os.getenv("DATAHUB_GMS_TOKEN"),
    "Set RUN_DATAHUB_INTEGRATION=1 and DATAHUB_GMS_TOKEN for live mutations",
)
class LiveDataHubIntegrationTest(unittest.TestCase):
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

        cls.gateway = SDKDataHubGateway(
            cls.settings.datahub_gms_url,
            cls.settings.datahub_gms_token,
        )
        cls.first_seed = cls.gateway.seed_demo_graph()
        cls.second_seed = cls.gateway.seed_demo_graph()

    @classmethod
    def tearDownClass(cls) -> None:
        if os.getenv("REGLINEAGE_TEST_CLEANUP", "0") == "1":
            cls.gateway.cleanup_demo_graph(hard=False)

    def test_seed_is_idempotent_and_all_assets_read_back(self) -> None:
        self.assertEqual(
            self.first_seed.upserted_urns,
            self.second_seed.upserted_urns,
        )
        for urn in DEMO_ASSET_URNS:
            with self.subTest(urn=urn):
                self.assertEqual(self.gateway.get_asset(urn).urn, urn)

    def test_expected_two_hop_path_and_dashboard_path_are_retrievable(self) -> None:
        feature_path = self.gateway.get_lineage_path(
            CUSTOMER_EVENTS_URN,
            CUSTOMER_FEATURES_URN,
            max_depth=2,
        )
        self.assertIsNotNone(feature_path)
        assert feature_path is not None
        self.assertEqual(
            feature_path.ordered_urns,
            (CUSTOMER_EVENTS_URN, JOB_URN, CUSTOMER_FEATURES_URN),
        )
        dashboard_path = self.gateway.get_lineage_path(
            CUSTOMER_EVENTS_URN,
            DASHBOARD_URN,
            max_depth=3,
        )
        self.assertIsNotNone(dashboard_path)

    def test_live_assets_match_and_path_validates(self) -> None:
        source = load_source_manifest(
            PROJECT_ROOT / "fixtures/phase1a/cppa_source_manifest.json"
        )
        obligation = load_obligation(
            PROJECT_ROOT / "fixtures/phase1a/obligation_7613_b_1.json"
        )
        assets = [self.gateway.get_asset(urn) for urn in DEMO_ASSET_URNS]
        paths = {
            urn: path
            for urn in (JOB_URN, CUSTOMER_FEATURES_URN, DASHBOARD_URN)
            if (
                path := self.gateway.get_lineage_path(
                    CUSTOMER_EVENTS_URN,
                    urn,
                    max_depth=3,
                )
            )
            is not None
        }
        matches = match_assets(
            obligation,
            source,
            assets,
            paths,
            as_of_date=date(2026, 1, 1),
        )
        by_urn = {match.asset_urn: match for match in matches}
        self.assertEqual(
            by_urn[CUSTOMER_EVENTS_URN].status,
            CandidateStatus.MATCHED_DIRECT,
        )
        self.assertEqual(by_urn[JOB_URN].status, CandidateStatus.MATCHED_DIRECT)
        self.assertEqual(
            by_urn[CUSTOMER_FEATURES_URN].status,
            CandidateStatus.MATCHED_DOWNSTREAM,
        )
        result = validate_graph_path(
            paths[CUSTOMER_FEATURES_URN],
            self.gateway,
            max_depth=2,
        )
        self.assertTrue(result.passed, result.failure_codes)


if __name__ == "__main__":
    unittest.main()
