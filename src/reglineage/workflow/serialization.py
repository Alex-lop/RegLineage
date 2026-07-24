"""Deterministic JSON reconstitution for workflow records."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Mapping

from reglineage.models import (
    AssetSnapshot,
    CandidateImpact,
    CandidateStatus,
    EvidenceSpan,
    LineageEdge,
    LineagePath,
    RegulatoryObligation,
    SourceManifest,
)
from reglineage.models.workflow import (
    AnalysisState,
    ApprovalRecord,
    AuditEvent,
    ClaimKind,
    HumanReviewDecision,
    ImpactAnalysis,
    ImpactClaim,
    PublicationReceipt,
    PublicationRequest,
    RetryRecord,
    ReviewDecisionType,
    ReviewPackage,
    ValidationAttempt,
)


def _dt(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def evidence_from_dict(data: Mapping[str, Any]) -> EvidenceSpan:
    return EvidenceSpan(**data)


def optional_evidence_from_dict(
    data: Mapping[str, Any] | None,
) -> EvidenceSpan | None:
    if data is None:
        return None
    return evidence_from_dict(data)


def lineage_edge_from_dict(data: Mapping[str, Any]) -> LineageEdge:
    return LineageEdge(
        upstream_urn=data["upstream_urn"],
        downstream_urn=data["downstream_urn"],
        relationship_type=data["relationship_type"],
        source=data["source"],
        observed_at=_dt(data["observed_at"]),
    )


def lineage_path_from_dict(data: Mapping[str, Any] | None) -> LineagePath | None:
    if data is None:
        return None
    return LineagePath(
        ordered_urns=tuple(data["ordered_urns"]),
        ordered_edges=tuple(
            lineage_edge_from_dict(edge) for edge in data["ordered_edges"]
        ),
        start_urn=data["start_urn"],
        end_urn=data["end_urn"],
        max_depth_used=data["max_depth_used"],
        snapshot_time=_dt(data["snapshot_time"]),
        snapshot_fingerprint=data["snapshot_fingerprint"],
    )


def asset_from_dict(data: Mapping[str, Any]) -> AssetSnapshot:
    return AssetSnapshot(
        urn=data["urn"],
        asset_type=data["asset_type"],
        name=data["name"],
        owners=tuple(data["owners"]),
        domains=tuple(data["domains"]),
        glossary_terms=tuple(data["glossary_terms"]),
        structured_properties=data["structured_properties"],
        snapshot_time=_dt(data["snapshot_time"]),
    )


def candidate_from_dict(data: Mapping[str, Any]) -> CandidateImpact:
    return CandidateImpact(
        candidate_id=data["candidate_id"],
        obligation_id=data["obligation_id"],
        asset_urn=data["asset_urn"],
        impact_scope=data["impact_scope"],
        rule_hits=tuple(data["rule_hits"]),
        unresolved_dimensions=tuple(data["unresolved_dimensions"]),
        lineage_path=lineage_path_from_dict(data.get("lineage_path")),
        evidence_ids=tuple(data["evidence_ids"]),
        status=CandidateStatus(data["status"]),
    )


def claim_from_dict(data: Mapping[str, Any]) -> ImpactClaim:
    return ImpactClaim(
        claim_id=data["claim_id"],
        asset_urn=data["asset_urn"],
        claim_kind=ClaimKind(data["claim_kind"]),
        statement=data["statement"],
        evidence=optional_evidence_from_dict(data.get("evidence")),
        lineage_path=lineage_path_from_dict(data.get("lineage_path")),
        candidate_status=CandidateStatus(data["candidate_status"]),
        unresolved_dimensions=tuple(data["unresolved_dimensions"]),
    )


def source_from_dict(data: Mapping[str, Any]) -> SourceManifest:
    return SourceManifest(
        source_id=data["source_id"],
        title=data["title"],
        publisher=data["publisher"],
        source_uri=data["source_uri"],
        jurisdiction=data["jurisdiction"],
        legislative_status=data["legislative_status"],
        effective_date=date.fromisoformat(data["effective_date"]),
        local_path=data["local_path"],
        sha256=data["sha256"],
        page_count=data["page_count"],
        schema_version=data["schema_version"],
    )


def obligation_from_dict(data: Mapping[str, Any]) -> RegulatoryObligation:
    return RegulatoryObligation(
        obligation_id=data["obligation_id"],
        subject=data["subject"],
        action=data["action"],
        object=data["object"],
        included_scope=tuple(data["included_scope"]),
        trigger=data["trigger"],
        jurisdiction=data["jurisdiction"],
        effective_date=date.fromisoformat(data["effective_date"]),
        modality=data["modality"],
        qualifications=tuple(data["qualifications"]),
        source_evidence_ids=tuple(data["source_evidence_ids"]),
        schema_version=data["schema_version"],
    )


def analysis_from_dict(data: Mapping[str, Any]) -> ImpactAnalysis:
    return ImpactAnalysis(
        analysis_id=data["analysis_id"],
        analysis_version=data["analysis_version"],
        state=AnalysisState(data["state"]),
        source=source_from_dict(data["source"]),
        obligation=obligation_from_dict(data["obligation"]),
        evidence_spans=tuple(evidence_from_dict(item) for item in data["evidence_spans"]),
        asset_snapshots=tuple(asset_from_dict(item) for item in data["asset_snapshots"]),
        candidate_impacts=tuple(
            candidate_from_dict(item) for item in data["candidate_impacts"]
        ),
        claims=tuple(claim_from_dict(item) for item in data["claims"]),
        schema_version=data["schema_version"],
        created_at=_dt(data["created_at"]),
        updated_at=_dt(data["updated_at"]),
        analysis_hash=data["analysis_hash"],
        validator_manifest_hash=data["validator_manifest_hash"],
        notes=data.get(
            "notes",
            "Technical potential-impact analysis only. Not legal advice. "
            "Applicability remains unresolved without qualified human review.",
        ),
    )


def validation_from_dict(data: Mapping[str, Any]) -> ValidationAttempt:
    return ValidationAttempt(
        attempt_id=data["attempt_id"],
        analysis_id=data["analysis_id"],
        analysis_version=data["analysis_version"],
        attempt_number=data["attempt_number"],
        passed=data["passed"],
        blocking_failures=tuple(data["blocking_failures"]),
        nonblocking_requirements=tuple(data["nonblocking_requirements"]),
        checked_claims=tuple(data["checked_claims"]),
        validator_versions=tuple(data["validator_versions"]),
        analysis_hash_before=data["analysis_hash_before"],
        analysis_hash_after=data["analysis_hash_after"],
        retry_permitted=data["retry_permitted"],
        created_at=_dt(data["created_at"]),
    )


def retry_from_dict(data: Mapping[str, Any]) -> RetryRecord:
    return RetryRecord(
        retry_id=data["retry_id"],
        analysis_id=data["analysis_id"],
        analysis_version=data["analysis_version"],
        retry_number=data["retry_number"],
        reason_codes=tuple(data["reason_codes"]),
        original_values=tuple(tuple(item) for item in data["original_values"]),
        corrected_values=tuple(tuple(item) for item in data["corrected_values"]),
        created_at=_dt(data["created_at"]),
    )


def review_package_from_dict(data: Mapping[str, Any]) -> ReviewPackage:
    return ReviewPackage(
        package_id=data["package_id"],
        analysis_id=data["analysis_id"],
        analysis_version=data["analysis_version"],
        analysis_hash=data["analysis_hash"],
        source_manifest_hash=data["source_manifest_hash"],
        evidence_hash=data["evidence_hash"],
        lineage_hash=data["lineage_hash"],
        validator_manifest_hash=data["validator_manifest_hash"],
        frozen_at=_dt(data["frozen_at"]),
        package_hash=data["package_hash"],
        unresolved_dimensions=tuple(data["unresolved_dimensions"]),
        mlmodel_disposition=data["mlmodel_disposition"],
    )


def decision_from_dict(data: Mapping[str, Any]) -> HumanReviewDecision:
    return HumanReviewDecision(
        decision_id=data["decision_id"],
        analysis_id=data["analysis_id"],
        analysis_version=data["analysis_version"],
        decision=ReviewDecisionType(data["decision"]),
        reviewer_id=data["reviewer_id"],
        rationale=data["rationale"],
        approved_analysis_hash=data.get("approved_analysis_hash"),
        mlmodel_marked_context_only=data["mlmodel_marked_context_only"],
        decided_at=_dt(data["decided_at"]),
    )


def approval_from_dict(data: Mapping[str, Any]) -> ApprovalRecord:
    return ApprovalRecord(
        approval_id=data["approval_id"],
        analysis_id=data["analysis_id"],
        analysis_version=data["analysis_version"],
        approved_analysis_hash=data["approved_analysis_hash"],
        source_manifest_hash=data["source_manifest_hash"],
        graph_path_hash=data["graph_path_hash"],
        validator_manifest_hash=data["validator_manifest_hash"],
        reviewer_id=data["reviewer_id"],
        decision_id=data["decision_id"],
        approved_at=_dt(data["approved_at"]),
    )


def request_from_dict(data: Mapping[str, Any]) -> PublicationRequest:
    return PublicationRequest(
        request_id=data["request_id"],
        analysis_id=data["analysis_id"],
        analysis_version=data["analysis_version"],
        approved_analysis_hash=data["approved_analysis_hash"],
        idempotency_key=data["idempotency_key"],
        destination_namespace=data["destination_namespace"],
        document_urn=data["document_urn"],
        related_asset_urns=tuple(data["related_asset_urns"]),
        requested_by=data["requested_by"],
        requested_at=_dt(data["requested_at"]),
        content_hash=data["content_hash"],
    )


def receipt_from_dict(data: Mapping[str, Any]) -> PublicationReceipt:
    return PublicationReceipt(
        receipt_id=data["receipt_id"],
        request_id=data["request_id"],
        analysis_id=data["analysis_id"],
        analysis_version=data["analysis_version"],
        document_urn=data["document_urn"],
        content_hash=data["content_hash"],
        related_asset_urns=tuple(data["related_asset_urns"]),
        idempotency_key=data["idempotency_key"],
        published_at=_dt(data["published_at"]),
        was_duplicate=data["was_duplicate"],
        read_back_verified=data["read_back_verified"],
    )


def audit_from_dict(data: Mapping[str, Any]) -> AuditEvent:
    previous_state = data.get("previous_state")
    new_state = data.get("new_state")
    return AuditEvent(
        event_id=data["event_id"],
        event_type=data["event_type"],
        actor=data["actor"],
        analysis_id=data["analysis_id"],
        analysis_version=data["analysis_version"],
        previous_state=None if previous_state is None else AnalysisState(previous_state),
        new_state=None if new_state is None else AnalysisState(new_state),
        input_hash=data.get("input_hash"),
        output_hash=data.get("output_hash"),
        validation_result=data.get("validation_result"),
        retry_reason=data.get("retry_reason"),
        review_rationale=data.get("review_rationale"),
        publication_result=data.get("publication_result"),
        created_at=_dt(data["created_at"]),
        previous_event_hash=data.get("previous_event_hash"),
        event_hash=data["event_hash"],
    )
