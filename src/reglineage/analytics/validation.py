"""Post-execution proof checks against an approved analytics plan."""

from __future__ import annotations

import re

from reglineage.analytics.models import AnalysisManifest, AnalysisPlan

_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)


def validate_manifest(
    plan: AnalysisPlan, manifest: AnalysisManifest
) -> tuple[str, ...]:
    failures: list[str] = []
    approved_fields = {
        f"{decision.asset_urn}#{decision.field_path}"
        for decision in plan.field_decisions
    }
    approved_joins = {decision.join.join_id for decision in plan.join_decisions}
    approved_transforms = set(plan.required_transformations)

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
    if not approved_transforms.issubset(set(manifest.transformations_applied)):
        failures.append("REQUIRED_TRANSFORMATION_MISSING")
    if not set(manifest.transformations_applied).issubset(approved_transforms):
        failures.append("UNAPPROVED_TRANSFORMATION_EXECUTED")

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
    return tuple(dict.fromkeys(failures))
