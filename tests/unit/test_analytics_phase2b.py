from __future__ import annotations

import hashlib
import tempfile
import unittest
from dataclasses import fields, replace
from datetime import timedelta
from pathlib import Path

from reglineage.analytics.compiler import (
    PlanCompilationError,
    compile_plan,
    fitness_analysis_spec,
)
from reglineage.analytics.duckdb_engine import DuckDBAnalyticsEngine
from reglineage.analytics.execution_service import (
    ExecutionAuthorizationError,
    GovernedExecutionService,
)
from reglineage.analytics.fixtures import (
    FIXTURE_TIME,
    build_metadata_gateway,
    build_permission_state,
    build_policy_resolution,
    build_purpose_contract,
    build_requested_fields,
    build_requested_joins,
)
from reglineage.analytics.lifecycle import result_approval_is_current
from reglineage.analytics.models import (
    AnalysisManifest,
    AnalyticsState,
    ProcessingMode,
    with_canonical_hash,
)
from reglineage.analytics.policy import evaluate_policy
from reglineage.analytics.publication import build_publication_payload
from reglineage.analytics.service import AnalyticsWorkflowService
from reglineage.analytics.store import AnalyticsStore
from reglineage.analytics.synthetic_data import (
    RAW_BIOMETRIC_SENTINEL,
    RAW_EMAIL_SENTINEL,
    build_synthetic_sources,
    source_snapshots,
)
from reglineage.analytics.tokenization import IdentityTokenizer
from reglineage.analytics.validation import validate_manifest
from reglineage.canonical import canonical_json

REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"
TEST_KEY = hashlib.sha256(b"reglineage-phase-2b-test-configuration").digest()


def _rehash_manifest(manifest: AnalysisManifest, **changes: object) -> AnalysisManifest:
    values = {
        field.name: getattr(manifest, field.name)
        for field in fields(manifest)
        if field.name != "manifest_hash"
    }
    values.update(changes)
    return with_canonical_hash(AnalysisManifest, **values)


class Phase2BTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AnalyticsStore(Path(self.tmp.name) / "phase2b.db")
        self.workflow = AnalyticsWorkflowService(self.store)
        self.execution = GovernedExecutionService(
            self.store, DuckDBAnalyticsEngine()
        )
        self.purpose = build_purpose_contract()
        self.permission = build_permission_state()
        self.sources = build_synthetic_sources()
        self.run = self.workflow.create(self.purpose, now=FIXTURE_TIME)
        self.policy_resolution = build_policy_resolution()
        self.run, gate = self.workflow.evaluate(
            self.run,
            purpose=self.purpose,
            permission_state=self.permission,
            requested_fields=build_requested_fields(),
            requested_joins=build_requested_joins(),
            metadata=build_metadata_gateway(),
            policy_resolution=self.policy_resolution,
            now=FIXTURE_TIME,
        )
        self.plan = gate.plan
        self.run, self.plan_approval = self.workflow.approve_plan(
            self.run,
            self.plan,
            reviewer_id=REVIEWER,
            rationale="Phase 2B deterministic test approval.",
            current_policy_evidence=self.plan.policy_evidence,
            now=FIXTURE_TIME,
        )

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def execute(self):
        return self.execution.execute(
            self.run,
            plan=self.plan,
            purpose=self.purpose,
            permission_state=self.permission,
            current_metadata_hashes=self.plan.metadata_snapshot_hashes,
            current_policy_evidence=self.plan.policy_evidence,
            plan_approval=self.plan_approval,
            sources=self.sources,
            tokenization_key=TEST_KEY,
            approved_source_snapshots=source_snapshots(self.sources),
            now=FIXTURE_TIME + timedelta(hours=1),
        )


class GovernedDuckDBExecutionTest(Phase2BTestCase):
    def test_approved_plan_executes_and_stops_at_result_review(self):
        run, manifest, result, package = self.execute()
        self.assertEqual(run.state, AnalyticsState.RESULT_AWAITING_REVIEW)
        self.assertEqual(manifest.execution_attestation_hash,
                         result.attestation.attestation_hash)
        self.assertEqual(package.manifest_hash, manifest.manifest_hash)

    def test_execution_without_plan_approval_is_blocked(self):
        unapproved_run = replace(
            self.run, state=AnalyticsState.PLAN_AWAITING_REVIEW
        )
        with self.assertRaises(ExecutionAuthorizationError):
            self.execution.execute(
                unapproved_run,
                plan=self.plan,
                purpose=self.purpose,
                permission_state=self.permission,
                current_metadata_hashes=self.plan.metadata_snapshot_hashes,
                current_policy_evidence=self.plan.policy_evidence,
                plan_approval=None,
                sources=self.sources,
                tokenization_key=TEST_KEY,
                now=FIXTURE_TIME + timedelta(hours=1),
            )
        self.assertIn(
            "EXECUTION_BLOCKED",
            [item["event_type"] for item in self.store.list_audit(self.run.analysis_id)],
        )

    def test_metadata_drift_invalidates_approval(self):
        with self.assertRaises(ExecutionAuthorizationError):
            self.execution.execute(
                self.run,
                plan=self.plan,
                purpose=self.purpose,
                permission_state=self.permission,
                current_metadata_hashes=(*self.plan.metadata_snapshot_hashes, "f" * 64),
                current_policy_evidence=self.plan.policy_evidence,
                plan_approval=self.plan_approval,
                sources=self.sources,
                tokenization_key=TEST_KEY,
                now=FIXTURE_TIME + timedelta(hours=1),
            )
        payload = self.store.load_payload(
            "analytics_runs", "analysis_id", self.run.analysis_id
        )
        self.assertEqual(payload["state"], AnalyticsState.APPROVAL_INVALIDATED.value)

    def test_permission_drift_invalidates_approval(self):
        with self.assertRaises(ExecutionAuthorizationError):
            self.execution.execute(
                self.run,
                plan=self.plan,
                purpose=self.purpose,
                permission_state=build_permission_state(biometric_allowed=False),
                current_metadata_hashes=self.plan.metadata_snapshot_hashes,
                current_policy_evidence=self.plan.policy_evidence,
                plan_approval=self.plan_approval,
                sources=self.sources,
                tokenization_key=TEST_KEY,
                now=FIXTURE_TIME + timedelta(hours=1),
            )

    def test_missing_population_biometric_permission_blocks_policy(self):
        gate = evaluate_policy(
            purpose=self.purpose,
            permission_state=build_permission_state(biometric_allowed=False),
            requested_fields=build_requested_fields(),
            requested_joins=build_requested_joins(),
            metadata=build_metadata_gateway(),
            evaluated_at=FIXTURE_TIME,
        )
        self.assertFalse(gate.approved)

    def test_per_row_permission_filter_is_attested(self):
        _, _, result, _ = self.execute()
        self.assertEqual(result.attestation.permission_exclusion_count, 2)
        self.assertNotIn("synthetic.user.024", canonical_json(result))

    def test_source_snapshot_drift_is_detected(self):
        original = source_snapshots(self.sources)
        changed_profiles = list(self.sources.customer_profiles)
        changed_profiles[1] = {**changed_profiles[1], "device_type": "changed"}
        changed = replace(self.sources, customer_profiles=tuple(changed_profiles))
        with self.assertRaisesRegex(ExecutionAuthorizationError, "Source snapshot"):
            self.execution.execute(
                self.run,
                plan=self.plan,
                purpose=self.purpose,
                permission_state=self.permission,
                current_metadata_hashes=self.plan.metadata_snapshot_hashes,
                current_policy_evidence=self.plan.policy_evidence,
                plan_approval=self.plan_approval,
                sources=changed,
                tokenization_key=TEST_KEY,
                approved_source_snapshots=original,
                now=FIXTURE_TIME + timedelta(hours=1),
            )


class RestrictedCompilerTest(Phase2BTestCase):
    def test_unapproved_field_is_rejected(self):
        spec = fitness_analysis_spec()
        spec = replace(spec, accessed_fields=(*spec.accessed_fields,
                                              "urn:li:dataset:unknown#secret"))
        with self.assertRaisesRegex(PlanCompilationError, "unapproved fields"):
            compile_plan(self.plan, spec)

    def test_unapproved_join_is_rejected(self):
        spec = replace(
            fitness_analysis_spec(),
            join_ids=(*fitness_analysis_spec().join_ids, "unapproved_join"),
        )
        with self.assertRaisesRegex(PlanCompilationError, "unapproved joins"):
            compile_plan(self.plan, spec)

    def test_secure_compute_field_cannot_be_projected(self):
        spec = fitness_analysis_spec()
        altered_schema = (*spec.output_schema, "resting_heart_rate")
        spec = replace(spec, output_schema=altered_schema)
        altered_plan_values = {
            field.name: getattr(self.plan, field.name)
            for field in fields(self.plan)
            if field.name != "plan_hash"
        }
        altered_plan_values["approved_output_schema"] = altered_schema
        altered_plan = with_canonical_hash(type(self.plan), **altered_plan_values)
        with self.assertRaisesRegex(PlanCompilationError, "Secure-compute-only"):
            compile_plan(altered_plan, spec)

    def test_query_hash_is_stable_for_same_plan(self):
        self.assertEqual(
            compile_plan(self.plan).query_hash,
            compile_plan(self.plan).query_hash,
        )

    def test_changed_plan_changes_query_hash(self):
        changed_purpose = build_purpose_contract(
            business_question="Changed governed cohort question"
        )
        changed_gate = evaluate_policy(
            purpose=changed_purpose,
            permission_state=self.permission,
            requested_fields=build_requested_fields(),
            requested_joins=build_requested_joins(),
            metadata=build_metadata_gateway(),
            evaluated_at=FIXTURE_TIME,
        )
        self.assertNotEqual(
            compile_plan(self.plan).query_hash,
            compile_plan(changed_gate.plan).query_hash,
        )

    def test_executed_fields_are_approved_subset_and_joins_are_exact(self):
        _, _, result, _ = self.execute()
        approved_fields = {
            f"{item.asset_urn}#{item.field_path}" for item in self.plan.field_decisions
        }
        self.assertTrue(set(result.attestation.fields_accessed) <= approved_fields)
        self.assertEqual(
            result.attestation.joins_executed,
            tuple(item.join.join_id for item in self.plan.join_decisions),
        )


class IdentityAndLeakageTest(Phase2BTestCase):
    def test_email_tokenization_is_keyed_hmac_not_plain_hash(self):
        tokenizer = IdentityTokenizer(TEST_KEY)
        token = tokenizer.tokenize_email(RAW_EMAIL_SENTINEL)
        plain = hashlib.sha256(RAW_EMAIL_SENTINEL.encode()).hexdigest()
        self.assertTrue(token.startswith("hmac-sha256:"))
        self.assertNotEqual(token.removeprefix("hmac-sha256:"), plain)
        self.assertEqual(token, tokenizer.tokenize_email(RAW_EMAIL_SENTINEL.upper()))

    def test_key_is_required_and_not_optional(self):
        with self.assertRaises(ValueError):
            IdentityTokenizer(b"short-key")

    def test_raw_sentinels_absent_from_all_released_and_persisted_artifacts(self):
        run, manifest, result, package = self.execute()
        publication = build_publication_payload(
            manifest, result.attestation, package
        )
        artifacts = "\n".join(
            (
                result.compiled_query.sql,
                canonical_json(result.aggregate_outputs),
                canonical_json(result.attestation),
                canonical_json(manifest),
                canonical_json(package),
                canonical_json(publication),
                canonical_json(self.store.list_audit(run.analysis_id)),
                canonical_json(self.store.load_payload(
                    "analytics_manifests", "manifest_id", manifest.manifest_id
                )),
                canonical_json(self.store.load_payload(
                    "analytics_runtime_attestations",
                    "attestation_hash",
                    result.attestation.attestation_hash,
                )),
                canonical_json(self.store.load_payload(
                    "analytics_result_review_packages",
                    "package_hash",
                    package.package_hash,
                )),
            )
        )
        self.assertNotIn(RAW_EMAIL_SENTINEL, artifacts)
        self.assertNotIn(str(RAW_BIOMETRIC_SENTINEL), artifacts)
        self.assertNotIn("identity_token", canonical_json(result.aggregate_outputs))

    def test_secure_fields_do_not_cross_output_schema(self):
        _, manifest, result, _ = self.execute()
        secure_names = {
            field.rsplit("#", 1)[-1]
            for field in result.attestation.secure_only_fields_accessed
        }
        self.assertFalse(secure_names.intersection(manifest.aggregate_output_schema))


class SuppressionFindingAndManifestTest(Phase2BTestCase):
    def test_small_cohort_is_suppressed_without_reconstructable_details(self):
        _, manifest, result, _ = self.execute()
        self.assertEqual(result.attestation.suppressed_group_count, 1)
        suppressed = [item for item in manifest.aggregate_outputs if item.suppressed]
        self.assertEqual(len(suppressed), 1)
        payload = canonical_json((manifest.aggregate_outputs, manifest.findings))
        self.assertNotIn("EXPERIMENTAL", payload)
        self.assertNotIn("TRIAL", payload)
        self.assertNotIn("IMPROVING", payload)

    def test_aggregate_output_hash_is_stable(self):
        _, _, first, _ = self.execute()
        second = DuckDBAnalyticsEngine().execute(
            plan=self.plan,
            compiled_query=compile_plan(self.plan),
            sources=self.sources,
            tokenization_key=TEST_KEY,
            run_id="second-run",
            executed_at=FIXTURE_TIME + timedelta(hours=2),
        )
        self.assertEqual(first.attestation.output_hash,
                         second.attestation.output_hash)

    def test_manifest_is_generated_from_observed_runtime(self):
        _, manifest, result, _ = self.execute()
        self.assertEqual(manifest.concrete_fields,
                         result.attestation.fields_accessed)
        self.assertEqual(manifest.query_hash,
                         result.compiled_query.query_hash)
        self.assertEqual(manifest.aggregate_output_hash,
                         result.attestation.output_hash)

    def test_fabricated_manifest_with_fewer_fields_is_rejected(self):
        _, manifest, result, _ = self.execute()
        fabricated = _rehash_manifest(
            manifest, concrete_fields=manifest.concrete_fields[:-1]
        )
        failures = validate_manifest(
            self.plan,
            fabricated,
            attestation=result.attestation,
            compiled_query=result.compiled_query,
            current_source_snapshots=source_snapshots(self.sources),
        )
        self.assertIn("ATTESTED_FIELDS_MISMATCH", failures)

    def test_fabricated_query_hash_is_rejected(self):
        _, manifest, result, _ = self.execute()
        fabricated = _rehash_manifest(manifest, query_hash="f" * 64)
        failures = validate_manifest(
            self.plan,
            fabricated,
            attestation=result.attestation,
            compiled_query=result.compiled_query,
        )
        self.assertIn("QUERY_HASH_MISMATCH", failures)

    def test_deterministic_finding_uses_observed_rates(self):
        _, manifest, _, _ = self.execute()
        finding = manifest.findings[0]
        self.assertIn("78.3%", finding.metric_value)
        self.assertIn("20.0%", finding.metric_value)
        self.assertIn("requires separate approval", finding.recommendation)
        self.assertIn("design—not rollout", finding.recommendation)
        self.assertIn("neither cause nor expected lift", finding.recommendation)
        self.assertTrue(
            any("no individual driver was isolated" in item for item in finding.limitations)
        )
        self.assertIn("medical diagnosis", finding.prohibited_interpretations)
        self.assertIn("individual health conclusion",
                      finding.prohibited_interpretations)

    def test_result_approval_binds_final_manifest_and_edit_invalidates(self):
        run, manifest, result, _ = self.execute()
        approved, approval = self.workflow.approve_result(
            run,
            plan=self.plan,
            manifest=manifest,
            reviewer_id=REVIEWER,
            rationale="Observed aggregate result reviewed.",
            current_policy_evidence=self.plan.policy_evidence,
            now=FIXTURE_TIME + timedelta(hours=2),
            attestation=result.attestation,
            compiled_query=result.compiled_query,
            current_source_snapshots=source_snapshots(self.sources),
        )
        self.assertEqual(approved.state, AnalyticsState.RESULT_APPROVED)
        self.assertEqual(approval.bound_hash, manifest.manifest_hash)
        edited_finding = replace(
            manifest.findings[0], recommendation="Edited after approval"
        )
        edited = _rehash_manifest(manifest, findings=(edited_finding,))
        self.assertFalse(
            result_approval_is_current(
                approval, edited, self.plan, self.plan.policy_evidence
            )
        )

    def test_runtime_result_cannot_be_approved_without_execution_evidence(self):
        run, manifest, _, _ = self.execute()
        with self.assertRaisesRegex(ValueError, "requires query, attestation"):
            self.workflow.approve_result(
                run,
                plan=self.plan,
                manifest=manifest,
                reviewer_id=REVIEWER,
                rationale="Evidence intentionally omitted.",
                current_policy_evidence=self.plan.policy_evidence,
                now=FIXTURE_TIME + timedelta(hours=2),
            )


if __name__ == "__main__":
    unittest.main()
