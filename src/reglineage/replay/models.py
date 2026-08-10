"""Immutable records for historical replay, registered tools, and repair evidence."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from datetime import datetime
from enum import StrEnum
from typing import Any, TypeVar

from reglineage.canonical import canonical_sha256
from reglineage.runtime import BoundaryGrant, LeaseScope, TruthLabel

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_T = TypeVar("_T")


def _validate_hash(value: object, name: str) -> None:
    actual = getattr(value, name)
    expected = canonical_sha256(
        {
            field.name: getattr(value, field.name)
            for field in fields(value)
            if field.name != name
        }
    )
    if not _SHA256.fullmatch(actual) or actual != expected:
        raise ValueError(f"{name} does not match canonical content")


def _aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def hashed(cls: type[_T], /, **values: Any) -> _T:
    name = fields(cls)[-1].name
    if not name.endswith("_hash"):
        raise TypeError(f"{cls.__name__} is not hash-bound")
    return cls(**values, **{name: canonical_sha256(values)})


class ReplayState(StrEnum):
    READY = "READY"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    COMPLETE = "COMPLETE"


class ToolLifecycle(StrEnum):
    ACTIVE = "ACTIVE"
    CANDIDATE = "CANDIDATE"


@dataclass(frozen=True, slots=True)
class ReplayBatch:
    batch_id: str
    ordinal: int
    first_sequence: int
    last_sequence: int
    row_count: int
    source_watermark: str
    first_event_at: str
    last_event_at: str
    emitted_at: datetime
    truth_label: TruthLabel
    batch_hash: str

    def __post_init__(self) -> None:
        if (
            min(self.ordinal, self.first_sequence, self.last_sequence, self.row_count)
            < 1
        ):
            raise ValueError("Replay batch indexes and row count must be positive")
        if self.last_sequence < self.first_sequence:
            raise ValueError("Replay batch sequence is inverted")
        if self.truth_label != TruthLabel.LIVE_REPLAYED:
            raise ValueError("Historical accelerated replay must be LIVE_REPLAYED")
        if not self.first_event_at or not self.last_event_at:
            raise ValueError("Replay batch requires source-local event timestamps")
        _aware(self.emitted_at, "emitted_at")
        _validate_hash(self, "batch_hash")


@dataclass(frozen=True, slots=True)
class ReplayStatus:
    state: ReplayState
    source_sha256: str
    source_row_count: int
    replayed_row_count: int
    batch_count: int
    cursor: int
    source_watermark: str | None
    speed: float
    clock_started_at: datetime


@dataclass(frozen=True, slots=True)
class ToolField:
    asset_urn: str
    field_name: str
    capabilities: tuple[str, ...]

    @property
    def identity(self) -> str:
        return f"{self.asset_urn}#{self.field_name}"


@dataclass(frozen=True, slots=True)
class ParameterSpec:
    name: str
    native_type: str
    required: bool
    description: str


@dataclass(frozen=True, slots=True)
class OutputField:
    name: str
    native_type: str


@dataclass(frozen=True, slots=True)
class RegisteredToolManifest:
    tool_id: str
    version: str
    lifecycle: ToolLifecycle
    source_relation: str
    persisted_relation: str | None
    assets: tuple[str, ...]
    output_asset_urn: str
    fields: tuple[ToolField, ...]
    operations: tuple[str, ...]
    transformations: tuple[str, ...]
    row_constraints: tuple[str, ...]
    parameters: tuple[ParameterSpec, ...]
    minimum_cohort_size: int
    output_class: str
    output_schema: tuple[OutputField, ...]
    compiler_version: str
    compiler_hash: str
    field_dependencies: tuple[tuple[str, tuple[str, ...]], ...]
    lease_scope: LeaseScope
    manifest_hash: str

    def __post_init__(self) -> None:
        if self.minimum_cohort_size < 2:
            raise ValueError("Registered tools require a suppression threshold")
        if not _SHA256.fullmatch(self.compiler_hash):
            raise ValueError("compiler_hash must be SHA-256")
        _validate_hash(self, "manifest_hash")

    @property
    def key(self) -> tuple[str, str]:
        return self.tool_id, self.version


@dataclass(frozen=True, slots=True)
class ToolRegistration:
    manifest: RegisteredToolManifest
    lifecycle: ToolLifecycle
    activation_evidence_hash: str | None
    registration_hash: str

    def __post_init__(self) -> None:
        if self.lifecycle == ToolLifecycle.CANDIDATE and self.activation_evidence_hash:
            raise ValueError("Inactive candidate cannot carry activation evidence")
        if (
            self.lifecycle == ToolLifecycle.ACTIVE
            and self.manifest.lifecycle == ToolLifecycle.CANDIDATE
        ):
            if not self.activation_evidence_hash or not _SHA256.fullmatch(
                self.activation_evidence_hash
            ):
                raise ValueError(
                    "Activated candidate requires verified activation evidence"
                )
        _validate_hash(self, "registration_hash")

    @property
    def key(self) -> tuple[str, str]:
        return self.manifest.key


@dataclass(frozen=True, slots=True)
class CompiledToolQuery:
    tool_id: str
    version: str
    manifest_hash: str
    parameters: tuple[tuple[str, str], ...]
    sql: str
    suppression_sql: str
    query_hash: str

    def __post_init__(self) -> None:
        _validate_hash(self, "query_hash")


@dataclass(frozen=True, slots=True)
class PendingExecution:
    execution_id: str
    lease_id: str
    tool_manifest_hash: str
    plan_approval_hash: str
    query_hash: str
    parameters: tuple[tuple[str, str], ...]
    source_watermark: str
    output_hash: str
    emitted_group_count: int
    suppressed_group_count: int
    created_at: datetime
    pending_hash: str

    def __post_init__(self) -> None:
        for name in (
            "tool_manifest_hash",
            "plan_approval_hash",
            "query_hash",
            "output_hash",
        ):
            if not _SHA256.fullmatch(getattr(self, name)):
                raise ValueError(f"{name} must be SHA-256")
        _aware(self.created_at, "created_at")
        _validate_hash(self, "pending_hash")


@dataclass(frozen=True, slots=True)
class ResultApprovalEvidence:
    approval_id: str
    result_id: str
    result_hash: str
    reviewer_id: str
    rationale: str
    approved_at: datetime
    approval_hash: str

    def __post_init__(self) -> None:
        if not _SHA256.fullmatch(self.result_hash):
            raise ValueError("result_hash must be SHA-256")
        _aware(self.approved_at, "approved_at")
        _validate_hash(self, "approval_hash")


@dataclass(frozen=True, slots=True)
class ReleasedAggregate:
    result_id: str
    result_hash: str
    result_approval_hash: str
    output: tuple[tuple[tuple[str, object], ...], ...]
    released_at: datetime
    release_hash: str

    def __post_init__(self) -> None:
        _aware(self.released_at, "released_at")
        _validate_hash(self, "release_hash")


@dataclass(frozen=True, slots=True)
class RepairValidationSpec:
    required_schema: tuple[tuple[str, str], ...]
    minimum_cohort_size: int
    checks: tuple[str, ...]
    spec_hash: str

    def __post_init__(self) -> None:
        _validate_hash(self, "spec_hash")


@dataclass(frozen=True, slots=True)
class RepairProposal:
    proposal_id: str
    recipe_id: str
    recipe_version: str
    event_id: str
    event_hash: str
    source_snapshot_hashes: tuple[str, ...]
    ddl: tuple[str, ...]
    ddl_hash: str
    validation_spec: RepairValidationSpec
    candidate_manifest: RegisteredToolManifest
    replacement_scope: LeaseScope
    proposed_at: datetime
    proposal_hash: str

    def __post_init__(self) -> None:
        if self.candidate_manifest.lifecycle != ToolLifecycle.CANDIDATE:
            raise ValueError("Repair proposal must carry an inactive candidate")
        if (
            self.replacement_scope.scope_hash
            != self.candidate_manifest.lease_scope.scope_hash
        ):
            raise ValueError("Replacement scope differs from the candidate manifest")
        if self.ddl_hash != canonical_sha256(self.ddl):
            raise ValueError("ddl_hash does not bind the reviewed DDL")
        _aware(self.proposed_at, "proposed_at")
        _validate_hash(self, "proposal_hash")


@dataclass(frozen=True, slots=True)
class RepairApprovalEvidence:
    approval_id: str
    proposal_hash: str
    repair_binding_hash: str
    reviewer_id: str
    rationale: str
    approved_at: datetime
    approval_hash: str

    def __post_init__(self) -> None:
        if not _SHA256.fullmatch(self.repair_binding_hash):
            raise ValueError("repair_binding_hash must be SHA-256 hex")
        _aware(self.approved_at, "approved_at")
        _validate_hash(self, "approval_hash")


@dataclass(frozen=True, slots=True)
class CandidateValidation:
    proposal_hash: str
    candidate_manifest_hash: str
    persisted_relation: str
    governed_view: str
    input_row_count: int
    distinct_input_row_count: int
    candidate_row_count: int
    emitted_cohort_count: int
    suppressed_cohort_count: int
    source_metric_total: str
    candidate_metric_total: str
    candidate_content_hash: str
    status: str
    validated_at: datetime
    validation_hash: str

    def __post_init__(self) -> None:
        if self.status != "QUARANTINED":
            raise ValueError("Database validation cannot activate a candidate")
        _aware(self.validated_at, "validated_at")
        _validate_hash(self, "validation_hash")


@dataclass(frozen=True, slots=True)
class PublicationReadbackEvidence:
    candidate_manifest_hash: str
    proposal_hash: str
    validation_hash: str
    publication_grant_hash: str
    publication_receipt_hash: str
    fresh_readback_hash: str
    verified_at: datetime
    evidence_hash: str

    def __post_init__(self) -> None:
        for name in (
            "validation_hash",
            "publication_grant_hash",
            "publication_receipt_hash",
            "fresh_readback_hash",
        ):
            if not _SHA256.fullmatch(getattr(self, name)):
                raise ValueError(f"{name} must be SHA-256")
        _aware(self.verified_at, "verified_at")
        _validate_hash(self, "evidence_hash")


@dataclass(frozen=True, slots=True)
class ActivationEvidence:
    candidate_manifest_hash: str
    proposal_hash: str
    validation_hash: str
    candidate_content_hash: str
    source_snapshot_hashes: tuple[str, ...]
    replacement_lease_id: str
    replacement_lease_hash: str
    publication_lease_id: str
    publication_lease_hash: str
    publication: PublicationReadbackEvidence
    publication_grant: BoundaryGrant
    activated_at: datetime
    activation_hash: str

    def __post_init__(self) -> None:
        for name in (
            "candidate_manifest_hash",
            "proposal_hash",
            "validation_hash",
            "candidate_content_hash",
            "replacement_lease_hash",
            "publication_lease_hash",
        ):
            if not _SHA256.fullmatch(getattr(self, name)):
                raise ValueError(f"{name} must be SHA-256")
        if len(self.source_snapshot_hashes) != 3 or any(
            not _SHA256.fullmatch(value) for value in self.source_snapshot_hashes
        ):
            raise ValueError("Activation requires exact source snapshot hashes")
        _aware(self.activated_at, "activated_at")
        _validate_hash(self, "activation_hash")
