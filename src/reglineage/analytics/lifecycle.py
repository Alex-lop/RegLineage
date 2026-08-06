"""Explicit two-gate lifecycle and hash-bound analytics approvals."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4

from reglineage.analytics.models import (
    AnalysisManifest,
    AnalysisPlan,
    AnalyticsApproval,
    AnalyticsRun,
    AnalyticsState,
    ApprovalBoundary,
    PurposeContract,
    UserPermissionState,
    with_canonical_hash,
)
from reglineage.analytics.execution_models import CompiledQuery, RuntimeAttestation, SourceSnapshot
from reglineage.analytics.policy_contract import ApplicablePolicyEvidence
from reglineage.analytics.validation import validate_manifest


class InvalidAnalyticsTransition(ValueError):
    pass


ALLOWED_ANALYTICS_TRANSITIONS: dict[AnalyticsState, frozenset[AnalyticsState]] = {
    AnalyticsState.DRAFT: frozenset(
        {AnalyticsState.POLICY_EVALUATED, AnalyticsState.PLAN_REJECTED}
    ),
    AnalyticsState.POLICY_EVALUATED: frozenset(
        {AnalyticsState.PLAN_AWAITING_REVIEW, AnalyticsState.PLAN_REJECTED}
    ),
    AnalyticsState.PLAN_AWAITING_REVIEW: frozenset(
        {
            AnalyticsState.PLAN_APPROVED,
            AnalyticsState.PLAN_REJECTED,
            AnalyticsState.EXECUTION_BLOCKED,
            AnalyticsState.ESCALATED,
        }
    ),
    AnalyticsState.PLAN_APPROVED: frozenset(
        {
            AnalyticsState.READY_FOR_EXECUTION,
            AnalyticsState.EXECUTION_BLOCKED,
            AnalyticsState.APPROVAL_INVALIDATED,
        }
    ),
    AnalyticsState.READY_FOR_EXECUTION: frozenset(
        {
            AnalyticsState.EXECUTED,
            AnalyticsState.EXECUTION_BLOCKED,
            AnalyticsState.APPROVAL_INVALIDATED,
        }
    ),
    AnalyticsState.EXECUTED: frozenset(
        {
            AnalyticsState.RESULT_AWAITING_REVIEW,
            AnalyticsState.EXECUTION_BLOCKED,
        }
    ),
    AnalyticsState.RESULT_AWAITING_REVIEW: frozenset(
        {
            AnalyticsState.RESULT_APPROVED,
            AnalyticsState.RESULT_REJECTED,
            AnalyticsState.ESCALATED,
        }
    ),
    AnalyticsState.RESULT_APPROVED: frozenset(
        {AnalyticsState.PUBLISHING, AnalyticsState.APPROVAL_INVALIDATED}
    ),
    AnalyticsState.PUBLISHING: frozenset(
        {AnalyticsState.PUBLISHED, AnalyticsState.PUBLICATION_FAILED}
    ),
    AnalyticsState.PUBLICATION_FAILED: frozenset(
        {AnalyticsState.RESULT_APPROVED, AnalyticsState.ESCALATED}
    ),
    AnalyticsState.APPROVAL_INVALIDATED: frozenset(
        {AnalyticsState.DRAFT, AnalyticsState.ESCALATED}
    ),
    AnalyticsState.PUBLISHED: frozenset(),
    AnalyticsState.PLAN_REJECTED: frozenset(),
    AnalyticsState.EXECUTION_BLOCKED: frozenset(),
    AnalyticsState.RESULT_REJECTED: frozenset(),
    AnalyticsState.ESCALATED: frozenset(),
}


def assert_analytics_transition(
    current: AnalyticsState, target: AnalyticsState
) -> None:
    if target not in ALLOWED_ANALYTICS_TRANSITIONS.get(current, frozenset()):
        raise InvalidAnalyticsTransition(
            f"Invalid analytics state transition: {current.value} → {target.value}"
        )


def transition_run(
    run: AnalyticsRun,
    target: AnalyticsState,
    *,
    now: datetime | None = None,
    plan_hash: str | None = None,
    manifest_hash: str | None = None,
) -> AnalyticsRun:
    assert_analytics_transition(run.state, target)
    return replace(
        run,
        state=target,
        plan_hash=run.plan_hash if plan_hash is None else plan_hash,
        manifest_hash=run.manifest_hash if manifest_hash is None else manifest_hash,
        updated_at=now or datetime.now(timezone.utc),
    )


def approve_plan(
    *,
    analysis_id: str,
    plan: AnalysisPlan,
    reviewer_id: str,
    rationale: str,
    current_policy_evidence: ApplicablePolicyEvidence,
    approved_at: datetime | None = None,
) -> AnalyticsApproval:
    clock = approved_at or datetime.now(timezone.utc)
    if (
        current_policy_evidence.evidence_hash != plan.policy_evidence.evidence_hash
        or current_policy_evidence.policy_resolution_set_fingerprint
        != plan.policy_evidence.policy_resolution_set_fingerprint
    ):
        raise PermissionError("Applicable policy changed before plan approval")
    if reviewer_id not in plan.required_reviewers:
        raise PermissionError("Plan approval requires a reviewer named by the plan")
    return with_canonical_hash(
        AnalyticsApproval,
        approval_id=f"plan-approval:{uuid4().hex[:12]}",
        analysis_id=analysis_id,
        boundary=ApprovalBoundary.PLAN,
        bound_hash=plan.plan_hash,
        purpose_hash=plan.purpose_contract.purpose_hash,
        permission_snapshot_hash=plan.permission_snapshot_hash,
        metadata_snapshot_hashes=plan.metadata_snapshot_hashes,
        policy_resolution_set_fingerprint=(
            current_policy_evidence.policy_resolution_set_fingerprint
        ),
        reviewer_id=reviewer_id,
        rationale=rationale,
        approved_at=clock,
    )


def plan_approval_is_current(
    approval: AnalyticsApproval,
    *,
    plan: AnalysisPlan,
    purpose: PurposeContract,
    permission_state: UserPermissionState,
    current_metadata_hashes: tuple[str, ...],
    current_policy_evidence: ApplicablePolicyEvidence,
) -> bool:
    return (
        approval.boundary == ApprovalBoundary.PLAN
        and approval.bound_hash == plan.plan_hash
        and approval.purpose_hash == purpose.purpose_hash
        and plan.purpose_contract.purpose_hash == purpose.purpose_hash
        and approval.permission_snapshot_hash == permission_state.permission_hash
        and plan.permission_snapshot_hash == permission_state.permission_hash
        and set(approval.metadata_snapshot_hashes) == set(current_metadata_hashes)
        and set(plan.metadata_snapshot_hashes) == set(current_metadata_hashes)
        and approval.policy_resolution_set_fingerprint
        == current_policy_evidence.policy_resolution_set_fingerprint
        == plan.policy_evidence.policy_resolution_set_fingerprint
        and current_policy_evidence.evidence_hash == plan.policy_evidence.evidence_hash
    )


def approve_result(
    *,
    analysis_id: str,
    plan: AnalysisPlan,
    manifest: AnalysisManifest,
    reviewer_id: str,
    rationale: str,
    current_policy_evidence: ApplicablePolicyEvidence,
    approved_at: datetime | None = None,
    attestation: RuntimeAttestation | None = None,
    compiled_query: CompiledQuery | None = None,
    current_source_snapshots: tuple[SourceSnapshot, ...] | None = None,
) -> AnalyticsApproval:
    if manifest.execution_attestation_hash is not None and (
        attestation is None
        or compiled_query is None
        or current_source_snapshots is None
    ):
        raise ValueError(
            "Runtime-backed result approval requires query, attestation, and source evidence"
        )
    failures = validate_manifest(
        plan,
        manifest,
        attestation=attestation,
        compiled_query=compiled_query,
        current_source_snapshots=current_source_snapshots,
    )
    if failures:
        raise ValueError(f"Manifest is outside approved plan: {', '.join(failures)}")
    if (
        current_policy_evidence.evidence_hash != plan.policy_evidence.evidence_hash
        or current_policy_evidence.policy_resolution_set_fingerprint
        != plan.policy_evidence.policy_resolution_set_fingerprint
    ):
        raise PermissionError("Applicable policy changed before result approval")
    if reviewer_id not in plan.result_reviewers:
        raise PermissionError("Result approval requires a reviewer named by the plan")
    return with_canonical_hash(
        AnalyticsApproval,
        approval_id=f"result-approval:{uuid4().hex[:12]}",
        analysis_id=analysis_id,
        boundary=ApprovalBoundary.RESULT,
        bound_hash=manifest.manifest_hash,
        purpose_hash=manifest.purpose_hash,
        permission_snapshot_hash=manifest.permission_snapshot_hash,
        metadata_snapshot_hashes=manifest.metadata_snapshot_hashes,
        policy_resolution_set_fingerprint=(
            current_policy_evidence.policy_resolution_set_fingerprint
        ),
        reviewer_id=reviewer_id,
        rationale=rationale,
        approved_at=approved_at or datetime.now(timezone.utc),
    )


def result_approval_is_current(
    approval: AnalyticsApproval,
    manifest: AnalysisManifest,
    plan: AnalysisPlan,
    current_policy_evidence: ApplicablePolicyEvidence,
) -> bool:
    return (
        approval.boundary == ApprovalBoundary.RESULT
        and approval.bound_hash == manifest.manifest_hash
        and approval.purpose_hash == manifest.purpose_hash
        and approval.permission_snapshot_hash == manifest.permission_snapshot_hash
        and set(approval.metadata_snapshot_hashes)
        == set(manifest.metadata_snapshot_hashes)
        and approval.policy_resolution_set_fingerprint
        == plan.policy_evidence.policy_resolution_set_fingerprint
        == current_policy_evidence.policy_resolution_set_fingerprint
        and current_policy_evidence.evidence_hash == plan.policy_evidence.evidence_hash
    )
