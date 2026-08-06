from __future__ import annotations

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from reglineage.analytics.fixtures import (
    FIXTURE_TIME,
    INPUT_URNS,
    JURISDICTION,
    PURPOSE,
    build_requested_fields,
    build_metadata_gateway,
    build_permission_state,
    build_purpose_contract,
    build_requested_joins,
)
from reglineage.analytics.policy_contract import (
    PolicyResolutionCode,
    resolve_policy_documents,
    snapshot_context_document,
)
from reglineage.canonical import canonical_json, canonical_sha256, sha256_text
from reglineage.datahub.context_fixtures import (
    DATA_USE_POLICY_DOCUMENT_URN,
    REGULATORY_IMPACT_DOCUMENT_URN,
    build_approved_context_documents,
)

DIMENSIONS = (
    "plan_difficulty",
    "workout_frequency_band",
    "subscription_tier",
    "recovery_trend_band",
)


def _resolve(documents):
    return resolve_policy_documents(
        documents,
        jurisdiction=JURISDICTION,
        purpose=PURPOSE,
        requested_dataset_urns=INPUT_URNS,
        requested_fields=tuple(item.identity for item in build_requested_fields()),
        requested_dimensions=DIMENSIONS,
        requested_output_class="AGGREGATE_ONLY",
        now=FIXTURE_TIME,
    )


def _rewrite_policy(document, mutate) -> None:
    body = json.loads(str(document["text"]))
    mutate(body)
    body["contract_hash"] = canonical_sha256(
        {name: value for name, value in body.items() if name != "contract_hash"}
    )
    text = canonical_json(body)
    document["text"] = text
    document["related_asset_urns"] = tuple(body["covered_dataset_urns"])
    custom = document["custom_properties"]
    custom.update(
        {
            "reglineage_artifact_hash": sha256_text(text),
            "reglineage_policy_id": body["policy_id"],
            "reglineage_policy_version": str(body["version"]),
            "reglineage_policy_status": body["status"],
            "reglineage_contract_hash": body["contract_hash"],
            "reglineage_jurisdiction": body["jurisdiction"],
            "reglineage_effective_at": body["effective_at"],
            "reglineage_expires_at": body["expires_at"],
        }
    )


def _codes(result) -> set[PolicyResolutionCode]:
    return {item.code for item in result.failures}


class PolicyContractResolutionTest(unittest.TestCase):
    def test_zero_and_non_authorizing_documents_fail_closed(self):
        self.assertEqual(
            _codes(_resolve({})),
            {PolicyResolutionCode.POLICY_DOCUMENTS_MISSING},
        )
        documents = build_approved_context_documents()
        documents.pop(DATA_USE_POLICY_DOCUMENT_URN)
        self.assertEqual(
            _codes(_resolve(documents)),
            {PolicyResolutionCode.NON_AUTHORIZING_DOCUMENTS_ONLY},
        )

    def test_workflow_and_demo_callers_cannot_bypass_zero_policy(self):
        from reglineage.analytics.demo import run_analytics_demo
        from reglineage.analytics.service import AnalyticsWorkflowService
        from reglineage.analytics.store import AnalyticsStore

        resolution = _resolve({})
        with tempfile.TemporaryDirectory() as tmp:
            store = AnalyticsStore(Path(tmp) / "workflow.db")
            try:
                workflow = AnalyticsWorkflowService(store)
                purpose = build_purpose_contract()
                run = workflow.create(purpose, now=FIXTURE_TIME)
                run, gate = workflow.evaluate(
                    run,
                    purpose=purpose,
                    permission_state=build_permission_state(),
                    requested_fields=build_requested_fields(),
                    requested_joins=build_requested_joins(),
                    metadata=build_metadata_gateway(),
                    policy_resolution=resolution,
                    now=FIXTURE_TIME,
                )
                self.assertEqual(run.state.value, "PLAN_REJECTED")
                self.assertIsNone(gate.plan)
                self.assertIn(
                    PolicyResolutionCode.POLICY_DOCUMENTS_MISSING,
                    _codes(resolution),
                )
            finally:
                store.close()

            with patch(
                "reglineage.analytics.demo.build_policy_resolution",
                return_value=resolution,
            ), self.assertRaisesRegex(RuntimeError, "governed analysis was rejected"):
                run_analytics_demo(
                    db_path=Path(tmp) / "demo.db",
                    tokenization_key=b"x" * 32,
                    now=FIXTURE_TIME,
                )

    def test_malformed_or_inconsistent_relevant_document_blocks_resolution(self):
        documents = build_approved_context_documents()
        documents["urn:li:document:broken"] = {
            "title": "broken data use policy"
        }
        self.assertEqual(
            _codes(_resolve(documents)),
            {PolicyResolutionCode.MALFORMED_RELEVANT_DOCUMENT},
        )

        documents = build_approved_context_documents()
        documents[DATA_USE_POLICY_DOCUMENT_URN]["custom_properties"][
            "reglineage_policy_version"
        ] = "99"
        self.assertEqual(
            _codes(_resolve(documents)),
            {PolicyResolutionCode.MALFORMED_RELEVANT_DOCUMENT},
        )

    def test_policy_lifecycle_and_jurisdiction_codes_are_stable(self):
        cases = (
            (
                PolicyResolutionCode.POLICY_UNPUBLISHED,
                lambda document: document.update(status="DRAFT"),
            ),
            (
                PolicyResolutionCode.POLICY_NOT_APPROVED,
                lambda document: document["custom_properties"].update(
                    reglineage_approval_status="PENDING"
                ),
            ),
            (
                PolicyResolutionCode.POLICY_INACTIVE,
                lambda document: _rewrite_policy(
                    document, lambda body: body.update(status="INACTIVE")
                ),
            ),
            (
                PolicyResolutionCode.POLICY_NOT_EFFECTIVE,
                lambda document: _rewrite_policy(
                    document,
                    lambda body: body.update(
                        effective_at="2026-08-01T00:00:00Z",
                        expires_at="2027-01-01T00:00:00Z",
                    ),
                ),
            ),
            (
                PolicyResolutionCode.POLICY_EXPIRED,
                lambda document: _rewrite_policy(
                    document,
                    lambda body: body.update(
                        effective_at="2025-01-01T00:00:00Z",
                        expires_at="2026-01-01T00:00:00Z",
                    ),
                ),
            ),
            (
                PolicyResolutionCode.POLICY_JURISDICTION_MISMATCH,
                lambda document: _rewrite_policy(
                    document, lambda body: body.update(jurisdiction="US-NV")
                ),
            ),
        )
        for expected, mutate in cases:
            with self.subTest(expected=expected):
                documents = build_approved_context_documents()
                mutate(documents[DATA_USE_POLICY_DOCUMENT_URN])
                self.assertIn(expected, _codes(_resolve(documents)))

    def test_policy_scope_and_reviewer_codes_are_stable(self):
        cases = (
            (
                PolicyResolutionCode.POLICY_ASSETS_MISSING,
                lambda body: body.update(covered_dataset_urns=list(INPUT_URNS[:-1])),
            ),
            (
                PolicyResolutionCode.POLICY_PURPOSE_DENIED,
                lambda body: body.update(authorized_purposes=["advertising"]),
            ),
            (
                PolicyResolutionCode.POLICY_OUTPUT_DENIED,
                lambda body: body.update(allowed_output_classes=["ROW_LEVEL"]),
            ),
            (
                PolicyResolutionCode.POLICY_FIELD_DENIED,
                lambda body: body.update(allowed_fields=body["allowed_fields"][:-1]),
            ),
            (
                PolicyResolutionCode.POLICY_DIMENSION_DENIED,
                lambda body: body.update(
                    allowed_dimensions=body["allowed_dimensions"][:-1]
                ),
            ),
            (
                PolicyResolutionCode.POLICY_REVIEWERS_MISSING,
                lambda body: body["result_review"].update(
                    allowed_principal_urns=[]
                ),
            ),
        )
        for expected, mutate in cases:
            with self.subTest(expected=expected):
                documents = build_approved_context_documents()
                _rewrite_policy(documents[DATA_USE_POLICY_DOCUMENT_URN], mutate)
                self.assertIn(expected, _codes(_resolve(documents)))

    def test_regulatory_evidence_can_only_restrict(self):
        for disposition, expected in (
            ("REVIEW_REQUIRED", PolicyResolutionCode.REGULATORY_REVIEW_REQUIRED),
            (
                "POLICY_REPLACEMENT_REQUIRED",
                PolicyResolutionCode.POLICY_REPLACEMENT_REQUIRED,
            ),
        ):
            with self.subTest(disposition=disposition):
                documents = build_approved_context_documents()
                regulatory = documents[REGULATORY_IMPACT_DOCUMENT_URN]
                regulatory["custom_properties"][
                    "reglineage_regulatory_disposition"
                ] = disposition
                snapshot = snapshot_context_document(
                    REGULATORY_IMPACT_DOCUMENT_URN, regulatory
                )
                _rewrite_policy(
                    documents[DATA_USE_POLICY_DOCUMENT_URN],
                    lambda body: body["regulatory_evidence"][0].update(
                        expected_snapshot_hash=snapshot.snapshot_hash
                    ),
                )
                self.assertIn(expected, _codes(_resolve(documents)))

        documents = build_approved_context_documents()
        documents[REGULATORY_IMPACT_DOCUMENT_URN]["custom_properties"][
            "reglineage_source_hash"
        ] = "changed"
        self.assertIn(
            PolicyResolutionCode.REGULATORY_EVIDENCE_HASH_MISMATCH,
            _codes(_resolve(documents)),
        )

    def test_exactly_one_applicable_policy_and_history_changes_fingerprint(self):
        documents = build_approved_context_documents()
        duplicate = deepcopy(documents[DATA_USE_POLICY_DOCUMENT_URN])
        documents["urn:li:document:second_active_policy"] = duplicate
        self.assertEqual(
            _codes(_resolve(documents)),
            {PolicyResolutionCode.MULTIPLE_APPLICABLE_POLICIES},
        )

        baseline = _resolve(build_approved_context_documents())
        documents = build_approved_context_documents()
        historical = deepcopy(documents[DATA_USE_POLICY_DOCUMENT_URN])
        _rewrite_policy(
            historical,
            lambda body: body.update(version=2, status="INACTIVE"),
        )
        documents["urn:li:document:historical_policy_v2"] = historical
        current = _resolve(documents)
        self.assertTrue(current.authorized)
        self.assertNotEqual(
            current.resolution_set_fingerprint,
            baseline.resolution_set_fingerprint,
        )


if __name__ == "__main__":
    unittest.main()
