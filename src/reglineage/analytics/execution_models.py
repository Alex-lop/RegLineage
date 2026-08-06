"""Immutable contracts at the secure analytics execution boundary."""

from __future__ import annotations

import re
from dataclasses import MISSING, dataclass, fields
from datetime import datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable

from reglineage.analytics.models import (
    CAPABILITY_ORDER,
    AggregateOutput,
    AnalysisPlan,
    Capability,
    InsightFinding,
)
from reglineage.analytics.output_schema import build_field_lineage, value_contributors
from reglineage.canonical import canonical_sha256

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def _validate_hash(value: object, hash_field: str) -> None:
    digest = getattr(value, hash_field)
    if not _SHA256.fullmatch(digest):
        raise ValueError(f"{hash_field} must be SHA-256 hex")
    payload = {
        field.name: getattr(value, field.name)
        for field in fields(value)
        if field.name != hash_field
    }
    if canonical_sha256(payload) != digest:
        raise ValueError(f"{hash_field} does not match canonical content")


class ExecutionStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True, slots=True)
class RestrictedAnalysisSpec:
    specification_id: str
    accessed_fields: tuple[str, ...]
    join_ids: tuple[str, ...]
    grouping_dimensions: tuple[str, ...]
    aggregate_metrics: tuple[str, ...]
    output_schema: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.specification_id.strip():
            raise ValueError("Restricted analysis specification ID is required")
        if not (
            self.accessed_fields
            and self.join_ids
            and self.grouping_dimensions
            and self.aggregate_metrics
            and self.output_schema
        ):
            raise ValueError("Restricted analysis requires groups, metrics, and schema")


@dataclass(frozen=True, slots=True)
class CompiledQuery:
    compiler_version: str
    specification_id: str
    approved_plan_hash: str
    sql: str
    accessed_assets: tuple[str, ...]
    accessed_fields: tuple[str, ...]
    executed_join_ids: tuple[str, ...]
    transformations: tuple[str, ...]
    grouping_dimensions: tuple[str, ...]
    aggregate_metrics: tuple[str, ...]
    output_schema: tuple[str, ...]
    query_hash: str

    def __post_init__(self) -> None:
        if not self.sql.strip() or not self.compiler_version.strip():
            raise ValueError("Compiled query SQL and compiler version are required")
        _validate_hash(self, "query_hash")


@dataclass(frozen=True, slots=True)
class SourceSnapshot:
    asset_urn: str
    row_count: int
    content_hash: str

    def __post_init__(self) -> None:
        if self.row_count < 0 or not _SHA256.fullmatch(self.content_hash):
            raise ValueError("Source snapshot count and hash must be valid")


@dataclass(frozen=True, slots=True)
class CapabilityEnforcementRecord:
    """Evidence that one capability was enforced, not merely decided.

    ``fields_exercised`` are the fields the run actually used under this
    capability; ``fields_blocked`` are the fields the plan authorized for other
    capabilities but withheld from this one.  A reviewer can compare the two
    against the plan without trusting the narrative.
    """

    capability: Capability
    chokepoint: str
    fields_exercised: tuple[str, ...]
    fields_blocked: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.chokepoint.strip():
            raise ValueError("A capability record must name its chokepoint")
        overlap = set(self.fields_exercised) & set(self.fields_blocked)
        if overlap:
            raise ValueError(
                f"A field cannot be both exercised and blocked: {sorted(overlap)}"
            )


def build_capability_enforcement(
    plan: AnalysisPlan,
    *,
    accessed: tuple[str, ...],
    withheld: tuple[str, ...],
    computed: tuple[str, ...],
    released_columns: tuple[str, ...],
) -> tuple[CapabilityEnforcementRecord, ...]:
    """Record, per capability, which fields the run used and which it withheld."""

    exposed = {
        identity
        for column, identities in value_contributors(build_field_lineage()).items()
        if column in released_columns
        for identity in identities
    }
    per_capability: dict[Capability, tuple[str, ...]] = {
        # ACCESS, COMPUTE and DESCRIBE record what this run actually did.
        Capability.ACCESS: accessed,
        Capability.COMPUTE: computed,
        # Nothing reached a model during execution; the egress screen owns that.
        Capability.MODEL_CONTEXT: (),
        Capability.DESCRIBE: tuple(sorted(exposed)),
        # Release happens later, so PUBLISH records which exposed fields are
        # cleared for release rather than claiming any release occurred.
        Capability.PUBLISH: tuple(
            sorted(
                identity
                for identity in exposed
                if plan.permits(identity, Capability.PUBLISH)
            )
        ),
    }
    chokepoints = {
        Capability.ACCESS: "duckdb_engine._register_secure_sources",
        Capability.COMPUTE: "compiler.compile_plan",
        Capability.MODEL_CONTEXT: "agent.egress.screen",
        Capability.DESCRIBE: "duckdb_engine._generate_finding",
        Capability.PUBLISH: "publication.build_approved_publication_payload",
    }
    records: list[CapabilityEnforcementRecord] = []
    for capability in CAPABILITY_ORDER:
        exercised = tuple(sorted(set(per_capability[capability])))
        blocked = set(plan.fields_denying(capability)) | set(withheld)
        records.append(
            CapabilityEnforcementRecord(
                capability=capability,
                chokepoint=chokepoints[capability],
                fields_exercised=exercised,
                fields_blocked=tuple(sorted(blocked - set(exercised))),
            )
        )
    return tuple(records)


@dataclass(frozen=True, slots=True)
class RuntimeAttestation:
    run_id: str
    approved_plan_hash: str
    purpose_hash: str
    permission_snapshot_hash: str
    metadata_snapshot_hashes: tuple[str, ...]
    compiled_query_hash: str
    source_snapshots: tuple[SourceSnapshot, ...]
    execution_engine: str
    execution_engine_version: str
    source_gateway_identity: str
    executed_at: datetime
    fields_accessed: tuple[str, ...]
    joins_executed: tuple[str, ...]
    transformations_applied: tuple[str, ...]
    secure_only_fields_accessed: tuple[str, ...]
    capability_enforcement: tuple[CapabilityEnforcementRecord, ...]
    released_output_schema: tuple[str, ...]
    output_hash: str
    input_row_count: int
    permission_exclusion_count: int
    emitted_cohort_count: int
    suppressed_group_count: int
    suppression_rule: str
    expected_dataflow_urn: str
    expected_datajob_urn: str
    output_asset_urn: str
    status: ExecutionStatus
    attestation_hash: str

    def __post_init__(self) -> None:
        for name in (
            "approved_plan_hash",
            "purpose_hash",
            "permission_snapshot_hash",
            "compiled_query_hash",
            "output_hash",
        ):
            if not _SHA256.fullmatch(getattr(self, name)):
                raise ValueError(f"{name} must be SHA-256 hex")
        if min(
            self.input_row_count,
            self.permission_exclusion_count,
            self.emitted_cohort_count,
            self.suppressed_group_count,
        ) < 0:
            raise ValueError("Runtime counts cannot be negative")
        if not self.source_gateway_identity.strip():
            raise ValueError("Runtime source gateway identity is required")
        covered = tuple(item.capability for item in self.capability_enforcement)
        if covered != CAPABILITY_ORDER:
            raise ValueError(
                "Attestation must record every capability exactly once in order"
            )
        _aware(self.executed_at, "Runtime executed_at")
        _validate_hash(self, "attestation_hash")

    def enforcement(self, capability: Capability) -> CapabilityEnforcementRecord:
        for item in self.capability_enforcement:
            if item.capability == capability:
                return item
        raise KeyError(f"Capability was not attested: {capability}")


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    compiled_query: CompiledQuery
    attestation: RuntimeAttestation
    aggregate_outputs: tuple[AggregateOutput, ...]
    finding: InsightFinding


@dataclass(frozen=True, slots=True)
class ResultReviewPackage:
    package_id: str
    analysis_id: str
    approved_plan_hash: str
    manifest_hash: str
    attestation_hash: str
    aggregate_output_hash: str
    finding_ids: tuple[str, ...]
    created_at: datetime
    package_hash: str

    def __post_init__(self) -> None:
        _aware(self.created_at, "Result review package created_at")
        _validate_hash(self, "package_hash")


@dataclass(frozen=True, slots=True)
class SyntheticSources:
    """Raw fixture rows. This type must never be persisted or audited."""

    customer_profiles: tuple[dict[str, object], ...]
    workout_sessions: tuple[dict[str, object], ...]
    subscription_events: tuple[dict[str, object], ...]
    biometric_summaries: tuple[dict[str, object], ...]


@runtime_checkable
class AnalyticsExecutionEngine(Protocol):
    @property
    def identity(self) -> str:
        ...

    def execute(
        self,
        *,
        plan: AnalysisPlan,
        compiled_query: CompiledQuery,
        sources: SyntheticSources,
        tokenization_key: bytes,
        run_id: str,
        executed_at: datetime,
    ) -> ExecutionResult:
        ...


def with_execution_hash(cls: type, /, **values: object):
    hash_fields = {
        CompiledQuery: "query_hash",
        RuntimeAttestation: "attestation_hash",
        ResultReviewPackage: "package_hash",
    }
    hash_field = hash_fields.get(cls)
    if hash_field is None:
        raise TypeError(f"No execution hash registered for {cls.__name__}")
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
