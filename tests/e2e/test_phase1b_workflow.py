from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from reglineage.config import Settings
from reglineage.datahub.publisher import InMemoryDataHubPublisher
from reglineage.datahub.seed import CUSTOMER_FEATURES_URN, MLMODEL_URN
from reglineage.models.workflow import AnalysisState, ClaimKind
from reglineage.workflow.service import PublicationDenied, WorkflowService
from reglineage.workflow.store import WorkflowStore
from reglineage.workflow.testing import build_demo_gateway


class Phase1BEndToEndTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = WorkflowStore(Path(self.tmp.name) / "e2e.db")
        self.gateway = build_demo_gateway()
        self.publisher = InMemoryDataHubPublisher()
        self.service = WorkflowService(
            self.store,
            self.gateway,
            self.publisher,
            Settings(),
        )

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_full_phase1b_workflow(self) -> None:
        analysis = self.service.analyze(analysis_id="reglineage_probe_analysis_e2e")
        validations = self.store.list_validations(analysis.analysis_id)
        self.assertGreaterEqual(len(validations), 2)
        self.assertFalse(validations[0].passed)
        for code in ("PAGE_MISMATCH", "EDGE_NOT_FOUND", "SHORTCUT_INFERRED"):
            self.assertIn(code, validations[0].blocking_failures)
        self.assertTrue(validations[-1].passed)

        retries = self.store.list_retries(analysis.analysis_id)
        self.assertEqual(len(retries), 1)
        feature = next(
            claim
            for claim in analysis.claims
            if claim.asset_urn == CUSTOMER_FEATURES_URN
        )
        self.assertEqual(feature.evidence.page_number if feature.evidence else None, 11)
        self.assertIsNotNone(feature.lineage_path)
        assert feature.lineage_path is not None
        self.assertEqual(len(feature.lineage_path.ordered_edges), 2)

        mlmodel = next(
            claim for claim in analysis.claims if claim.asset_urn == MLMODEL_URN
        )
        self.assertEqual(mlmodel.claim_kind, ClaimKind.CONTEXT_ONLY)

        package = self.store.get_review_package(analysis.analysis_id)
        self.assertIsNotNone(package)
        assert package is not None
        self.assertEqual(package.analysis_hash, analysis.analysis_hash)
        self.assertEqual(analysis.state, AnalysisState.AWAITING_HUMAN_REVIEW)

        with self.assertRaises(PublicationDenied) as denied:
            self.service.publish(
                analysis.analysis_id,
                requested_by="reglineage_probe_reviewer",
            )
        self.assertIn("STATE_NOT_APPROVED", denied.exception.reasons)

        approved = self.service.approve(
            analysis.analysis_id,
            reviewer_id="reglineage_probe_reviewer",
            rationale=(
                "Supported potential impact on customer_features via recorded lineage. "
                "MLModel marked context-only. Not legal advice."
            ),
        )
        self.assertEqual(approved.state, AnalysisState.APPROVED)

        receipt = self.service.publish(
            approved.analysis_id,
            requested_by="reglineage_probe_reviewer",
            idempotency_key="reglineage_probe_idem_e2e",
        )
        self.assertFalse(receipt.was_duplicate)
        self.assertTrue(receipt.read_back_verified)
        document = self.publisher.get_context_document(receipt.document_urn)
        self.assertEqual(document.content_hash, receipt.content_hash)
        self.assertIn("not legal advice", document.text.lower())
        self.assertNotIn(" is compliant", document.text.lower())
        self.assertNotIn(" is noncompliant", document.text.lower())
        self.assertIn(
            "do not declare the organization compliant or\nnoncompliant",
            document.text.lower(),
        )

        replay = self.service.publish(
            approved.analysis_id,
            requested_by="reglineage_probe_reviewer",
            idempotency_key="reglineage_probe_idem_e2e",
        )
        self.assertTrue(replay.was_duplicate)
        self.assertEqual(replay.content_hash, receipt.content_hash)

        # Editing after approval invalidates the bound approval (separate run).
        second = self.service.analyze(analysis_id="reglineage_probe_analysis_e2e_edit")
        self.service.approve(
            second.analysis_id,
            reviewer_id="reglineage_probe_reviewer",
            rationale="Second approval used only to prove invalidation on edit.",
        )

        def mutate(current):
            claims = list(current.claims)
            index = next(
                i
                for i, claim in enumerate(claims)
                if claim.asset_urn == CUSTOMER_FEATURES_URN
            )
            claim = claims[index]
            claims[index] = replace(
                claim,
                statement=claim.statement + " Post-approval edit.",
            )
            return replace(current, claims=tuple(claims))

        invalidated = self.service.invalidate_after_edit(
            second.analysis_id,
            actor="reglineage_probe_reviewer",
            mutate=mutate,
        )
        self.assertEqual(invalidated.state, AnalysisState.APPROVAL_INVALIDATED)
        with self.assertRaises(PublicationDenied):
            self.service.publish(
                second.analysis_id,
                requested_by="reglineage_probe_reviewer",
                idempotency_key="reglineage_probe_idem_e2e_edit",
            )


if __name__ == "__main__":
    unittest.main()
