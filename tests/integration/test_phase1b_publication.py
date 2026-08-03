from __future__ import annotations

import os
import tempfile
import unittest
import urllib.request
from pathlib import Path

from reglineage.config import Settings
from reglineage.datahub.publisher import IdempotencyConflictError
from reglineage.datahub.sdk_gateway import SDKDataHubGateway
from reglineage.datahub.seed import (
    CUSTOMER_EVENTS_URN,
    CUSTOMER_FEATURES_URN,
    DOCUMENT_URN,
    JOB_URN,
)
from reglineage.models.workflow import AnalysisState
from reglineage.workflow.service import WorkflowService
from reglineage.workflow.store import WorkflowStore


@unittest.skipUnless(
    os.getenv("RUN_DATAHUB_INTEGRATION") == "1" and os.getenv("DATAHUB_GMS_TOKEN"),
    "Set RUN_DATAHUB_INTEGRATION=1 and DATAHUB_GMS_TOKEN for live mutations",
)
class Phase1BLivePublicationTest(unittest.TestCase):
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
        cls.gateway.seed_demo_graph()

    @classmethod
    def tearDownClass(cls) -> None:
        if os.getenv("REGLINEAGE_TEST_CLEANUP", "0") == "1":
            cls.gateway.cleanup_demo_graph(hard=False)

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = WorkflowStore(Path(self.tmp.name) / "phase1b_live.db")
        self.service = WorkflowService(
            self.store,
            self.gateway,
            self.gateway,
            self.settings,
        )

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_live_path_repair_publish_readback_idempotency(self) -> None:
        analysis = self.service.analyze(
            analysis_id="reglineage_probe_analysis_live_pub"
        )
        self.assertEqual(analysis.state, AnalysisState.AWAITING_HUMAN_REVIEW)

        feature = next(
            claim
            for claim in analysis.claims
            if claim.asset_urn == CUSTOMER_FEATURES_URN
        )
        self.assertIsNotNone(feature.lineage_path)
        assert feature.lineage_path is not None
        self.assertEqual(
            feature.lineage_path.ordered_urns,
            (CUSTOMER_EVENTS_URN, JOB_URN, CUSTOMER_FEATURES_URN),
        )

        approved = self.service.approve(
            analysis.analysis_id,
            reviewer_id="reglineage_probe_reviewer",
            rationale=(
                "Live DataHub path supports potential impact on customer_features. "
                "MLModel remains context-only. Requires qualified human review."
            ),
        )
        key = "reglineage_probe_idem_live_pub"
        receipt = self.service.publish(
            approved.analysis_id,
            requested_by="reglineage_probe_reviewer",
            idempotency_key=key,
        )
        self.assertEqual(receipt.document_urn, DOCUMENT_URN)
        self.assertTrue(receipt.read_back_verified)

        document = self.gateway.get_context_document(DOCUMENT_URN)
        self.assertEqual(document.content_hash, receipt.content_hash)
        self.assertEqual(
            set(document.related_asset_urns),
            {CUSTOMER_EVENTS_URN, CUSTOMER_FEATURES_URN},
        )
        self.assertEqual(document.custom_properties.get("review_status"), "APPROVED")

        replay = self.service.publish(
            approved.analysis_id,
            requested_by="reglineage_probe_reviewer",
            idempotency_key=key,
        )
        self.assertTrue(replay.was_duplicate)
        self.assertEqual(replay.content_hash, receipt.content_hash)

        from datetime import datetime, timezone
        from uuid import uuid4

        from reglineage.canonical import sha256_text
        from reglineage.models.workflow import PublicationRequest
        from reglineage.workflow.publication_gate import SYNTHETIC_NAMESPACE

        changed = "conflict payload for idempotency key reuse"
        conflict_request = PublicationRequest(
            request_id=f"pubreq_{uuid4().hex[:8]}",
            analysis_id=approved.analysis_id,
            analysis_version=approved.analysis_version,
            approved_analysis_hash=approved.analysis_hash,
            idempotency_key=key,
            destination_namespace=SYNTHETIC_NAMESPACE,
            document_urn=DOCUMENT_URN,
            related_asset_urns=(CUSTOMER_EVENTS_URN, CUSTOMER_FEATURES_URN),
            requested_by="reglineage_probe_reviewer",
            requested_at=datetime.now(timezone.utc),
            content_hash=sha256_text(changed),
        )
        with self.assertRaises(IdempotencyConflictError):
            self.gateway.publish_context_document(
                conflict_request,
                title="conflict",
                text=changed,
                custom_properties={"probe": "conflict"},
            )


if __name__ == "__main__":
    unittest.main()
