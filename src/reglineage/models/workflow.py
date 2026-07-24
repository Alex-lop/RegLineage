"""Immutable typed records for the Phase 1B review and publication workflow."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from reglineage.models.asset import AssetSnapshot
from reglineage.models.evidence import EvidenceSpan
from reglineage.models.impact import CandidateImpact, CandidateStatus
from reglineage.models.lineage import LineagePath
from reglineage.models.obligation import RegulatoryObligation
from reglineage.models.source import SourceManifest

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class AnalysisState(StrEnum):
    DRAFT = "DRAFT"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    RETRYING = "RETRYING"
    MACHINE_VALIDATED = "MACHINE_VALIDATED"
    AWAITING_HUMAN_REVIEW = "AWAITING_HUMAN_REVIEW"
    APPROVED = "APPROVED"
    PUBLISHING = "PUBLISHING"
    PUBLISHED = "PUBLISHED"
    ESCALATED = "ESCALATED"
    REJECTED = "REJECTED"
    APPROVAL_INVALIDATED = "APPROVAL_INVALIDATED"
    PUBLICATION_FAILED = "PUBLICATION_FAILED"


class ClaimKind(StrEnum):
    POTENTIAL_IMPACT = "POTENTIAL_IMPACT"
    CONTEXT_ONLY = "CONTEXT_ONLY"
    UNRESOLVED = "UNRESOLVED"


class ReviewDecisionType(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REQUEST_CHANGES = "REQUEST_CHANGES"


@dataclass(frozen=True, slots=True)
class ImpactClaim:
    claim_id: str
    asset_urn: str
    claim_kind: ClaimKind
    statement: str
    evidence: EvidenceSpan | None
    lineage_path: LineagePath | None
    candidate_status: CandidateStatus
    unresolved_dimensions: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.claim_id.strip():
            raise ValueError("Claim ID is required")
        if not self.asset_urn.startswith("urn:li:"):
            raise ValueError("Claim asset must be a DataHub URN")
        if not self.statement.strip():
            raise ValueError("Claim statement is required")
        lowered = self.statement.lower()
        for banned in ("compliant", "noncompliant", "violation", "unlawful", "lawful"):
            if banned in lowered:
                raise ValueError(
                    f"Claim statement must not contain legal conclusion language: {banned}"
                )


@dataclass(frozen=True, slots=True)
class ImpactAnalysis:
    analysis_id: str
    analysis_version: int
    state: AnalysisState
    source: SourceManifest
    obligation: RegulatoryObligation
    evidence_spans: tuple[EvidenceSpan, ...]
    asset_snapshots: tuple[AssetSnapshot, ...]
    candidate_impacts: tuple[CandidateImpact, ...]
    claims: tuple[ImpactClaim, ...]
    schema_version: str
    created_at: datetime
    updated_at: datetime
    analysis_hash: str
    validator_manifest_hash: str
    notes: str = (
        "Technical potential-impact analysis only. Not legal advice. "
        "Applicability remains unresolved without qualified human review."
    )

    def __post_init__(self) -> None:
        if not self.analysis_id.strip():
            raise ValueError("Analysis ID is required")
        if self.analysis_version < 1:
            raise ValueError("Analysis version must be positive")
        if not self.evidence_spans:
            raise ValueError("Analysis requires evidence spans")
        if not self.claims:
            raise ValueError("Analysis requires at least one claim")
        if not _SHA256.fullmatch(self.analysis_hash):
            raise ValueError("Analysis hash must be SHA-256 hex")
        if not _SHA256.fullmatch(self.validator_manifest_hash):
            raise ValueError("Validator manifest hash must be SHA-256 hex")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("Analysis created_at must be timezone-aware")
        if self.updated_at.tzinfo is None or self.updated_at.utcoffset() is None:
            raise ValueError("Analysis updated_at must be timezone-aware")


@dataclass(frozen=True, slots=True)
class ValidationAttempt:
    attempt_id: str
    analysis_id: str
    analysis_version: int
    attempt_number: int
    passed: bool
    blocking_failures: tuple[str, ...]
    nonblocking_requirements: tuple[str, ...]
    checked_claims: tuple[str, ...]
    validator_versions: tuple[str, ...]
    analysis_hash_before: str
    analysis_hash_after: str
    retry_permitted: bool
    created_at: datetime

    def __post_init__(self) -> None:
        if self.attempt_number < 1:
            raise ValueError("Validation attempt number must be positive")
        if not _SHA256.fullmatch(self.analysis_hash_before):
            raise ValueError("analysis_hash_before must be SHA-256 hex")
        if not _SHA256.fullmatch(self.analysis_hash_after):
            raise ValueError("analysis_hash_after must be SHA-256 hex")


@dataclass(frozen=True, slots=True)
class RetryRecord:
    retry_id: str
    analysis_id: str
    analysis_version: int
    retry_number: int
    reason_codes: tuple[str, ...]
    original_values: tuple[tuple[str, str], ...]
    corrected_values: tuple[tuple[str, str], ...]
    created_at: datetime

    def __post_init__(self) -> None:
        if self.retry_number < 1:
            raise ValueError("Retry number must be positive")
        if not self.reason_codes:
            raise ValueError("Retry requires at least one reason code")


@dataclass(frozen=True, slots=True)
class ReviewPackage:
    package_id: str
    analysis_id: str
    analysis_version: int
    analysis_hash: str
    source_manifest_hash: str
    evidence_hash: str
    lineage_hash: str
    validator_manifest_hash: str
    frozen_at: datetime
    package_hash: str
    unresolved_dimensions: tuple[str, ...]
    mlmodel_disposition: str

    def __post_init__(self) -> None:
        for value in (
            self.analysis_hash,
            self.source_manifest_hash,
            self.evidence_hash,
            self.lineage_hash,
            self.validator_manifest_hash,
            self.package_hash,
        ):
            if not _SHA256.fullmatch(value):
                raise ValueError("Review package hashes must be SHA-256 hex")
        if self.frozen_at.tzinfo is None or self.frozen_at.utcoffset() is None:
            raise ValueError("Review package frozen_at must be timezone-aware")


@dataclass(frozen=True, slots=True)
class HumanReviewDecision:
    decision_id: str
    analysis_id: str
    analysis_version: int
    decision: ReviewDecisionType
    reviewer_id: str
    rationale: str
    approved_analysis_hash: str | None
    mlmodel_marked_context_only: bool
    decided_at: datetime

    def __post_init__(self) -> None:
        if not self.reviewer_id.strip():
            raise ValueError("Reviewer identity is required")
        if not self.rationale.strip():
            raise ValueError("Review rationale is required")
        if self.decision == ReviewDecisionType.APPROVE:
            if not self.approved_analysis_hash or not _SHA256.fullmatch(
                self.approved_analysis_hash
            ):
                raise ValueError("Approval requires a bound analysis hash")
        if self.decided_at.tzinfo is None or self.decided_at.utcoffset() is None:
            raise ValueError("Decision timestamp must be timezone-aware")


@dataclass(frozen=True, slots=True)
class ApprovalRecord:
    approval_id: str
    analysis_id: str
    analysis_version: int
    approved_analysis_hash: str
    source_manifest_hash: str
    graph_path_hash: str
    validator_manifest_hash: str
    reviewer_id: str
    decision_id: str
    approved_at: datetime

    def __post_init__(self) -> None:
        for value in (
            self.approved_analysis_hash,
            self.source_manifest_hash,
            self.graph_path_hash,
            self.validator_manifest_hash,
        ):
            if not _SHA256.fullmatch(value):
                raise ValueError("Approval hashes must be SHA-256 hex")


@dataclass(frozen=True, slots=True)
class PublicationRequest:
    request_id: str
    analysis_id: str
    analysis_version: int
    approved_analysis_hash: str
    idempotency_key: str
    destination_namespace: str
    document_urn: str
    related_asset_urns: tuple[str, ...]
    requested_by: str
    requested_at: datetime
    content_hash: str

    def __post_init__(self) -> None:
        if not self.idempotency_key.strip():
            raise ValueError("Publication idempotency key is required")
        if not self.document_urn.startswith("urn:li:document:"):
            raise ValueError("Publication destination must be a Document URN")
        if not _SHA256.fullmatch(self.approved_analysis_hash):
            raise ValueError("Publication approved hash must be SHA-256 hex")
        if not _SHA256.fullmatch(self.content_hash):
            raise ValueError("Publication content hash must be SHA-256 hex")


@dataclass(frozen=True, slots=True)
class PublicationReceipt:
    receipt_id: str
    request_id: str
    analysis_id: str
    analysis_version: int
    document_urn: str
    content_hash: str
    related_asset_urns: tuple[str, ...]
    idempotency_key: str
    published_at: datetime
    was_duplicate: bool
    read_back_verified: bool

    def __post_init__(self) -> None:
        if not _SHA256.fullmatch(self.content_hash):
            raise ValueError("Publication receipt content hash must be SHA-256 hex")


@dataclass(frozen=True, slots=True)
class AuditEvent:
    event_id: str
    event_type: str
    actor: str
    analysis_id: str
    analysis_version: int
    previous_state: AnalysisState | None
    new_state: AnalysisState | None
    input_hash: str | None
    output_hash: str | None
    validation_result: str | None
    retry_reason: str | None
    review_rationale: str | None
    publication_result: str | None
    created_at: datetime
    previous_event_hash: str | None
    event_hash: str

    def __post_init__(self) -> None:
        if not self.event_id.strip() or not self.event_type.strip():
            raise ValueError("Audit event ID and type are required")
        if not self.actor.strip():
            raise ValueError("Audit actor is required")
        if not _SHA256.fullmatch(self.event_hash):
            raise ValueError("Audit event hash must be SHA-256 hex")
        if self.previous_event_hash is not None and not _SHA256.fullmatch(
            self.previous_event_hash
        ):
            raise ValueError("Previous audit event hash must be SHA-256 hex")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("Audit timestamp must be timezone-aware")
