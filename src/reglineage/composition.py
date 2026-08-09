"""Shared composition for the deterministic NYC Taxi vertical slice."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Callable, Mapping

import duckdb

from reglineage.canonical import canonical_data, canonical_sha256
from reglineage.integration import AnalysisPlan, HumanApproval, IntegrationStore, hashed
from reglineage.monitoring import (
    ContextPatch,
    ContextPatchService,
    DemoGovernanceMutator,
    GovernancePoller,
    MonitoringStore,
    PULOCATION_TARGET,
    RepairValidationEvidence,
    TOOL_DEPENDENCIES,
    ZONE_TOOL_ID,
    build_publication_manifest,
    hashed as monitoring_hashed,
)
from reglineage.replay import (
    BOROUGH_TOOL_ID,
    BOROUGH_VERSION,
    OVERALL_TOOL_ID,
    OVERALL_VERSION,
    REPAIR_RECIPE_ID,
    REPAIR_RECIPE_VERSION,
    ZONE_VERSION,
    CandidateValidation,
    PublicationReadbackEvidence,
    RegisteredToolExecutor,
    RepairApprovalEvidence,
    RepairProposal,
    ResultApprovalEvidence,
    TaxiReplay,
    ToolRegistry,
    ToolLifecycle,
    activate_borough_candidate,
    create_borough_candidate,
    propose_borough_repair,
)
from reglineage.replay.models import hashed as replay_hashed
from reglineage.runtime import (
    Boundary,
    BoundaryDenied,
    CapabilityLease,
    CapabilityRuntime,
    LeaseScope,
    LeaseState,
    RevalidationOutcome,
    ResultCandidate,
    hashed as runtime_hashed,
)
from reglineage.taxi_datahub import StrictTaxiDataHub


DEFAULT_WINDOW = {
    "start_at": "2024-01-01T00:00:00",
    "end_at": "2024-02-01T00:00:00",
}


class GovernedToolRegistry:
    """Hide tools whose current native governance no longer authorizes them."""

    def __init__(self, registry: ToolRegistry, datahub: StrictTaxiDataHub) -> None:
        self._registry = registry
        self._datahub = datahub

    def _allowed(self, tool_id: str) -> bool:
        modes = self._datahub.read_governance_snapshot(PULOCATION_TARGET).allowed_processing_modes
        if tool_id == ZONE_TOOL_ID:
            return modes == ("ALLOW_RAW",)
        if tool_id == BOROUGH_TOOL_ID:
            return modes == ("ALLOW_TRANSFORMED: borough_only",)
        return True

    def discover(self):
        return tuple(item for item in self._registry.discover() if self._allowed(item.manifest.tool_id))

    def resolve(self, tool_id: str, version: str):
        if not self._allowed(tool_id):
            raise PermissionError("Current DataHub governance does not authorize this registered tool")
        return self._registry.resolve(tool_id, version)

    def __getattr__(self, name: str):
        return getattr(self._registry, name)


class TaxiSlice:
    """Compose specialist contracts without adding another agent loop."""

    def __init__(
        self,
        root: Path | str,
        *,
        stage_path: Path | str,
        clock_started_at: datetime = datetime(2026, 8, 9, tzinfo=timezone.utc),
        datahub_server: str | None = None,
        datahub_token: str | None = None,
    ) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.replay_db = self.root / "taxi-replay.duckdb"
        self.runtime = CapabilityRuntime(self.root / "runtime.sqlite")
        self.records = IntegrationStore(self.root / "integration.sqlite")
        self.monitoring = MonitoringStore(self.root / "monitoring.sqlite")
        self.datahub = StrictTaxiDataHub(
            self.root / "datahub.sqlite",
            server=datahub_server,
            token=datahub_token,
        )
        self.datahub.seed_taxi_context()
        self.replay = TaxiReplay(
            self.replay_db,
            stage_path,
            clock_started_at=clock_started_at,
        )
        registry = ToolRegistry(
            self.replay_db,
            runtime=self.runtime,
            publication_verifier=self.datahub.verify_publication_evidence,
        )
        self.registry = GovernedToolRegistry(registry, self.datahub)
        self.executor = RegisteredToolExecutor(
            self.replay_db,
            self.runtime,
            self.datahub.verify_publication_evidence,
        )
        raw_active = {
            (item.manifest.tool_id, item.manifest.version)
            for item in registry.discover()
            if item.lifecycle == ToolLifecycle.ACTIVE
        }
        monitored_tool = BOROUGH_TOOL_ID if (BOROUGH_TOOL_ID, BOROUGH_VERSION) in raw_active else ZONE_TOOL_ID
        active_zone = next(item for item in TOOL_DEPENDENCIES if item.tool_id == monitored_tool)
        self.poller = GovernancePoller(
            self.monitoring,
            self.datahub,
            (active_zone,),
        )
        self.mutator = DemoGovernanceMutator(self.monitoring, self.datahub)
        self.patches = ContextPatchService(self.monitoring, self.datahub)

    def close(self) -> None:
        self.runtime.close()
        self.monitoring.close()

    def source_snapshot_hashes(self) -> tuple[str, str, str]:
        connection = duckdb.connect(str(self.replay_db), read_only=True)
        try:
            row = connection.execute(
                "SELECT source_sha256, stage_content_hash, source_watermark "
                "FROM replay_configuration WHERE singleton"
            ).fetchone()
        finally:
            connection.close()
        if row is None or any(value is None for value in row):
            raise RuntimeError("Replay source snapshot is incomplete")
        return tuple(str(value) for value in row)  # type: ignore[return-value]

    def create_plan(
        self,
        tool_id: str,
        version: str,
        *,
        client_id: str,
        client_kind: str,
        now: datetime,
        parameters: Mapping[str, str] = DEFAULT_WINDOW,
    ) -> AnalysisPlan:
        manifest = self.registry.resolve(tool_id, version)
        status = self.replay.status()
        if status.source_watermark is None:
            raise RuntimeError("Plan creation requires a replay watermark")
        snapshot = self.datahub.read_governance_snapshot(PULOCATION_TARGET)
        values = {
            "plan_id": f"plan:{client_id}:{tool_id}:{version}:{status.source_watermark[:16]}",
            "tool_id": tool_id,
            "tool_version": version,
            "manifest_hash": manifest.manifest_hash,
            "parameters": tuple(sorted((str(key), str(value)) for key, value in parameters.items())),
            "source_watermark": status.source_watermark,
            "policy_hash": canonical_sha256(snapshot.allowed_processing_modes),
            "permission_hash": canonical_sha256("taxi-aggregate-permission"),
            "metadata_hashes": tuple(value for _, value in snapshot.aspect_fingerprints),
            "lineage_hashes": (canonical_sha256(snapshot.lineage_urns),),
            "policy_epoch": snapshot.source_version,
            "client_id": client_id,
            "client_kind": client_kind,
            "created_at": now,
        }
        plan = hashed(AnalysisPlan, **values)
        self.records.save("analysis_plan", plan, actor=client_id, created_at=now)
        return plan

    def _persisted_approval(
        self,
        approval: HumanApproval,
        *,
        subject_id: str,
        approval_kind: str,
    ) -> HumanApproval:
        persisted = self.records.approval(subject_id, approval_kind)
        if persisted != approval:
            raise PermissionError("Approval is not the authoritative durable human record")
        return persisted

    def _fresh_governance_check(self, lease: CapabilityLease) -> None:
        if lease.tool_id == OVERALL_TOOL_ID:
            return
        snapshot = self.datahub.read_governance_snapshot(PULOCATION_TARGET)
        expected = (
            ("ALLOW_RAW",)
            if lease.tool_id == ZONE_TOOL_ID
            else ("ALLOW_TRANSFORMED: borough_only",)
        )
        if snapshot.source_version != self.runtime.lease_status(lease.lease_id).policy_epoch:
            raise BoundaryDenied("Fresh DataHub policy epoch differs from the capability epoch")
        if snapshot.allowed_processing_modes != expected:
            raise BoundaryDenied("Fresh DataHub governance denies this capability")
        if lease.policy_hash != canonical_sha256(snapshot.allowed_processing_modes):
            raise BoundaryDenied("Fresh DataHub policy hash differs from the capability")
        if lease.metadata_hashes != tuple(
            value for _, value in snapshot.aspect_fingerprints
        ):
            raise BoundaryDenied("Fresh DataHub native aspects differ from the capability")
        if lease.lineage_hashes != (canonical_sha256(snapshot.lineage_urns),):
            raise BoundaryDenied("Fresh DataHub lineage differs from the capability")

    def request_plan_approval(self, plan: AnalysisPlan, *, now: datetime):
        return self.records.request_approval(
            "plan",
            plan.plan_id,
            plan.plan_hash,
            client_id=plan.client_id,
            now=now,
        )

    def approve_request(
        self,
        request_id: str,
        *,
        reviewer: str,
        rationale: str,
        now: datetime,
    ) -> HumanApproval:
        return self.records.approve(
            request_id,
            reviewer=reviewer,
            rationale=rationale,
            now=now,
        )

    @staticmethod
    def _lease(
        *,
        lease_id: str,
        tool_id: str,
        tool_version: str,
        scope: LeaseScope,
        source_watermark: str,
        approval_hashes: tuple[str, ...],
        policy_hash: str,
        permission_hash: str,
        metadata_hashes: tuple[str, ...],
        lineage_hashes: tuple[str, ...],
        policy_epoch: int,
        client_id: str,
        client_kind: str,
        issued_at: datetime,
        replacement_for: str | None = None,
    ) -> CapabilityLease:
        purpose_hash = canonical_sha256("nyc-taxi-revenue")
        approval_context_hash = canonical_sha256(
            {
                "tool_id": tool_id,
                "tool_version": tool_version,
                "purpose_hash": purpose_hash,
                "jurisdiction": "US-NY",
                "scope_hash": scope.scope_hash,
                "policy_hash": policy_hash,
                "permission_hash": permission_hash,
                "metadata_hashes": metadata_hashes,
                "lineage_hashes": lineage_hashes,
                "source_watermark": source_watermark,
                "policy_epoch": policy_epoch,
            }
        )
        return runtime_hashed(
            CapabilityLease,
            lease_id=lease_id,
            tool_id=tool_id,
            tool_version=tool_version,
            purpose_id="nyc-taxi-revenue",
            purpose_hash=purpose_hash,
            jurisdiction="US-NY",
            scope=scope,
            policy_hash=policy_hash,
            permission_hash=permission_hash,
            metadata_hashes=metadata_hashes,
            lineage_hashes=lineage_hashes,
            source_watermark=source_watermark,
            approval_hashes=approval_hashes,
            approval_context_hash=approval_context_hash,
            policy_epoch=policy_epoch,
            issued_at=issued_at,
            expires_at=issued_at + timedelta(hours=4),
            client_id=client_id,
            client_kind=client_kind,
            replacement_for=replacement_for,
        )

    def issue_plan_lease(
        self,
        plan: AnalysisPlan,
        approval: HumanApproval,
        *,
        lease_id: str,
        now: datetime,
    ) -> CapabilityLease:
        persisted_plan = self.records.load("analysis_plan", plan.plan_id)
        if persisted_plan != canonical_data(plan):
            raise PermissionError("Plan is not the authoritative durable record")
        approval = self._persisted_approval(
            approval,
            subject_id=plan.plan_id,
            approval_kind="plan",
        )
        manifest = self.registry.resolve(plan.tool_id, plan.tool_version)
        if approval.subject_hash != plan.plan_hash or approval.approval_kind != "plan":
            raise PermissionError("Plan approval does not bind this exact plan")
        lease = self._lease(
            lease_id=lease_id,
            tool_id=plan.tool_id,
            tool_version=plan.tool_version,
            scope=manifest.lease_scope,
            source_watermark=plan.source_watermark,
            approval_hashes=(approval.approval_hash,),
            policy_hash=plan.policy_hash,
            permission_hash=plan.permission_hash,
            metadata_hashes=plan.metadata_hashes,
            lineage_hashes=plan.lineage_hashes,
            policy_epoch=plan.policy_epoch,
            client_id=plan.client_id,
            client_kind=plan.client_kind,
            issued_at=now,
        )
        self.runtime.issue_lease(
            lease,
            actor=approval.reviewer_attribution,
            idempotency_key=f"issue:{lease_id}",
        )
        return lease

    def execute_and_seal(
        self,
        plan: AnalysisPlan,
        approval: HumanApproval,
        lease: CapabilityLease,
        *,
        execution_id: str,
        result_id: str,
        now: datetime,
    ) -> ResultCandidate:
        status = self.runtime.lease_status(lease.lease_id)
        self._fresh_governance_check(lease)
        source = self.runtime.enforce_boundary(
            lease.lease_id,
            Boundary.SOURCE_OPEN,
            expected_lease_hash=lease.lease_hash,
            approval_hash=approval.approval_hash,
            expected_fencing_epoch=status.fencing_epoch,
            expected_policy_epoch=status.policy_epoch,
            now=now,
        )
        pending = self.executor.execute(
            execution_id=execution_id,
            tool_id=plan.tool_id,
            version=plan.tool_version,
            parameters=dict(plan.parameters),
            lease=lease,
            plan_approval_hash=approval.approval_hash,
            source_grant=source,
            created_at=now + timedelta(milliseconds=1),
        )
        status = self.runtime.lease_status(lease.lease_id)
        self._fresh_governance_check(lease)
        post = self.runtime.enforce_boundary(
            lease.lease_id,
            Boundary.POST_EXECUTION,
            expected_lease_hash=lease.lease_hash,
            approval_hash=approval.approval_hash,
            expected_fencing_epoch=status.fencing_epoch,
            expected_policy_epoch=status.policy_epoch,
            now=now + timedelta(milliseconds=2),
        )
        result = self.executor.seal(
            pending,
            result_id=result_id,
            lease=lease,
            post_execution_grant=post,
            created_at=now + timedelta(milliseconds=3),
        )
        self.runtime.register_result(result, post)
        self.records.save("pending_execution", pending, actor="registered-runtime", created_at=pending.created_at)
        self.records.save("result_candidate", result, actor="registered-runtime", created_at=result.created_at)
        return result

    def request_result_approval(self, result: ResultCandidate, *, client_id: str, now: datetime):
        return self.records.request_approval(
            "result", result.result_id, result.result_hash, client_id=client_id, now=now
        )

    def release_result(
        self,
        result: ResultCandidate,
        approval: HumanApproval,
        plan_approval: HumanApproval,
        lease: CapabilityLease,
        *,
        now: datetime,
    ):
        if approval.subject_hash != result.result_hash or approval.approval_kind != "result":
            raise PermissionError("Result approval does not bind this candidate")
        result_payload = self.records.load("result_candidate", result.result_id)
        if result_payload != canonical_data(result):
            raise PermissionError("Result is not the authoritative durable candidate")
        approval = self._persisted_approval(
            approval,
            subject_id=result.result_id,
            approval_kind="result",
        )
        plan_approval = self._persisted_approval(
            plan_approval,
            subject_id=plan_approval.subject_id,
            approval_kind="plan",
        )
        evidence = replay_hashed(
            ResultApprovalEvidence,
            approval_id=approval.approval_id,
            result_id=result.result_id,
            result_hash=result.result_hash,
            reviewer_id=approval.reviewer_attribution,
            rationale=approval.rationale,
            approved_at=approval.approved_at,
        )
        status = self.runtime.lease_status(lease.lease_id)
        self._fresh_governance_check(lease)
        grant = self.runtime.enforce_boundary(
            lease.lease_id,
            Boundary.RESULT_RELEASE,
            expected_lease_hash=lease.lease_hash,
            approval_hash=plan_approval.approval_hash,
            expected_fencing_epoch=status.fencing_epoch,
            expected_policy_epoch=status.policy_epoch,
            now=now,
        )
        released = self.executor.release(
            result,
            lease=lease,
            result_approval=evidence,
            result_release_grant=grant,
        )
        self.records.save("released_result", released, actor=approval.reviewer_attribution, created_at=now)
        return released

    def repair(
        self,
        zone_lease: CapabilityLease,
        *,
        actor: str,
        now: datetime,
        on_suspended: Callable[[], None] | None = None,
    ) -> tuple[RepairProposal, CandidateValidation, PublicationReadbackEvidence, CapabilityLease]:
        resumed = self._resume_activated_repair(zone_lease, now=now)
        if resumed is not None:
            return resumed
        mutation = self.mutator.inject_borough_only(
            "taxi-pulocation-borough-only",
            actor="external-datahub-admin",
            now=now,
        )
        event_id = self.mutator.await_observation(
            mutation.mutation_id,
            self.poller,
            self.runtime,
        )
        event = self.monitoring.event(event_id)
        pending = self.runtime.lease_status(zone_lease.lease_id)
        try:
            self.runtime.enforce_boundary(
                zone_lease.lease_id,
                Boundary.RESULT_RELEASE,
                expected_lease_hash=zone_lease.lease_hash,
                approval_hash=zone_lease.approval_hashes[0],
                expected_fencing_epoch=pending.fencing_epoch,
                expected_policy_epoch=pending.policy_epoch,
                now=now + timedelta(milliseconds=1),
            )
        except BoundaryDenied:
            pass
        else:
            raise RuntimeError("Affected release did not fail closed during revalidation")
        self.runtime.complete_revalidation(
            zone_lease.lease_id,
            event_id,
            RevalidationOutcome.RESTRICTION_CONFIRMED,
            actor="deterministic-revalidator",
            idempotency_key=f"restrict:{event_id}:{zone_lease.lease_id}",
            expected_fencing_epoch=pending.fencing_epoch,
            datahub_readback_verified=(
                self.datahub.read_governance_snapshot(PULOCATION_TARGET).snapshot_hash
                == mutation.injected_snapshot_hash
            ),
            now=now + timedelta(seconds=1),
        )
        if on_suspended is not None:
            on_suspended()
        proposal = propose_borough_repair(
            event,
            source_snapshot_hashes=self.source_snapshot_hashes(),
            proposed_at=now + timedelta(seconds=2),
        )
        self.records.save("repair_proposal", proposal, actor="fixed-repair-recipe", created_at=proposal.proposed_at)
        request = self.records.request_approval(
            "repair",
            proposal.proposal_id,
            proposal.proposal_hash,
            client_id="repair-orchestrator",
            now=now + timedelta(seconds=3),
        )
        approval = self.records.approve(
            request.request_id,
            reviewer=actor,
            rationale="Approve exact fixed borough repair proposal.",
            now=now + timedelta(seconds=4),
        )
        repair_approval = replay_hashed(
            RepairApprovalEvidence,
            approval_id=approval.approval_id,
            proposal_hash=proposal.proposal_hash,
            reviewer_id=approval.reviewer_attribution,
            rationale=approval.rationale,
            approved_at=approval.approved_at,
        )
        snapshot = self.datahub.read_governance_snapshot(PULOCATION_TARGET)
        repair_lease = self._lease(
            lease_id="lease:borough-repair:v1",
            tool_id=REPAIR_RECIPE_ID,
            tool_version=REPAIR_RECIPE_VERSION,
            scope=proposal.replacement_scope,
            source_watermark=proposal.source_snapshot_hashes[2],
            approval_hashes=(repair_approval.approval_hash,),
            policy_hash=canonical_sha256(snapshot.allowed_processing_modes),
            permission_hash=canonical_sha256("taxi-aggregate-permission"),
            metadata_hashes=tuple(value for _, value in snapshot.aspect_fingerprints),
            lineage_hashes=(canonical_sha256(snapshot.lineage_urns),),
            policy_epoch=snapshot.source_version,
            client_id="repair-orchestrator",
            client_kind="reglineage-terminal",
            issued_at=now + timedelta(seconds=5),
        )
        repair_status = self.runtime.issue_lease(
            repair_lease,
            actor=actor,
            idempotency_key="issue:lease:borough-repair:v1",
        )
        self._fresh_governance_check(repair_lease)
        database_grant = self.runtime.enforce_boundary(
            repair_lease.lease_id,
            Boundary.DATABASE_COMMIT,
            expected_lease_hash=repair_lease.lease_hash,
            approval_hash=repair_approval.approval_hash,
            expected_fencing_epoch=repair_status.fencing_epoch,
            expected_policy_epoch=repair_status.policy_epoch,
            now=now + timedelta(seconds=6),
        )
        validation = create_borough_candidate(
            self.replay_db,
            proposal,
            approval=repair_approval,
            database_commit_grant=database_grant,
            runtime=self.runtime,
            repair_lease=repair_lease,
            validated_at=now + timedelta(seconds=7),
        )
        observed_validation = monitoring_hashed(
            RepairValidationEvidence,
            evidence_id=f"repair-validation:{proposal.proposal_hash[:24]}",
            event_id=event_id,
            repair_recipe_hash=proposal.proposal_hash,
            candidate_view_urn=proposal.candidate_manifest.output_asset_urn,
            candidate_view_hash=validation.candidate_content_hash,
            ddl_hash=proposal.ddl_hash,
            test_hashes=tuple(canonical_sha256(item) for item in proposal.validation_spec.checks),
            snapshot_hashes=proposal.source_snapshot_hashes,
            evaluation_results=tuple((item, "PASS") for item in proposal.validation_spec.checks),
            validator_attribution="deterministic-candidate-validator",
            validated_at=validation.validated_at,
        )
        self.patches.record_repair_validation(observed_validation)
        validation_approval = self.patches.approve_repair_validation(
            observed_validation.evidence_hash,
            reviewer="context-reviewer",
            rationale="Accept observed candidate validation for ContextPatch review.",
            approved_at=now + timedelta(seconds=8),
            expires_at=now + timedelta(hours=1),
        )
        patch = monitoring_hashed(
            ContextPatch,
            patch_id=f"contextpatch:{proposal.proposal_hash[:24]}",
            event_id=event_id,
            correction="Replace raw pickup-zone grouping with minimum-cohort borough aggregation.",
            affected_datasets=event.affected_datasets,
            affected_fields=event.affected_fields,
            affected_metrics=("trip_count", "total_revenue"),
            affected_tools=(ZONE_TOOL_ID, BOROUGH_TOOL_ID),
            purposes=("nyc-taxi-revenue",),
            jurisdictions=("US-NY",),
            evidence_hashes=(observed_validation.evidence_hash, repair_approval.approval_hash),
            confidence=1.0,
            submitter_attribution="repair-orchestrator",
            owner="urn:li:corpuser:reglineage_probe_data_owner",
            effective_at=now + timedelta(seconds=8),
            expires_at=now + timedelta(days=30),
            prior_behavior="Group approved aggregate by pickup zone.",
            proposed_behavior="Group approved aggregate by borough with cohort suppression.",
            tool_versions=((ZONE_TOOL_ID, "v1"), (BOROUGH_TOOL_ID, "v2")),
            skill_versions=(("reglineage-runtime", "v1"),),
            evaluation_results=observed_validation.evaluation_results,
            repair_approval_hash=validation_approval.approval_hash,
        )
        self.patches.draft_patch(
            patch,
            actor=patch.submitter_attribution,
            idempotency_key=f"draft:{patch.patch_hash}",
            now=now + timedelta(seconds=9),
        )
        self.patches.validate_patch(patch.patch_hash, actor="context-validator", now=now + timedelta(seconds=10))
        self.patches.request_review(patch.patch_hash, actor="context-validator", now=now + timedelta(seconds=11))
        manifest = build_publication_manifest(patch, observed_validation, validation_approval)
        publication_request = self.records.request_approval(
            "publication",
            manifest.manifest_id,
            manifest.manifest_hash,
            client_id="repair-orchestrator",
            now=now + timedelta(seconds=12),
        )
        publication_human = self.records.approve(
            publication_request.request_id,
            reviewer="publication-reviewer",
            rationale="Approve exact ContextPatch and publication manifest.",
            now=now + timedelta(seconds=13),
        )
        publication_approval = self.patches.approve_publication(
            patch.patch_hash,
            manifest,
            reviewer=publication_human.reviewer_attribution,
            rationale=publication_human.rationale,
            approved_at=publication_human.approved_at,
            expires_at=now + timedelta(hours=1),
        )
        publication_lease = self._lease(
            lease_id="lease:borough-publication:v1",
            tool_id=REPAIR_RECIPE_ID,
            tool_version=REPAIR_RECIPE_VERSION,
            scope=proposal.replacement_scope,
            source_watermark=proposal.source_snapshot_hashes[2],
            approval_hashes=(publication_approval.approval_hash,),
            policy_hash=canonical_sha256(snapshot.allowed_processing_modes),
            permission_hash=canonical_sha256("taxi-aggregate-permission"),
            metadata_hashes=tuple(value for _, value in snapshot.aspect_fingerprints),
            lineage_hashes=(canonical_sha256(snapshot.lineage_urns),),
            policy_epoch=snapshot.source_version,
            client_id="publication-boundary",
            client_kind="reglineage-terminal",
            issued_at=now + timedelta(seconds=14),
        )
        publication_status = self.runtime.issue_lease(
            publication_lease,
            actor=publication_human.reviewer_attribution,
            idempotency_key="issue:lease:borough-publication:v1",
        )
        self._fresh_governance_check(publication_lease)
        publication_grant = self.runtime.enforce_boundary(
            publication_lease.lease_id,
            Boundary.DATAHUB_PUBLICATION,
            expected_lease_hash=publication_lease.lease_hash,
            approval_hash=publication_approval.approval_hash,
            expected_fencing_epoch=publication_status.fencing_epoch,
            expected_policy_epoch=publication_status.policy_epoch,
            now=now + timedelta(seconds=15),
        )
        receipt = self.patches.publish(
            manifest,
            publication_approval.approval_hash,
            now=now + timedelta(seconds=16),
        )
        if not receipt.verified:
            raise RuntimeError("Database success plus DataHub failure cannot activate")
        readback_hash = canonical_sha256(self.datahub.read_context_patch(manifest.manifest_id))
        publication = replay_hashed(
            PublicationReadbackEvidence,
            candidate_manifest_hash=proposal.candidate_manifest.manifest_hash,
            proposal_hash=proposal.proposal_hash,
            validation_hash=validation.validation_hash,
            publication_grant_hash=canonical_sha256(publication_grant),
            publication_receipt_hash=receipt.receipt_hash,
            fresh_readback_hash=readback_hash,
            verified_at=now + timedelta(seconds=17),
        )
        self.datahub.authorize_publication_evidence(publication, manifest)
        replacement = self._lease(
            lease_id="lease:borough-registration:v2",
            tool_id=BOROUGH_TOOL_ID,
            tool_version=BOROUGH_VERSION,
            scope=proposal.replacement_scope,
            source_watermark=proposal.source_snapshot_hashes[2],
            approval_hashes=(repair_approval.approval_hash, publication_approval.approval_hash),
            policy_hash=canonical_sha256(snapshot.allowed_processing_modes),
            permission_hash=canonical_sha256("taxi-aggregate-permission"),
            metadata_hashes=tuple(value for _, value in snapshot.aspect_fingerprints),
            lineage_hashes=(canonical_sha256(snapshot.lineage_urns),),
            policy_epoch=snapshot.source_version,
            client_id="replacement-registration",
            client_kind="reglineage-runtime",
            issued_at=now + timedelta(seconds=18),
            replacement_for=zone_lease.lease_id,
        )
        replacement_status = self.runtime.issue_lease(
            replacement,
            actor=publication_human.reviewer_attribution,
            idempotency_key="issue:lease:borough-registration:v2",
            publication_verified=True,
        )
        activate_borough_candidate(
            self.replay_db,
            proposal,
            validation,
            replacement_status=replacement_status,
            publication=publication,
            publication_lease=publication_lease,
            publication_grant=publication_grant,
            runtime=self.runtime,
            publication_verifier=self.datahub.verify_publication_evidence,
        )
        self.poller.dependencies = tuple(
            item for item in TOOL_DEPENDENCIES if item.tool_id == BOROUGH_TOOL_ID
        )
        old = self.runtime.lease_status(zone_lease.lease_id)
        self.runtime.supersede_lease(
            zone_lease.lease_id,
            replacement.lease_id,
            actor="capability-runtime",
            idempotency_key="supersede:zone-v1:borough-v2",
            expected_fencing_epoch=old.fencing_epoch,
            datahub_readback_verified=self.datahub.verify_publication_evidence(publication),
            now=now + timedelta(seconds=19),
        )
        return proposal, validation, publication, replacement

    def _resume_activated_repair(
        self,
        zone_lease: CapabilityLease,
        *,
        now: datetime,
    ) -> tuple[RepairProposal, CandidateValidation, PublicationReadbackEvidence, CapabilityLease] | None:
        raw = {
            (item.manifest.tool_id, item.manifest.version)
            for item in self.registry._registry.discover()
            if item.lifecycle == ToolLifecycle.ACTIVE
        }
        if (BOROUGH_TOOL_ID, BOROUGH_VERSION) not in raw:
            return None
        connection = duckdb.connect(str(self.replay_db), read_only=True)
        try:
            activation_row = connection.execute(
                "SELECT payload_json FROM registered_tool_activations "
                "WHERE candidate_manifest_hash = ?",
                [self.registry._registry.resolve(BOROUGH_TOOL_ID, BOROUGH_VERSION).manifest_hash],
            ).fetchone()
            validation_row = connection.execute(
                "SELECT payload_json FROM repair_candidates ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
        finally:
            connection.close()
        if activation_row is None or validation_row is None:
            raise RuntimeError("Activated borough repair is missing durable evidence")
        activation = json.loads(str(activation_row[0]))
        publication_value = activation["publication"]
        publication = replay_hashed(
            PublicationReadbackEvidence,
            candidate_manifest_hash=publication_value["candidate_manifest_hash"],
            proposal_hash=publication_value["proposal_hash"],
            validation_hash=publication_value["validation_hash"],
            publication_grant_hash=publication_value["publication_grant_hash"],
            publication_receipt_hash=publication_value["publication_receipt_hash"],
            fresh_readback_hash=publication_value["fresh_readback_hash"],
            verified_at=datetime.fromisoformat(publication_value["verified_at"]),
        )
        from reglineage.replay.repair import _validation_from_json

        validation = _validation_from_json(str(validation_row[0]))
        proposal_record = next(
            item
            for item in self.records.list("repair_proposal")
            if item["proposal_hash"] == activation["proposal_hash"]
        )
        event = self.monitoring.event(str(proposal_record["event_id"]))
        proposal = propose_borough_repair(
            event,
            source_snapshot_hashes=tuple(proposal_record["source_snapshot_hashes"]),
            proposed_at=datetime.fromisoformat(str(proposal_record["proposed_at"])),
        )
        replacement = self.runtime.lease_status(str(activation["replacement_lease_id"])).lease
        verified = self.datahub.verify_publication_evidence(publication)
        if not verified:
            raise RuntimeError("Activated repair no longer has exact fresh DataHub readback")
        old = self.runtime.lease_status(zone_lease.lease_id)
        if old.state != LeaseState.SUPERSEDED:
            self.runtime.supersede_lease(
                zone_lease.lease_id,
                replacement.lease_id,
                actor="capability-runtime",
                idempotency_key="supersede:zone-v1:borough-v2",
                expected_fencing_epoch=old.fencing_epoch,
                datahub_readback_verified=True,
                now=now,
            )
        self.poller.dependencies = tuple(
            item for item in TOOL_DEPENDENCIES if item.tool_id == BOROUGH_TOOL_ID
        )
        return proposal, validation, publication, replacement


def create_mcp_backend():
    """Factory used by project-scoped MCP clients."""

    from reglineage.mcp_backend import ComposedTerminalBackend
    from reglineage.config import Settings

    settings = Settings.from_env()
    service = TaxiSlice(
        settings.taxi_root,
        stage_path=_require_stage(settings.taxi_stage_path),
        datahub_server=settings.datahub_gms_url if settings.live_datahub else None,
        datahub_token=settings.datahub_gms_token,
    )
    return ComposedTerminalBackend(service)


def _require_stage(path: Path | None) -> Path:
    if path is None or not path.is_file():
        raise RuntimeError("REGLINEAGE_TAXI_STAGE_PATH is required")
    return path


def run_mcp_stdio() -> None:
    from reglineage.mcp_sdk import run_stdio

    run_stdio(create_mcp_backend())
