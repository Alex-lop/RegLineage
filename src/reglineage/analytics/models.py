"""Immutable contracts for governed analytics.

The analytics domain is intentionally independent from the Phase 1 regulatory-impact
models.  Every record that crosses an approval boundary carries a canonical hash.
"""

from __future__ import annotations

import re
from dataclasses import MISSING, dataclass, fields
from datetime import datetime
from enum import StrEnum

from reglineage.canonical import canonical_sha256
from reglineage.analytics.policy_contract import ApplicablePolicyEvidence

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _hash(value: object, hash_field: str) -> str:
    payload = {
        field.name: getattr(value, field.name)
        for field in fields(value)
        if field.name != hash_field
    }
    return canonical_sha256(payload)


def _validate_hash(value: object, hash_field: str) -> None:
    actual = getattr(value, hash_field)
    if not _SHA256.fullmatch(actual):
        raise ValueError(f"{hash_field} must be SHA-256 hex")
    expected = _hash(value, hash_field)
    if actual != expected:
        raise ValueError(f"{hash_field} does not match canonical content")


class ProcessingMode(StrEnum):
    ALLOW_RAW = "ALLOW_RAW"
    ALLOW_SECURE_COMPUTE_ONLY = "ALLOW_SECURE_COMPUTE_ONLY"
    ALLOW_TOKENIZED = "ALLOW_TOKENIZED"
    ALLOW_DERIVED = "ALLOW_DERIVED"
    ALLOW_AGGREGATED = "ALLOW_AGGREGATED"
    REQUIRE_CONSENT = "REQUIRE_CONSENT"
    REQUIRE_REVIEW = "REQUIRE_REVIEW"
    DENY = "DENY"


class Capability(StrEnum):
    """Independently authorized things an analysis may do with one field.

    Accessing data, computing with it, exposing it to a model, describing a
    subject with it, and publishing a derived value are distinct permissions.
    A single processing mode cannot express them, so each is decided, enforced,
    and attested separately.
    """

    ACCESS = "ACCESS"
    COMPUTE = "COMPUTE"
    MODEL_CONTEXT = "MODEL_CONTEXT"
    DESCRIBE = "DESCRIBE"
    PUBLISH = "PUBLISH"


CAPABILITY_ORDER: tuple[Capability, ...] = (
    Capability.ACCESS,
    Capability.COMPUTE,
    Capability.MODEL_CONTEXT,
    Capability.DESCRIBE,
    Capability.PUBLISH,
)


def capability_property_name(capability: Capability) -> str:
    """The DataHub structured-property name that stores this capability."""
    return f"cap_{capability.value.lower()}"


CAPABILITY_PROPERTY_KEYS: tuple[str, ...] = tuple(
    capability_property_name(item) for item in CAPABILITY_ORDER
)


class CapabilityDecision(StrEnum):
    ALLOW = "ALLOW"
    ALLOW_TRANSFORMED = "ALLOW_TRANSFORMED"
    REQUIRE_CONSENT = "REQUIRE_CONSENT"
    REQUIRE_REVIEW = "REQUIRE_REVIEW"
    DENY = "DENY"

    @property
    def permits_use(self) -> bool:
        return self in {
            CapabilityDecision.ALLOW,
            CapabilityDecision.ALLOW_TRANSFORMED,
        }


class ReasonCode(StrEnum):
    POLICY_EVIDENCE_MISSING = "POLICY_EVIDENCE_MISSING"
    POLICY_NOT_EFFECTIVE = "POLICY_NOT_EFFECTIVE"
    POLICY_SCOPE_MISMATCH = "POLICY_SCOPE_MISMATCH"
    POLICY_FIELD_DENIED = "POLICY_FIELD_DENIED"
    POLICY_RESOLUTION_SET_CHANGED = "POLICY_RESOLUTION_SET_CHANGED"
    PURPOSE_ALLOWED = "PURPOSE_ALLOWED"
    PURPOSE_NOT_ALLOWED = "PURPOSE_NOT_ALLOWED"
    DIRECT_IDENTIFIER_TOKENIZATION_REQUIRED = "DIRECT_IDENTIFIER_TOKENIZATION_REQUIRED"
    BIOMETRIC_SECURE_COMPUTE_ONLY = "BIOMETRIC_SECURE_COMPUTE_ONLY"
    CONSENT_MISSING = "CONSENT_MISSING"
    QUALITY_BELOW_THRESHOLD = "QUALITY_BELOW_THRESHOLD"
    PROFILE_STALE = "PROFILE_STALE"
    OWNER_REVIEW_REQUIRED = "OWNER_REVIEW_REQUIRED"
    METADATA_MISSING = "METADATA_MISSING"
    RETENTION_EXPIRED = "RETENTION_EXPIRED"
    JURISDICTION_NOT_SUPPORTED = "JURISDICTION_NOT_SUPPORTED"
    CATEGORY_NOT_REQUESTED = "CATEGORY_NOT_REQUESTED"
    PROCESSING_MODE_NOT_ALLOWED = "PROCESSING_MODE_NOT_ALLOWED"
    JOIN_ALLOWED = "JOIN_ALLOWED"
    JOIN_KEY_TOKENIZATION_REQUIRED = "JOIN_KEY_TOKENIZATION_REQUIRED"
    JOIN_NOT_AUTHORIZED = "JOIN_NOT_AUTHORIZED"
    CROSS_PURPOSE_JOIN = "CROSS_PURPOSE_JOIN"
    SENSITIVE_COMBINATION_REVIEW_REQUIRED = "SENSITIVE_COMBINATION_REVIEW_REQUIRED"
    JOIN_METADATA_MISSING = "JOIN_METADATA_MISSING"
    MODEL_CONTEXT_DENIED_DIRECT_IDENTIFIER = "MODEL_CONTEXT_DENIED_DIRECT_IDENTIFIER"
    MODEL_CONTEXT_DENIED_BIOMETRIC = "MODEL_CONTEXT_DENIED_BIOMETRIC"
    DESCRIBE_REQUIRES_COHORT_AGGREGATION = "DESCRIBE_REQUIRES_COHORT_AGGREGATION"
    PUBLISH_DENIED_PERMISSION_SIGNAL = "PUBLISH_DENIED_PERMISSION_SIGNAL"
    CAPABILITY_NOT_GRANTED_BY_CATALOG = "CAPABILITY_NOT_GRANTED_BY_CATALOG"
    SOURCE_ASSERTION_FAILING = "SOURCE_ASSERTION_FAILING"
    SOURCE_INCIDENT_ACTIVE = "SOURCE_INCIDENT_ACTIVE"


class PermissionCategory(StrEnum):
    ANALYTICS_USE = "ANALYTICS_USE"
    SENSITIVE_DATA_USE = "SENSITIVE_DATA_USE"
    SALE_OR_SHARING = "SALE_OR_SHARING"
    MODEL_TRAINING = "MODEL_TRAINING"
    ADVERTISING = "ADVERTISING"
    ADULT_POPULATION = "ADULT_POPULATION"


class AnalyticsState(StrEnum):
    DRAFT = "DRAFT"
    POLICY_EVALUATED = "POLICY_EVALUATED"
    PLAN_AWAITING_REVIEW = "PLAN_AWAITING_REVIEW"
    PLAN_APPROVED = "PLAN_APPROVED"
    READY_FOR_EXECUTION = "READY_FOR_EXECUTION"
    EXECUTED = "EXECUTED"
    RESULT_AWAITING_REVIEW = "RESULT_AWAITING_REVIEW"
    RESULT_APPROVED = "RESULT_APPROVED"
    PUBLISHING = "PUBLISHING"
    PUBLISHED = "PUBLISHED"
    PLAN_REJECTED = "PLAN_REJECTED"
    EXECUTION_BLOCKED = "EXECUTION_BLOCKED"
    APPROVAL_INVALIDATED = "APPROVAL_INVALIDATED"
    RESULT_REJECTED = "RESULT_REJECTED"
    PUBLICATION_FAILED = "PUBLICATION_FAILED"
    ESCALATED = "ESCALATED"


class ApprovalBoundary(StrEnum):
    PLAN = "PLAN"
    RESULT = "RESULT"


@dataclass(frozen=True, slots=True)
class PurposeContract:
    purpose_id: str
    version: int
    business_question: str
    approved_purpose: str
    requested_population: str
    jurisdiction: str
    requested_data_categories: tuple[str, ...]
    prohibited_outputs: tuple[str, ...]
    requested_by: str
    required_reviewers: tuple[str, ...]
    created_at: datetime
    expires_at: datetime
    purpose_hash: str

    def __post_init__(self) -> None:
        if not all(
            item.strip()
            for item in (
                self.purpose_id,
                self.business_question,
                self.approved_purpose,
                self.requested_population,
                self.jurisdiction,
                self.requested_by,
            )
        ):
            raise ValueError(
                "Purpose identity, scope, question, and requester are required"
            )
        if self.version < 1:
            raise ValueError("Purpose version must be positive")
        if not self.requested_data_categories:
            raise ValueError("Purpose requires requested data categories")
        if not self.prohibited_outputs:
            raise ValueError("Purpose requires explicit prohibited outputs")
        _aware(self.created_at, "Purpose created_at")
        _aware(self.expires_at, "Purpose expires_at")
        if self.expires_at <= self.created_at:
            raise ValueError("Purpose expiration must follow creation")
        _validate_hash(self, "purpose_hash")


@dataclass(frozen=True, slots=True)
class DataUsePassport:
    passport_id: str
    asset_urn: str
    field_path: str
    data_category: str
    source_system: str
    schema_field_type: str
    provenance: tuple[str, ...]
    owners: tuple[str, ...]
    domains: tuple[str, ...]
    classifications: tuple[str, ...]
    sensitivity: str
    permitted_purposes: tuple[str, ...]
    prohibited_purposes: tuple[str, ...]
    allowed_processing_modes: tuple[ProcessingMode, ...]
    required_permissions: tuple[PermissionCategory, ...]
    jurisdictions: tuple[str, ...]
    retention_expires_at: datetime
    quality_score: float
    freshness_observed_at: datetime
    required_reviewers: tuple[str, ...]
    allowed_join_targets: tuple[str, ...]
    metadata_source: str
    metadata_snapshot_hash: str
    # Capability ceilings read from the catalog, as (capability, decision) pairs.
    # A ceiling may only tighten the derived grant, never widen it.
    capability_grants: tuple[tuple[str, str], ...] = ()
    # Canonical hashes of the DataHub aspect groups used to build this passport.
    aspect_fingerprints: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if not self.asset_urn.startswith("urn:li:dataset:"):
            raise ValueError("Passport asset must be a DataHub Dataset URN")
        for name, value in self.capability_grants:
            if name not in {item.value for item in Capability}:
                raise ValueError(f"Unknown capability in catalog grant: {name}")
            if value not in {item.value for item in CapabilityDecision}:
                raise ValueError(f"Unknown capability decision: {value}")
        aspect_names = tuple(name for name, _ in self.aspect_fingerprints)
        if len(aspect_names) != len(set(aspect_names)):
            raise ValueError("Passport aspect fingerprints must be unique")
        if any(
            not name.strip() or not _SHA256.fullmatch(value)
            for name, value in self.aspect_fingerprints
        ):
            raise ValueError("Passport aspect fingerprints must be named SHA-256 hashes")
        if not all(
            item.strip()
            for item in (
                self.passport_id,
                self.field_path,
                self.data_category,
                self.source_system,
                self.schema_field_type,
                self.sensitivity,
                self.metadata_source,
            )
        ):
            raise ValueError("Passport identity and metadata are required")
        if not self.owners or not self.domains or not self.classifications:
            raise ValueError("Passport requires ownership, domain, and classification")
        if not self.permitted_purposes or not self.allowed_processing_modes:
            raise ValueError("Passport requires purpose and processing metadata")
        if not 0.0 <= self.quality_score <= 1.0:
            raise ValueError("Passport quality score must be between zero and one")
        _aware(self.retention_expires_at, "Passport retention_expires_at")
        _aware(self.freshness_observed_at, "Passport freshness_observed_at")
        _validate_hash(self, "metadata_snapshot_hash")


@dataclass(frozen=True, slots=True)
class PermissionGrant:
    category: PermissionCategory
    allowed: bool
    purposes: tuple[str, ...]
    data_categories: tuple[str, ...]
    effective_at: datetime
    expires_at: datetime
    source: str

    def __post_init__(self) -> None:
        if not self.source.strip() or not self.purposes:
            raise ValueError("Permission source and purposes are required")
        _aware(self.effective_at, "Permission effective_at")
        _aware(self.expires_at, "Permission expires_at")
        if self.expires_at <= self.effective_at:
            raise ValueError("Permission expiration must follow effective date")


@dataclass(frozen=True, slots=True)
class UserPermissionState:
    permission_state_id: str
    population: str
    jurisdiction: str
    grants: tuple[PermissionGrant, ...]
    observed_at: datetime
    permission_hash: str

    def __post_init__(self) -> None:
        if not self.permission_state_id.strip() or not self.population.strip():
            raise ValueError("Permission state identity and population are required")
        if not self.grants:
            raise ValueError("Permission state requires explicit grants")
        _aware(self.observed_at, "Permission observed_at")
        _validate_hash(self, "permission_hash")


@dataclass(frozen=True, slots=True)
class RequestedField:
    asset_urn: str
    field_path: str
    requested_transformation: str | None = None

    @property
    def identity(self) -> str:
        return f"{self.asset_urn}#{self.field_path}"


@dataclass(frozen=True, slots=True)
class RequestedJoin:
    join_id: str
    left_asset_urn: str
    right_asset_urn: str
    left_key: str
    right_key: str
    cardinality: str
    identity_resolution: bool

    def __post_init__(self) -> None:
        if not self.join_id.strip() or not self.cardinality.strip():
            raise ValueError("Join identity and cardinality are required")
        if self.left_asset_urn == self.right_asset_urn:
            raise ValueError("Join assets must be distinct")


@dataclass(frozen=True, slots=True)
class FieldCapabilityGrant:
    """One capability decision for one field, with its own reasons."""

    capability: Capability
    decision: CapabilityDecision
    reason_codes: tuple[ReasonCode, ...]
    required_transformation: str | None
    grant_hash: str

    def __post_init__(self) -> None:
        if not self.reason_codes:
            raise ValueError("Capability grant requires reason codes")
        if self.decision == CapabilityDecision.ALLOW_TRANSFORMED and not (
            self.required_transformation or ""
        ).strip():
            raise ValueError(
                "ALLOW_TRANSFORMED requires an explicit required transformation"
            )
        if (
            self.decision != CapabilityDecision.ALLOW_TRANSFORMED
            and self.required_transformation is not None
        ):
            raise ValueError(
                "Only ALLOW_TRANSFORMED may carry a required transformation"
            )
        _validate_hash(self, "grant_hash")

    @property
    def permits_use(self) -> bool:
        return self.decision.permits_use


@dataclass(frozen=True, slots=True)
class FieldAccessDecision:
    decision_id: str
    purpose_hash: str
    passport_snapshot_hash: str
    permission_snapshot_hash: str
    asset_urn: str
    field_path: str
    mode: ProcessingMode
    capabilities: tuple[FieldCapabilityGrant, ...]
    reason_codes: tuple[ReasonCode, ...]
    required_transformation: str | None
    decision_engine_version: str
    expires_at: datetime
    decision_hash: str

    def __post_init__(self) -> None:
        if not self.reason_codes:
            raise ValueError("Field decision requires reason codes")
        covered = tuple(grant.capability for grant in self.capabilities)
        if covered != CAPABILITY_ORDER:
            raise ValueError(
                "Field decision must grant every capability exactly once in order"
            )
        _aware(self.expires_at, "Field decision expires_at")
        _validate_hash(self, "decision_hash")

    @property
    def identity(self) -> str:
        return f"{self.asset_urn}#{self.field_path}"

    def grant(self, capability: Capability) -> FieldCapabilityGrant:
        for item in self.capabilities:
            if item.capability == capability:
                return item
        raise KeyError(f"Capability not decided: {capability}")

    def permits(self, capability: Capability) -> bool:
        return self.grant(capability).permits_use


@dataclass(frozen=True, slots=True)
class JoinAccessDecision:
    decision_id: str
    purpose_hash: str
    permission_snapshot_hash: str
    join: RequestedJoin
    left_passport_hash: str
    right_passport_hash: str
    mode: ProcessingMode
    reason_codes: tuple[ReasonCode, ...]
    processing_restrictions: tuple[str, ...]
    decision_engine_version: str
    expires_at: datetime
    decision_hash: str

    def __post_init__(self) -> None:
        if not self.reason_codes:
            raise ValueError("Join decision requires reason codes")
        _aware(self.expires_at, "Join decision expires_at")
        _validate_hash(self, "decision_hash")


@dataclass(frozen=True, slots=True)
class InsightFinding:
    finding_id: str
    cohort: str
    metric_name: str
    metric_value: str
    recommendation: str
    limitations: tuple[str, ...]
    prohibited_interpretations: tuple[str, ...]
    evidence_quality: str
    provenance_references: tuple[str, ...]

    def __post_init__(self) -> None:
        if not all(
            item.strip()
            for item in (
                self.finding_id,
                self.cohort,
                self.metric_name,
                self.metric_value,
                self.recommendation,
                self.evidence_quality,
            )
        ):
            raise ValueError(
                "Finding identity, evidence, and recommendation are required"
            )
        if not self.limitations or not self.prohibited_interpretations:
            raise ValueError(
                "Finding requires limitations and prohibited interpretations"
            )
        if not self.provenance_references:
            raise ValueError("Finding requires provenance")


@dataclass(frozen=True, slots=True)
class AnalysisPlan:
    plan_id: str
    version: int
    purpose_contract: PurposeContract
    policy_evidence: ApplicablePolicyEvidence
    permission_snapshot_hash: str
    approved_datasets: tuple[str, ...]
    field_decisions: tuple[FieldAccessDecision, ...]
    join_decisions: tuple[JoinAccessDecision, ...]
    required_transformations: tuple[str, ...]
    secure_compute_only_inputs: tuple[str, ...]
    model_visible_outputs: tuple[str, ...]
    expected_aggregate_outputs: tuple[str, ...]
    approved_grouping_dimensions: tuple[str, ...]
    approved_aggregate_metrics: tuple[str, ...]
    approved_output_schema: tuple[str, ...]
    prohibited_outputs: tuple[str, ...]
    minimum_cohort_size: int
    metadata_snapshot_hashes: tuple[str, ...]
    required_reviewers: tuple[str, ...]
    result_reviewers: tuple[str, ...]
    created_at: datetime
    expires_at: datetime
    plan_hash: str

    def __post_init__(self) -> None:
        if self.version < 1 or self.minimum_cohort_size < 2:
            raise ValueError("Plan version and minimum cohort size must be valid")
        if not self.approved_datasets or not self.field_decisions:
            raise ValueError("Plan requires approved datasets and fields")
        if not self.required_reviewers or not self.result_reviewers:
            raise ValueError("Plan and result reviewer principals are required")
        if not (
            self.approved_grouping_dimensions
            and self.approved_aggregate_metrics
            and self.approved_output_schema
        ):
            raise ValueError("Plan requires an explicit aggregate output contract")
        if any(
            decision.mode in {ProcessingMode.DENY, ProcessingMode.REQUIRE_CONSENT}
            for decision in (*self.field_decisions, *self.join_decisions)
        ):
            raise ValueError("Denied or consent-blocked decisions cannot enter a plan")
        if any(
            not decision.permits(Capability.ACCESS)
            for decision in self.field_decisions
        ):
            raise ValueError("A field without an ACCESS grant cannot enter a plan")
        required_hashes = {
            decision.passport_snapshot_hash for decision in self.field_decisions
        }
        required_hashes.update(
            value
            for decision in self.join_decisions
            for value in (decision.left_passport_hash, decision.right_passport_hash)
        )
        if set(self.metadata_snapshot_hashes) != required_hashes:
            raise ValueError(
                "Plan metadata hashes must bind every field and join passport"
            )
        field_identities = {decision.identity for decision in self.field_decisions}
        evidence = self.policy_evidence
        if (
            self.purpose_contract.approved_purpose not in evidence.authorized_purposes
            or self.purpose_contract.jurisdiction != evidence.jurisdiction
            or set(self.approved_datasets) != set(evidence.covered_dataset_urns)
            or not field_identities.issubset(evidence.allowed_fields)
            or set(self.approved_grouping_dimensions) - set(evidence.allowed_dimensions)
            or self.minimum_cohort_size != evidence.minimum_cohort_size
            or not set(evidence.plan_review.allowed_principal_urns).issubset(
                self.required_reviewers
            )
            or not set(evidence.result_review.allowed_principal_urns).issubset(
                self.result_reviewers
            )
        ):
            raise ValueError("Plan scope is inconsistent with applicable policy evidence")
        _aware(self.created_at, "Plan created_at")
        _aware(self.expires_at, "Plan expires_at")
        if self.expires_at <= self.created_at or self.expires_at > evidence.expires_at:
            raise ValueError("Plan expiration must follow creation")
        _validate_hash(self, "plan_hash")

    @property
    def context_snapshot_hashes(self) -> tuple[str, ...]:
        return self.policy_evidence.context_snapshot_hashes

    def field_decision(self, identity: str) -> FieldAccessDecision:
        for decision in self.field_decisions:
            if decision.identity == identity:
                return decision
        raise KeyError(f"Field is not authorized by this plan: {identity}")

    def permits(self, identity: str, capability: Capability) -> bool:
        try:
            return self.field_decision(identity).permits(capability)
        except KeyError:
            return False

    def fields_permitting(self, capability: Capability) -> tuple[str, ...]:
        return tuple(
            sorted(
                decision.identity
                for decision in self.field_decisions
                if decision.permits(capability)
            )
        )

    def fields_denying(self, capability: Capability) -> tuple[str, ...]:
        return tuple(
            sorted(
                decision.identity
                for decision in self.field_decisions
                if not decision.permits(capability)
            )
        )


@dataclass(frozen=True, slots=True)
class AggregateOutput:
    output_id: str
    cohort: str
    cohort_size: int
    metrics: tuple[tuple[str, str], ...]
    suppressed: bool

    def __post_init__(self) -> None:
        if self.cohort_size < 0:
            raise ValueError("Cohort size cannot be negative")
        if not self.suppressed and not self.metrics:
            raise ValueError("Unsuppressed aggregate requires metrics")


@dataclass(frozen=True, slots=True)
class AnalysisManifest:
    manifest_id: str
    version: int
    approved_plan_hash: str
    purpose_hash: str
    permission_snapshot_hash: str
    concrete_assets: tuple[str, ...]
    concrete_fields: tuple[str, ...]
    executed_join_ids: tuple[str, ...]
    transformations_applied: tuple[str, ...]
    query_hash: str
    runtime_identifier: str
    metadata_snapshot_hashes: tuple[str, ...]
    aggregate_outputs: tuple[AggregateOutput, ...]
    findings: tuple[InsightFinding, ...]
    suppressed_output_ids: tuple[str, ...]
    quality_observations: tuple[str, ...]
    reviewer_decision_ids: tuple[str, ...]
    created_at: datetime
    expires_at: datetime
    manifest_hash: str
    source_snapshot_hashes: tuple[str, ...] = ()
    execution_attestation_hash: str | None = None
    aggregate_output_schema: tuple[str, ...] = ()
    aggregate_output_hash: str | None = None
    permission_filter_summary: tuple[str, ...] = ()
    expected_dataflow_urn: str | None = None
    expected_datajob_urn: str | None = None
    output_asset_urn: str | None = None

    def __post_init__(self) -> None:
        if self.version < 1 or not self.runtime_identifier.strip():
            raise ValueError("Manifest version and runtime are required")
        for name in (
            "approved_plan_hash",
            "purpose_hash",
            "permission_snapshot_hash",
            "query_hash",
        ):
            if not _SHA256.fullmatch(getattr(self, name)):
                raise ValueError(f"{name} must be SHA-256 hex")
        for name in ("execution_attestation_hash", "aggregate_output_hash"):
            value = getattr(self, name)
            if value is not None and not _SHA256.fullmatch(value):
                raise ValueError(f"{name} must be SHA-256 hex when present")
        if any(not _SHA256.fullmatch(value) for value in self.source_snapshot_hashes):
            raise ValueError("Source snapshot hashes must be SHA-256 hex")
        _aware(self.created_at, "Manifest created_at")
        _aware(self.expires_at, "Manifest expires_at")
        if self.expires_at <= self.created_at:
            raise ValueError("Manifest expiration must follow creation")
        _validate_hash(self, "manifest_hash")


@dataclass(frozen=True, slots=True)
class AnalyticsApproval:
    approval_id: str
    analysis_id: str
    boundary: ApprovalBoundary
    bound_hash: str
    purpose_hash: str
    permission_snapshot_hash: str
    metadata_snapshot_hashes: tuple[str, ...]
    policy_resolution_set_fingerprint: str
    reviewer_id: str
    rationale: str
    approved_at: datetime
    approval_hash: str

    def __post_init__(self) -> None:
        if not self.reviewer_id.strip() or not self.rationale.strip():
            raise ValueError("Approval reviewer and rationale are required")
        _aware(self.approved_at, "Approval approved_at")
        if not _SHA256.fullmatch(self.policy_resolution_set_fingerprint):
            raise ValueError("Approval policy resolution fingerprint must be SHA-256")
        _validate_hash(self, "approval_hash")


@dataclass(frozen=True, slots=True)
class AnalyticsRun:
    analysis_id: str
    version: int
    state: AnalyticsState
    purpose_hash: str
    plan_hash: str | None
    manifest_hash: str | None
    updated_at: datetime

    def __post_init__(self) -> None:
        if self.version < 1 or not self.analysis_id.strip():
            raise ValueError("Analytics run identity and version are required")
        _aware(self.updated_at, "Analytics run updated_at")


def with_canonical_hash(cls: type, /, **values: object):
    """Construct a hash-bound dataclass without allowing callers to choose its hash."""

    hash_fields = {
        PurposeContract: "purpose_hash",
        DataUsePassport: "metadata_snapshot_hash",
        UserPermissionState: "permission_hash",
        FieldCapabilityGrant: "grant_hash",
        FieldAccessDecision: "decision_hash",
        JoinAccessDecision: "decision_hash",
        AnalysisPlan: "plan_hash",
        AnalysisManifest: "manifest_hash",
        AnalyticsApproval: "approval_hash",
    }
    hash_field = hash_fields.get(cls)
    if hash_field is None:
        raise TypeError(f"No canonical hash constructor registered for {cls.__name__}")
    complete = dict(values)
    for field in fields(cls):
        if field.name == hash_field or field.name in complete:
            continue
        if field.default is not MISSING:
            complete[field.name] = field.default
        elif field.default_factory is not MISSING:
            complete[field.name] = field.default_factory()
    digest = canonical_sha256(complete)
    return cls(**complete, **{hash_field: digest})
