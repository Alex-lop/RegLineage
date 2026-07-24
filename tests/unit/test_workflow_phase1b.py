from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from reglineage.config import Settings
from reglineage.datahub.publisher import IdempotencyConflictError, InMemoryDataHubPublisher
from reglineage.datahub.seed import CUSTOMER_FEATURES_URN, MLMODEL_URN
from reglineage.models.workflow import AnalysisState, ClaimKind
from reglineage.workflow.analysis_validation import validate_analysis
from reglineage.workflow.draft import build_flawed_draft
from reglineage.workflow.hashing import compute_analysis_hash
from reglineage.workflow.retry import MAX_RETRIES, RetryBoundExceeded, apply_bounded_retry
from reglineage.workflow.service import PublicationDenied, WorkflowService
from reglineage.workflow.states import InvalidStateTransition, assert_transition
from reglineage.workflow.store import WorkflowStore
from reglineage.workflow.testing import build_demo_gateway


class StateMachineTest(unittest.TestCase):
    def test_allowed_transition(self) -> None:
        assert_transition(AnalysisState.DRAFT, AnalysisState.VALIDATION_FAILED)

    def test_invalid_transition_fails(self) -> None:
        with self.assertRaises(InvalidStateTransition):
            assert_transition(AnalysisState.DRAFT, AnalysisState.PUBLISHED)


class AnalysisHashingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = Settings()
        self.gateway = build_demo_gateway()
        self.draft = build_flawed_draft(self.gateway, self.settings)

    def test_hash_stable_for_same_payload(self) -> None:
        again = compute_analysis_hash(
            analysis_id=self.draft.analysis_id,
            analysis_version=self.draft.analysis_version,
            source=self.draft.source,
            obligation=self.draft.obligation,
            evidence_spans=self.draft.evidence_spans,
            asset_snapshots=self.draft.asset_snapshots,
            candidate_impacts=self.draft.candidate_impacts,
            claims=self.draft.claims,
            schema_version=self.draft.schema_version,
        )
        self.assertEqual(again, self.draft.analysis_hash)

    def test_claim_change_changes_hash(self) -> None:
        altered_claims = list(self.draft.claims)
        first = altered_claims[0]
        altered_claims[0] = replace(
            first,
            statement=first.statement + " Additional review note.",
        )
        changed = compute_analysis_hash(
            analysis_id=self.draft.analysis_id,
            analysis_version=self.draft.analysis_version,
            source=self.draft.source,
            obligation=self.draft.obligation,
            evidence_spans=self.draft.evidence_spans,
            asset_snapshots=self.draft.asset_snapshots,
            candidate_impacts=self.draft.candidate_impacts,
            claims=tuple(altered_claims),
            schema_version=self.draft.schema_version,
        )
        self.assertNotEqual(changed, self.draft.analysis_hash)


class UnifiedValidationAndRetryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = Settings()
        self.gateway = build_demo_gateway()
        self.draft = build_flawed_draft(self.gateway, self.settings)

    def test_initial_draft_has_expected_blocking_failures(self) -> None:
        result = validate_analysis(
            self.draft,
            self.gateway,
            self.settings,
            attempt_number=1,
            max_retries=MAX_RETRIES,
        )
        self.assertFalse(result.attempt.passed)
        self.assertIn("PAGE_MISMATCH", result.blocking_failures)
        self.assertIn("EDGE_NOT_FOUND", result.blocking_failures)
        self.assertIn("SHORTCUT_INFERRED", result.blocking_failures)
        self.assertTrue(result.retry_permitted)
        self.assertIn("MLMODEL_CONTEXT_ONLY", result.nonblocking_requirements)

    def test_retry_repairs_citation_and_path(self) -> None:
        first = validate_analysis(
            self.draft,
            self.gateway,
            self.settings,
            attempt_number=1,
            max_retries=MAX_RETRIES,
        )
        repaired, record = apply_bounded_retry(
            self.draft,
            self.gateway,
            self.settings,
            reason_codes=first.blocking_failures,
            retry_number=1,
        )
        self.assertEqual(record.retry_number, 1)
        feature = next(
            claim
            for claim in repaired.claims
            if claim.asset_urn == CUSTOMER_FEATURES_URN
        )
        self.assertIsNotNone(feature.evidence)
        assert feature.evidence is not None
        self.assertEqual(feature.evidence.page_number, 11)
        self.assertIsNotNone(feature.lineage_path)
        assert feature.lineage_path is not None
        self.assertEqual(len(feature.lineage_path.ordered_edges), 2)
        second = validate_analysis(
            repaired,
            self.gateway,
            self.settings,
            attempt_number=2,
            max_retries=MAX_RETRIES,
        )
        self.assertTrue(second.attempt.passed, second.blocking_failures)
        self.assertFalse(second.retry_permitted)

    def test_retry_bound_is_one(self) -> None:
        with self.assertRaises(RetryBoundExceeded):
            apply_bounded_retry(
                self.draft,
                self.gateway,
                self.settings,
                reason_codes=("PAGE_MISMATCH",),
                retry_number=2,
            )


class WorkflowPersistenceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "workflow.db"
        self.store = WorkflowStore(self.db)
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

    def test_analyze_freezes_review_package(self) -> None:
        analysis = self.service.analyze(analysis_id="reglineage_probe_analysis_unit1")
        self.assertEqual(analysis.state, AnalysisState.AWAITING_HUMAN_REVIEW)
        package = self.store.get_review_package(analysis.analysis_id)
        self.assertIsNotNone(package)
        assert package is not None
        self.assertEqual(package.analysis_hash, analysis.analysis_hash)
        self.assertEqual(package.mlmodel_disposition, ClaimKind.CONTEXT_ONLY.value)

    def test_pre_approval_publication_denied(self) -> None:
        analysis = self.service.analyze(analysis_id="reglineage_probe_analysis_unit2")
        with self.assertRaises(PublicationDenied) as ctx:
            self.service.publish(
                analysis.analysis_id,
                requested_by="reglineage_probe_reviewer",
            )
        self.assertIn("STATE_NOT_APPROVED", ctx.exception.reasons)

    def test_approval_publication_and_idempotency(self) -> None:
        analysis = self.service.analyze(analysis_id="reglineage_probe_analysis_unit3")
        approved = self.service.approve(
            analysis.analysis_id,
            reviewer_id="reglineage_probe_reviewer",
            rationale=(
                "Potential impact on customer_features is supported by the recorded "
                "path. MLModel remains context-only. Requires qualified human review."
            ),
        )
        self.assertEqual(approved.state, AnalysisState.APPROVED)
        first = self.service.publish(
            approved.analysis_id,
            requested_by="reglineage_probe_reviewer",
            idempotency_key="reglineage_probe_idem_unit3",
        )
        self.assertFalse(first.was_duplicate)
        self.assertTrue(first.read_back_verified)
        second = self.service.publish(
            approved.analysis_id,
            requested_by="reglineage_probe_reviewer",
            idempotency_key="reglineage_probe_idem_unit3",
        )
        self.assertTrue(second.was_duplicate)
        self.assertEqual(second.document_urn, first.document_urn)
        self.assertEqual(second.content_hash, first.content_hash)

        from datetime import datetime, timezone
        from uuid import uuid4

        from reglineage.canonical import sha256_text
        from reglineage.models.workflow import PublicationRequest

        changed_text = "deliberately different payload"
        bad_request = PublicationRequest(
            request_id=f"pubreq_{uuid4().hex[:8]}",
            analysis_id=approved.analysis_id,
            analysis_version=approved.analysis_version,
            approved_analysis_hash=approved.analysis_hash,
            idempotency_key="reglineage_probe_idem_unit3",
            destination_namespace="reglineage_probe_",
            document_urn=first.document_urn,
            related_asset_urns=first.related_asset_urns,
            requested_by="reglineage_probe_reviewer",
            requested_at=datetime.now(timezone.utc),
            content_hash=sha256_text(changed_text),
        )
        with self.assertRaises(IdempotencyConflictError):
            self.publisher.publish_context_document(
                bad_request,
                title="changed",
                text=changed_text,
                custom_properties={},
            )

    def test_edit_after_approval_invalidates(self) -> None:
        analysis = self.service.analyze(analysis_id="reglineage_probe_analysis_unit4")
        self.service.approve(
            analysis.analysis_id,
            reviewer_id="reglineage_probe_reviewer",
            rationale="Approve supported potential impact for review publication.",
        )

        def mutate(current):
            claims = list(current.claims)
            feature_index = next(
                index
                for index, claim in enumerate(claims)
                if claim.asset_urn == CUSTOMER_FEATURES_URN
            )
            feature = claims[feature_index]
            claims[feature_index] = replace(
                feature,
                statement=feature.statement + " Edited after approval.",
            )
            return replace(current, claims=tuple(claims))

        updated = self.service.invalidate_after_edit(
            analysis.analysis_id,
            actor="reglineage_probe_reviewer",
            mutate=mutate,
        )
        self.assertEqual(updated.state, AnalysisState.APPROVAL_INVALIDATED)
        self.assertIsNone(self.store.get_approval(analysis.analysis_id))
        with self.assertRaises(PublicationDenied):
            self.service.publish(
                analysis.analysis_id,
                requested_by="reglineage_probe_reviewer",
            )

    def test_audit_events_are_ordered_and_chained(self) -> None:
        analysis = self.service.analyze(analysis_id="reglineage_probe_analysis_unit5")
        events = self.store.list_audit(analysis.analysis_id)
        self.assertGreaterEqual(len(events), 4)
        self.assertIsNone(events[0].previous_event_hash)
        for previous, current in zip(events, events[1:]):
            self.assertEqual(current.previous_event_hash, previous.event_hash)
        types = [event.event_type for event in events]
        self.assertIn("VALIDATION_FAILED", types)
        self.assertIn("RETRY_STARTED", types)
        self.assertIn("MACHINE_VALIDATED", types)
        self.assertIn("REVIEW_PACKAGE_FROZEN", types)
        mlmodel = next(
            claim for claim in analysis.claims if claim.asset_urn == MLMODEL_URN
        )
        self.assertEqual(mlmodel.claim_kind, ClaimKind.CONTEXT_ONLY)


if __name__ == "__main__":
    unittest.main()
