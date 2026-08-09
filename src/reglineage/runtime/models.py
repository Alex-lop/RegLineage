"""Immutable contracts for scoped, revocable capability leases."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from datetime import datetime
from enum import StrEnum
from typing import Any, TypeVar

from reglineage.canonical import canonical_sha256

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_T = TypeVar("_T")


def _aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _nonempty(values: tuple[str, ...], name: str) -> None:
    if not values or any(not value.strip() for value in values):
        raise ValueError(f"{name} must contain non-empty values")


def _validate_hash(value: object, field_name: str) -> None:
    actual = getattr(value, field_name)
    expected = canonical_sha256(
        {
            field.name: getattr(value, field.name)
            for field in fields(value)
            if field.name != field_name
        }
    )
    if not _SHA256.fullmatch(actual) or actual != expected:
        raise ValueError(f"{field_name} does not match canonical content")


def hashed(cls: type[_T], /, **values: Any) -> _T:
    """Construct one canonical-hash-bound frozen record."""

    hash_field = fields(cls)[-1].name
    if not hash_field.endswith("_hash"):
        raise TypeError(f"{cls.__name__} is not a hash-bound record")
    return cls(**values, **{hash_field: canonical_sha256(values)})


class LeaseState(StrEnum):
    ACTIVE = "ACTIVE"
    PENDING_REVALIDATION = "PENDING_REVALIDATION"
    SUSPENDED = "SUSPENDED"
    SUPERSEDED = "SUPERSEDED"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


class Boundary(StrEnum):
    SOURCE_OPEN = "SOURCE_OPEN"
    POST_EXECUTION = "POST_EXECUTION"
    EGRESS = "EGRESS"
    RESULT_RELEASE = "RESULT_RELEASE"
    DATABASE_COMMIT = "DATABASE_COMMIT"
    DATAHUB_PUBLICATION = "DATAHUB_PUBLICATION"


ENFORCEMENT_BOUNDARIES: tuple[Boundary, ...] = tuple(Boundary)


class ChangeKind(StrEnum):
    POLICY = "POLICY"
    PERMISSION = "PERMISSION"
    CONSENT = "CONSENT"
    SCHEMA = "SCHEMA"
    LINEAGE = "LINEAGE"
    QUALITY = "QUALITY"


class TruthLabel(StrEnum):
    OBSERVED = "OBSERVED"
    INFERRED = "INFERRED"
    HISTORICAL = "HISTORICAL"
    LIVE_REPLAYED = "LIVE_REPLAYED"
    INJECTED = "INJECTED"
    LEGACY_SYNTHETIC = "LEGACY_SYNTHETIC"


class ChangeEffect(StrEnum):
    AMBIGUOUS = "AMBIGUOUS"
    REPAIRABLE_RESTRICTION = "REPAIRABLE_RESTRICTION"
    EXPLICIT_PROHIBITION = "EXPLICIT_PROHIBITION"
    CONSENT_WITHDRAWAL = "CONSENT_WITHDRAWAL"
    PERMISSION_EXPIRY = "PERMISSION_EXPIRY"
    CRITICAL_BREACH = "CRITICAL_BREACH"

    @property
    def hard_denial(self) -> bool:
        return self in {
            ChangeEffect.EXPLICIT_PROHIBITION,
            ChangeEffect.CONSENT_WITHDRAWAL,
            ChangeEffect.PERMISSION_EXPIRY,
            ChangeEffect.CRITICAL_BREACH,
        }


class RevalidationOutcome(StrEnum):
    RESTRICTION_CONFIRMED = "RESTRICTION_CONFIRMED"
    HARD_DENIAL_CONFIRMED = "HARD_DENIAL_CONFIRMED"
    SAFE_REPLACEMENT_VERIFIED = "SAFE_REPLACEMENT_VERIFIED"


@dataclass(frozen=True, slots=True)
class LeaseScope:
    datasets: tuple[str, ...]
    fields: tuple[str, ...]
    operations: tuple[str, ...]
    transformations: tuple[str, ...]
    row_constraints: tuple[str, ...]
    cohort_constraints: tuple[str, ...]
    output_class: str
    lineage_urns: tuple[str, ...]
    scope_hash: str

    def __post_init__(self) -> None:
        for name in (
            "datasets",
            "fields",
            "operations",
            "transformations",
            "row_constraints",
            "cohort_constraints",
            "lineage_urns",
        ):
            _nonempty(getattr(self, name), name)
        if not self.output_class.strip():
            raise ValueError("output_class is required")
        _validate_hash(self, "scope_hash")


@dataclass(frozen=True, slots=True)
class CapabilityLease:
    lease_id: str
    tool_id: str
    tool_version: str
    purpose_id: str
    purpose_hash: str
    jurisdiction: str
    scope: LeaseScope
    policy_hash: str
    permission_hash: str
    metadata_hashes: tuple[str, ...]
    lineage_hashes: tuple[str, ...]
    source_watermark: str
    approval_hashes: tuple[str, ...]
    approval_context_hash: str
    policy_epoch: int
    issued_at: datetime
    expires_at: datetime
    client_id: str
    client_kind: str
    replacement_for: str | None
    lease_hash: str

    def __post_init__(self) -> None:
        for name in (
            "lease_id",
            "tool_id",
            "tool_version",
            "purpose_id",
            "jurisdiction",
            "source_watermark",
            "client_id",
            "client_kind",
        ):
            if not str(getattr(self, name)).strip():
                raise ValueError(f"{name} is required")
        for name in (
            "purpose_hash",
            "policy_hash",
            "permission_hash",
            "approval_context_hash",
        ):
            if not _SHA256.fullmatch(getattr(self, name)):
                raise ValueError(f"{name} must be SHA-256 hex")
        _nonempty(self.metadata_hashes, "metadata_hashes")
        _nonempty(self.lineage_hashes, "lineage_hashes")
        _nonempty(self.approval_hashes, "approval_hashes")
        for values in (self.metadata_hashes, self.lineage_hashes, self.approval_hashes):
            if any(not _SHA256.fullmatch(value) for value in values):
                raise ValueError("Lease evidence hashes must be SHA-256 hex")
        if self.policy_epoch < 0:
            raise ValueError("policy_epoch cannot be negative")
        _aware(self.issued_at, "issued_at")
        _aware(self.expires_at, "expires_at")
        if self.expires_at <= self.issued_at:
            raise ValueError("Lease expiration must follow issuance")
        expected_approval_context = canonical_sha256(
            {
                "tool_id": self.tool_id,
                "tool_version": self.tool_version,
                "purpose_hash": self.purpose_hash,
                "jurisdiction": self.jurisdiction,
                "scope_hash": self.scope.scope_hash,
                "policy_hash": self.policy_hash,
                "permission_hash": self.permission_hash,
                "metadata_hashes": self.metadata_hashes,
                "lineage_hashes": self.lineage_hashes,
                "source_watermark": self.source_watermark,
                "policy_epoch": self.policy_epoch,
            }
        )
        if self.approval_context_hash != expected_approval_context:
            raise ValueError("approval_context_hash is stale or outside the lease scope")
        _validate_hash(self, "lease_hash")


@dataclass(frozen=True, slots=True)
class ChangeEvent:
    event_id: str
    stream_id: str
    source: str
    kind: ChangeKind
    effect: ChangeEffect
    policy_epoch: int
    affected_datasets: tuple[str, ...]
    affected_fields: tuple[str, ...]
    affected_operations: tuple[str, ...]
    affected_tools: tuple[str, ...]
    affected_lineage_urns: tuple[str, ...]
    affected_boundaries: tuple[Boundary, ...]
    observed_at: datetime
    truth_label: TruthLabel
    event_hash: str

    def __post_init__(self) -> None:
        for name in ("event_id", "stream_id", "source"):
            if not str(getattr(self, name)).strip():
                raise ValueError(f"{name} is required")
        try:
            TruthLabel(self.truth_label)
        except ValueError as exc:
            raise ValueError("truth_label is outside the North-Star vocabulary") from exc
        if self.policy_epoch < 1:
            raise ValueError("Event policy_epoch must be positive")
        _nonempty(self.affected_datasets, "affected_datasets")
        _nonempty(tuple(item.value for item in self.affected_boundaries), "affected_boundaries")
        _aware(self.observed_at, "observed_at")
        _validate_hash(self, "event_hash")


@dataclass(frozen=True, slots=True)
class ImpactAssessment:
    assessment_id: str
    event_id: str
    lease_id: str
    relevant: bool
    out_of_order: bool
    intersecting_datasets: tuple[str, ...]
    intersecting_fields: tuple[str, ...]
    intersecting_operations: tuple[str, ...]
    intersecting_tools: tuple[str, ...]
    intersecting_lineage_urns: tuple[str, ...]
    blocked_boundaries: tuple[Boundary, ...]
    reason: str
    assessed_at: datetime
    assessment_hash: str

    def __post_init__(self) -> None:
        _aware(self.assessed_at, "assessed_at")
        if self.relevant and not self.intersecting_datasets:
            raise ValueError("Relevant impact requires an intersecting dataset")
        _validate_hash(self, "assessment_hash")


@dataclass(frozen=True, slots=True)
class CapabilityTransition:
    transition_id: str
    lease_id: str
    from_state: LeaseState | None
    to_state: LeaseState
    reason: str
    event_id: str | None
    replacement_lease_id: str | None
    blocked_boundaries: tuple[Boundary, ...]
    policy_epoch: int
    fencing_epoch: int
    idempotency_key: str
    occurred_at: datetime
    previous_transition_hash: str | None
    transition_hash: str

    def __post_init__(self) -> None:
        if self.fencing_epoch < 0 or self.policy_epoch < 0:
            raise ValueError("Transition epochs cannot be negative")
        _aware(self.occurred_at, "occurred_at")
        _validate_hash(self, "transition_hash")


@dataclass(frozen=True, slots=True)
class ResultCandidate:
    result_id: str
    lease_id: str
    output_hash: str
    plan_approval_hash: str
    created_at: datetime
    result_hash: str

    def __post_init__(self) -> None:
        if not self.result_id.strip() or not self.lease_id.strip():
            raise ValueError("Result and lease identity are required")
        if not _SHA256.fullmatch(self.output_hash) or not _SHA256.fullmatch(
            self.plan_approval_hash
        ):
            raise ValueError("Result evidence must be SHA-256 hex")
        _aware(self.created_at, "created_at")
        _validate_hash(self, "result_hash")


@dataclass(frozen=True, slots=True)
class ResultImpact:
    impact_id: str
    result_id: str
    event_id: str
    stale: bool
    publishable: bool
    reason: str
    idempotency_key: str
    occurred_at: datetime
    impact_hash: str

    def __post_init__(self) -> None:
        if self.stale and self.publishable:
            raise ValueError("A stale result cannot be publishable")
        _aware(self.occurred_at, "occurred_at")
        _validate_hash(self, "impact_hash")


@dataclass(frozen=True, slots=True)
class AuditEvidence:
    audit_id: str
    subject_id: str
    action: str
    actor: str
    input_hash: str | None
    output_hash: str | None
    detail: str
    occurred_at: datetime
    previous_audit_hash: str | None
    audit_hash: str

    def __post_init__(self) -> None:
        _aware(self.occurred_at, "occurred_at")
        _validate_hash(self, "audit_hash")


@dataclass(frozen=True, slots=True)
class LeaseStatus:
    lease: CapabilityLease
    state: LeaseState
    policy_epoch: int
    fencing_epoch: int
    blocked_boundaries: tuple[Boundary, ...]
    last_transition_hash: str


@dataclass(frozen=True, slots=True)
class BoundaryGrant:
    lease_id: str
    lease_hash: str
    approval_hash: str
    boundary: Boundary
    policy_epoch: int
    fencing_epoch: int
    checked_at: datetime
