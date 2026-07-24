"""Deterministic publication gate. Approval and publication remain separate."""

from __future__ import annotations

from dataclasses import dataclass

from reglineage.config import Settings
from reglineage.datahub.gateway import DataHubGateway
from reglineage.datahub.seed import (
    CUSTOMER_EVENTS_URN,
    CUSTOMER_FEATURES_URN,
    DOCUMENT_URN,
    PREFIX,
)
from reglineage.models.workflow import (
    AnalysisState,
    ApprovalRecord,
    ImpactAnalysis,
    PublicationRequest,
    ReviewPackage,
    ValidationAttempt,
)
from reglineage.workflow.analysis_validation import validate_analysis
from reglineage.workflow.hashing import (
    evidence_spans_hash,
    lineage_paths_hash,
    source_manifest_hash,
    validator_manifest_hash,
)
from reglineage.workflow.review import ACCEPTED_REVIEWERS


SYNTHETIC_NAMESPACE = PREFIX
SUPPORTED_RELATED_ASSETS = (CUSTOMER_EVENTS_URN, CUSTOMER_FEATURES_URN)


@dataclass(frozen=True, slots=True)
class PublicationGateResult:
    allowed: bool
    denial_reasons: tuple[str, ...]


def evaluate_publication_gate(
    analysis: ImpactAnalysis,
    *,
    approval: ApprovalRecord | None,
    review_package: ReviewPackage | None,
    last_validation: ValidationAttempt | None,
    request: PublicationRequest,
    gateway: DataHubGateway,
    settings: Settings,
) -> PublicationGateResult:
    denials: list[str] = []

    if analysis.state != AnalysisState.APPROVED:
        denials.append("STATE_NOT_APPROVED")
    if approval is None:
        denials.append("APPROVAL_MISSING")
    if review_package is None:
        denials.append("REVIEW_PACKAGE_MISSING")
    if last_validation is None or not last_validation.passed:
        denials.append("BLOCKING_VALIDATORS_FAILED")
    elif last_validation.blocking_failures:
        denials.append("BLOCKING_VALIDATORS_FAILED")

    if approval is not None:
        if analysis.analysis_hash != approval.approved_analysis_hash:
            denials.append("ANALYSIS_HASH_MISMATCH")
        if request.approved_analysis_hash != approval.approved_analysis_hash:
            denials.append("REQUEST_HASH_MISMATCH")
        if approval.reviewer_id not in ACCEPTED_REVIEWERS:
            denials.append("REVIEWER_NOT_ACCEPTED")
        if approval.source_manifest_hash != source_manifest_hash(analysis.source):
            denials.append("SOURCE_HASH_CHANGED")
        if approval.graph_path_hash != lineage_paths_hash(analysis.claims):
            denials.append("LINEAGE_HASH_CHANGED")
        if approval.validator_manifest_hash != validator_manifest_hash():
            denials.append("VALIDATOR_MANIFEST_CHANGED")

    if review_package is not None:
        if review_package.analysis_hash != analysis.analysis_hash:
            denials.append("REVIEW_PACKAGE_STALE")
        if review_package.evidence_hash != evidence_spans_hash(analysis.evidence_spans):
            denials.append("EVIDENCE_HASH_CHANGED")

    if not request.idempotency_key.strip():
        denials.append("IDEMPOTENCY_KEY_INVALID")
    if not request.destination_namespace.startswith(SYNTHETIC_NAMESPACE):
        denials.append("DESTINATION_NAMESPACE_INVALID")
    if request.document_urn != DOCUMENT_URN:
        denials.append("DOCUMENT_URN_INVALID")
    if tuple(request.related_asset_urns) != SUPPORTED_RELATED_ASSETS:
        denials.append("RELATED_ASSETS_UNSUPPORTED")

    # Re-run mandatory validators against live gateway/source.
    live = validate_analysis(analysis, gateway, settings, attempt_number=1, max_retries=0)
    if not live.attempt.passed:
        denials.append("LIVE_VALIDATION_FAILED")
        denials.extend(f"LIVE:{code}" for code in live.blocking_failures)

    for claim in analysis.claims:
        if claim.evidence is None and claim.claim_kind.value == "POTENTIAL_IMPACT":
            denials.append(f"MISSING_EVIDENCE:{claim.claim_id}")
        if claim.lineage_path is not None and len(claim.lineage_path.ordered_edges) > 0:
            for edge in claim.lineage_path.ordered_edges:
                path = gateway.get_lineage_path(
                    edge.upstream_urn,
                    edge.downstream_urn,
                    max_depth=1,
                )
                if path is None:
                    denials.append(
                        f"EDGE_MISSING:{edge.upstream_urn}->{edge.downstream_urn}"
                    )

    return PublicationGateResult(
        allowed=not denials,
        denial_reasons=tuple(dict.fromkeys(denials)),
    )
