from __future__ import annotations

import hashlib
import os
import tempfile
import time
import unittest
from pathlib import Path

from reglineage.agent.models import ScriptedAgentModel
from reglineage.agent.service import GuidedAgentService
from reglineage.analytics.fixtures import INPUT_URNS
from reglineage.analytics.store import AnalyticsStore
from reglineage.config import Settings
from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway
from reglineage.datahub.analytics_publisher import SDKAnalyticsPublisher
from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder
from reglineage.datahub.discovery import ContextKind, SDKCatalogDiscoveryGateway

QUESTION = (
    "Why are California fitness customers abandoning their plans in week two, "
    "and may we segment results by plan difficulty, workout frequency, "
    "subscription tier, and recovery trend?"
)
REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"


@unittest.skipUnless(
    os.getenv("RUN_DATAHUB_INTEGRATION") == "1",
    "Set RUN_DATAHUB_INTEGRATION=1 for the authenticated live contract",
)
class LiveAgentDataHubContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        settings = Settings.from_env()
        if not settings.datahub_gms_token:
            raise AssertionError(
                "DATAHUB_GMS_TOKEN is required when RUN_DATAHUB_INTEGRATION=1"
            )
        cls.settings = settings
        cls.seeder = SDKAnalyticsDataHubSeeder(
            settings.datahub_gms_url, settings.datahub_gms_token
        )
        cls.seeder.seed()
        cls.metadata = SDKAnalyticsMetadataGateway(
            settings.datahub_gms_url, settings.datahub_gms_token
        )
        cls.catalog = SDKCatalogDiscoveryGateway(
            settings.datahub_gms_url, settings.datahub_gms_token
        )

    def test_agent_discovers_governs_publishes_and_freshly_verifies(self) -> None:
        contexts = ()
        for _ in range(20):
            contexts = self.catalog.search_approved_context(
                "fitness week two abandonment", 5
            )
            if any(item.context_kind == ContextKind.DATA_USE_POLICY for item in contexts):
                break
            time.sleep(0.5)
        self.assertTrue(
            any(item.context_kind == ContextKind.DATA_USE_POLICY for item in contexts),
            "Seeded approved data-use policy was not discoverable",
        )

        discovered = self.catalog.search_assets("fitness retention", 4)
        self.assertEqual(tuple(item.urn for item in discovered), INPUT_URNS)
        self.assertTrue(all(item.schema_fields for item in discovered))
        self.assertTrue(all(item.owners and item.domain for item in discovered))
        self.assertTrue(all(item.quality_status == "PASS" for item in discovered))

        with tempfile.TemporaryDirectory() as directory:
            publisher = SDKAnalyticsPublisher(
                self.settings.datahub_gms_url, self.settings.datahub_gms_token
            )
            service = GuidedAgentService(
                store=AnalyticsStore(Path(directory) / "agent-live.db"),
                model=ScriptedAgentModel(),
                catalog=self.catalog,
                metadata=self.metadata,
                publisher=publisher,
                tokenization_key=hashlib.sha256(b"agent-live-contract-key").digest(),
            )
            try:
                view = service.start(QUESTION)
                self.assertEqual(view["state"], "PLAN_AWAITING_REVIEW")
                self.assertEqual({item["urn"] for item in view["assets"]}, set(INPUT_URNS))
                self.assertTrue(view["approved_contexts"])
                service.approve_plan(view["session_id"], REVIEWER, "Live plan reviewed")
                service.execute(view["session_id"])
                service.approve_result(
                    view["session_id"], REVIEWER, "Live aggregate reviewed"
                )
                published = service.publish(
                    view["session_id"], REVIEWER, "phase3a-agent-live-contract"
                )
                verified = service.verify_publication(view["session_id"])
                self.assertEqual(verified["trust_receipt"]["status"], "VERIFIED")
                self.assertEqual(
                    verified["trust_receipt"]["raw_sensitive_fields_released"], 0
                )
                document_urn = published["publication"]["receipt"]["document_urn"]
                found = self.catalog.search_approved_context(
                    "week two abandonment governed analysis", 5
                )
                self.assertIn(document_urn, {item.document_urn for item in found})
            finally:
                service.close()


if __name__ == "__main__":
    unittest.main()
