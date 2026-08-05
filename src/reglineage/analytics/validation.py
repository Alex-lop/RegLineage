"""Post-execution proof checks against an approved analytics plan."""

from __future__ import annotations

import re

from reglineage.analytics.execution_models import CompiledQuery, RuntimeAttestation, SourceSnapshot
from reglineage.analytics.models import (
    CAPABILITY_ORDER,
    AnalysisManifest,
    AnalysisPlan,
    Capability,
)
from reglineage.canonical import canonical_sha256

_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)


def _capability_failures(
    plan: AnalysisPlan, attestation: RuntimeAttestation
) -> tuple[str, ...]:
    """Confirm the run exercised no capability the plan withheld."""

    failures: list[str] = []
    for capability in CAPABILITY_ORDER:
        record = attestation.enforcement(capability)
        overreach = sorted(
            identity
            for identity in record.fields_exercised
            if not plan.permits(identity, capability)
        )
        if overreach:
            failures.append(f"CAPABILITY_OVERREACH_{capability.value}")
    # A column the ACCESS chokepoint refused to materialize must not reappear
    # in the compute set.  Derived columns legitimately compute without being
    # registered, so the check runs one way only.
    withheld = set(attestation.enforcement(Capability.ACCESS).fields_blocked)
    if withheld & set(attestation.fields_accessed):
        failures.append("WITHHELD_FIELD_REACHED_COMPUTE")
    return tuple(failures)


def validate_manifest(
    plan: AnalysisPlan,
    manifest: AnalysisManifest,
    *,
    attestation: RuntimeAttestation | None = None,
    compiled_query: CompiledQuery | None = None,
    current_source_snapshots: tuple[SourceSnapshot, ...] | None = None,
) -> tuple[str, ...]:
    failures: list[str] = []
    approved_fields = {
        f"{decision.asset_urn}#{decision.field_path}"
        for decision in plan.field_decisions
    }
    approved_joins = {decision.join.join_id for decision in plan.join_decisions}
    approved_transforms = set(plan.required_transformations)
    required_transforms = {
        f"{decision.asset_urn}#{decision.field_path}:{decision.required_transformation}"
        for decision in plan.field_decisions
        if decision.required_transformation
        and f"{decision.asset_urn}#{decision.field_path}" in manifest.concrete_fields
    }
    required_transforms.update(
        f"{decision.join.join_id}:{restriction}"
        for decision in plan.join_decisions
        if decision.join.join_id in manifest.executed_join_ids
        for restriction in decision.processing_restrictions
    )

    if manifest.approved_plan_hash != plan.plan_hash:
        failures.append("PLAN_HASH_MISMATCH")
    if manifest.purpose_hash != plan.purpose_contract.purpose_hash:
        failures.append("PURPOSE_HASH_MISMATCH")
    if manifest.permission_snapshot_hash != plan.permission_snapshot_hash:
        failures.append("PERMISSION_HASH_MISMATCH")
    if set(manifest.metadata_snapshot_hashes) != set(
        plan.metadata_snapshot_hashes
    ):
        failures.append("METADATA_SNAPSHOT_MISMATCH")
    if not set(manifest.concrete_assets).issubset(plan.approved_datasets):
        failures.append("UNAPPROVED_ASSET_EXECUTED")
    if not set(manifest.concrete_fields).issubset(approved_fields):
        failures.append("UNAPPROVED_FIELD_EXECUTED")
    if not set(manifest.executed_join_ids).issubset(approved_joins):
        failures.append("UNAPPROVED_JOIN_EXECUTED")
    if not required_transforms.issubset(set(manifest.transformations_applied)):
        failures.append("REQUIRED_TRANSFORMATION_MISSING")
    if not set(manifest.transformations_applied).issubset(approved_transforms):
        failures.append("UNAPPROVED_TRANSFORMATION_EXECUTED")
    if manifest.aggregate_output_schema and (
        manifest.aggregate_output_schema != plan.approved_output_schema
    ):
        failures.append("OUTPUT_SCHEMA_DRIFT")
    if manifest.aggregate_output_hash is not None and (
        manifest.aggregate_output_hash != canonical_sha256(manifest.aggregate_outputs)
    ):
        failures.append("OUTPUT_HASH_MISMATCH")

    suppressed = set(manifest.suppressed_output_ids)
    for output in manifest.aggregate_outputs:
        if output.cohort_size < plan.minimum_cohort_size:
            if not output.suppressed or output.output_id not in suppressed:
                failures.append("SMALL_COHORT_NOT_SUPPRESSED")
        elif output.suppressed and output.output_id not in suppressed:
            failures.append("SUPPRESSION_RECORD_MISSING")

    visible_payload = " ".join(
        (
            *(item for output in manifest.aggregate_outputs for pair in output.metrics for item in pair),
            *(
                value
                for finding in manifest.findings
                for value in (
                    finding.cohort,
                    finding.metric_name,
                    finding.metric_value,
                    finding.recommendation,
                    *finding.limitations,
                    *finding.prohibited_interpretations,
                )
            ),
        )
    )
    if _EMAIL.search(visible_payload):
        failures.append("RAW_EMAIL_IN_VISIBLE_OUTPUT")

    if compiled_query is not None:
        if manifest.query_hash != compiled_query.query_hash:
            failures.append("QUERY_HASH_MISMATCH")
        if manifest.approved_plan_hash != compiled_query.approved_plan_hash:
            failures.append("COMPILED_PLAN_HASH_MISMATCH")
        if manifest.aggregate_output_schema != compiled_query.output_schema:
            failures.append("COMPILED_OUTPUT_SCHEMA_MISMATCH")
    if attestation is not None:
        if manifest.execution_attestation_hash != attestation.attestation_hash:
            failures.append("ATTESTATION_HASH_MISMATCH")
        if manifest.query_hash != attestation.compiled_query_hash:
            failures.append("ATTESTED_QUERY_HASH_MISMATCH")
        if manifest.concrete_fields != attestation.fields_accessed:
            failures.append("ATTESTED_FIELDS_MISMATCH")
        if manifest.executed_join_ids != attestation.joins_executed:
            failures.append("ATTESTED_JOINS_MISMATCH")
        if manifest.transformations_applied != attestation.transformations_applied:
            failures.append("ATTESTED_TRANSFORMATIONS_MISMATCH")
        if manifest.aggregate_output_schema != attestation.released_output_schema:
            failures.append("ATTESTED_OUTPUT_SCHEMA_MISMATCH")
        if manifest.aggregate_output_hash != attestation.output_hash:
            failures.append("ATTESTED_OUTPUT_HASH_MISMATCH")
        secure_field_names = {
            identity.rsplit("#", 1)[-1]
            for identity in attestation.secure_only_fields_accessed
        }
        if secure_field_names.intersection(attestation.released_output_schema):
            failures.append("SECURE_FIELD_ESCAPED_BOUNDARY")
        failures.extend(_capability_failures(plan, attestation))
        attested_sources = tuple(
            snapshot.content_hash for snapshot in attestation.source_snapshots
        )
        if manifest.source_snapshot_hashes != attested_sources:
            failures.append("ATTESTED_SOURCE_SNAPSHOT_MISMATCH")
    if current_source_snapshots is not None:
        current_hashes = tuple(
            snapshot.content_hash for snapshot in current_source_snapshots
        )
        if manifest.source_snapshot_hashes != current_hashes:
            failures.append("SOURCE_SNAPSHOT_DRIFT")
    return tuple(dict.fromkeys(failures))
