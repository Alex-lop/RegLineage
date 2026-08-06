"""Canonical Data Use Policy parsing and deterministic applicability resolution."""

from __future__ import annotations

import json
import re
from dataclasses import MISSING, dataclass, fields
from datetime import datetime, timezone
from enum import StrEnum
from typing import Mapping

from reglineage.canonical import canonical_sha256, sha256_text

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_REVIEWER_URN = re.compile(r"^urn:li:corpuser:[^\s]+$")


class PolicyStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class RegulatoryDisposition(StrEnum):
    NO_ADDITIONAL_RESTRICTION = "NO_ADDITIONAL_RESTRICTION"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    POLICY_REPLACEMENT_REQUIRED = "POLICY_REPLACEMENT_REQUIRED"


class PolicyResolutionCode(StrEnum):
    POLICY_DOCUMENTS_MISSING = "POLICY_DOCUMENTS_MISSING"
    NON_AUTHORIZING_DOCUMENTS_ONLY = "NON_AUTHORIZING_DOCUMENTS_ONLY"
    MALFORMED_RELEVANT_DOCUMENT = "MALFORMED_RELEVANT_DOCUMENT"
    POLICY_UNPUBLISHED = "POLICY_UNPUBLISHED"
    POLICY_NOT_APPROVED = "POLICY_NOT_APPROVED"
    POLICY_INACTIVE = "POLICY_INACTIVE"
    POLICY_NOT_EFFECTIVE = "POLICY_NOT_EFFECTIVE"
    POLICY_EXPIRED = "POLICY_EXPIRED"
    POLICY_JURISDICTION_MISMATCH = "POLICY_JURISDICTION_MISMATCH"
    POLICY_ASSETS_MISSING = "POLICY_ASSETS_MISSING"
    POLICY_PURPOSE_DENIED = "POLICY_PURPOSE_DENIED"
    POLICY_OUTPUT_DENIED = "POLICY_OUTPUT_DENIED"
    POLICY_FIELD_DENIED = "POLICY_FIELD_DENIED"
    POLICY_DIMENSION_DENIED = "POLICY_DIMENSION_DENIED"
    POLICY_REVIEWERS_MISSING = "POLICY_REVIEWERS_MISSING"
    REGULATORY_EVIDENCE_MISSING = "REGULATORY_EVIDENCE_MISSING"
    REGULATORY_EVIDENCE_HASH_MISMATCH = "REGULATORY_EVIDENCE_HASH_MISMATCH"
    REGULATORY_REVIEW_REQUIRED = "REGULATORY_REVIEW_REQUIRED"
    POLICY_REPLACEMENT_REQUIRED = "POLICY_REPLACEMENT_REQUIRED"
    MULTIPLE_APPLICABLE_POLICIES = "MULTIPLE_APPLICABLE_POLICIES"
    POLICY_RESOLUTION_SET_CHANGED = "POLICY_RESOLUTION_SET_CHANGED"


def _aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _parse_time(value: object, name: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    _aware(parsed, name)
    return parsed


def _validate_hash(value: object, hash_field: str) -> None:
    actual = getattr(value, hash_field)
    payload = {
        field.name: getattr(value, field.name)
        for field in fields(value)
        if field.name != hash_field
    }
    if not _SHA256.fullmatch(actual) or canonical_sha256(payload) != actual:
        raise ValueError(f"{hash_field} does not match canonical content")


@dataclass(frozen=True, slots=True)
class ReviewerRequirement:
    role: str
    allowed_principal_urns: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.role.strip() or not self.allowed_principal_urns:
            raise ValueError("Review role and allowed principals are required")
        if any(not _REVIEWER_URN.fullmatch(item) for item in self.allowed_principal_urns):
            raise ValueError("Review principals must be DataHub corpuser URNs")


@dataclass(frozen=True, slots=True)
class RegulatoryEvidenceReference:
    document_urn: str
    expected_snapshot_hash: str

    def __post_init__(self) -> None:
        if not self.document_urn.startswith("urn:li:document:"):
            raise ValueError("Regulatory evidence must be a DataHub Document URN")
        if not _SHA256.fullmatch(self.expected_snapshot_hash):
            raise ValueError("Regulatory evidence snapshot hash must be SHA-256")


@dataclass(frozen=True, slots=True)
class DataUsePolicyContract:
    schema_version: str
    policy_id: str
    version: int
    status: PolicyStatus
    effective_at: datetime
    expires_at: datetime
    jurisdiction: str
    authorized_purposes: tuple[str, ...]
    covered_dataset_urns: tuple[str, ...]
    allowed_output_classes: tuple[str, ...]
    allowed_fields: tuple[str, ...]
    allowed_dimensions: tuple[str, ...]
    prohibited_fields: tuple[str, ...]
    prohibited_dimensions: tuple[str, ...]
    minimum_cohort_size: int
    plan_review: ReviewerRequirement
    result_review: ReviewerRequirement
    regulatory_evidence: tuple[RegulatoryEvidenceReference, ...]
    contract_hash: str

    def __post_init__(self) -> None:
        if not self.schema_version.strip() or not self.policy_id.strip():
            raise ValueError("Policy schema version and ID are required")
        if self.version < 1 or self.minimum_cohort_size < 2:
            raise ValueError("Policy version and minimum cohort must be positive")
        _aware(self.effective_at, "Policy effective_at")
        _aware(self.expires_at, "Policy expires_at")
        if self.expires_at <= self.effective_at:
            raise ValueError("Policy expiration must follow its effective time")
        required = (
            self.authorized_purposes,
            self.covered_dataset_urns,
            self.allowed_output_classes,
            self.allowed_fields,
            self.allowed_dimensions,
            self.regulatory_evidence,
        )
        if any(not item for item in required):
            raise ValueError("Policy authorization scope is incomplete")
        if any(not urn.startswith("urn:li:dataset:") for urn in self.covered_dataset_urns):
            raise ValueError("Policy assets must be DataHub Dataset URNs")
        if set(self.allowed_fields) & set(self.prohibited_fields):
            raise ValueError("A policy field cannot be both allowed and prohibited")
        if set(self.allowed_dimensions) & set(self.prohibited_dimensions):
            raise ValueError("A policy dimension cannot be both allowed and prohibited")
        _validate_hash(self, "contract_hash")


@dataclass(frozen=True, slots=True)
class ContextEvidenceSnapshot:
    document_urn: str
    context_kind: str
    publication_status: str
    approval_status: str
    jurisdiction: str
    related_asset_urns: tuple[str, ...]
    effective_at: datetime
    expires_at: datetime
    content_hash: str
    source_hash: str | None
    regulatory_disposition: RegulatoryDisposition | None
    snapshot_hash: str

    def __post_init__(self) -> None:
        if not self.document_urn.startswith("urn:li:document:"):
            raise ValueError("Context evidence requires a DataHub Document URN")
        _aware(self.effective_at, "Context effective_at")
        _aware(self.expires_at, "Context expires_at")
        if self.expires_at <= self.effective_at:
            raise ValueError(
                "Context is not currently effective: expiration must follow its effective time"
            )
        _validate_hash(self, "snapshot_hash")


@dataclass(frozen=True, slots=True)
class ApplicablePolicyEvidence:
    policy_document_urn: str
    policy_id: str
    policy_version: int
    policy_hash: str
    document_snapshot: ContextEvidenceSnapshot
    policy_resolution_set_fingerprint: str
    regulatory_snapshots: tuple[ContextEvidenceSnapshot, ...]
    authorized_purposes: tuple[str, ...]
    covered_dataset_urns: tuple[str, ...]
    allowed_output_classes: tuple[str, ...]
    allowed_fields: tuple[str, ...]
    allowed_dimensions: tuple[str, ...]
    prohibited_fields: tuple[str, ...]
    prohibited_dimensions: tuple[str, ...]
    minimum_cohort_size: int
    plan_review: ReviewerRequirement
    result_review: ReviewerRequirement
    effective_at: datetime
    expires_at: datetime
    jurisdiction: str
    evidence_hash: str

    def __post_init__(self) -> None:
        if self.policy_version < 1 or self.minimum_cohort_size < 2:
            raise ValueError("Applicable policy version and cohort size are invalid")
        if self.policy_document_urn != self.document_snapshot.document_urn:
            raise ValueError("Policy evidence document snapshots do not match")
        if any(
            not _SHA256.fullmatch(item)
            for item in (self.policy_hash, self.policy_resolution_set_fingerprint)
        ):
            raise ValueError("Applicable policy hashes must be SHA-256")
        _validate_hash(self, "evidence_hash")

    @property
    def context_snapshot_hashes(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                {
                    self.document_snapshot.snapshot_hash,
                    *(item.snapshot_hash for item in self.regulatory_snapshots),
                }
            )
        )


@dataclass(frozen=True, slots=True)
class PolicyResolutionFailure:
    code: PolicyResolutionCode
    subject: str
    detail: str


@dataclass(frozen=True, slots=True)
class PolicyResolutionResult:
    evidence: ApplicablePolicyEvidence | None
    resolution_set_fingerprint: str
    failures: tuple[PolicyResolutionFailure, ...]

    @property
    def authorized(self) -> bool:
        return self.evidence is not None and not self.failures


def with_policy_hash(cls: type, /, **values: object):
    hash_fields = {
        DataUsePolicyContract: "contract_hash",
        ContextEvidenceSnapshot: "snapshot_hash",
        ApplicablePolicyEvidence: "evidence_hash",
    }
    hash_field = hash_fields.get(cls)
    if hash_field is None:
        raise TypeError(f"No policy hash registered for {cls.__name__}")
    complete = dict(values)
    for field in fields(cls):
        if field.name == hash_field or field.name in complete:
            continue
        if field.default is not MISSING:
            complete[field.name] = field.default
        elif field.default_factory is not MISSING:
            complete[field.name] = field.default_factory()
    return cls(**complete, **{hash_field: canonical_sha256(complete)})


def contract_from_json(text: str) -> DataUsePolicyContract:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Policy body is not JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("Policy body must be a JSON object")
    required = {field.name for field in fields(DataUsePolicyContract)}
    if set(value) != required:
        raise ValueError("Policy body fields do not match the canonical schema")
    try:
        plan_review = ReviewerRequirement(
            role=value["plan_review"]["role"],
            allowed_principal_urns=tuple(value["plan_review"]["allowed_principal_urns"]),
        )
        result_review = ReviewerRequirement(
            role=value["result_review"]["role"],
            allowed_principal_urns=tuple(value["result_review"]["allowed_principal_urns"]),
        )
        regulatory = tuple(
            RegulatoryEvidenceReference(
                document_urn=item["document_urn"],
                expected_snapshot_hash=item["expected_snapshot_hash"],
            )
            for item in value["regulatory_evidence"]
        )
        return DataUsePolicyContract(
            schema_version=value["schema_version"],
            policy_id=value["policy_id"],
            version=value["version"],
            status=PolicyStatus(value["status"]),
            effective_at=_parse_time(value["effective_at"], "Policy effective_at"),
            expires_at=_parse_time(value["expires_at"], "Policy expires_at"),
            jurisdiction=value["jurisdiction"],
            authorized_purposes=tuple(value["authorized_purposes"]),
            covered_dataset_urns=tuple(value["covered_dataset_urns"]),
            allowed_output_classes=tuple(value["allowed_output_classes"]),
            allowed_fields=tuple(value["allowed_fields"]),
            allowed_dimensions=tuple(value["allowed_dimensions"]),
            prohibited_fields=tuple(value["prohibited_fields"]),
            prohibited_dimensions=tuple(value["prohibited_dimensions"]),
            minimum_cohort_size=value["minimum_cohort_size"],
            plan_review=plan_review,
            result_review=result_review,
            regulatory_evidence=regulatory,
            contract_hash=value["contract_hash"],
        )
    except (KeyError, TypeError) as exc:
        raise ValueError("Policy body has malformed values") from exc


def snapshot_context_document(
    document_urn: str, document: Mapping[str, object]
) -> ContextEvidenceSnapshot:
    custom = document.get("custom_properties")
    if not isinstance(custom, Mapping):
        raise ValueError("Context Document properties are malformed")
    required = (
        "reglineage_context_kind",
        "reglineage_approval_status",
        "reglineage_jurisdiction",
        "reglineage_effective_at",
        "reglineage_expires_at",
        "reglineage_artifact_hash",
    )
    if any(not custom.get(name) for name in required):
        raise ValueError("Context Document governance metadata is incomplete")
    text = str(document.get("text") or "")
    content_hash = str(custom["reglineage_artifact_hash"])
    if not _SHA256.fullmatch(content_hash) or content_hash != sha256_text(text):
        raise ValueError("Context Document content hash mismatch")
    kind = str(custom["reglineage_context_kind"])
    disposition = (
        RegulatoryDisposition(str(custom["reglineage_regulatory_disposition"]))
        if kind == "REGULATORY_IMPACT"
        else None
    )
    return with_policy_hash(
        ContextEvidenceSnapshot,
        document_urn=document_urn,
        context_kind=kind,
        publication_status=str(document.get("status") or ""),
        approval_status=str(custom["reglineage_approval_status"]),
        jurisdiction=str(custom["reglineage_jurisdiction"]),
        related_asset_urns=tuple(
            sorted(str(item) for item in document.get("related_asset_urns", ()))
        ),
        effective_at=_parse_time(custom["reglineage_effective_at"], "Context effective_at"),
        expires_at=_parse_time(custom["reglineage_expires_at"], "Context expires_at"),
        content_hash=content_hash,
        source_hash=(
            str(custom["reglineage_source_hash"])
            if custom.get("reglineage_source_hash")
            else None
        ),
        regulatory_disposition=disposition,
    )


def _relevant(document: Mapping[str, object]) -> bool:
    custom = document.get("custom_properties")
    kind = str(custom.get("reglineage_context_kind") or "") if isinstance(custom, Mapping) else ""
    title = str(document.get("title") or "").lower()
    return kind in {"DATA_USE_POLICY", "REGULATORY_IMPACT"} or any(
        phrase in title for phrase in ("data use policy", "regulatory impact")
    )


def _failure(
    code: PolicyResolutionCode, subject: str, detail: str
) -> PolicyResolutionResult:
    return PolicyResolutionResult(
        evidence=None,
        resolution_set_fingerprint="0" * 64,
        failures=(PolicyResolutionFailure(code, subject, detail),),
    )


def resolve_policy_documents(
    documents: Mapping[str, Mapping[str, object]],
    *,
    jurisdiction: str,
    purpose: str,
    requested_dataset_urns: tuple[str, ...],
    requested_fields: tuple[str, ...],
    requested_dimensions: tuple[str, ...],
    requested_output_class: str,
    now: datetime | None = None,
) -> PolicyResolutionResult:
    """Select exactly one current authorizing policy from the complete relevant set."""

    clock = now or datetime.now(timezone.utc)
    relevant = {
        urn: dict(document)
        for urn, document in documents.items()
        if _relevant(document)
    }
    fingerprint = canonical_sha256(
        tuple(
            (urn, canonical_sha256(document))
            for urn, document in sorted(relevant.items())
        )
    )
    if not relevant:
        return PolicyResolutionResult(
            None,
            fingerprint,
            (
                PolicyResolutionFailure(
                    PolicyResolutionCode.POLICY_DOCUMENTS_MISSING,
                    "context_catalog",
                    "No relevant DataHub Context Documents were found",
                ),
            ),
        )

    snapshots: dict[str, ContextEvidenceSnapshot] = {}
    malformed: list[PolicyResolutionFailure] = []
    for urn, document in relevant.items():
        try:
            snapshots[urn] = snapshot_context_document(urn, document)
        except (KeyError, TypeError, ValueError) as exc:
            malformed.append(
                PolicyResolutionFailure(
                    PolicyResolutionCode.MALFORMED_RELEVANT_DOCUMENT,
                    urn,
                    str(exc),
                )
            )
    if malformed:
        return PolicyResolutionResult(None, fingerprint, tuple(malformed))

    policy_urns = tuple(
        urn
        for urn, snapshot in snapshots.items()
        if snapshot.context_kind == "DATA_USE_POLICY"
    )
    if not policy_urns:
        return PolicyResolutionResult(
            None,
            fingerprint,
            (
                PolicyResolutionFailure(
                    PolicyResolutionCode.NON_AUTHORIZING_DOCUMENTS_ONLY,
                    "context_catalog",
                    "Regulatory evidence cannot authorize analytics",
                ),
            ),
        )

    applicable: list[tuple[str, DataUsePolicyContract]] = []
    rejected: list[PolicyResolutionFailure] = []
    regulatory = {
        urn: snapshot
        for urn, snapshot in snapshots.items()
        if snapshot.context_kind == "REGULATORY_IMPACT"
    }
    for urn in policy_urns:
        document = relevant[urn]
        snapshot = snapshots[urn]
        try:
            raw_contract = json.loads(str(document.get("text") or ""))
        except json.JSONDecodeError:
            raw_contract = None
        if isinstance(raw_contract, Mapping) and any(
            not isinstance(raw_contract.get(name), Mapping)
            or not str(raw_contract[name].get("role") or "").strip()
            or not raw_contract[name].get("allowed_principal_urns")
            for name in ("plan_review", "result_review")
        ):
            rejected.append(
                PolicyResolutionFailure(
                    PolicyResolutionCode.POLICY_REVIEWERS_MISSING,
                    urn,
                    "Policy plan and result reviewer roles require allowed principals",
                )
            )
            continue
        try:
            contract = contract_from_json(str(document.get("text") or ""))
        except ValueError as exc:
            rejected.append(
                PolicyResolutionFailure(
                    PolicyResolutionCode.MALFORMED_RELEVANT_DOCUMENT, urn, str(exc)
                )
            )
            continue
        custom = document["custom_properties"]
        assert isinstance(custom, Mapping)
        consistent = (
            str(custom.get("reglineage_policy_id")) == contract.policy_id
            and str(custom.get("reglineage_policy_version")) == str(contract.version)
            and str(custom.get("reglineage_policy_status")) == contract.status.value
            and str(custom.get("reglineage_contract_hash")) == contract.contract_hash
            and snapshot.jurisdiction == contract.jurisdiction
            and snapshot.effective_at == contract.effective_at
            and snapshot.expires_at == contract.expires_at
            and set(snapshot.related_asset_urns) == set(contract.covered_dataset_urns)
        )
        if not consistent:
            rejected.append(
                PolicyResolutionFailure(
                    PolicyResolutionCode.MALFORMED_RELEVANT_DOCUMENT,
                    urn,
                    "Policy body, properties, assets, or hashes are inconsistent",
                )
            )
            continue
        checks = (
            (snapshot.publication_status == "PUBLISHED", PolicyResolutionCode.POLICY_UNPUBLISHED),
            (snapshot.approval_status == "APPROVED", PolicyResolutionCode.POLICY_NOT_APPROVED),
            (contract.status == PolicyStatus.ACTIVE, PolicyResolutionCode.POLICY_INACTIVE),
            (clock >= contract.effective_at, PolicyResolutionCode.POLICY_NOT_EFFECTIVE),
            (clock < contract.expires_at, PolicyResolutionCode.POLICY_EXPIRED),
            (contract.jurisdiction == jurisdiction, PolicyResolutionCode.POLICY_JURISDICTION_MISMATCH),
            (purpose in contract.authorized_purposes, PolicyResolutionCode.POLICY_PURPOSE_DENIED),
            (requested_output_class in contract.allowed_output_classes, PolicyResolutionCode.POLICY_OUTPUT_DENIED),
            (set(requested_dataset_urns) == set(contract.covered_dataset_urns), PolicyResolutionCode.POLICY_ASSETS_MISSING),
            (
                set(requested_fields).issubset(contract.allowed_fields)
                and not set(requested_fields).intersection(contract.prohibited_fields),
                PolicyResolutionCode.POLICY_FIELD_DENIED,
            ),
            (
                set(requested_dimensions).issubset(contract.allowed_dimensions)
                and not set(requested_dimensions).intersection(contract.prohibited_dimensions),
                PolicyResolutionCode.POLICY_DIMENSION_DENIED,
            ),
            (
                bool(contract.plan_review.allowed_principal_urns)
                and bool(contract.result_review.allowed_principal_urns),
                PolicyResolutionCode.POLICY_REVIEWERS_MISSING,
            ),
        )
        failed = next((code for passed, code in checks if not passed), None)
        if failed is not None:
            rejected.append(PolicyResolutionFailure(failed, urn, failed.value))
            continue
        references = {item.document_urn: item for item in contract.regulatory_evidence}
        if set(references) != set(regulatory):
            rejected.append(
                PolicyResolutionFailure(
                    PolicyResolutionCode.REGULATORY_EVIDENCE_MISSING,
                    urn,
                    "Policy regulatory references do not match the relevant set",
                )
            )
            continue
        invalid_regulatory = next(
            (
                evidence_urn
                for evidence_urn, item in regulatory.items()
                if item.publication_status != "PUBLISHED"
                or item.approval_status != "APPROVED"
                or item.jurisdiction != jurisdiction
                or clock < item.effective_at
                or clock >= item.expires_at
            ),
            None,
        )
        if invalid_regulatory is not None:
            rejected.append(
                PolicyResolutionFailure(
                    PolicyResolutionCode.REGULATORY_EVIDENCE_MISSING,
                    invalid_regulatory,
                    "Referenced regulatory evidence is not current and approved",
                )
            )
            continue
        mismatched = [
            evidence_urn
            for evidence_urn, reference in references.items()
            if regulatory[evidence_urn].snapshot_hash != reference.expected_snapshot_hash
        ]
        if mismatched:
            rejected.append(
                PolicyResolutionFailure(
                    PolicyResolutionCode.REGULATORY_EVIDENCE_HASH_MISMATCH,
                    mismatched[0],
                    "Regulatory evidence snapshot changed",
                )
            )
            continue
        disposition = next(
            (
                item.regulatory_disposition
                for item in regulatory.values()
                if item.regulatory_disposition
                != RegulatoryDisposition.NO_ADDITIONAL_RESTRICTION
            ),
            None,
        )
        if disposition is not None:
            code = (
                PolicyResolutionCode.REGULATORY_REVIEW_REQUIRED
                if disposition == RegulatoryDisposition.REVIEW_REQUIRED
                else PolicyResolutionCode.POLICY_REPLACEMENT_REQUIRED
            )
            rejected.append(PolicyResolutionFailure(code, urn, disposition.value))
            continue
        applicable.append((urn, contract))

    if len(applicable) > 1:
        return PolicyResolutionResult(
            None,
            fingerprint,
            (
                PolicyResolutionFailure(
                    PolicyResolutionCode.MULTIPLE_APPLICABLE_POLICIES,
                    "context_catalog",
                    "Exactly one applicable active policy is required",
                ),
            ),
        )
    if not applicable:
        failures = tuple(rejected) or (
            PolicyResolutionFailure(
                PolicyResolutionCode.NON_AUTHORIZING_DOCUMENTS_ONLY,
                "context_catalog",
                "No policy authorizes the requested use",
            ),
        )
        return PolicyResolutionResult(None, fingerprint, failures)

    urn, contract = applicable[0]
    evidence = with_policy_hash(
        ApplicablePolicyEvidence,
        policy_document_urn=urn,
        policy_id=contract.policy_id,
        policy_version=contract.version,
        policy_hash=contract.contract_hash,
        document_snapshot=snapshots[urn],
        policy_resolution_set_fingerprint=fingerprint,
        regulatory_snapshots=tuple(regulatory[urn] for urn in sorted(regulatory)),
        authorized_purposes=contract.authorized_purposes,
        covered_dataset_urns=contract.covered_dataset_urns,
        allowed_output_classes=contract.allowed_output_classes,
        allowed_fields=contract.allowed_fields,
        allowed_dimensions=contract.allowed_dimensions,
        prohibited_fields=contract.prohibited_fields,
        prohibited_dimensions=contract.prohibited_dimensions,
        minimum_cohort_size=contract.minimum_cohort_size,
        plan_review=contract.plan_review,
        result_review=contract.result_review,
        effective_at=contract.effective_at,
        expires_at=contract.expires_at,
        jurisdiction=contract.jurisdiction,
    )
    return PolicyResolutionResult(evidence, fingerprint, ())
