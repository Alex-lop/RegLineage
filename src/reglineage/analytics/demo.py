"""Safe Phase 2B demonstration that stops at result review."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from reglineage.analytics.duckdb_engine import DuckDBAnalyticsEngine
from reglineage.analytics.execution_service import GovernedExecutionService
from reglineage.analytics.fixtures import (
    build_metadata_gateway,
    build_policy_resolution,
    build_purpose_contract,
    build_requested_fields,
    build_requested_joins,
)
from reglineage.analytics.service import AnalyticsWorkflowService
from reglineage.analytics.store import AnalyticsStore
from reglineage.analytics.source_gateway import FixtureSourceGateway

DEMO_REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"


def run_analytics_demo(
    *,
    db_path: Path,
    tokenization_key: bytes,
    now: datetime | None = None,
) -> dict[str, object]:
    clock = now or datetime.now(timezone.utc)
    purpose = build_purpose_contract()
    metadata = build_metadata_gateway()
    source_gateway = FixtureSourceGateway()
    permission = source_gateway.permission_state(observed_at=clock)
    policy_resolution = build_policy_resolution(now=clock)
    store = AnalyticsStore(db_path)
    try:
        workflow = AnalyticsWorkflowService(store)
        run = workflow.create(purpose, now=clock)
        run, gate = workflow.evaluate(
            run,
            purpose=purpose,
            permission_state=permission,
            requested_fields=build_requested_fields(),
            requested_joins=build_requested_joins(),
            metadata=metadata,
            policy_resolution=policy_resolution,
            now=clock,
        )
        if gate.plan is None:
            raise RuntimeError("Synthetic governed analysis was rejected")
        run, plan_approval = workflow.approve_plan(
            run,
            gate.plan,
            reviewer_id=DEMO_REVIEWER,
            rationale="Synthetic Phase 2B plan approved for controlled execution.",
            current_policy_evidence=policy_resolution.evidence,
            now=clock,
        )
        execution = GovernedExecutionService(store, DuckDBAnalyticsEngine())
        run, manifest, result, package = execution.execute(
            run,
            plan=gate.plan,
            purpose=purpose,
            permission_state=permission,
            current_metadata_hashes=gate.plan.metadata_snapshot_hashes,
            current_policy_evidence=policy_resolution.evidence,
            plan_approval=plan_approval,
            source_gateway=source_gateway,
            metadata=metadata,
            tokenization_key=tokenization_key,
            now=clock,
        )
        return {
            "analysis_id": run.analysis_id,
            "state": run.state.value,
            "purpose_hash": purpose.purpose_hash,
            "plan_hash": gate.plan.plan_hash,
            "compiled_query_hash": result.compiled_query.query_hash,
            "attestation_hash": result.attestation.attestation_hash,
            "manifest_hash": manifest.manifest_hash,
            "result_review_package_hash": package.package_hash,
            "permission_exclusion_count": (
                result.attestation.permission_exclusion_count
            ),
            "suppressed_group_count": result.attestation.suppressed_group_count,
            "aggregate_outputs": result.aggregate_outputs,
            "finding": result.finding,
            "next_action": "Human result review required; no publication performed.",
            "audit_event_types": tuple(
                item["event_type"] for item in store.list_audit(run.analysis_id)
            ),
        }
    finally:
        store.close()
