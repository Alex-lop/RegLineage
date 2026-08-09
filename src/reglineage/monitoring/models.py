"""Immutable contracts for DataHub polling, demo mutation, and ContextPatch."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, fields
from datetime import datetime
from enum import StrEnum

from reglineage.canonical import canonical_sha256
from reglineage.runtime import TruthLabel

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _nonempty(values: tuple[str, ...], name: str) -> None:
    if not values or any(not value.strip() for value in values):
        raise ValueError(f"{name} must contain non-empty values")


def _hashes(values: tuple[str, ...], name: str) -> None:
    _nonempty(values, name)
    if any(not _SHA256.fullmatch(value) for value in values):
        raise ValueError(f"{name} must contain SHA-256 hashes")


def _validate_hash(value: object, field_name: str) -> None:
    actual = getattr(value, field_name)
    content = {
        field.name: getattr(value, field.name)
        for field in fields(value)
        if field.name != field_name
    }
    if isinstance(value, GovernanceSnapshot):
        content.pop("observed_at")
    expected = canonical_sha256(content)
    if not _SHA256.fullmatch(actual) or actual != expected:
        raise ValueError(f"{field_name} does not match canonical content")


def hashed(cls, /, **values):
    hash_field = fields(cls)[-1].name
    content = values if cls is not GovernanceSnapshot else {
        name: value for name, value in values.items() if name != "observed_at"
    }
    return cls(**values, **{hash_field: canonical_sha256(content)})


@dataclass(frozen=True, slots=True)
class GovernanceTarget:
    dataset_urn: str
    field_path: str
    stream_id: str
    required_aspects: tuple[str, ...]

    def __post_init__(self) -> None:
        for name in ("dataset_urn", "field_path", "stream_id"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} is required")
        _nonempty(self.required_aspects, "required_aspects")

    @property
    def identity(self) -> str:
        return f"{self.dataset_urn}#{self.field_path}"


@dataclass(frozen=True, slots=True)
class AspectSnapshot:
    name: str
    payload_json: str
    fingerprint: str

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("Aspect name is required")
        try:
            payload = json.loads(self.payload_json)
        except json.JSONDecodeError as exc:
            raise ValueError("Aspect payload must be JSON") from exc
        if self.fingerprint != canonical_sha256(payload):
            raise ValueError("Aspect fingerprint does not match payload")


@dataclass(frozen=True, slots=True)
class GovernanceSnapshot:
    target: GovernanceTarget
    source_version: int
    aspects: tuple[AspectSnapshot, ...]
    allowed_processing_modes: tuple[str, ...]
    lineage_urns: tuple[str, ...]
    observed_at: datetime
    truth_label: TruthLabel
    snapshot_hash: str

    def __post_init__(self) -> None:
        if self.source_version < 1:
            raise ValueError("source_version must be positive")
        names = tuple(item.name for item in self.aspects)
        if len(names) != len(set(names)):
            raise ValueError("A snapshot cannot contain duplicate aspects")
        _aware(self.observed_at, "observed_at")
        _validate_hash(self, "snapshot_hash")

    @property
    def aspect_fingerprints(self) -> tuple[tuple[str, str], ...]:
        return tuple(sorted((item.name, item.fingerprint) for item in self.aspects))


@dataclass(frozen=True, slots=True)
class RegisteredToolDependency:
    tool_id: str
    tool_version: str
    datasets: tuple[str, ...]
    fields: tuple[str, ...]
    operations: tuple[str, ...]
    lineage_urns: tuple[str, ...]
    enforcing_aspects: tuple[str, ...]
    dependency_hash: str

    def __post_init__(self) -> None:
        for name in ("tool_id", "tool_version"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} is required")
        for name in (
            "datasets",
            "fields",
            "operations",
            "lineage_urns",
            "enforcing_aspects",
        ):
            _nonempty(getattr(self, name), name)
        _validate_hash(self, "dependency_hash")


class PollDisposition(StrEnum):
    BASELINE = "BASELINE"
    UNCHANGED = "UNCHANGED"
    CHANGED_RELEVANT = "CHANGED_RELEVANT"
    CHANGED_IRRELEVANT = "CHANGED_IRRELEVANT"
    OUT_OF_ORDER = "OUT_OF_ORDER"


@dataclass(frozen=True, slots=True)
class PollObservation:
    observation_id: str
    stream_id: str
    target_identity: str
    source_version: int
    disposition: PollDisposition
    previous_snapshot_hash: str | None
    current_snapshot_hash: str
    changed_aspects: tuple[str, ...]
    event_id: str | None
    truth_label: TruthLabel
    observed_at: datetime
    elapsed_ms: float
    observation_hash: str

    def __post_init__(self) -> None:
        if self.source_version < 1:
            raise ValueError("source_version must be positive")
        if self.elapsed_ms < 0:
            raise ValueError("elapsed_ms cannot be negative")
        _aware(self.observed_at, "observed_at")
        _validate_hash(self, "observation_hash")


@dataclass(frozen=True, slots=True)
class GovernanceMutationIntent:
    mutation_id: str
    target_identity: str
    previous_snapshot: GovernanceSnapshot
    actor_attribution: str
    created_at: datetime
    intent_hash: str

    def __post_init__(self) -> None:
        if self.previous_snapshot.target.identity != self.target_identity:
            raise ValueError("Mutation intent target does not match its recovery snapshot")
        _aware(self.created_at, "created_at")
        _validate_hash(self, "intent_hash")


@dataclass(frozen=True, slots=True)
class GovernanceMutation:
    mutation_id: str
    target_identity: str
    previous_snapshot: GovernanceSnapshot
    injected_snapshot_hash: str
    actor_attribution: str
    injected_at: datetime
    truth_label: TruthLabel
    mutation_hash: str

    def __post_init__(self) -> None:
        if self.truth_label != TruthLabel.INJECTED:
            raise ValueError("Demo mutation must be labeled INJECTED")
        _hashes((self.injected_snapshot_hash,), "injected_snapshot_hash")
        _aware(self.injected_at, "injected_at")
        _validate_hash(self, "mutation_hash")


@dataclass(frozen=True, slots=True)
class RestorationReceipt:
    restoration_id: str
    mutation_id: str
    restored_snapshot_hash: str
    observed_event_id: str | None
    actor_attribution: str
    restored_at: datetime
    receipt_hash: str

    def __post_init__(self) -> None:
        _hashes((self.restored_snapshot_hash,), "restored_snapshot_hash")
        _aware(self.restored_at, "restored_at")
        _validate_hash(self, "receipt_hash")


class ContextPatchStatus(StrEnum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    AWAITING_REVIEW = "AWAITING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    EXPIRED = "EXPIRED"


@dataclass(frozen=True, slots=True)
class RepairValidationEvidence:
    evidence_id: str
    event_id: str
    repair_recipe_hash: str
    candidate_view_urn: str
    candidate_view_hash: str
    ddl_hash: str
    test_hashes: tuple[str, ...]
    snapshot_hashes: tuple[str, ...]
    evaluation_results: tuple[tuple[str, str], ...]
    validator_attribution: str
    validated_at: datetime
    evidence_hash: str

    def __post_init__(self) -> None:
        _hashes(
            (
                self.repair_recipe_hash,
                self.candidate_view_hash,
                self.ddl_hash,
                *self.test_hashes,
                *self.snapshot_hashes,
            ),
            "repair evidence hashes",
        )
        _aware(self.validated_at, "validated_at")
        _validate_hash(self, "evidence_hash")


@dataclass(frozen=True, slots=True)
class RepairValidationApproval:
    approval_id: str
    event_id: str
    repair_validation_hash: str
    reviewer_attribution: str
    rationale: str
    approved_at: datetime
    expires_at: datetime
    approval_hash: str

    def __post_init__(self) -> None:
        _hashes((self.repair_validation_hash,), "repair_validation_hash")
        _aware(self.approved_at, "approved_at")
        _aware(self.expires_at, "expires_at")
        if self.expires_at <= self.approved_at:
            raise ValueError("Repair validation approval expiry must follow approval")
        _validate_hash(self, "approval_hash")


@dataclass(frozen=True, slots=True)
class ContextPatch:
    patch_id: str
    event_id: str
    correction: str
    affected_datasets: tuple[str, ...]
    affected_fields: tuple[str, ...]
    affected_metrics: tuple[str, ...]
    affected_tools: tuple[str, ...]
    purposes: tuple[str, ...]
    jurisdictions: tuple[str, ...]
    evidence_hashes: tuple[str, ...]
    confidence: float
    submitter_attribution: str
    owner: str
    effective_at: datetime
    expires_at: datetime
    prior_behavior: str
    proposed_behavior: str
    tool_versions: tuple[tuple[str, str], ...]
    skill_versions: tuple[tuple[str, str], ...]
    evaluation_results: tuple[tuple[str, str], ...]
    repair_approval_hash: str
    patch_hash: str

    def __post_init__(self) -> None:
        for name in (
            "affected_datasets",
            "affected_fields",
            "affected_metrics",
            "affected_tools",
            "purposes",
            "jurisdictions",
        ):
            _nonempty(getattr(self, name), name)
        _hashes(self.evidence_hashes, "evidence_hashes")
        _hashes((self.repair_approval_hash,), "repair_approval_hash")
        if not 0 <= self.confidence <= 1:
            raise ValueError("confidence must be between zero and one")
        _aware(self.effective_at, "effective_at")
        _aware(self.expires_at, "expires_at")
        if self.expires_at <= self.effective_at:
            raise ValueError("ContextPatch expiry must follow its effective time")
        _validate_hash(self, "patch_hash")


@dataclass(frozen=True, slots=True)
class PatchTransition:
    transition_id: str
    patch_hash: str
    from_status: ContextPatchStatus | None
    to_status: ContextPatchStatus
    reason: str
    actor_attribution: str
    idempotency_key: str
    occurred_at: datetime
    previous_transition_hash: str | None
    transition_hash: str

    def __post_init__(self) -> None:
        _aware(self.occurred_at, "occurred_at")
        _validate_hash(self, "transition_hash")


@dataclass(frozen=True, slots=True)
class GraphEntity:
    urn: str
    entity_type: str
    name: str
    schema_fields: tuple[tuple[str, str], ...]
    owners: tuple[str, ...]
    domain: str
    classifications: tuple[str, ...]
    quality_assertions: tuple[tuple[str, str], ...]
    structured_properties: tuple[tuple[str, str], ...]
    entity_hash: str

    def __post_init__(self) -> None:
        if not all((self.urn, self.entity_type, self.name, self.domain)):
            raise ValueError("Graph entity identity, type, name, and domain are required")
        _nonempty(self.owners, "owners")
        _validate_hash(self, "entity_hash")


@dataclass(frozen=True, slots=True)
class JobMembership:
    job_urn: str
    flow_urn: str
    input_urns: tuple[str, ...]
    output_urns: tuple[str, ...]
    membership_hash: str

    def __post_init__(self) -> None:
        _nonempty(self.input_urns, "input_urns")
        _nonempty(self.output_urns, "output_urns")
        _validate_hash(self, "membership_hash")


@dataclass(frozen=True, slots=True)
class FineGrainedLineage:
    upstream_field_urn: str
    downstream_field_urn: str
    transformation: str
    lineage_hash: str

    def __post_init__(self) -> None:
        if not all((self.upstream_field_urn, self.downstream_field_urn, self.transformation)):
            raise ValueError("Fine-grained lineage fields are required")
        _validate_hash(self, "lineage_hash")


@dataclass(frozen=True, slots=True)
class ContextDocument:
    document_urn: str
    context_kind: str
    title: str
    body_json: str
    related_urns: tuple[str, ...]
    custom_properties: tuple[tuple[str, str], ...]
    document_hash: str

    def __post_init__(self) -> None:
        json.loads(self.body_json)
        _nonempty(self.related_urns, "related_urns")
        _validate_hash(self, "document_hash")


@dataclass(frozen=True, slots=True)
class PublicationManifest:
    manifest_id: str
    patch_hash: str
    repair_validation_hash: str
    entities: tuple[GraphEntity, ...]
    memberships: tuple[JobMembership, ...]
    dataset_lineage: tuple[tuple[str, str], ...]
    field_lineage: tuple[FineGrainedLineage, ...]
    documents: tuple[ContextDocument, ...]
    manifest_hash: str

    def __post_init__(self) -> None:
        _hashes((self.patch_hash, self.repair_validation_hash), "manifest bindings")
        if not self.entities or not self.memberships or not self.dataset_lineage:
            raise ValueError("Publication manifest requires graph evidence")
        _nonempty(tuple(item.document_urn for item in self.documents), "documents")
        _validate_hash(self, "manifest_hash")


@dataclass(frozen=True, slots=True)
class PatchPublicationApproval:
    approval_id: str
    patch_hash: str
    repair_validation_hash: str
    publication_manifest_hash: str
    reviewer_attribution: str
    rationale: str
    approved_at: datetime
    expires_at: datetime
    approval_hash: str

    def __post_init__(self) -> None:
        _hashes(
            (
                self.patch_hash,
                self.repair_validation_hash,
                self.publication_manifest_hash,
            ),
            "publication approval bindings",
        )
        _aware(self.approved_at, "approved_at")
        _aware(self.expires_at, "expires_at")
        if self.expires_at <= self.approved_at:
            raise ValueError("Publication approval expiry must follow approval")
        _validate_hash(self, "approval_hash")


@dataclass(frozen=True, slots=True)
class PublicationReceipt:
    receipt_id: str
    patch_hash: str
    repair_validation_hash: str
    publication_manifest_hash: str
    publication_approval_hash: str
    readback_fingerprint: str | None
    verified: bool
    failure_reasons: tuple[str, ...]
    published_at: datetime
    receipt_hash: str

    def __post_init__(self) -> None:
        _hashes(
            (
                self.patch_hash,
                self.repair_validation_hash,
                self.publication_manifest_hash,
                self.publication_approval_hash,
            ),
            "publication receipt bindings",
        )
        if self.readback_fingerprint is not None:
            _hashes((self.readback_fingerprint,), "readback_fingerprint")
        _aware(self.published_at, "published_at")
        if self.verified == bool(self.failure_reasons):
            raise ValueError("Verified receipts have no failures; failed receipts require reasons")
        _validate_hash(self, "receipt_hash")
