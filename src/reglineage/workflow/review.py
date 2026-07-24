"""Review-package freezing and human-decision helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from reglineage.canonical import canonical_sha256
from reglineage.datahub.seed import MLMODEL_URN
from reglineage.models.workflow import (
    ClaimKind,
    HumanReviewDecision,
    ImpactAnalysis,
    ReviewDecisionType,
    ReviewPackage,
)
from reglineage.workflow.hashing import (
    evidence_spans_hash,
    lineage_paths_hash,
    source_manifest_hash,
    validator_manifest_hash,
)


ACCEPTED_REVIEWERS = frozenset({"reglineage_probe_reviewer"})


class ReviewerPolicyError(PermissionError):
    """Raised when the reviewer identity is not accepted by local policy."""


def assert_accepted_reviewer(reviewer_id: str) -> None:
    if reviewer_id not in ACCEPTED_REVIEWERS:
        raise ReviewerPolicyError(
            f"Reviewer '{reviewer_id}' is not accepted by the synthetic local policy"
        )


def freeze_review_package(
    analysis: ImpactAnalysis,
    *,
    now: datetime | None = None,
) -> ReviewPackage:
    clock = now or datetime.now(timezone.utc)
    unresolved = tuple(
        sorted(
            {
                dimension
                for claim in analysis.claims
                for dimension in claim.unresolved_dimensions
            }
        )
    )
    mlmodel_claim = next(
        (claim for claim in analysis.claims if claim.asset_urn == MLMODEL_URN),
        None,
    )
    mlmodel_disposition = (
        mlmodel_claim.claim_kind.value
        if mlmodel_claim is not None
        else ClaimKind.UNRESOLVED.value
    )
    source_hash = source_manifest_hash(analysis.source)
    evidence_hash = evidence_spans_hash(analysis.evidence_spans)
    lineage_hash = lineage_paths_hash(analysis.claims)
    validators_hash = validator_manifest_hash()
    package_id = f"review_{uuid4().hex[:12]}"
    package_hash = canonical_sha256(
        {
            "package_id": package_id,
            "analysis_id": analysis.analysis_id,
            "analysis_version": analysis.analysis_version,
            "analysis_hash": analysis.analysis_hash,
            "source_manifest_hash": source_hash,
            "evidence_hash": evidence_hash,
            "lineage_hash": lineage_hash,
            "validator_manifest_hash": validators_hash,
            "unresolved_dimensions": unresolved,
            "mlmodel_disposition": mlmodel_disposition,
        }
    )
    return ReviewPackage(
        package_id=package_id,
        analysis_id=analysis.analysis_id,
        analysis_version=analysis.analysis_version,
        analysis_hash=analysis.analysis_hash,
        source_manifest_hash=source_hash,
        evidence_hash=evidence_hash,
        lineage_hash=lineage_hash,
        validator_manifest_hash=validators_hash,
        frozen_at=clock,
        package_hash=package_hash,
        unresolved_dimensions=unresolved,
        mlmodel_disposition=mlmodel_disposition,
    )


def build_human_decision(
    analysis: ImpactAnalysis,
    *,
    decision: ReviewDecisionType,
    reviewer_id: str,
    rationale: str,
    mlmodel_marked_context_only: bool = True,
    now: datetime | None = None,
) -> HumanReviewDecision:
    assert_accepted_reviewer(reviewer_id)
    clock = now or datetime.now(timezone.utc)
    return HumanReviewDecision(
        decision_id=f"decision_{uuid4().hex[:12]}",
        analysis_id=analysis.analysis_id,
        analysis_version=analysis.analysis_version,
        decision=decision,
        reviewer_id=reviewer_id,
        rationale=rationale.strip(),
        approved_analysis_hash=(
            analysis.analysis_hash if decision == ReviewDecisionType.APPROVE else None
        ),
        mlmodel_marked_context_only=mlmodel_marked_context_only,
        decided_at=clock,
    )
