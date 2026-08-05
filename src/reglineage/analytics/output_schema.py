"""Shared aggregate output schema and field-lineage contract for publication."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from reglineage.analytics.fixtures import (
    BIOMETRIC_SUMMARIES_URN,
    CUSTOMER_PROFILES_URN,
    SUBSCRIPTION_EVENTS_URN,
    WORKOUT_SESSIONS_URN,
)

if TYPE_CHECKING:
    from reglineage.analytics.models import AnalysisPlan, Capability

OUTPUT_CLASS = "AGGREGATE_ONLY"
DERIVED_TAG_URN = "urn:li:tag:reglineage_probe_derived"
DERIVED_TERM_URN = "urn:li:glossaryTerm:reglineage_probe_derived"

FLOW_DESCRIPTION = (
    "Deterministic governed DuckDB analysis flow. Fixed compiler only — "
    "no arbitrary SQL, no raw identifier release on outputs."
)
JOB_DESCRIPTION = (
    "Policy-gated aggregate analysis. Inputs are the four governed source "
    "datasets; outlet is the aggregate-only cohort Dataset. No arbitrary SQL."
)
DATASET_DESCRIPTION = (
    "Approved aggregate-only week-two abandonment cohorts. Email, linkage "
    "tokens, and raw biometric values are never released on this schema."
)


@dataclass(frozen=True, slots=True)
class OutputFieldSpec:
    name: str
    native_type: str
    description: str


@dataclass(frozen=True, slots=True)
class FieldLineageMapping:
    """Dataset→dataset column lineage for one upstream source.

    Process lineage remains Job-mediated (five governed edges). This mapping is
    published separately because the DataHub SDK only accepts column_lineage on
    dataset→dataset edges.

    ``linkage_only_upstreams`` names upstream fields that contribute structure
    rather than value.  The join key participates in producing ``cohort_size``
    because rows must be linked before they can be counted, but no part of its
    value survives into the published column.  The distinction matters because
    a linkage contribution does not require the upstream field to hold PUBLISH.
    """

    upstream_dataset_urn: str
    column_lineage: tuple[tuple[str, tuple[str, ...]], ...]
    linkage_only_upstreams: tuple[str, ...] = ()

    def value_upstreams(self, downstream: str) -> tuple[str, ...]:
        """Upstream fields whose value reaches ``downstream``."""
        return tuple(
            sorted(
                {
                    upstream
                    for name, upstreams in self.column_lineage
                    if name == downstream
                    for upstream in upstreams
                    if upstream not in self.linkage_only_upstreams
                }
            )
        )


OUTPUT_FIELD_SPECS: tuple[OutputFieldSpec, ...] = (
    OutputFieldSpec(
        "plan_difficulty",
        "VARCHAR",
        "Aggregate grouping dimension from workout plan difficulty. Aggregate-only.",
    ),
    OutputFieldSpec(
        "workout_frequency_band",
        "VARCHAR",
        "Banded workout frequency (derived). Aggregate-only; raw session counts withheld.",
    ),
    OutputFieldSpec(
        "subscription_tier",
        "VARCHAR",
        "Aggregate grouping dimension from subscription tier. Aggregate-only.",
    ),
    OutputFieldSpec(
        "recovery_trend_band",
        "VARCHAR",
        "Secure-compute recovery trend band from biometrics. Raw HR never released.",
    ),
    OutputFieldSpec(
        "cohort_size",
        "BIGINT",
        "Suppressed-aware cohort size. Count only; no individual rows or emails.",
    ),
    OutputFieldSpec(
        "abandonment_count",
        "BIGINT",
        "Aggregate abandonment count within the cohort. Aggregate-only.",
    ),
    OutputFieldSpec(
        "week_2_abandonment_rate",
        "DOUBLE",
        "Aggregate abandonment rate over suppressed cohorts; no individual rows.",
    ),
)

OUTPUT_SCHEMA_NAMES: tuple[str, ...] = tuple(item.name for item in OUTPUT_FIELD_SPECS)
OUTPUT_SCHEMA_TYPES: tuple[tuple[str, str], ...] = tuple(
    (item.name, item.native_type) for item in OUTPUT_FIELD_SPECS
)
OUTPUT_SCHEMA_DESCRIPTIONS: dict[str, str] = {
    item.name: item.description for item in OUTPUT_FIELD_SPECS
}


def output_type(field: str) -> str:
    for item in OUTPUT_FIELD_SPECS:
        if item.name == field:
            return item.native_type
    return "VARCHAR"


def schema_triples(
    field_names: tuple[str, ...] | None = None,
) -> tuple[tuple[str, str, str], ...]:
    """SDK SchemaFieldsInputType: (name, type, description)."""

    names = field_names or OUTPUT_SCHEMA_NAMES
    return tuple(
        (
            name,
            output_type(name),
            OUTPUT_SCHEMA_DESCRIPTIONS.get(
                name, "Aggregate-only governed output field."
            ),
        )
        for name in names
    )


def build_field_lineage() -> tuple[FieldLineageMapping, ...]:
    """Deterministic CLL for the fitness_week_2_abandonment template."""

    return (
        FieldLineageMapping(
            upstream_dataset_urn=CUSTOMER_PROFILES_URN,
            column_lineage=(
                # Join hub only — email is never an output column.
                ("cohort_size", ("email",)),
            ),
            linkage_only_upstreams=("email",),
        ),
        FieldLineageMapping(
            upstream_dataset_urn=WORKOUT_SESSIONS_URN,
            column_lineage=(
                ("plan_difficulty", ("plan_difficulty",)),
                ("workout_frequency_band", ("workout_frequency",)),
                ("cohort_size", ("email",)),
            ),
            linkage_only_upstreams=("email",),
        ),
        FieldLineageMapping(
            upstream_dataset_urn=SUBSCRIPTION_EVENTS_URN,
            column_lineage=(
                ("subscription_tier", ("subscription_tier",)),
                ("abandonment_count", ("plan_abandoned",)),
                ("week_2_abandonment_rate", ("plan_abandoned",)),
                ("cohort_size", ("email",)),
            ),
            linkage_only_upstreams=("email",),
        ),
        FieldLineageMapping(
            upstream_dataset_urn=BIOMETRIC_SUMMARIES_URN,
            column_lineage=(
                ("recovery_trend_band", ("resting_heart_rate_trend",)),
                ("cohort_size", ("email",)),
            ),
            linkage_only_upstreams=("email",),
        ),
    )


def value_contributors(
    mappings: tuple[FieldLineageMapping, ...],
) -> dict[str, tuple[str, ...]]:
    """Map each output column to the source field identities it exposes."""
    contributors: dict[str, set[str]] = {}
    for mapping in mappings:
        for downstream, _ in mapping.column_lineage:
            bucket = contributors.setdefault(downstream, set())
            bucket.update(
                f"{mapping.upstream_dataset_urn}#{upstream}"
                for upstream in mapping.value_upstreams(downstream)
            )
    return {name: tuple(sorted(values)) for name, values in contributors.items()}


def capability_violations(
    plan: "AnalysisPlan",
    capability: "Capability",
    output_columns: tuple[str, ...],
    mappings: tuple[FieldLineageMapping, ...] | None = None,
) -> tuple[tuple[str, str], ...]:
    """Output columns whose value contributors lack ``capability``.

    Returns ``(output_column, source_identity)`` pairs so the caller can name
    exactly which upstream field blocked which released column.
    """
    contributors = value_contributors(mappings or build_field_lineage())
    violations: list[tuple[str, str]] = []
    for column in output_columns:
        for identity in contributors.get(column, ()):
            if not plan.permits(identity, capability):
                violations.append((column, identity))
    return tuple(sorted(set(violations)))


def field_lineage_summary(
    mappings: tuple[FieldLineageMapping, ...],
) -> tuple[dict[str, object], ...]:
    return tuple(
        {
            "upstream_dataset_urn": item.upstream_dataset_urn,
            "column_lineage": {
                downstream: list(upstreams)
                for downstream, upstreams in item.column_lineage
            },
        }
        for item in mappings
    )


def column_lineage_dict(
    mapping: FieldLineageMapping,
) -> dict[str, list[str]]:
    return {
        downstream: list(upstreams) for downstream, upstreams in mapping.column_lineage
    }
