from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from reglineage.analytics.fixtures import (
    BIOMETRIC_SUMMARIES_URN,
    CUSTOMER_PROFILES_URN,
    FIXTURE_TIME,
    WORKOUT_SESSIONS_URN,
    build_metadata_gateway,
    build_permission_state,
    build_policy_resolution,
    build_purpose_contract,
    build_requested_fields,
    build_requested_joins,
)
from reglineage.analytics.lifecycle import (
    InvalidAnalyticsTransition,
    approve_plan,
    approve_result,
    assert_analytics_transition,
    plan_approval_is_current,
    result_approval_is_current,
)
from reglineage.analytics.models import (
    AggregateOutput,
    AnalysisManifest,
    AnalysisPlan,
    AnalyticsState,
    DataUsePassport,
    InsightFinding,
    ProcessingMode,
    PurposeContract,
    ReasonCode,
    RequestedField,
    RequestedJoin,
    with_canonical_hash,
)
from reglineage.analytics.policy import evaluate_policy
from reglineage.analytics.store import AnalyticsStore
from reglineage.analytics.service import AnalyticsWorkflowService
from reglineage.analytics.validation import validate_manifest
from reglineage.canonical import canonical_data, canonical_sha256
from reglineage.datahub.analytics_gateway import (
    InMemoryAnalyticsMetadataGateway,
    UnverifiedLiveAnalyticsMetadataGateway,
)

REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"


def valid_gate(**overrides):
    values = {
        "purpose": build_purpose_contract(),
        "permission_state": build_permission_state(),
        "requested_fields": build_requested_fields(),
        "requested_joins": build_requested_joins(),
        "metadata": build_metadata_gateway(),
        "evaluated_at": FIXTURE_TIME,
    }
    values.update(overrides)
    return evaluate_policy(**values)


def build_manifest(
    plan: AnalysisPlan,
    *,
    concrete_fields: tuple[str, ...] | None = None,
    outputs: tuple[AggregateOutput, ...] | None = None,
    findings: tuple[InsightFinding, ...] | None = None,
    approved_plan_hash: str | None = None,
) -> AnalysisManifest:
    field_ids = tuple(
        f"{decision.asset_urn}#{decision.field_path}"
        for decision in plan.field_decisions
    )
    aggregate_outputs = outputs or (
        AggregateOutput(
            "cohort:standard:moderate",
            "standard tier / moderate plan difficulty",
            42,
            (("week_2_abandonment_rate", "0.31"),),
            False,
        ),
    )
    insight_findings = findings or (
        InsightFinding(
            "finding:week2:difficulty",
            "standard tier / moderate plan difficulty",
            "week_2_abandonment_rate",
            "0.31",
            "Test a gentler week-two progression for this cohort.",
            ("Synthetic data", "Association does not establish causation"),
            ("medical diagnosis", "individual health conclusion"),
            "deterministic aggregate",
            ("cohort:standard:moderate", plan.plan_hash),
        ),
    )
    return with_canonical_hash(
        AnalysisManifest,
        manifest_id="manifest:fitness-retention-2026-07",
        version=1,
        approved_plan_hash=approved_plan_hash or plan.plan_hash,
        purpose_hash=plan.purpose_contract.purpose_hash,
        permission_snapshot_hash=plan.permission_snapshot_hash,
        concrete_assets=plan.approved_datasets,
        concrete_fields=concrete_fields or field_ids,
        executed_join_ids=tuple(
            decision.join.join_id for decision in plan.join_decisions
        ),
        transformations_applied=plan.required_transformations,
        query_hash=canonical_sha256(
            {"query_template": "approved-week-2-cohort-query-v1"}
        ),
        runtime_identifier="deferred-execution-contract-v1",
        metadata_snapshot_hashes=plan.metadata_snapshot_hashes,
        aggregate_outputs=aggregate_outputs,
        findings=insight_findings,
        suppressed_output_ids=tuple(
            output.output_id for output in aggregate_outputs if output.suppressed
        ),
        quality_observations=("All fixture inputs quality >= 0.80",),
        reviewer_decision_ids=(),
        created_at=FIXTURE_TIME + timedelta(hours=1),
        expires_at=plan.expires_at,
    )


class AnalyticsContractTest(unittest.TestCase):
    def test_hashes_are_reproducible_and_changes_are_visible(self):
        first = build_purpose_contract()
        second = build_purpose_contract()
        changed = build_purpose_contract(
            business_question="Which approved cohorts abandon during week two?"
        )
        self.assertEqual(first, second)
        self.assertEqual(first.purpose_hash, second.purpose_hash)
        self.assertNotEqual(first.purpose_hash, changed.purpose_hash)

    def test_invalid_contract_hash_is_rejected(self):
        purpose = build_purpose_contract()
        with self.assertRaisesRegex(ValueError, "does not match"):
            PurposeContract(
                **{
                    **canonical_data(purpose),
                    "created_at": purpose.created_at,
                    "expires_at": purpose.expires_at,
                    "purpose_hash": "0" * 64,
                }
            )

    def test_passports_are_field_level_and_immutable(self):
        passport = build_metadata_gateway().get_field_passport(
            CUSTOMER_PROFILES_URN, "email"
        )
        self.assertIsInstance(passport, DataUsePassport)
        self.assertIn("direct_identifier", passport.classifications)
        with self.assertRaises(Exception):
            passport.field_path = "changed"

    def test_plan_and_manifest_have_independent_hashes(self):
        plan = valid_gate().plan
        manifest = build_manifest(plan)
        self.assertNotEqual(plan.plan_hash, manifest.manifest_hash)
        self.assertEqual(manifest.approved_plan_hash, plan.plan_hash)


class DeterministicPolicyGateTest(unittest.TestCase):
    def test_valid_product_improvement_purpose_produces_plan(self):
        result = valid_gate()
        self.assertTrue(result.approved)
        self.assertEqual(len(result.plan.approved_datasets), 4)
        self.assertEqual(result.plan.minimum_cohort_size, 20)

    def test_email_is_tokenized_and_never_raw(self):
        result = valid_gate()
        email = next(
            item for item in result.field_decisions if item.field_path == "email"
        )
        self.assertEqual(email.mode, ProcessingMode.ALLOW_TOKENIZED)
        self.assertIn(
            ReasonCode.DIRECT_IDENTIFIER_TOKENIZATION_REQUIRED,
            email.reason_codes,
        )
        self.assertNotIn(
            f"{CUSTOMER_PROFILES_URN}#email", result.plan.model_visible_outputs
        )

    def test_raw_biometrics_are_secure_compute_only(self):
        result = valid_gate()
        heart_rate = next(
            item
            for item in result.field_decisions
            if item.field_path == "resting_heart_rate"
        )
        self.assertEqual(
            heart_rate.mode, ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY
        )
        self.assertIn(
            f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate",
            result.plan.secure_compute_only_inputs,
        )

    def test_missing_biometric_permission_blocks_plan(self):
        result = valid_gate(permission_state=build_permission_state(
            biometric_allowed=False
        ))
        self.assertFalse(result.approved)
        self.assertTrue(
            any(item.code == ReasonCode.CONSENT_MISSING for item in result.rejections)
        )

    def test_unauthorized_field_is_rejected_before_execution(self):
        fields = (*build_requested_fields(), RequestedField(
            CUSTOMER_PROFILES_URN, "advertising_segment"
        ))
        result = valid_gate(requested_fields=fields)
        self.assertFalse(result.approved)
        self.assertIn(ReasonCode.POLICY_FIELD_DENIED,
                      {item.code for item in result.rejections})

    def test_allowed_field_does_not_authorize_join(self):
        join = RequestedJoin(
            "email_to_workouts",
            CUSTOMER_PROFILES_URN,
            WORKOUT_SESSIONS_URN,
            "email",
            "customer_id",
            "ONE_TO_MANY",
            True,
        )
        result = valid_gate(requested_joins=(join,))
        self.assertFalse(result.approved)
        self.assertEqual(result.join_decisions[0].mode, ProcessingMode.DENY)
        self.assertIn(
            ReasonCode.JOIN_NOT_AUTHORIZED,
            result.join_decisions[0].reason_codes,
        )

    def test_missing_join_metadata_fails_closed(self):
        join = replace(build_requested_joins()[0], right_key="unknown_key")
        result = valid_gate(requested_joins=(join,))
        self.assertFalse(result.approved)
        self.assertIn(ReasonCode.JOIN_METADATA_MISSING,
                      {item.code for item in result.rejections})

    def test_unverified_live_capabilities_fail_closed(self):
        result = valid_gate(metadata=UnverifiedLiveAnalyticsMetadataGateway())
        self.assertFalse(result.approved)
        self.assertEqual(result.rejections[0].code, ReasonCode.METADATA_MISSING)

    def test_low_quality_metadata_fails_closed(self):
        passports = list(
            build_metadata_gateway()._passports.values()  # deterministic test fake
        )
        source = passports[0]
        values = {
            field: getattr(source, field)
            for field in source.__slots__
            if field != "metadata_snapshot_hash"
        }
        values["quality_score"] = 0.20
        passports[0] = with_canonical_hash(DataUsePassport, **values)
        result = valid_gate(
            metadata=InMemoryAnalyticsMetadataGateway(tuple(passports))
        )
        self.assertFalse(result.approved)
        self.assertIn(ReasonCode.QUALITY_BELOW_THRESHOLD,
                      {code for item in result.field_decisions
                       for code in item.reason_codes})


class LifecycleAndManifestTest(unittest.TestCase):
    def setUp(self):
        self.purpose = build_purpose_contract()
        self.permission = build_permission_state()
        self.plan = valid_gate(
            purpose=self.purpose, permission_state=self.permission
        ).plan
        self.approval = approve_plan(
            analysis_id="analytics:fitness-retention",
            plan=self.plan,
            reviewer_id=REVIEWER,
            rationale="Purpose, transformations, and cohort controls reviewed.",
            current_policy_evidence=self.plan.policy_evidence,
            approved_at=FIXTURE_TIME + timedelta(minutes=5),
        )

    def test_lifecycle_has_distinct_approval_boundaries(self):
        assert_analytics_transition(
            AnalyticsState.PLAN_AWAITING_REVIEW, AnalyticsState.PLAN_APPROVED
        )
        assert_analytics_transition(
            AnalyticsState.RESULT_AWAITING_REVIEW, AnalyticsState.RESULT_APPROVED
        )
        with self.assertRaises(InvalidAnalyticsTransition):
            assert_analytics_transition(
                AnalyticsState.PLAN_APPROVED, AnalyticsState.EXECUTED
            )

    def test_metadata_drift_invalidates_plan_approval(self):
        self.assertTrue(
            plan_approval_is_current(
                self.approval,
                plan=self.plan,
                purpose=self.purpose,
                permission_state=self.permission,
                current_metadata_hashes=self.plan.metadata_snapshot_hashes,
                current_policy_evidence=self.plan.policy_evidence,
            )
        )
        self.assertFalse(
            plan_approval_is_current(
                self.approval,
                plan=self.plan,
                purpose=self.purpose,
                permission_state=self.permission,
                current_metadata_hashes=(*self.plan.metadata_snapshot_hashes, "f" * 64),
                current_policy_evidence=self.plan.policy_evidence,
            )
        )

    def test_changed_purpose_or_permission_invalidates_plan_approval(self):
        changed_purpose = build_purpose_contract(
            business_question="Changed question requiring renewed approval"
        )
        self.assertFalse(
            plan_approval_is_current(
                self.approval,
                plan=self.plan,
                purpose=changed_purpose,
                permission_state=self.permission,
                current_metadata_hashes=self.plan.metadata_snapshot_hashes,
                current_policy_evidence=self.plan.policy_evidence,
            )
        )
        changed_permission = build_permission_state(biometric_allowed=False)
        self.assertFalse(
            plan_approval_is_current(
                self.approval,
                plan=self.plan,
                purpose=self.purpose,
                permission_state=changed_permission,
                current_metadata_hashes=self.plan.metadata_snapshot_hashes,
                current_policy_evidence=self.plan.policy_evidence,
            )
        )

    def test_field_outside_plan_fails_manifest_validation(self):
        manifest = build_manifest(
            self.plan,
            concrete_fields=("urn:li:dataset:unknown#secret",),
        )
        self.assertIn("UNAPPROVED_FIELD_EXECUTED",
                      validate_manifest(self.plan, manifest))

    def test_small_cohort_must_be_suppressed(self):
        output = AggregateOutput(
            "small", "tiny cohort", 3, (("rate", "0.5"),), False
        )
        manifest = build_manifest(self.plan, outputs=(output,))
        self.assertIn("SMALL_COHORT_NOT_SUPPRESSED",
                      validate_manifest(self.plan, manifest))
        suppressed = AggregateOutput("small", "tiny cohort", 3, (), True)
        valid = build_manifest(self.plan, outputs=(suppressed,))
        self.assertNotIn("SMALL_COHORT_NOT_SUPPRESSED",
                         validate_manifest(self.plan, valid))

    def test_raw_email_is_rejected_from_visible_output(self):
        finding = InsightFinding(
            "leak", "alex@example.com", "rate", "0.5", "Do something",
            ("Synthetic",), ("medical diagnosis",), "invalid",
            ("fixture",),
        )
        manifest = build_manifest(self.plan, findings=(finding,))
        self.assertIn("RAW_EMAIL_IN_VISIBLE_OUTPUT",
                      validate_manifest(self.plan, manifest))

    def test_result_approval_is_bound_to_manifest_hash(self):
        manifest = build_manifest(self.plan)
        approval = approve_result(
            analysis_id="analytics:fitness-retention",
            plan=self.plan,
            manifest=manifest,
            reviewer_id=REVIEWER,
            rationale="Aggregate result and limitations reviewed.",
            current_policy_evidence=self.plan.policy_evidence,
            approved_at=FIXTURE_TIME + timedelta(hours=2),
        )
        self.assertTrue(
            result_approval_is_current(
                approval, manifest, self.plan, self.plan.policy_evidence
            )
        )
        changed = build_manifest(
            self.plan,
            findings=(
                replace(manifest.findings[0], recommendation="Different recommendation"),
            ),
        )
        self.assertFalse(
            result_approval_is_current(
                approval, changed, self.plan, self.plan.policy_evidence
            )
        )


class AnalyticsPersistenceTest(unittest.TestCase):
    def test_additive_records_and_audit_chain(self):
        plan = valid_gate().plan
        manifest = build_manifest(plan)
        with tempfile.TemporaryDirectory() as directory:
            store = AnalyticsStore(Path(directory) / "analytics.db")
            store.save_purpose(plan.purpose_contract)
            store.save_plan(plan)
            store.save_manifest(manifest)
            first = store.append_audit(
                analysis_id="analytics:fitness-retention",
                event_type="PURPOSE_CREATED",
                actor="Product Analytics",
                output_hash=plan.purpose_contract.purpose_hash,
                now=FIXTURE_TIME,
            )
            second = store.append_audit(
                analysis_id="analytics:fitness-retention",
                event_type="PLAN_CREATED",
                actor="policy-gate",
                input_hash=plan.purpose_contract.purpose_hash,
                output_hash=plan.plan_hash,
                now=FIXTURE_TIME + timedelta(seconds=1),
            )
            self.assertEqual(second.previous_event_hash, first.event_hash)
            self.assertEqual(
                store.load_payload("analytics_plans", "plan_id", plan.plan_id)[
                    "plan_hash"
                ],
                plan.plan_hash,
            )
            self.assertEqual(len(store.list_audit("analytics:fitness-retention")), 2)
            store.close()

    def test_service_enforces_both_review_gates_and_audits_events(self):
        purpose = build_purpose_contract()
        permission = build_permission_state()
        with tempfile.TemporaryDirectory() as directory:
            store = AnalyticsStore(Path(directory) / "analytics-service.db")
            service = AnalyticsWorkflowService(store)
            run = service.create(purpose, now=FIXTURE_TIME)
            run, result = service.evaluate(
                run,
                purpose=purpose,
                permission_state=permission,
                requested_fields=build_requested_fields(),
                requested_joins=build_requested_joins(),
                metadata=build_metadata_gateway(),
                policy_resolution=build_policy_resolution(),
                now=FIXTURE_TIME,
            )
            self.assertEqual(run.state, AnalyticsState.PLAN_AWAITING_REVIEW)
            run, plan_approval = service.approve_plan(
                run,
                result.plan,
                reviewer_id=REVIEWER,
                rationale="Plan reviewed.",
                current_policy_evidence=result.plan.policy_evidence,
                now=FIXTURE_TIME + timedelta(minutes=1),
            )
            run = service.authorize_execution(
                run,
                approval=plan_approval,
                plan=result.plan,
                purpose=purpose,
                permission_state=permission,
                current_metadata_hashes=result.plan.metadata_snapshot_hashes,
                current_policy_evidence=result.plan.policy_evidence,
                now=FIXTURE_TIME + timedelta(minutes=2),
            )
            self.assertEqual(run.state, AnalyticsState.READY_FOR_EXECUTION)
            manifest = build_manifest(result.plan)
            run = service.record_manifest(
                run,
                plan=result.plan,
                manifest=manifest,
                now=FIXTURE_TIME + timedelta(minutes=3),
            )
            self.assertEqual(run.state, AnalyticsState.RESULT_AWAITING_REVIEW)
            run, result_approval = service.approve_result(
                run,
                plan=result.plan,
                manifest=manifest,
                reviewer_id=REVIEWER,
                rationale="Aggregate result reviewed.",
                current_policy_evidence=result.plan.policy_evidence,
                now=FIXTURE_TIME + timedelta(minutes=4),
            )
            self.assertEqual(run.state, AnalyticsState.RESULT_APPROVED)
            self.assertEqual(result_approval.bound_hash, manifest.manifest_hash)
            events = store.list_audit(run.analysis_id)
            self.assertEqual(
                [item["event_type"] for item in events],
                [
                    "PURPOSE_CREATED",
                    "PLAN_CREATED",
                    "PLAN_APPROVED",
                    "EXECUTION_AUTHORIZED",
                    "EXECUTION_MANIFEST_CREATED",
                    "RESULT_APPROVED",
                ],
            )
            store.close()


if __name__ == "__main__":
    unittest.main()
