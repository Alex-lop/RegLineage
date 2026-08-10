"""Shared composition for the deterministic NYC Taxi vertical slice."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from typing import Callable, Mapping

import duckdb

from reglineage.canonical import canonical_data, canonical_sha256
from reglineage.integration import (
    AnalysisPlan,
    ApprovalRequest,
    HumanApproval,
    IntegrationStore,
    hashed,
)
from reglineage.monitoring import (
    ContextPatch,
    ContextPatchService,
    DemoGovernanceMutator,
    GovernancePoller,
    MonitoringStore,
    PULOCATION_TARGET,
    PatchPublicationApproval,
    PollDisposition,
    PollObservation,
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
    REPAIR_RECIPE_ID,
    REPAIR_RECIPE_VERSION,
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
from reglineage.replay.models import ActivationEvidence, hashed as replay_hashed
from reglineage.replay.registry import (
    GOVERNED_BOROUGH_VIEW,
    PERSISTED_BOROUGH_RELATION,
    ZONE_SCOPE,
)
from reglineage.replay.repair import (
    _candidate_content_hash,
    _governed_content_hash,
    _validation_from_json,
)
from reglineage.monitoring.service import is_fixed_borough_event
from reglineage.runtime import (
    Boundary,
    BoundaryGrant,
    BoundaryDenied,
    CapabilityLease,
    CapabilityRuntime,
    ChangeEvent,
    ChangeKind,
    LeaseScope,
    LeaseState,
    RevalidationOutcome,
    ResultCandidate,
    TruthLabel,
    hashed as runtime_hashed,
)
from reglineage.taxi_datahub import StrictTaxiDataHub


DEFAULT_WINDOW = {
    "start_at": "2024-01-01T00:00:00",
    "end_at": "2024-02-01T00:00:00",
}


@dataclass(frozen=True, slots=True)
class RepairAwaitingApproval(RuntimeError):
    approval_kind: str
    request_id: str
    subject_id: str
    subject_hash: str
    state: str = "AWAITING_HUMAN_APPROVAL"

    def __str__(self) -> str:
        return f"{self.state}: {self.approval_kind} {self.request_id}"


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

    def _authoritative_plan(
        self,
        plan: AnalysisPlan,
        approval: HumanApproval,
        *,
        require_current_authorization: bool = True,
    ) -> tuple[HumanApproval, object]:
        if self.records.load("analysis_plan", plan.plan_id) != canonical_data(plan):
            raise PermissionError("Plan is not the authoritative durable record")
        approval = self._persisted_approval(
            approval,
            subject_id=plan.plan_id,
            approval_kind="plan",
        )
        if approval.subject_hash != plan.plan_hash or approval.approval_kind != "plan":
            raise PermissionError("Plan approval does not bind this exact plan")
        request = self.records.load("approval_request", f"plan-request:{plan.plan_id}")
        if (
            request["approval_kind"] != "plan"
            or request["subject_id"] != plan.plan_id
            or request["subject_hash"] != plan.plan_hash
            or request["client_id"] != plan.client_id
            or approval.client_id != plan.client_id
            or approval.request_id != request["request_id"]
            or approval.request_hash != request["request_hash"]
            or approval.approved_at <= datetime.fromisoformat(str(request["requested_at"]))
        ):
            raise PermissionError("Plan approval does not follow the exact durable request")
        registry = self.registry if require_current_authorization else self.registry._registry
        manifest = registry.resolve(plan.tool_id, plan.tool_version)
        if manifest.manifest_hash != plan.manifest_hash:
            raise PermissionError("Plan does not bind the current registered manifest")
        return approval, manifest

    def _approval_for_request(
        self,
        request: ApprovalRequest,
        *,
        subject_kind: str,
        subject: object,
    ) -> HumanApproval | None:
        if self.records.load("approval_request", request.request_id) != canonical_data(
            request
        ):
            raise PermissionError("Approval request is not the authoritative durable record")
        if self.records.load(subject_kind, request.subject_id) != canonical_data(subject):
            raise PermissionError("Approval subject is not the authoritative durable record")
        try:
            approval = self.records.approval(request.subject_id, request.approval_kind)
        except KeyError:
            return None
        if (
            approval.approval_kind != request.approval_kind
            or approval.subject_id != request.subject_id
            or approval.subject_hash != request.subject_hash
            or approval.client_id != request.client_id
            or approval.request_id != request.request_id
            or approval.request_hash != request.request_hash
        ):
            raise PermissionError("Approval does not bind the exact durable request")
        if approval.approved_at <= request.requested_at:
            raise PermissionError("Approval does not follow the durable request")
        proposed_at = getattr(subject, "proposed_at", None)
        if proposed_at is not None and approval.approved_at <= proposed_at:
            raise PermissionError("Approval does not follow durable subject creation")
        return approval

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
        if now < plan.created_at:
            raise ValueError("Plan approval request predates the durable plan")
        return self.records.request_approval(
            "plan",
            plan.plan_id,
            plan.plan_hash,
            client_id=plan.client_id,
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
        approval, manifest = self._authoritative_plan(plan, approval)
        if now <= approval.approved_at:
            raise PermissionError("Plan approval must precede lease issuance")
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
        approval, manifest = self._authoritative_plan(
            plan, approval, require_current_authorization=False
        )
        expected_lease = self._lease(
            lease_id=lease.lease_id,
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
            issued_at=lease.issued_at,
        )
        if lease != expected_lease:
            raise PermissionError("Lease does not bind the authoritative approved plan")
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
        if now < result.created_at:
            raise ValueError("Result approval request predates the sealed candidate")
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
        request = self.records.load(
            "approval_request", f"result-request:{result.result_id}"
        )
        if (
            request["approval_kind"] != "result"
            or request["subject_id"] != result.result_id
            or request["subject_hash"] != result.result_hash
            or approval.client_id != request["client_id"]
            or approval.request_id != request["request_id"]
            or approval.request_hash != request["request_hash"]
            or approval.approved_at <= datetime.fromisoformat(str(request["requested_at"]))
            or now <= approval.approved_at
        ):
            raise PermissionError("Result approval does not precede this exact release")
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

    def _validated_repair_event(
        self, zone_lease: CapabilityLease, *, event_id: str
    ) -> tuple[ChangeEvent, PollObservation]:
        event = self.monitoring.event(event_id)
        observations = self.monitoring.observations(PULOCATION_TARGET.stream_id)
        matches = tuple(item for item in observations if item.event_id == event_id)
        if len(matches) != 1:
            raise PermissionError("Repair requires one exact durable observation")
        observation = matches[0]
        status = self.runtime.lease_status(zone_lease.lease_id)
        expected_event_id = "datahub-change:" + canonical_sha256(
            {
                "stream_id": PULOCATION_TARGET.stream_id,
                "previous_snapshot_hash": observation.previous_snapshot_hash,
                "current_snapshot_hash": observation.current_snapshot_hash,
                "changed_aspects": observation.changed_aspects,
                "tools": event.affected_tools,
            }
        )[:24]
        observation_values = {
            "stream_id": observation.stream_id,
            "target_identity": observation.target_identity,
            "source_version": observation.source_version,
            "disposition": observation.disposition,
            "previous_snapshot_hash": observation.previous_snapshot_hash,
            "current_snapshot_hash": observation.current_snapshot_hash,
            "changed_aspects": observation.changed_aspects,
            "event_id": observation.event_id,
            "truth_label": observation.truth_label,
            "observed_at": observation.observed_at,
            "elapsed_ms": observation.elapsed_ms,
        }
        expected_observation_id = (
            "poll:" + canonical_sha256(observation_values)[:24]
        )
        if (
            observation.truth_label != TruthLabel.OBSERVED
            or observation.stream_id != PULOCATION_TARGET.stream_id
            or observation.target_identity != PULOCATION_TARGET.identity
            or observation.disposition != PollDisposition.CHANGED_RELEVANT
            or observation.event_id != event_id
            or observation.observation_id != expected_observation_id
            or observation.previous_snapshot_hash is None
            or observation.changed_aspects != ("policyProperties",)
            or observation.source_version != event.policy_epoch
            or event.event_id != expected_event_id
            or event.kind != ChangeKind.POLICY
            or event.observed_at != observation.observed_at
            or not is_fixed_borough_event(event)
            or not self.monitoring.event_delivered(event_id)
            or self.monitoring.mutation_event("taxi-pulocation-borough-only") != event_id
            or status.lease != zone_lease
            or zone_lease.tool_id != ZONE_TOOL_ID
            or zone_lease.tool_version != "v1"
            or zone_lease.scope != ZONE_SCOPE
            or status.state
            not in {
                LeaseState.PENDING_REVALIDATION,
                LeaseState.SUSPENDED,
                LeaseState.SUPERSEDED,
            }
        ):
            raise PermissionError("Event does not authorize repair of this exact lease")
        try:
            runtime_event = self.runtime.accepted_event(event_id)
        except KeyError as exc:
            raise PermissionError(
                "Runtime did not accept this exact event"
            ) from exc
        if runtime_event != event:
            raise PermissionError("Event differs from the authoritative runtime event")
        transitions = self.runtime.transitions(zone_lease.lease_id)
        if not any(
            item.event_id == event_id
            and item.to_state == LeaseState.PENDING_REVALIDATION
            for item in transitions
        ):
            raise PermissionError("Runtime did not assess this event against the lease")
        persisted = self.monitoring.snapshot(PULOCATION_TARGET.stream_id)
        fresh = self.datahub.read_governance_snapshot(PULOCATION_TARGET)
        if (
            persisted is None
            or persisted.snapshot_hash != observation.current_snapshot_hash
            or fresh.target != PULOCATION_TARGET
            or fresh.source_version != event.policy_epoch
            or fresh.snapshot_hash != observation.current_snapshot_hash
            or fresh.allowed_processing_modes
            != ("ALLOW_TRANSFORMED: borough_only",)
            or fresh.aspect_fingerprints != persisted.aspect_fingerprints
            or fresh.lineage_urns != persisted.lineage_urns
        ):
            raise PermissionError("Observed event is stale against fresh DataHub readback")
        position = observations.index(observation)
        if any(
            item.disposition != PollDisposition.OUT_OF_ORDER
            and item.current_snapshot_hash != observation.current_snapshot_hash
            for item in observations[position + 1 :]
        ):
            raise PermissionError("A later accepted snapshot makes the event stale")
        return runtime_event, observation

    def _bound_repair_proposal(
        self,
        zone_lease: CapabilityLease,
        event: ChangeEvent,
        observation: PollObservation,
        *,
        now: datetime,
    ) -> RepairProposal:
        existing = tuple(
            item
            for item in self.records.list("repair_event_binding")
            if item["event_id"] == event.event_id
            or item["lease_id"] == zone_lease.lease_id
        )
        if existing:
            if len(existing) != 1:
                raise PermissionError("Repair binding is ambiguous")
            binding = existing[0]
            if (
                binding["event_id"] != event.event_id
                or binding["event_hash"] != event.event_hash
                or binding["observation_id"] != observation.observation_id
                or binding["observation_hash"] != observation.observation_hash
                or binding["current_snapshot_hash"]
                != observation.current_snapshot_hash
                or binding["lease_id"] != zone_lease.lease_id
                or binding["lease_hash"] != zone_lease.lease_hash
            ):
                raise PermissionError("Event or lease is already bound elsewhere")
            source_hashes = tuple(binding["source_snapshot_hashes"])
            proposed_at = datetime.fromisoformat(str(binding["proposed_at"]))
        else:
            source_hashes = self.source_snapshot_hashes()
            proposed_at = now
        proposal = propose_borough_repair(
            event,
            source_snapshot_hashes=source_hashes,
            proposed_at=proposed_at,
        )
        body = {
            "binding_id": proposal.proposal_id,
            "event_id": event.event_id,
            "event_hash": event.event_hash,
            "observation_id": observation.observation_id,
            "observation_hash": observation.observation_hash,
            "current_snapshot_hash": observation.current_snapshot_hash,
            "lease_id": zone_lease.lease_id,
            "lease_hash": zone_lease.lease_hash,
            "proposal_id": proposal.proposal_id,
            "proposal_hash": proposal.proposal_hash,
            "source_snapshot_hashes": source_hashes,
            "proposed_at": proposed_at,
        }
        binding_body = {**body, "binding_hash": canonical_sha256(body)}
        binding = {
            **binding_body,
            # IntegrationStore selects the lexicographically last *_hash as
            # its envelope integrity hash.  Keep the immutable authorization
            # subject hash distinct from that generic record checksum.
            "record_hash": canonical_sha256(binding_body),
        }
        self.records.save(
            "repair_event_binding",
            binding,
            actor="fixed-repair-recipe",
            created_at=proposed_at,
        )
        self.records.save(
            "repair_proposal",
            proposal,
            actor="fixed-repair-recipe",
            created_at=proposal.proposed_at,
        )
        return proposal

    def _preflight_repair_binding(
        self,
        zone_lease: CapabilityLease,
        event: ChangeEvent,
        observation: PollObservation,
    ) -> None:
        existing = tuple(
            item
            for item in self.records.list("repair_event_binding")
            if item["event_id"] == event.event_id
            or item["lease_id"] == zone_lease.lease_id
        )
        if not existing:
            return
        if len(existing) != 1:
            raise PermissionError("Repair binding is ambiguous")
        binding = existing[0]
        if (
            binding["event_id"] != event.event_id
            or binding["event_hash"] != event.event_hash
            or binding["observation_id"] != observation.observation_id
            or binding["observation_hash"] != observation.observation_hash
            or binding["current_snapshot_hash"]
            != observation.current_snapshot_hash
            or binding["lease_id"] != zone_lease.lease_id
            or binding["lease_hash"] != zone_lease.lease_hash
        ):
            raise PermissionError("Event or lease is already bound elsewhere")
        proposal = propose_borough_repair(
            event,
            source_snapshot_hashes=tuple(binding["source_snapshot_hashes"]),
            proposed_at=datetime.fromisoformat(str(binding["proposed_at"])),
        )
        if (
            proposal.proposal_id != binding["proposal_id"]
            or proposal.proposal_hash != binding["proposal_hash"]
        ):
            raise PermissionError("Existing repair proposal differs from its binding")
        try:
            durable_proposal = self.records.load(
                "repair_proposal", proposal.proposal_id
            )
        except KeyError:
            return
        if durable_proposal != canonical_data(proposal):
            raise PermissionError("Existing repair proposal differs from its binding")

    def _repair_candidate(self, proposal_hash: str) -> CandidateValidation | None:
        connection = duckdb.connect(str(self.replay_db), read_only=True)
        try:
            row = connection.execute(
                "SELECT payload_json FROM repair_candidates WHERE proposal_hash = ?",
                [proposal_hash],
            ).fetchone()
        finally:
            connection.close()
        return None if row is None else _validation_from_json(str(row[0]))

    def _verify_repair_candidate(
        self, proposal: RepairProposal, validation: CandidateValidation
    ) -> None:
        connection = duckdb.connect(str(self.replay_db), read_only=True)
        try:
            snapshot = connection.execute(
                "SELECT source_sha256, stage_content_hash, source_watermark "
                "FROM replay_configuration WHERE singleton"
            ).fetchone()
            valid = (
                snapshot is not None
                and tuple(str(value) for value in snapshot)
                == proposal.source_snapshot_hashes
                and validation.proposal_hash == proposal.proposal_hash
                and validation.candidate_manifest_hash
                == proposal.candidate_manifest.manifest_hash
                and validation.status == "QUARANTINED"
                and validation.persisted_relation == PERSISTED_BOROUGH_RELATION
                and validation.governed_view == GOVERNED_BOROUGH_VIEW
                and _candidate_content_hash(connection)
                == validation.candidate_content_hash
                and _governed_content_hash(connection, GOVERNED_BOROUGH_VIEW)
                == _governed_content_hash(connection, PERSISTED_BOROUGH_RELATION)
            )
        except duckdb.Error:
            valid = False
        finally:
            connection.close()
        if not valid:
            raise PermissionError("Durable physical candidate differs from validation")

    @staticmethod
    def _unused_approval_is_current(approval: HumanApproval, now: datetime) -> bool:
        return approval.approved_at < now < approval.approved_at + timedelta(hours=1)

    def _assert_overall_active(self) -> None:
        with sqlite3.connect(self.runtime.db_path) as connection:
            rows = connection.execute(
                "SELECT lease_id, payload_json FROM capability_leases"
            ).fetchall()
        for lease_id, payload in rows:
            if json.loads(str(payload))["tool_id"] == OVERALL_TOOL_ID and (
                self.runtime.lease_status(str(lease_id)).state != LeaseState.ACTIVE
            ):
                raise PermissionError("The unaffected overall-v1 lease is not ACTIVE")

    def repair(
        self,
        zone_lease: CapabilityLease,
        *,
        event_id: str,
        now: datetime,
        on_suspended: Callable[[], None] | None = None,
    ) -> tuple[RepairProposal, CandidateValidation, PublicationReadbackEvidence, CapabilityLease]:
        event, observation = self._validated_repair_event(
            zone_lease, event_id=event_id
        )
        if event.observed_at >= now or observation.observed_at >= now:
            raise PermissionError("Repair action must follow the exact observed event")
        self._preflight_repair_binding(zone_lease, event, observation)
        self._assert_overall_active()
        resumed = self._resume_activated_repair(
            zone_lease, event_id=event_id, now=now
        )
        if resumed is not None:
            return resumed
        pending = self.runtime.lease_status(zone_lease.lease_id)
        newly_pending = pending.state == LeaseState.PENDING_REVALIDATION
        try:
            self.runtime.enforce_boundary(
                zone_lease.lease_id,
                Boundary.RESULT_RELEASE,
                expected_lease_hash=zone_lease.lease_hash,
                approval_hash=zone_lease.approval_hashes[0],
                expected_fencing_epoch=pending.fencing_epoch,
                expected_policy_epoch=pending.policy_epoch,
                now=now,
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
            datahub_readback_verified=True,
            now=now,
        )
        if newly_pending and on_suspended is not None:
            on_suspended()
        self._assert_overall_active()
        proposal = self._bound_repair_proposal(
            zone_lease, event, observation, now=now
        )
        binding = self.records.load("repair_event_binding", proposal.proposal_id)
        request = self.records.request_approval(
            "repair",
            str(binding["binding_id"]),
            str(binding["binding_hash"]),
            client_id="repair-orchestrator",
            now=proposal.proposed_at + timedelta(microseconds=1),
        )
        approval = self._approval_for_request(
            request,
            subject_kind="repair_event_binding",
            subject=binding,
        )
        if approval is None:
            raise RepairAwaitingApproval(
                "repair",
                request.request_id,
                str(binding["binding_id"]),
                str(binding["binding_hash"]),
            )
        repair_approval = replay_hashed(
            RepairApprovalEvidence,
            approval_id=approval.approval_id,
            proposal_hash=proposal.proposal_hash,
            repair_binding_hash=str(binding["binding_hash"]),
            reviewer_id=approval.reviewer_attribution,
            rationale=approval.rationale,
            approved_at=approval.approved_at,
        )
        validation = self._repair_candidate(proposal.proposal_hash)
        if validation is None:
            if not self._unused_approval_is_current(approval, now):
                raise PermissionError("Unused repair approval is expired")
        else:
            self._verify_repair_candidate(proposal, validation)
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
            issued_at=approval.approved_at + timedelta(microseconds=1),
        )
        repair_status = self.runtime.issue_lease(
            repair_lease,
            actor=approval.reviewer_attribution,
            idempotency_key="issue:lease:borough-repair:v1",
        )
        self._fresh_governance_check(repair_lease)
        if validation is None:
            database_grant = self.runtime.enforce_boundary(
                repair_lease.lease_id,
                Boundary.DATABASE_COMMIT,
                expected_lease_hash=repair_lease.lease_hash,
                approval_hash=repair_approval.approval_hash,
                expected_fencing_epoch=repair_status.fencing_epoch,
                expected_policy_epoch=repair_status.policy_epoch,
                now=now,
            )
            validation = create_borough_candidate(
                self.replay_db,
                proposal,
                approval=repair_approval,
                repair_binding_hash=str(binding["binding_hash"]),
                database_commit_grant=database_grant,
                runtime=self.runtime,
                repair_lease=repair_lease,
                validated_at=now,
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
            approved_at=validation.validated_at + timedelta(microseconds=1),
            expires_at=validation.validated_at + timedelta(hours=1),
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
            effective_at=validation.validated_at + timedelta(microseconds=1),
            expires_at=validation.validated_at + timedelta(days=30),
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
            now=validation.validated_at + timedelta(microseconds=2),
        )
        self.patches.validate_patch(
            patch.patch_hash,
            actor="context-validator",
            now=validation.validated_at + timedelta(microseconds=3),
        )
        self.patches.request_review(
            patch.patch_hash,
            actor="context-validator",
            now=validation.validated_at + timedelta(microseconds=4),
        )
        manifest = build_publication_manifest(patch, observed_validation, validation_approval)
        self.records.save(
            "publication_manifest",
            manifest,
            actor="repair-orchestrator",
            created_at=validation.validated_at + timedelta(microseconds=5),
        )
        publication_binding = {
            "binding_id": proposal.proposal_id,
            "proposal_hash": proposal.proposal_hash,
            "publication_id": manifest.manifest_id,
            "publication_hash": manifest.manifest_hash,
        }
        self.records.save(
            "repair_publication_binding",
            {
                **publication_binding,
                "stage_hash": canonical_sha256(publication_binding),
            },
            actor="repair-orchestrator",
            created_at=validation.validated_at + timedelta(microseconds=5),
        )
        publication_request = self.records.request_approval(
            "publication",
            manifest.manifest_id,
            manifest.manifest_hash,
            client_id="repair-orchestrator",
            now=validation.validated_at + timedelta(microseconds=6),
        )
        publication_human = self._approval_for_request(
            publication_request,
            subject_kind="publication_manifest",
            subject=manifest,
        )
        if publication_human is None:
            raise RepairAwaitingApproval(
                "publication",
                publication_request.request_id,
                manifest.manifest_id,
                manifest.manifest_hash,
            )
        expected_publication_approval = monitoring_hashed(
            PatchPublicationApproval,
            approval_id=f"patch-publication-approval:{manifest.manifest_hash[:24]}",
            patch_hash=patch.patch_hash,
            repair_validation_hash=manifest.repair_validation_hash,
            publication_manifest_hash=manifest.manifest_hash,
            reviewer_attribution=publication_human.reviewer_attribution,
            rationale=publication_human.rationale,
            approved_at=publication_human.approved_at,
            expires_at=publication_human.approved_at + timedelta(hours=1),
        )
        prior_receipt = next(
            (
                item
                for item in self.monitoring.publication_receipts(patch.patch_hash)
                if item.verified
                and item.publication_manifest_hash == manifest.manifest_hash
                and item.publication_approval_hash
                == expected_publication_approval.approval_hash
            ),
            None,
        )
        if prior_receipt is None and not self._unused_approval_is_current(
            publication_human, now
        ):
            raise PermissionError("Unused publication approval is expired")
        publication_approval = self.patches.approve_publication(
            patch.patch_hash,
            manifest,
            reviewer=publication_human.reviewer_attribution,
            rationale=publication_human.rationale,
            approved_at=publication_human.approved_at,
            expires_at=publication_human.approved_at + timedelta(hours=1),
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
            issued_at=publication_human.approved_at + timedelta(microseconds=1),
        )
        publication_status = self.runtime.issue_lease(
            publication_lease,
            actor=publication_human.reviewer_attribution,
            idempotency_key="issue:lease:borough-publication:v1",
        )
        self._fresh_governance_check(publication_lease)
        if prior_receipt is None:
            publication_grant = self.runtime.enforce_boundary(
                publication_lease.lease_id,
                Boundary.DATAHUB_PUBLICATION,
                expected_lease_hash=publication_lease.lease_hash,
                approval_hash=publication_approval.approval_hash,
                expected_fencing_epoch=publication_status.fencing_epoch,
                expected_policy_epoch=publication_status.policy_epoch,
                now=now,
            )
        else:
            audits = tuple(
                item
                for item in self.runtime.audit_trail(publication_lease.lease_id)
                if item.action == "BOUNDARY_DATAHUB_PUBLICATION"
                and item.input_hash == publication_approval.approval_hash
                and item.occurred_at == prior_receipt.published_at
            )
            if len(audits) != 1:
                raise PermissionError("Verified publication lacks one exact durable grant")
            publication_grant = BoundaryGrant(
                lease_id=publication_lease.lease_id,
                lease_hash=publication_lease.lease_hash,
                approval_hash=publication_approval.approval_hash,
                boundary=Boundary.DATAHUB_PUBLICATION,
                policy_epoch=publication_status.policy_epoch,
                fencing_epoch=publication_status.fencing_epoch,
                checked_at=audits[0].occurred_at,
            )
            if audits[0].output_hash != canonical_sha256(publication_grant):
                raise PermissionError("Durable publication grant hash differs")
        receipt = prior_receipt or self.patches.publish(
            manifest, publication_approval.approval_hash, now=now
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
            verified_at=receipt.published_at + timedelta(microseconds=1),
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
            issued_at=publication.verified_at + timedelta(microseconds=1),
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
            now=publication.verified_at + timedelta(microseconds=2),
        )
        return proposal, validation, publication, replacement

    def _resume_activated_repair(
        self,
        zone_lease: CapabilityLease,
        *,
        event_id: str,
        now: datetime,
    ) -> tuple[RepairProposal, CandidateValidation, PublicationReadbackEvidence, CapabilityLease] | None:
        raw = {
            (item.manifest.tool_id, item.manifest.version)
            for item in self.registry._registry.discover()
            if item.lifecycle == ToolLifecycle.ACTIVE
        }
        if (BOROUGH_TOOL_ID, BOROUGH_VERSION) not in raw:
            return None
        binding = self.records.load(
            "repair_event_binding", f"borough-repair:{event_id}:v1"
        )
        if (
            binding["event_id"] != event_id
            or binding["lease_id"] != zone_lease.lease_id
            or binding["lease_hash"] != zone_lease.lease_hash
        ):
            raise PermissionError("Activated repair does not bind this event and lease")
        event = self.monitoring.event(event_id)
        proposal = propose_borough_repair(
            event,
            source_snapshot_hashes=tuple(binding["source_snapshot_hashes"]),
            proposed_at=datetime.fromisoformat(str(binding["proposed_at"])),
        )
        if (
            proposal.proposal_id != binding["proposal_id"]
            or proposal.proposal_hash != binding["proposal_hash"]
            or self.records.load("repair_proposal", proposal.proposal_id)
            != canonical_data(proposal)
        ):
            raise PermissionError("Activated repair proposal differs from its binding")
        connection = duckdb.connect(str(self.replay_db), read_only=True)
        try:
            activation_row = connection.execute(
                "SELECT payload_json FROM registered_tool_activations "
                "WHERE candidate_manifest_hash = ?",
                [proposal.candidate_manifest.manifest_hash],
            ).fetchone()
            validation_row = connection.execute(
                "SELECT payload_json FROM repair_candidates WHERE proposal_hash = ?",
                [proposal.proposal_hash],
            ).fetchone()
        finally:
            connection.close()
        if activation_row is None or validation_row is None:
            raise RuntimeError("Activated borough repair is missing durable evidence")
        activation_value = json.loads(str(activation_row[0]))
        publication_value = activation_value["publication"]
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
        validation = _validation_from_json(str(validation_row[0]))
        self._verify_repair_candidate(proposal, validation)
        grant_value = activation_value["publication_grant"]
        publication_grant = BoundaryGrant(
            lease_id=str(grant_value["lease_id"]),
            lease_hash=str(grant_value["lease_hash"]),
            approval_hash=str(grant_value["approval_hash"]),
            boundary=Boundary(str(grant_value["boundary"])),
            policy_epoch=int(grant_value["policy_epoch"]),
            fencing_epoch=int(grant_value["fencing_epoch"]),
            checked_at=datetime.fromisoformat(str(grant_value["checked_at"])),
        )
        activation = replay_hashed(
            ActivationEvidence,
            candidate_manifest_hash=str(activation_value["candidate_manifest_hash"]),
            proposal_hash=str(activation_value["proposal_hash"]),
            validation_hash=str(activation_value["validation_hash"]),
            candidate_content_hash=str(activation_value["candidate_content_hash"]),
            source_snapshot_hashes=tuple(activation_value["source_snapshot_hashes"]),
            replacement_lease_id=str(activation_value["replacement_lease_id"]),
            replacement_lease_hash=str(activation_value["replacement_lease_hash"]),
            publication_lease_id=str(activation_value["publication_lease_id"]),
            publication_lease_hash=str(activation_value["publication_lease_hash"]),
            publication=publication,
            publication_grant=publication_grant,
            activated_at=datetime.fromisoformat(str(activation_value["activated_at"])),
        )
        replacement_status = self.runtime.lease_status(
            activation.replacement_lease_id
        )
        publication_status = self.runtime.lease_status(
            activation.publication_lease_id
        )
        replacement = replacement_status.lease
        publication_binding = self.records.load(
            "repair_publication_binding", proposal.proposal_id
        )
        manifest = self.records.load(
            "publication_manifest", str(publication_binding["publication_id"])
        )

        def approval_request(value: dict[str, object]) -> ApprovalRequest:
            return ApprovalRequest(
                request_id=str(value["request_id"]),
                approval_kind=str(value["approval_kind"]),
                subject_id=str(value["subject_id"]),
                subject_hash=str(value["subject_hash"]),
                client_id=str(value["client_id"]),
                requested_at=datetime.fromisoformat(str(value["requested_at"])),
                request_hash=str(value["request_hash"]),
            )

        repair_request = approval_request(
            self.records.load(
                "approval_request", f"repair-request:{proposal.proposal_id}"
            )
        )
        repair_human = self._approval_for_request(
            repair_request,
            subject_kind="repair_event_binding",
            subject=binding,
        )
        publication_request = approval_request(
            self.records.load(
                "approval_request",
                f"publication-request:{publication_binding['publication_id']}",
            )
        )
        publication_human = self._approval_for_request(
            publication_request,
            subject_kind="publication_manifest",
            subject=manifest,
        )
        if repair_human is None or publication_human is None:
            raise PermissionError("Activated repair is missing exact human approvals")
        repair_approval = replay_hashed(
            RepairApprovalEvidence,
            approval_id=repair_human.approval_id,
            proposal_hash=proposal.proposal_hash,
            repair_binding_hash=str(binding["binding_hash"]),
            reviewer_id=repair_human.reviewer_attribution,
            rationale=repair_human.rationale,
            approved_at=repair_human.approved_at,
        )
        if len(replacement.approval_hashes) != 2:
            raise PermissionError("Activated replacement approval chain differs")
        patch_approval = self.monitoring.publication_approval(
            replacement.approval_hashes[1]
        )
        receipts = tuple(
            item
            for item in self.monitoring.publication_receipts(str(manifest["patch_hash"]))
            if item.receipt_hash == publication.publication_receipt_hash
        )
        if (
            canonical_data(activation) != activation_value
            or activation.proposal_hash != proposal.proposal_hash
            or activation.validation_hash != validation.validation_hash
            or activation.candidate_content_hash != validation.candidate_content_hash
            or activation.source_snapshot_hashes != proposal.source_snapshot_hashes
            or validation.proposal_hash != proposal.proposal_hash
            or validation.candidate_manifest_hash
            != proposal.candidate_manifest.manifest_hash
            or validation.status != "QUARANTINED"
            or activation.candidate_manifest_hash
            != proposal.candidate_manifest.manifest_hash
            or activation.replacement_lease_hash != replacement.lease_hash
            or replacement.replacement_for != zone_lease.lease_id
            or replacement.tool_id != BOROUGH_TOOL_ID
            or replacement.tool_version != BOROUGH_VERSION
            or replacement_status.state != LeaseState.ACTIVE
            or activation.publication_lease_hash
            != publication_status.lease.lease_hash
            or publication_status.state != LeaseState.ACTIVE
            or publication.proposal_hash != proposal.proposal_hash
            or publication.validation_hash != validation.validation_hash
            or publication.candidate_manifest_hash
            != proposal.candidate_manifest.manifest_hash
            or publication.publication_grant_hash
            != canonical_sha256(publication_grant)
            or publication_binding["proposal_hash"] != proposal.proposal_hash
            or publication_binding["publication_hash"] != manifest["manifest_hash"]
            or publication_request.subject_hash != manifest["manifest_hash"]
            or patch_approval.publication_manifest_hash != manifest["manifest_hash"]
            or patch_approval.reviewer_attribution
            != publication_human.reviewer_attribution
            or publication_status.lease.approval_hashes
            != (patch_approval.approval_hash,)
            or replacement.approval_hashes
            != (repair_approval.approval_hash, patch_approval.approval_hash)
            or len(receipts) != 1
            or not receipts[0].verified
            or receipts[0].publication_approval_hash != patch_approval.approval_hash
            or receipts[0].publication_manifest_hash != manifest["manifest_hash"]
        ):
            raise PermissionError("Activated repair evidence chain differs")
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
