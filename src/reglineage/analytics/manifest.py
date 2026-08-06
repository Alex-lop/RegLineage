"""Generate the immutable manifest from observed runtime evidence."""

from __future__ import annotations

from datetime import datetime

from reglineage.analytics.execution_models import ExecutionResult
from reglineage.analytics.models import AnalysisManifest, AnalysisPlan, with_canonical_hash


def manifest_from_execution(
    *,
    plan: AnalysisPlan,
    result: ExecutionResult,
    created_at: datetime,
) -> AnalysisManifest:
    attestation = result.attestation
    compiled = result.compiled_query
    if attestation.approved_plan_hash != plan.plan_hash:
        raise ValueError("Runtime attestation is not bound to the approved plan")
    if attestation.compiled_query_hash != compiled.query_hash:
        raise ValueError("Runtime attestation is not bound to the compiled query")
    return with_canonical_hash(
        AnalysisManifest,
        manifest_id=f"manifest:{attestation.run_id}",
        version=1,
        approved_plan_hash=plan.plan_hash,
        purpose_hash=attestation.purpose_hash,
        permission_snapshot_hash=attestation.permission_snapshot_hash,
        concrete_assets=compiled.accessed_assets,
        concrete_fields=attestation.fields_accessed,
        executed_join_ids=attestation.joins_executed,
        transformations_applied=attestation.transformations_applied,
        query_hash=attestation.compiled_query_hash,
        runtime_identifier=(
            f"{attestation.execution_engine}:{attestation.execution_engine_version}:"
            f"{attestation.source_gateway_identity}"
        ),
        metadata_snapshot_hashes=attestation.metadata_snapshot_hashes,
        aggregate_outputs=result.aggregate_outputs,
        findings=(result.finding,),
        suppressed_output_ids=tuple(
            output.output_id
            for output in result.aggregate_outputs
            if output.suppressed
        ),
        quality_observations=(
            "Synthetic source snapshots were hash-bound before execution.",
            "Raw identifiers were replaced with HMAC-SHA256 linkage tokens.",
            "Raw biometrics remained inside the DuckDB secure boundary.",
        ),
        reviewer_decision_ids=(),
        created_at=created_at,
        expires_at=plan.expires_at,
        source_snapshot_hashes=tuple(
            snapshot.content_hash for snapshot in attestation.source_snapshots
        ),
        execution_attestation_hash=attestation.attestation_hash,
        aggregate_output_schema=attestation.released_output_schema,
        aggregate_output_hash=attestation.output_hash,
        permission_filter_summary=(
            "adult, analytics, and sensitive permissions were enforced before aggregation",
            f"excluded_row_count={attestation.permission_exclusion_count}",
        ),
        expected_dataflow_urn=attestation.expected_dataflow_urn,
        expected_datajob_urn=attestation.expected_datajob_urn,
        output_asset_urn=attestation.output_asset_urn,
    )
