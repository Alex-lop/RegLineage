"""Immutable, canonically hash-bound records for the governed runtime."""

from __future__ import annotations

import re
from dataclasses import MISSING, dataclass, fields
from datetime import datetime

from reglineage.analytics.models import CAPABILITY_ORDER, Capability
from reglineage.canonical import canonical_sha256

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _required(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")


def _aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _digest(value: str | None, name: str, *, optional: bool = False) -> None:
    if value is None and optional:
        return
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError(f"{name} must be SHA-256 hex")


def validate_idempotency_key(value: str) -> None:
    if not isinstance(value, str) or not _IDEMPOTENCY_KEY.fullmatch(value):
        raise ValueError("idempotency_key must be an opaque safe token")


def _ordered(values: tuple[Capability, ...], *, empty: bool = False) -> None:
    if not values:
        if empty:
            return
        raise ValueError("Operations cannot be empty")
    if values != tuple(item for item in CAPABILITY_ORDER if item in values):
        raise ValueError("Operations must be a unique CAPABILITY_ORDER subset")


def _validate_hash(value: object, hash_field: str) -> None:
    digest = getattr(value, hash_field)
    _digest(digest, hash_field)
    payload = {
        field.name: getattr(value, field.name)
        for field in fields(value)
        if field.name != hash_field
    }
    if canonical_sha256(payload) != digest:
        raise ValueError(f"{hash_field} does not match canonical content")


@dataclass(frozen=True, slots=True)
class OperationScope:
    operation: Capability
    allowed_fields: tuple[str, ...]
    denied_fields: tuple[str, ...]
    field_grants: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        if not isinstance(self.operation, Capability):
            raise ValueError("operation must be a governed capability")
        if self.allowed_fields != tuple(sorted(set(self.allowed_fields))):
            raise ValueError("allowed_fields must be sorted and unique")
        if self.denied_fields != tuple(sorted(set(self.denied_fields))):
            raise ValueError("denied_fields must be sorted and unique")
        if set(self.allowed_fields) & set(self.denied_fields):
            raise ValueError("A field cannot be both allowed and denied")
        identities = tuple(identity for identity, _ in self.field_grants)
        if identities != tuple(sorted((*self.allowed_fields, *self.denied_fields))):
            raise ValueError("field_grants must bind every governed field")
        for _identity, digest in self.field_grants:
            _digest(digest, "field_grant")


@dataclass(frozen=True, slots=True)
class GovernanceSnapshot:
    snapshot_id: str
    analysis_id: str
    policy_evidence_hash: str
    policy_resolution_set_fingerprint: str
    metadata_snapshot_hashes: tuple[tuple[str, str], ...]
    source_snapshot_hashes: tuple[tuple[str, str], ...]
    target: str
    policy_properties_hash: str
    field_property_mode: str
    control_value: tuple[str, ...]
    observed_at: datetime
    snapshot_hash: str

    def __post_init__(self) -> None:
        for name in ("snapshot_id", "analysis_id", "target", "field_property_mode"):
            _required(getattr(self, name), name)
        for name in (
            "policy_evidence_hash",
            "policy_resolution_set_fingerprint",
            "policy_properties_hash",
        ):
            _digest(getattr(self, name), name)
        for name in ("metadata_snapshot_hashes", "source_snapshot_hashes"):
            pairs = getattr(self, name)
            if pairs != tuple(sorted(pairs)) or len({key for key, _ in pairs}) != len(pairs):
                raise ValueError(f"{name} must be sorted with unique subjects")
            for subject, digest in pairs:
                _required(subject, name)
                _digest(digest, name)
        if not self.control_value or any(not item.strip() for item in self.control_value):
            raise ValueError("control_value is required")
        _aware(self.observed_at, "observed_at")
        _validate_hash(self, "snapshot_hash")


@dataclass(frozen=True, slots=True)
class ScopedCapability:
    capability_id: str
    session_id: str
    analysis_id: str
    template_id: str
    plan_hash: str
    plan_approval_hash: str
    manifest_hash: str | None
    attestation_hash: str | None
    result_approval_hash: str | None
    governance_snapshot_hash: str
    scopes: tuple[OperationScope, ...]
    client_label: str
    identity_authenticated: bool
    predecessor_capability_hash: str | None
    issued_at: datetime
    expires_at: datetime
    capability_hash: str

    def __post_init__(self) -> None:
        for name in (
            "capability_id",
            "session_id",
            "analysis_id",
            "template_id",
            "client_label",
        ):
            _required(getattr(self, name), name)
        for name in ("plan_hash", "plan_approval_hash", "governance_snapshot_hash"):
            _digest(getattr(self, name), name)
        for name in (
            "manifest_hash",
            "attestation_hash",
            "result_approval_hash",
            "predecessor_capability_hash",
        ):
            _digest(getattr(self, name), name, optional=True)
        bound_result = (
            self.manifest_hash,
            self.attestation_hash,
            self.result_approval_hash,
        )
        if any(item is not None for item in bound_result) and any(
            item is None for item in bound_result
        ):
            raise ValueError("Result, manifest, and attestation bindings are atomic")
        if tuple(scope.operation for scope in self.scopes) != CAPABILITY_ORDER:
            raise ValueError("Scoped capability must contain exactly CAPABILITY_ORDER scopes")
        if self.identity_authenticated is not False:
            raise ValueError("Runtime client labels are explicitly unauthenticated")
        _aware(self.issued_at, "issued_at")
        _aware(self.expires_at, "expires_at")
        if self.expires_at <= self.issued_at:
            raise ValueError("Capability expiration must follow issuance")
        _validate_hash(self, "capability_hash")

    def scope(self, operation: Capability) -> OperationScope:
        return self.scopes[CAPABILITY_ORDER.index(operation)]


@dataclass(frozen=True, slots=True)
class EvidenceChange:
    component: str
    subject: str
    before_hash: str | None
    after_hash: str | None

    def __post_init__(self) -> None:
        _required(self.component, "component")
        _required(self.subject, "subject")
        _digest(self.before_hash, "before_hash", optional=True)
        _digest(self.after_hash, "after_hash", optional=True)
        if self.before_hash == self.after_hash:
            raise ValueError("Evidence change must alter a hash")


@dataclass(frozen=True, slots=True)
class ChangeSet:
    change_set_id: str
    analysis_id: str
    capability_hash: str
    before_snapshot_hash: str
    after_snapshot_hash: str
    changes: tuple[EvidenceChange, ...]
    affected_operations: tuple[Capability, ...]
    source_telemetry_delta: tuple[tuple[str, int], ...]
    detected_at: datetime
    change_hash: str

    def __post_init__(self) -> None:
        _required(self.change_set_id, "change_set_id")
        _required(self.analysis_id, "analysis_id")
        for name in ("capability_hash", "before_snapshot_hash", "after_snapshot_hash"):
            _digest(getattr(self, name), name)
        if not self.changes:
            raise ValueError("ChangeSet requires relevant changed evidence")
        _ordered(self.affected_operations)
        names = tuple(name for name, _ in self.source_telemetry_delta)
        if len(names) != len(set(names)) or any(
            not name.strip() or value < 0 for name, value in self.source_telemetry_delta
        ):
            raise ValueError("Source telemetry deltas must be unique and non-negative")
        _aware(self.detected_at, "detected_at")
        _validate_hash(self, "change_hash")


@dataclass(frozen=True, slots=True)
class OperationSuspension:
    suspension_id: str
    analysis_id: str
    capability_hash: str
    change_hash: str
    operations: tuple[Capability, ...]
    suspended_at: datetime
    suspension_hash: str

    def __post_init__(self) -> None:
        _required(self.suspension_id, "suspension_id")
        _required(self.analysis_id, "analysis_id")
        _digest(self.capability_hash, "capability_hash")
        _digest(self.change_hash, "change_hash")
        _ordered(self.operations)
        _aware(self.suspended_at, "suspended_at")
        _validate_hash(self, "suspension_hash")


@dataclass(frozen=True, slots=True)
class RepairProposal:
    proposal_id: str
    analysis_id: str
    capability_hash: str
    change_hash: str
    target: str
    expected_before_policy_properties_hash: str
    expected_after_policy_properties_hash: str
    replacement_value: tuple[str, ...]
    affected_operations: tuple[Capability, ...]
    requires_human_approval: bool
    proposed_at: datetime
    proposal_hash: str

    def __post_init__(self) -> None:
        for name in ("proposal_id", "analysis_id", "target"):
            _required(getattr(self, name), name)
        for name in (
            "capability_hash",
            "change_hash",
            "expected_before_policy_properties_hash",
            "expected_after_policy_properties_hash",
        ):
            _digest(getattr(self, name), name)
        if not self.replacement_value:
            raise ValueError("replacement_value is required")
        _ordered(self.affected_operations)
        if self.requires_human_approval is not True:
            raise ValueError("Every repair proposal requires human approval")
        _aware(self.proposed_at, "proposed_at")
        _validate_hash(self, "proposal_hash")


@dataclass(frozen=True, slots=True)
class RepairApproval:
    approval_id: str
    analysis_id: str
    proposal_hash: str
    change_hash: str
    target: str
    expected_before_policy_properties_hash: str
    expected_after_policy_properties_hash: str
    replacement_value: tuple[str, ...]
    replacement_session_id: str
    reviewer_label: str
    rationale: str
    identity_authenticated: bool
    approved_at: datetime
    approval_hash: str

    def __post_init__(self) -> None:
        for name in (
            "approval_id",
            "analysis_id",
            "target",
            "replacement_session_id",
            "reviewer_label",
            "rationale",
        ):
            _required(getattr(self, name), name)
        for name in (
            "proposal_hash",
            "change_hash",
            "expected_before_policy_properties_hash",
            "expected_after_policy_properties_hash",
        ):
            _digest(getattr(self, name), name)
        if not self.replacement_value:
            raise ValueError("replacement_value is required")
        if not re.fullmatch(r"agent:repair:[0-9a-f]{16}", self.replacement_session_id):
            raise ValueError("replacement_session_id is invalid")
        if self.identity_authenticated is not False:
            raise ValueError("Runtime reviewer labels are explicitly unauthenticated")
        _aware(self.approved_at, "approved_at")
        _validate_hash(self, "approval_hash")


@dataclass(frozen=True, slots=True)
class RepairApplication:
    application_id: str
    analysis_id: str
    proposal_hash: str
    approval_hash: str
    target: str
    expected_before_policy_properties_hash: str
    expected_after_policy_properties_hash: str
    resulting_governance_snapshot_hash: str
    original_session_id: str
    original_analysis_id: str
    replacement_session_id: str
    replacement_analysis_id: str
    replacement_plan_hash: str
    replacement_state: str
    verified: bool
    applied_by_label: str
    identity_authenticated: bool
    applied_at: datetime
    application_hash: str

    def __post_init__(self) -> None:
        for name in (
            "application_id",
            "analysis_id",
            "target",
            "original_session_id",
            "original_analysis_id",
            "replacement_session_id",
            "replacement_analysis_id",
            "replacement_state",
            "applied_by_label",
        ):
            _required(getattr(self, name), name)
        for name in (
            "proposal_hash",
            "approval_hash",
            "expected_before_policy_properties_hash",
            "expected_after_policy_properties_hash",
            "resulting_governance_snapshot_hash",
            "replacement_plan_hash",
        ):
            _digest(getattr(self, name), name)
        if self.analysis_id != self.original_analysis_id:
            raise ValueError("Repair application analysis must be the original analysis")
        if self.original_session_id == self.replacement_session_id:
            raise ValueError("Repair must open a fresh replacement session")
        if self.original_analysis_id == self.replacement_analysis_id:
            raise ValueError("Repair must open a fresh replacement analysis")
        if self.verified is not True:
            raise ValueError("Repair application records only verified post-read state")
        if self.identity_authenticated is not False:
            raise ValueError("Runtime operator labels are explicitly unauthenticated")
        _aware(self.applied_at, "applied_at")
        _validate_hash(self, "application_hash")


@dataclass(frozen=True, slots=True)
class CorrectionPublicationRequest:
    request_id: str
    analysis_id: str
    idempotency_key: str
    application_hash: str
    capability_hash: str
    governance_snapshot_hash: str
    payload_hash: str
    requested_at: datetime
    request_hash: str

    def __post_init__(self) -> None:
        for name in ("request_id", "analysis_id", "idempotency_key"):
            _required(getattr(self, name), name)
        validate_idempotency_key(self.idempotency_key)
        for name in (
            "application_hash",
            "capability_hash",
            "governance_snapshot_hash",
            "payload_hash",
        ):
            _digest(getattr(self, name), name)
        _aware(self.requested_at, "requested_at")
        _validate_hash(self, "request_hash")


@dataclass(frozen=True, slots=True)
class CorrectionPublicationReceipt:
    receipt_id: str
    analysis_id: str
    idempotency_key: str
    payload_hash: str
    application_hash: str
    capability_hash: str
    document_urn: str
    document_content_hash: str
    verified_lineage_edges: tuple[tuple[str, str], ...]
    read_back_fingerprint: str
    verified: bool
    was_duplicate: bool
    published_at: datetime
    receipt_hash: str

    def __post_init__(self) -> None:
        for name in ("receipt_id", "analysis_id", "idempotency_key", "document_urn"):
            _required(getattr(self, name), name)
        validate_idempotency_key(self.idempotency_key)
        if not self.document_urn.startswith("urn:li:document:"):
            raise ValueError("Correction receipt requires a DataHub Document URN")
        for name in (
            "payload_hash",
            "application_hash",
            "capability_hash",
            "document_content_hash",
            "read_back_fingerprint",
        ):
            _digest(getattr(self, name), name)
        if self.verified is not True or not self.verified_lineage_edges:
            raise ValueError("Correction publication requires verified readback and lineage")
        if not isinstance(self.was_duplicate, bool):
            raise ValueError("was_duplicate must be boolean")
        _aware(self.published_at, "published_at")
        _validate_hash(self, "receipt_hash")


@dataclass(frozen=True, slots=True)
class CorrectionHandoff:
    handoff_id: str
    analysis_id: str
    application_hash: str
    approval_hash: str
    receipt_hash: str
    capability_hash: str
    governance_snapshot_hash: str
    predecessor_capability_hash: str | None
    original_session_id: str
    replacement_session_id: str
    allowed_next_operations: tuple[Capability, ...]
    created_at: datetime
    handoff_hash: str

    def __post_init__(self) -> None:
        for name in (
            "handoff_id",
            "analysis_id",
            "original_session_id",
            "replacement_session_id",
        ):
            _required(getattr(self, name), name)
        for name in (
            "application_hash",
            "approval_hash",
            "receipt_hash",
            "capability_hash",
            "governance_snapshot_hash",
        ):
            _digest(getattr(self, name), name)
        _digest(
            self.predecessor_capability_hash,
            "predecessor_capability_hash",
            optional=True,
        )
        _ordered(self.allowed_next_operations, empty=True)
        _aware(self.created_at, "created_at")
        _validate_hash(self, "handoff_hash")


@dataclass(frozen=True, slots=True)
class CorrectionInheritance:
    inheritance_id: str
    analysis_id: str
    handoff_hash: str
    application_hash: str
    receipt_hash: str
    predecessor_capability_hash: str
    successor_capability_hash: str
    fresh_read_back_fingerprint: str
    allowed_next_operations: tuple[Capability, ...]
    client_label: str
    identity_authenticated: bool
    inherited_at: datetime
    expires_at: datetime
    inheritance_hash: str

    def __post_init__(self) -> None:
        for name in ("inheritance_id", "analysis_id", "client_label"):
            _required(getattr(self, name), name)
        for name in (
            "handoff_hash",
            "application_hash",
            "receipt_hash",
            "predecessor_capability_hash",
            "successor_capability_hash",
            "fresh_read_back_fingerprint",
        ):
            _digest(getattr(self, name), name)
        _ordered(self.allowed_next_operations, empty=True)
        if self.identity_authenticated is not False:
            raise ValueError("Runtime client labels are explicitly unauthenticated")
        _aware(self.inherited_at, "inherited_at")
        _aware(self.expires_at, "expires_at")
        if self.expires_at <= self.inherited_at:
            raise ValueError("Inheritance expiration must follow creation")
        _validate_hash(self, "inheritance_hash")


_HASH_FIELDS: dict[type, str] = {
    GovernanceSnapshot: "snapshot_hash",
    ScopedCapability: "capability_hash",
    ChangeSet: "change_hash",
    OperationSuspension: "suspension_hash",
    RepairProposal: "proposal_hash",
    RepairApproval: "approval_hash",
    RepairApplication: "application_hash",
    CorrectionPublicationRequest: "request_hash",
    CorrectionPublicationReceipt: "receipt_hash",
    CorrectionHandoff: "handoff_hash",
    CorrectionInheritance: "inheritance_hash",
}


def runtime_hash_field(cls: type) -> str:
    try:
        return _HASH_FIELDS[cls]
    except KeyError as exc:
        raise TypeError(f"No runtime hash registered for {cls.__name__}") from exc


def with_runtime_hash(cls: type, /, **values: object):
    """Construct a registered runtime record without caller-authored hashes."""

    hash_field = runtime_hash_field(cls)
    complete = dict(values)
    for field in fields(cls):
        if field.name == hash_field or field.name in complete:
            continue
        if field.default is not MISSING:
            complete[field.name] = field.default
        elif field.default_factory is not MISSING:
            complete[field.name] = field.default_factory()
    return cls(**complete, **{hash_field: canonical_sha256(complete)})
