"""Small deterministic application service for Phase 2A lifecycle enforcement."""

from __future__ import annotations

from datetime import datetime, timezone

from reglineage.analytics.lifecycle import (
    approve_plan,
    approve_result,
    plan_approval_is_current,
    transition_run,
)
from reglineage.analytics.models import (
    AnalysisManifest,
    AnalysisPlan,
    AnalyticsApproval,
    AnalyticsRun,
    AnalyticsState,
    PurposeContract,
    RequestedField,
    RequestedJoin,
    UserPermissionState,
)
from reglineage.analytics.execution_models import (
    CompiledQuery,
    RuntimeAttestation,
    SourceSnapshot,
)
from reglineage.analytics.policy import PolicyGateResult, evaluate_policy
from reglineage.analytics.policy import PolicyRejection
from reglineage.analytics.policy_contract import (
    ApplicablePolicyEvidence,
    PolicyResolutionResult,
)
from reglineage.analytics.store import AnalyticsStore
from reglineage.analytics.validation import validate_manifest
from reglineage.datahub.analytics_gateway import AnalyticsMetadataGateway


class AnalyticsWorkflowService:
    def __init__(self, store: AnalyticsStore) -> None:
        self.store = store

    def create(
        self,
        purpose: PurposeContract,
        *,
        now: datetime | None = None,
    ) -> AnalyticsRun:
        clock = now or datetime.now(timezone.utc)
        run = AnalyticsRun(
            analysis_id=f"analytics:{purpose.purpose_id}",
            version=purpose.version,
            state=AnalyticsState.DRAFT,
            purpose_hash=purpose.purpose_hash,
            plan_hash=None,
            manifest_hash=None,
            updated_at=clock,
        )
        self.store.save_purpose(purpose)
        self.store.save_run(run)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="PURPOSE_CREATED",
            actor=purpose.requested_by,
            new_state=run.state.value,
            output_hash=purpose.purpose_hash,
            now=clock,
        )
        return run

    def evaluate(
        self,
        run: AnalyticsRun,
        *,
        purpose: PurposeContract,
        permission_state: UserPermissionState,
        requested_fields: tuple[RequestedField, ...],
        requested_joins: tuple[RequestedJoin, ...],
        metadata: AnalyticsMetadataGateway,
        policy_resolution: PolicyResolutionResult,
        now: datetime | None = None,
    ) -> tuple[AnalyticsRun, PolicyGateResult]:
        clock = now or datetime.now(timezone.utc)
        self.store.save_permission_state(run.analysis_id, permission_state)
        if policy_resolution.evidence is None:
            result = PolicyGateResult(
                None,
                (),
                (),
                tuple(
                    PolicyRejection(item.code, item.subject, item.detail)
                    for item in policy_resolution.failures
                ),
            )
        else:
            result = evaluate_policy(
                purpose=purpose,
                permission_state=permission_state,
                requested_fields=requested_fields,
                requested_joins=requested_joins,
                metadata=metadata,
                policy_evidence=policy_resolution.evidence,
                evaluated_at=clock,
            )
        if result.plan is None:
            rejected = transition_run(run, AnalyticsState.PLAN_REJECTED, now=clock)
            self.store.save_run(rejected)
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="POLICY_REJECTED",
                actor="deterministic-policy-gate",
                previous_state=run.state.value,
                new_state=rejected.state.value,
                input_hash=purpose.purpose_hash,
                detail=",".join(item.code.value for item in result.rejections),
                now=clock,
            )
            return rejected, result

        evaluated = transition_run(
            run,
            AnalyticsState.POLICY_EVALUATED,
            now=clock,
            plan_hash=result.plan.plan_hash,
        )
        awaiting = transition_run(
            evaluated, AnalyticsState.PLAN_AWAITING_REVIEW, now=clock
        )
        self.store.save_plan(result.plan)
        self.store.save_run(awaiting)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="PLAN_CREATED",
            actor="deterministic-policy-gate",
            previous_state=run.state.value,
            new_state=awaiting.state.value,
            input_hash=purpose.purpose_hash,
            output_hash=result.plan.plan_hash,
            now=clock,
        )
        return awaiting, result

    def approve_plan(
        self,
        run: AnalyticsRun,
        plan: AnalysisPlan,
        *,
        reviewer_id: str,
        rationale: str,
        current_policy_evidence: ApplicablePolicyEvidence,
        now: datetime | None = None,
    ) -> tuple[AnalyticsRun, AnalyticsApproval]:
        clock = now or datetime.now(timezone.utc)
        approval = approve_plan(
            analysis_id=run.analysis_id,
            plan=plan,
            reviewer_id=reviewer_id,
            rationale=rationale,
            current_policy_evidence=current_policy_evidence,
            approved_at=clock,
        )
        approved = transition_run(
            run, AnalyticsState.PLAN_APPROVED, now=clock, plan_hash=plan.plan_hash
        )
        self.store.save_approval(approval)
        self.store.save_run(approved)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="PLAN_APPROVED",
            actor=reviewer_id,
            previous_state=run.state.value,
            new_state=approved.state.value,
            input_hash=plan.plan_hash,
            output_hash=approval.approval_hash,
            now=clock,
        )
        return approved, approval

    def authorize_execution(
        self,
        run: AnalyticsRun,
        *,
        approval: AnalyticsApproval,
        plan: AnalysisPlan,
        purpose: PurposeContract,
        permission_state: UserPermissionState,
        current_metadata_hashes: tuple[str, ...],
        current_policy_evidence: ApplicablePolicyEvidence,
        now: datetime | None = None,
    ) -> AnalyticsRun:
        clock = now or datetime.now(timezone.utc)
        current = plan_approval_is_current(
            approval,
            plan=plan,
            purpose=purpose,
            permission_state=permission_state,
            current_metadata_hashes=current_metadata_hashes,
            current_policy_evidence=current_policy_evidence,
        )
        target = (
            AnalyticsState.READY_FOR_EXECUTION
            if current
            else AnalyticsState.APPROVAL_INVALIDATED
        )
        updated = transition_run(run, target, now=clock)
        self.store.save_run(updated)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type=(
                "EXECUTION_AUTHORIZED" if current else "PLAN_APPROVAL_INVALIDATED"
            ),
            actor="analytics-authorization-gate",
            previous_state=run.state.value,
            new_state=updated.state.value,
            input_hash=approval.approval_hash,
            output_hash=plan.plan_hash if current else None,
            now=clock,
        )
        return updated

    def record_manifest(
        self,
        run: AnalyticsRun,
        *,
        plan: AnalysisPlan,
        manifest: AnalysisManifest,
        now: datetime | None = None,
        attestation: RuntimeAttestation | None = None,
        compiled_query: CompiledQuery | None = None,
        current_source_snapshots: tuple[SourceSnapshot, ...] | None = None,
    ) -> AnalyticsRun:
        if manifest.execution_attestation_hash is not None and (
            attestation is None
            or compiled_query is None
            or current_source_snapshots is None
        ):
            raise ValueError(
                "Runtime-backed manifest requires query, attestation, and source evidence"
            )
        failures = validate_manifest(
            plan,
            manifest,
            attestation=attestation,
            compiled_query=compiled_query,
            current_source_snapshots=current_source_snapshots,
        )
        clock = now or datetime.now(timezone.utc)
        if failures:
            blocked = transition_run(run, AnalyticsState.EXECUTION_BLOCKED, now=clock)
            self.store.save_run(blocked)
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="MANIFEST_REJECTED",
                actor="manifest-validator",
                previous_state=run.state.value,
                new_state=blocked.state.value,
                input_hash=manifest.manifest_hash,
                detail=",".join(failures),
                now=clock,
            )
            return blocked
        executed = transition_run(
            run,
            AnalyticsState.EXECUTED,
            now=clock,
            manifest_hash=manifest.manifest_hash,
        )
        awaiting = transition_run(
            executed, AnalyticsState.RESULT_AWAITING_REVIEW, now=clock
        )
        self.store.save_manifest(manifest)
        self.store.save_run(awaiting)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="EXECUTION_MANIFEST_CREATED",
            actor="execution-boundary",
            previous_state=run.state.value,
            new_state=awaiting.state.value,
            input_hash=plan.plan_hash,
            output_hash=manifest.manifest_hash,
            now=clock,
        )
        return awaiting

    def approve_result(
        self,
        run: AnalyticsRun,
        *,
        plan: AnalysisPlan,
        manifest: AnalysisManifest,
        reviewer_id: str,
        rationale: str,
        current_policy_evidence: ApplicablePolicyEvidence,
        now: datetime | None = None,
        attestation: RuntimeAttestation | None = None,
        compiled_query: CompiledQuery | None = None,
        current_source_snapshots: tuple[SourceSnapshot, ...] | None = None,
    ) -> tuple[AnalyticsRun, AnalyticsApproval]:
        clock = now or datetime.now(timezone.utc)
        approval = approve_result(
            analysis_id=run.analysis_id,
            plan=plan,
            manifest=manifest,
            reviewer_id=reviewer_id,
            rationale=rationale,
            current_policy_evidence=current_policy_evidence,
            approved_at=clock,
            attestation=attestation,
            compiled_query=compiled_query,
            current_source_snapshots=current_source_snapshots,
        )
        approved = transition_run(
            run,
            AnalyticsState.RESULT_APPROVED,
            now=clock,
            manifest_hash=manifest.manifest_hash,
        )
        self.store.save_approval(approval)
        self.store.save_run(approved)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="RESULT_APPROVED",
            actor=reviewer_id,
            previous_state=run.state.value,
            new_state=approved.state.value,
            input_hash=manifest.manifest_hash,
            output_hash=approval.approval_hash,
            now=clock,
        )
        return approved, approval
