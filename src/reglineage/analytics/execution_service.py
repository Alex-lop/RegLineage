"""Policy-gated execution orchestration with audit-safe runtime evidence."""

from __future__ import annotations

from datetime import datetime, timezone

from reglineage.analytics.compiler import PlanCompilationError, compile_plan
from reglineage.analytics.execution_models import (
    AnalyticsExecutionEngine,
    ExecutionResult,
    ResultReviewPackage,
    SourceSnapshot,
    SyntheticSources,
    with_execution_hash,
)
from reglineage.analytics.lifecycle import plan_approval_is_current, transition_run
from reglineage.analytics.manifest import manifest_from_execution
from reglineage.analytics.models import (
    AnalysisManifest,
    AnalysisPlan,
    AnalyticsApproval,
    AnalyticsRun,
    AnalyticsState,
    PurposeContract,
    UserPermissionState,
)
from reglineage.analytics.service import AnalyticsWorkflowService
from reglineage.analytics.policy_contract import ApplicablePolicyEvidence
from reglineage.analytics.store import AnalyticsStore
from reglineage.analytics.synthetic_data import source_snapshots
from reglineage.analytics.source_gateway import SourceGateway
from reglineage.datahub.analytics_gateway import AnalyticsMetadataGateway
from reglineage.analytics.validation import validate_manifest


class ExecutionAuthorizationError(PermissionError):
    pass


class GovernedExecutionService:
    def __init__(
        self,
        store: AnalyticsStore,
        engine: AnalyticsExecutionEngine,
    ) -> None:
        self.store = store
        self.engine = engine
        self.workflow = AnalyticsWorkflowService(store)

    def execute(
        self,
        run: AnalyticsRun,
        *,
        plan: AnalysisPlan,
        purpose: PurposeContract,
        permission_state: UserPermissionState,
        current_metadata_hashes: tuple[str, ...],
        current_policy_evidence: ApplicablePolicyEvidence,
        plan_approval: AnalyticsApproval | None,
        sources: SyntheticSources | None = None,
        source_gateway: SourceGateway | None = None,
        metadata: AnalyticsMetadataGateway | None = None,
        tokenization_key: bytes,
        approved_source_snapshots: tuple[SourceSnapshot, ...] | None = None,
        now: datetime | None = None,
    ) -> tuple[
        AnalyticsRun,
        AnalysisManifest,
        ExecutionResult,
        ResultReviewPackage,
    ]:
        clock = now or datetime.now(timezone.utc)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="EXECUTION_REQUESTED",
            actor="governed-execution-service",
            previous_state=run.state.value,
            input_hash=plan.plan_hash,
            now=clock,
        )
        if run.state != AnalyticsState.PLAN_APPROVED or plan_approval is None:
            self._block(run, "PLAN_APPROVAL_REQUIRED", clock)
            raise ExecutionAuthorizationError("Execution requires an approved plan")

        current = plan_approval_is_current(
            plan_approval,
            plan=plan,
            purpose=purpose,
            permission_state=permission_state,
            current_metadata_hashes=current_metadata_hashes,
            current_policy_evidence=current_policy_evidence,
        )
        if not current:
            invalidated = transition_run(
                run, AnalyticsState.APPROVAL_INVALIDATED, now=clock
            )
            self.store.save_run(invalidated)
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="PRE_EXECUTION_VALIDATION_FAILED",
                actor="analytics-authorization-gate",
                previous_state=run.state.value,
                new_state=invalidated.state.value,
                input_hash=plan_approval.approval_hash,
                detail="purpose, permission, metadata, or plan snapshot drift",
                now=clock,
            )
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="APPROVAL_INVALIDATED",
                actor="analytics-authorization-gate",
                previous_state=run.state.value,
                new_state=invalidated.state.value,
                input_hash=plan_approval.approval_hash,
                detail="approval-bound snapshots changed",
                now=clock,
            )
            raise ExecutionAuthorizationError("Plan approval is stale")
        if clock >= plan.expires_at or clock >= purpose.expires_at:
            self._block(run, "APPROVED_CONTRACT_EXPIRED", clock)
            raise ExecutionAuthorizationError("Approved contract has expired")
        if plan_approval.reviewer_id not in plan.required_reviewers:
            self._block(run, "REQUIRED_REVIEWER_MISSING", clock)
            raise ExecutionAuthorizationError("Required reviewer approval is missing")

        if source_gateway is not None:
            if metadata is None:
                self._block(run, "SOURCE_METADATA_REQUIRED", clock)
                raise ExecutionAuthorizationError(
                    "Source gateway requires fresh DataHub metadata"
                )
            execution_sources = source_gateway.load(
                plan=plan,
                metadata=metadata,
                tokenization_key=tokenization_key,
            )
            observed_sources = execution_sources.source_snapshots
        elif sources is not None:
            execution_sources = sources
            observed_sources = source_snapshots(sources)
        else:
            self._block(run, "SOURCE_GATEWAY_REQUIRED", clock)
            raise ExecutionAuthorizationError("Execution requires a source gateway")
        if approved_source_snapshots is not None:
            approved_pairs = tuple(
                sorted(
                    (item.asset_urn, item.content_hash)
                    for item in approved_source_snapshots
                )
            )
            observed_pairs = tuple(
                sorted((item.asset_urn, item.content_hash) for item in observed_sources)
            )
            unique = (
                len({item[0] for item in approved_pairs}) == len(approved_pairs)
                and len({item[0] for item in observed_pairs}) == len(observed_pairs)
            )
            if not unique or approved_pairs != observed_pairs:
                self._block(run, "SOURCE_SNAPSHOT_DRIFT", clock)
                raise ExecutionAuthorizationError("Source snapshot drift detected")

        ready = transition_run(run, AnalyticsState.READY_FOR_EXECUTION, now=clock)
        self.store.save_run(ready)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="PRE_EXECUTION_VALIDATION_PASSED",
            actor="analytics-authorization-gate",
            previous_state=run.state.value,
            new_state=ready.state.value,
            input_hash=plan_approval.approval_hash,
            output_hash=plan.plan_hash,
            now=clock,
        )
        try:
            compiled = compile_plan(plan)
        except PlanCompilationError as exc:
            self._block(ready, "QUERY_COMPILATION_BLOCKED", clock)
            raise ExecutionAuthorizationError(str(exc)) from exc

        self.store.save_compiled_query(run.analysis_id, compiled, created_at=clock)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="QUERY_COMPILED",
            actor="restricted-plan-compiler",
            previous_state=ready.state.value,
            new_state=ready.state.value,
            input_hash=plan.plan_hash,
            output_hash=compiled.query_hash,
            now=clock,
        )
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="EXECUTION_STARTED",
            actor=self.engine.identity,
            previous_state=ready.state.value,
            input_hash=compiled.query_hash,
            now=clock,
        )
        try:
            result = self.engine.execute(
                plan=plan,
                compiled_query=compiled,
                sources=execution_sources,
                tokenization_key=tokenization_key,
                run_id=run.analysis_id,
                executed_at=clock,
            )
        except Exception as exc:
            self._block(ready, f"EXECUTION_ENGINE_BLOCKED:{type(exc).__name__}", clock)
            raise

        self.store.save_runtime_attestation(run.analysis_id, result.attestation)
        self.store.save_aggregate_outputs(
            run.analysis_id,
            result.attestation.output_hash,
            result.aggregate_outputs,
            created_at=clock,
        )
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="EXECUTION_COMPLETED",
            actor=self.engine.identity,
            previous_state=ready.state.value,
            input_hash=compiled.query_hash,
            output_hash=result.attestation.attestation_hash,
            detail=(
                f"emitted_cohorts={result.attestation.emitted_cohort_count};"
                f"permission_exclusions={result.attestation.permission_exclusion_count}"
            ),
            now=clock,
        )
        if result.attestation.suppressed_group_count:
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="OUTPUT_SUPPRESSED",
                actor="cohort-suppression-gate",
                previous_state=ready.state.value,
                output_hash=result.attestation.output_hash,
                detail=(
                    f"suppressed_group_count={result.attestation.suppressed_group_count}"
                ),
                now=clock,
            )

        manifest = manifest_from_execution(plan=plan, result=result, created_at=clock)
        failures = validate_manifest(
            plan,
            manifest,
            attestation=result.attestation,
            compiled_query=compiled,
            current_source_snapshots=observed_sources,
        )
        if failures:
            self._block(ready, f"MANIFEST_REJECTED:{','.join(failures)}", clock)
            raise ExecutionAuthorizationError("Observed manifest failed validation")

        awaiting = self.workflow.record_manifest(
            ready,
            plan=plan,
            manifest=manifest,
            now=clock,
            attestation=result.attestation,
            compiled_query=compiled,
            current_source_snapshots=observed_sources,
        )
        package = with_execution_hash(
            ResultReviewPackage,
            package_id=f"review:{run.analysis_id}:v{manifest.version}",
            analysis_id=run.analysis_id,
            approved_plan_hash=plan.plan_hash,
            manifest_hash=manifest.manifest_hash,
            attestation_hash=result.attestation.attestation_hash,
            aggregate_output_hash=result.attestation.output_hash,
            finding_ids=tuple(item.finding_id for item in manifest.findings),
            created_at=clock,
        )
        self.store.save_result_review_package(package)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="RESULT_SENT_FOR_REVIEW",
            actor="governed-execution-service",
            previous_state=AnalyticsState.EXECUTED.value,
            new_state=awaiting.state.value,
            input_hash=manifest.manifest_hash,
            output_hash=package.package_hash,
            now=clock,
        )
        return awaiting, manifest, result, package

    def _block(self, run: AnalyticsRun, reason: str, clock: datetime) -> None:
        blocked = transition_run(run, AnalyticsState.EXECUTION_BLOCKED, now=clock)
        self.store.save_run(blocked)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="EXECUTION_BLOCKED",
            actor="governed-execution-service",
            previous_state=run.state.value,
            new_state=blocked.state.value,
            input_hash=run.plan_hash,
            detail=reason,
            now=clock,
        )
