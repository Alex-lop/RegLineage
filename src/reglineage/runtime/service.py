"""Terminal-owned orchestration for the fixed governed analytics runtime."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from reglineage.agent.egress import EgressBoundary, screen
from reglineage.agent.models import FITNESS_TEMPLATE_ID
from reglineage.agent.service import GuidedAgentService, sanitize_text
from reglineage.analytics.execution_models import SourceSnapshot
from reglineage.analytics.fixtures import INPUT_URNS
from reglineage.analytics.models import (
    CAPABILITY_ORDER,
    AnalysisPlan,
    AnalyticsState,
    Capability,
    ProcessingMode,
)
from reglineage.analytics.policy_contract import resolve_policy_documents
from reglineage.canonical import canonical_data, canonical_sha256
from reglineage.runtime.datahub import (
    CorrectionPublisher,
    REGISTERED_ALLOW_POLICY_PROPERTIES_HASH,
    REGISTERED_DENY_POLICY_PROPERTIES_HASH,
    REGISTERED_TARGET,
    RegisteredRepairControl,
    registered_policy_properties_hash,
)
from reglineage.runtime.models import (
    ChangeSet,
    CorrectionHandoff,
    CorrectionInheritance,
    CorrectionPublicationRequest,
    CorrectionPublicationReceipt,
    EvidenceChange,
    GovernanceSnapshot,
    OperationScope,
    OperationSuspension,
    RepairApplication,
    RepairApproval,
    RepairProposal,
    ScopedCapability,
    with_runtime_hash,
)
from reglineage.runtime.store import RuntimeStore

_SOURCE_OPERATIONS = (
    Capability.ACCESS,
    Capability.COMPUTE,
    Capability.PUBLISH,
)
_INHERITED_OPERATIONS = (
    Capability.MODEL_CONTEXT,
    Capability.DESCRIBE,
)
_EXECUTABLE_STATES = {
    AnalyticsState.PLAN_APPROVED.value,
    AnalyticsState.RESULT_AWAITING_REVIEW.value,
    AnalyticsState.RESULT_APPROVED.value,
    AnalyticsState.PUBLISHED.value,
}


class GovernedRuntime:
    """Add scoped, change-aware capabilities around ``GuidedAgentService``.

    MCP may issue and use capabilities after the independent plan gate. Approval,
    fixed control mutation, and publication remain terminal methods and accept no
    SQL, policy, or caller-selected mutation payload.
    """

    def __init__(
        self,
        guided: GuidedAgentService,
        store: RuntimeStore,
        repair_control: RegisteredRepairControl | None = None,
        correction_publisher: CorrectionPublisher | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.guided = guided
        self.store = store
        self.repair_control = repair_control
        self.correction_publisher = correction_publisher
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # Agent-safe MCP surface.

    def list_registered_analyses(self) -> tuple[dict[str, object], ...]:
        return (
            {
                "template_id": FITNESS_TEMPLATE_ID,
                "output_class": "AGGREGATE_ONLY",
                "operations": tuple(item.value for item in CAPABILITY_ORDER),
                "arbitrary_sql": False,
                "approval_transfer": False,
                "identity_authenticated": False,
            },
        )

    def get_capability(self, capability_hash: str) -> ScopedCapability:
        return self.store.get(ScopedCapability, capability_hash)

    def check_capability(self, capability_hash: str) -> object:
        capability = self._validated_capability(capability_hash)
        prior = self._latest_change(capability)
        suspended = prior is not None and self._is_suspended(
            capability.capability_hash
        )
        if prior is not None and not suspended:
            raise PermissionError("Change evidence has no suspension record")

        baseline = self.store.get(
            GovernanceSnapshot, capability.governance_snapshot_hash
        )
        session, plan = self._session_plan(capability.session_id)
        now = self._now()
        telemetry_before = self._telemetry()
        changes: list[EvidenceChange] = []
        affected: set[Capability] = (
            set(prior.affected_operations) if suspended and prior is not None else set()
        )

        try:
            policy = self._resolve_policy(capability.session_id, plan, now)
        except Exception:
            changes.append(
                EvidenceChange(
                    "POLICY_EVIDENCE",
                    "applicable_policy_set",
                    baseline.policy_evidence_hash,
                    None,
                )
            )
            affected.update(CAPABILITY_ORDER)
            after = self._fallback_snapshot(baseline, now)
        else:
            if policy.evidence is None:
                changes.append(
                    EvidenceChange(
                        "POLICY_EVIDENCE",
                        "applicable_policy_set",
                        baseline.policy_evidence_hash,
                        None,
                    )
                )
                affected.update(CAPABILITY_ORDER)
                after = self._fallback_snapshot(baseline, now)
            elif (
            policy.evidence.evidence_hash != baseline.policy_evidence_hash
            or policy.resolution_set_fingerprint
            != baseline.policy_resolution_set_fingerprint
            ):
                if policy.evidence.evidence_hash != baseline.policy_evidence_hash:
                    changes.append(
                        EvidenceChange(
                            "POLICY_EVIDENCE",
                            "applicable_policy",
                            baseline.policy_evidence_hash,
                            policy.evidence.evidence_hash,
                        )
                    )
                if (
                    policy.resolution_set_fingerprint
                    != baseline.policy_resolution_set_fingerprint
                ):
                    changes.append(
                        EvidenceChange(
                            "POLICY_EVIDENCE",
                            "policy_resolution_set",
                            baseline.policy_resolution_set_fingerprint,
                            policy.resolution_set_fingerprint,
                        )
                    )
                affected.update(CAPABILITY_ORDER)
                after = self._fallback_snapshot(
                    baseline,
                    now,
                    policy_evidence_hash=policy.evidence.evidence_hash,
                    policy_resolution_set_fingerprint=(
                        policy.resolution_set_fingerprint
                    ),
                )
            else:
                try:
                    metadata_hashes, policy_hash, field_mode, control_value = (
                        self._read_metadata(plan, now)
                    )
                except Exception:
                    changes.append(
                        EvidenceChange(
                            "METADATA",
                            "registered_metadata_boundary",
                            canonical_sha256(baseline.metadata_snapshot_hashes),
                            None,
                        )
                    )
                    affected.update(CAPABILITY_ORDER)
                    after = self._fallback_snapshot(baseline, now)
                else:
                    metadata_changes = self._metadata_changes(
                        baseline,
                        metadata_hashes,
                        policy_hash,
                        field_mode,
                    )
                    for change in metadata_changes:
                        operations = self._operations_for_metadata(capability, change)
                        if operations:
                            changes.append(change)
                            affected.update(operations)
                    if (
                        changes
                        or suspended and Capability.ACCESS in affected
                        or not capability.scope(Capability.ACCESS).allowed_fields
                    ):
                        after = self._snapshot(
                            analysis_id=baseline.analysis_id,
                            policy_evidence_hash=policy.evidence.evidence_hash,
                            policy_resolution_set_fingerprint=(
                                policy.resolution_set_fingerprint
                            ),
                            metadata_snapshot_hashes=metadata_hashes,
                            source_snapshot_hashes=baseline.source_snapshot_hashes,
                            policy_properties_hash=policy_hash,
                            field_property_mode=field_mode,
                            control_value=control_value,
                            observed_at=now,
                        )
                    else:
                        after, source_changes = self._read_source_state(
                            baseline,
                            plan,
                            metadata_hashes,
                            policy_hash,
                            field_mode,
                            control_value,
                            now,
                        )
                        changes.extend(source_changes)
                        for change in source_changes:
                            affected.update(
                                self._operations_for_source(capability, change.subject)
                            )

        telemetry_delta = self._telemetry_delta(telemetry_before, self._telemetry())
        if not changes:
            self._save(after, "RUNTIME_GOVERNANCE_OBSERVED")
            if suspended and prior is not None:
                self.store.append_audit(
                    analysis_id=capability.analysis_id,
                    event_type="RUNTIME_CAPABILITY_REMAINS_SUSPENDED",
                    record_hash=prior.change_hash,
                    occurred_at=now,
                )
                return prior
            self.store.append_audit(
                analysis_id=capability.analysis_id,
                event_type="RUNTIME_CAPABILITY_CURRENT",
                record_hash=capability.capability_hash,
                occurred_at=now,
            )
            return {
                "status": "ACTIVE",
                "capability_hash": capability.capability_hash,
                "governance_snapshot_hash": after.snapshot_hash,
                "source_telemetry_delta": telemetry_delta,
            }

        ordered_operations = tuple(
            item for item in CAPABILITY_ORDER if item in affected
        )
        if not ordered_operations:
            raise PermissionError("Changed evidence could not be scoped safely")
        ordered_changes = tuple(
            sorted(changes, key=lambda item: (item.component, item.subject))
        )
        if (
            suspended
            and prior is not None
            and prior.changes == ordered_changes
            and prior.affected_operations == ordered_operations
        ):
            self._save(after, "RUNTIME_GOVERNANCE_OBSERVED")
            self.store.append_audit(
                analysis_id=capability.analysis_id,
                event_type="RUNTIME_CAPABILITY_REMAINS_SUSPENDED",
                record_hash=prior.change_hash,
                occurred_at=now,
            )
            return prior
        change_set = with_runtime_hash(
            ChangeSet,
            change_set_id=f"runtime-change:{uuid4().hex[:16]}",
            analysis_id=capability.analysis_id,
            capability_hash=capability.capability_hash,
            before_snapshot_hash=baseline.snapshot_hash,
            after_snapshot_hash=after.snapshot_hash,
            changes=ordered_changes,
            affected_operations=ordered_operations,
            source_telemetry_delta=telemetry_delta,
            detected_at=now,
        )
        suspension = with_runtime_hash(
            OperationSuspension,
            suspension_id=f"runtime-suspension:{uuid4().hex[:16]}",
            analysis_id=capability.analysis_id,
            capability_hash=capability.capability_hash,
            change_hash=change_set.change_hash,
            operations=ordered_operations,
            suspended_at=now,
        )
        self.store.append_many_with_audit(
            (
                (after, "RUNTIME_GOVERNANCE_OBSERVED", now),
                (change_set, "RUNTIME_CHANGE_DETECTED", now),
                (suspension, "RUNTIME_OPERATIONS_SUSPENDED", now),
            )
        )
        return change_set

    def get_repair_proposal(self, change_set_hash: str) -> RepairProposal:
        change = self.store.get(ChangeSet, change_set_hash)
        before = self.store.get(GovernanceSnapshot, change.before_snapshot_hash)
        after = self.store.get(GovernanceSnapshot, change.after_snapshot_hash)
        before_metadata = dict(before.metadata_snapshot_hashes)
        after_metadata = dict(after.metadata_snapshot_hashes)
        before_metadata.pop(REGISTERED_TARGET, None)
        after_metadata.pop(REGISTERED_TARGET, None)
        exact_transition = (
            before.target == REGISTERED_TARGET
            and before.policy_properties_hash
            == REGISTERED_ALLOW_POLICY_PROPERTIES_HASH
            and before.control_value
            == (ProcessingMode.ALLOW_TOKENIZED.value,)
            and after.target == REGISTERED_TARGET
            and after.policy_properties_hash
            == REGISTERED_DENY_POLICY_PROPERTIES_HASH
            and after.control_value == (ProcessingMode.DENY.value,)
            and before.policy_evidence_hash == after.policy_evidence_hash
            and before.policy_resolution_set_fingerprint
            == after.policy_resolution_set_fingerprint
            and before.source_snapshot_hashes == after.source_snapshot_hashes
            and before.field_property_mode == after.field_property_mode
            and before_metadata == after_metadata
            and len(change.changes) == 1
            and all(
                item.subject == REGISTERED_TARGET
                and item.component in {"METADATA", "METADATA_POLICY_PROPERTIES"}
                for item in change.changes
            )
        )
        if not exact_transition:
            raise PermissionError("No registered deterministic repair applies")
        for proposal in self.store.list(RepairProposal, change.analysis_id):
            if proposal.change_hash == change.change_hash:
                return proposal
        proposal = with_runtime_hash(
            RepairProposal,
            proposal_id=f"runtime-repair:{uuid4().hex[:16]}",
            analysis_id=change.analysis_id,
            capability_hash=change.capability_hash,
            change_hash=change.change_hash,
            target=REGISTERED_TARGET,
            expected_before_policy_properties_hash=(
                REGISTERED_DENY_POLICY_PROPERTIES_HASH
            ),
            expected_after_policy_properties_hash=(
                REGISTERED_ALLOW_POLICY_PROPERTIES_HASH
            ),
            replacement_value=(ProcessingMode.ALLOW_TOKENIZED.value,),
            affected_operations=change.affected_operations,
            requires_human_approval=True,
            proposed_at=self._now(),
        )
        self._save(proposal, "RUNTIME_REPAIR_PROPOSED")
        return proposal

    def get_correction_handoff(self, handoff_hash: str) -> dict[str, object]:
        handoff, _receipt, _application, capability, _fresh = (
            self._validated_handoff(handoff_hash)
        )
        if self._now() >= capability.expires_at:
            raise PermissionError("Correction handoff has expired")
        return {
            "handoff": canonical_data(handoff),
            "approval_transfer": False,
            "identity_authenticated": False,
            "fresh_read_back_verified": True,
        }

    def inherit_correction(
        self, handoff_hash: str, submitted_agent_label: str
    ) -> dict[str, object]:
        handoff, _receipt, _application, predecessor, fresh = (
            self._validated_handoff(handoff_hash)
        )
        label = self._submitted_text(submitted_agent_label, "client_label")
        if self._now() >= predecessor.expires_at:
            raise PermissionError("Correction inheritance has expired")
        now = self._now()
        successor = with_runtime_hash(
            ScopedCapability,
            capability_id=f"runtime-inherited-capability:{uuid4().hex[:16]}",
            session_id=predecessor.session_id,
            analysis_id=predecessor.analysis_id,
            template_id=predecessor.template_id,
            plan_hash=predecessor.plan_hash,
            plan_approval_hash=predecessor.plan_approval_hash,
            manifest_hash=predecessor.manifest_hash,
            attestation_hash=predecessor.attestation_hash,
            result_approval_hash=predecessor.result_approval_hash,
            governance_snapshot_hash=predecessor.governance_snapshot_hash,
            scopes=self._inherited_scopes(predecessor),
            client_label=label,
            identity_authenticated=False,
            predecessor_capability_hash=predecessor.capability_hash,
            issued_at=now,
            expires_at=predecessor.expires_at,
        )
        inheritance = with_runtime_hash(
            CorrectionInheritance,
            inheritance_id=f"runtime-inheritance:{uuid4().hex[:16]}",
            analysis_id=predecessor.analysis_id,
            handoff_hash=handoff.handoff_hash,
            application_hash=handoff.application_hash,
            receipt_hash=handoff.receipt_hash,
            predecessor_capability_hash=predecessor.capability_hash,
            successor_capability_hash=successor.capability_hash,
            fresh_read_back_fingerprint=fresh,
            allowed_next_operations=_INHERITED_OPERATIONS,
            client_label=label,
            identity_authenticated=False,
            inherited_at=now,
            expires_at=successor.expires_at,
        )
        self._assert_inheritance_scope(
            inheritance, handoff, predecessor, successor
        )
        inheritance, successor = self.store.claim_inheritance(
            successor, inheritance, occurred_at=now
        )
        if inheritance.fresh_read_back_fingerprint != fresh:
            raise PermissionError("Inherited correction readback changed")
        self._assert_inheritance_scope(
            inheritance, handoff, predecessor, successor
        )
        return {
            "inheritance": canonical_data(inheritance),
            "capability": canonical_data(successor),
            "approval_transfer": False,
            "identity_authenticated": False,
            "fresh_read_back_verified": True,
        }

    # Agent-safe issuance and registered execution.

    def issue_capability(
        self, session_id: str, client_label: str
    ) -> ScopedCapability:
        if any(
            item.replacement_session_id == session_id
            for item in self.store.list(CorrectionHandoff)
        ):
            raise PermissionError(
                "Published correction sessions require scoped inheritance"
            )
        if self._repair_started_for_session(session_id):
            raise PermissionError("Original repair session is permanently superseded")
        replacement_approval = self._approval_for_replacement(session_id)
        replacement = self._application_for_replacement(session_id)
        if session_id.startswith("agent:repair:") and replacement_approval is None:
            raise PermissionError("Replacement session lacks approved repair intent")
        if replacement_approval is not None and replacement is None:
            raise PermissionError("Repair application is incomplete")
        if replacement is not None and (
            replacement_approval is None
            or replacement.approval_hash != replacement_approval.approval_hash
        ):
            raise PermissionError("Replacement repair binding changed")
        session, plan = self._session_plan(session_id)
        if str(session["state"]) not in _EXECUTABLE_STATES:
            raise PermissionError("Capability issuance requires plan approval")
        now = self._now()
        if now >= plan.expires_at:
            raise PermissionError("Approved plan has expired")
        approval = self.guided._approval(str(session["analysis_id"]), "PLAN")
        if approval is None or approval.bound_hash != plan.plan_hash:
            raise PermissionError("Current plan approval is missing")

        earlier = tuple(
            item
            for item in self.store.list(
                ScopedCapability, str(session["analysis_id"])
            )
            if item.session_id == session_id
        )
        if earlier:
            current = self.check_capability(earlier[-1].capability_hash)
            if isinstance(current, ChangeSet):
                raise PermissionError(
                    "Suspended session requires a fresh independently approved plan"
                )
            if not isinstance(current, dict) or current.get("status") != "ACTIVE":
                raise PermissionError("Current capability evidence is unavailable")
            observed = self.store.get(
                GovernanceSnapshot, str(current["governance_snapshot_hash"])
            )
        else:
            observed, _ = self._observe_current(
                plan, str(session["analysis_id"]), now
            )
            self._save(observed, "RUNTIME_GOVERNANCE_OBSERVED")
        now = self._now()
        if now >= plan.expires_at:
            raise PermissionError("Approved plan has expired")
        current_metadata = tuple(
            value for _subject, value in observed.metadata_snapshot_hashes
        )
        if (
            approval.purpose_hash != plan.purpose_contract.purpose_hash
            or approval.permission_snapshot_hash != plan.permission_snapshot_hash
            or set(approval.metadata_snapshot_hashes) != set(current_metadata)
            or approval.policy_resolution_set_fingerprint
            != observed.policy_resolution_set_fingerprint
        ):
            raise PermissionError("Current plan approval evidence is stale")
        predecessor_hash: str | None = None
        predecessor: ScopedCapability | None = None
        if replacement is None:
            governance = observed
        else:
            if (
                replacement.replacement_analysis_id != session["analysis_id"]
                or replacement.replacement_plan_hash != plan.plan_hash
            ):
                raise PermissionError("Replacement session binding changed")
            repaired = self.store.get(
                GovernanceSnapshot,
                replacement.resulting_governance_snapshot_hash,
            )
            self._assert_same_governance(repaired, observed)
            governance = observed
            proposal = self.store.get(RepairProposal, replacement.proposal_hash)
            predecessor_hash = proposal.capability_hash
            predecessor = self.store.get(ScopedCapability, predecessor_hash)
            if now >= predecessor.expires_at:
                raise PermissionError("Predecessor capability has expired")

        result_approval = self.guided._approval(
            str(session["analysis_id"]), "RESULT"
        )
        manifest_hash: str | None = None
        attestation_hash: str | None = None
        result_approval_hash: str | None = None
        if result_approval is not None:
            executed = self.guided._artifacts(session, executed=True)
            attested_sources = tuple(
                sorted(
                    (item.asset_urn, item.content_hash)
                    for item in executed["attestation"].source_snapshots
                )
            )
            if (
                result_approval.bound_hash != executed["manifest"].manifest_hash
                or result_approval.policy_resolution_set_fingerprint
                != observed.policy_resolution_set_fingerprint
                or set(result_approval.metadata_snapshot_hashes)
                != set(current_metadata)
                or attested_sources != observed.source_snapshot_hashes
            ):
                raise PermissionError("Current result approval evidence is stale")
            manifest_hash = executed["manifest"].manifest_hash
            attestation_hash = executed["attestation"].attestation_hash
            result_approval_hash = result_approval.approval_hash

        capability = with_runtime_hash(
            ScopedCapability,
            capability_id=f"runtime-capability:{uuid4().hex[:16]}",
            session_id=session_id,
            analysis_id=str(session["analysis_id"]),
            template_id=FITNESS_TEMPLATE_ID,
            plan_hash=plan.plan_hash,
            plan_approval_hash=approval.approval_hash,
            manifest_hash=manifest_hash,
            attestation_hash=attestation_hash,
            result_approval_hash=result_approval_hash,
            governance_snapshot_hash=governance.snapshot_hash,
            scopes=self._plan_scopes(plan),
            client_label=self._submitted_text(client_label, "client_label"),
            identity_authenticated=False,
            predecessor_capability_hash=predecessor_hash,
            issued_at=now,
            expires_at=(
                plan.expires_at
                if predecessor is None
                else min(plan.expires_at, predecessor.expires_at)
            ),
        )
        if predecessor is not None and not self._scopes_subset(
            capability, predecessor
        ):
            raise PermissionError("Replacement capability widened its predecessor")
        self._save(capability, "RUNTIME_CAPABILITY_ISSUED")
        return capability

    def execute(self, capability_hash: str) -> dict[str, object]:
        capability = self._validated_capability(capability_hash)
        used_operations = (
            Capability.ACCESS,
            Capability.COMPUTE,
            Capability.MODEL_CONTEXT,
            Capability.DESCRIBE,
        )
        for operation in used_operations:
            if not capability.scope(operation).allowed_fields:
                raise PermissionError(f"Capability has no {operation.value} scope")
        current = self.check_capability(capability_hash)
        if isinstance(current, ChangeSet) and set(used_operations).intersection(
            current.affected_operations
        ):
            raise PermissionError("Execution is suspended by a detected change")
        if self._now() >= capability.expires_at:
            raise PermissionError("Scoped capability has expired")
        session, plan = self._session_plan(capability.session_id)
        if session["analysis_id"] != capability.analysis_id:
            raise PermissionError("Capability session binding changed")
        if session["state"] != AnalyticsState.PLAN_APPROVED.value:
            raise PermissionError("Execution requires a fresh approved plan")
        self.store.append_audit(
            analysis_id=capability.analysis_id,
            event_type="RUNTIME_EXECUTION_AUTHORIZED",
            record_hash=capability.capability_hash,
            occurred_at=self._now(),
        )
        # GuidedAgentService owns the fixed compiler, protected source boundary,
        # tokenization, suppression, and aggregate-only return shape.
        governance = self.store.get(
            GovernanceSnapshot, capability.governance_snapshot_hash
        )
        source_hashes = dict(governance.source_snapshot_hashes)
        if set(source_hashes) != set(INPUT_URNS):
            raise PermissionError("Capability source bindings are incomplete")
        approved_sources = tuple(
            SourceSnapshot(asset_urn, 0, source_hashes[asset_urn])
            for asset_urn in INPUT_URNS
        )
        view = self.guided.execute(
            capability.session_id,
            approved_source_snapshots=approved_sources,
        )
        execution = view.get("execution")
        result = view.get("result")
        if not isinstance(execution, dict) or not isinstance(result, dict):
            raise PermissionError("Execution evidence is incomplete")
        payload = {
            "session_id": capability.session_id,
            "analysis_id": capability.analysis_id,
            "state": view.get("state"),
            "capability_hash": capability.capability_hash,
            "attestation_hash": execution.get("attestation_hash"),
            "output_hash": execution.get("output_hash"),
            "aggregate_outputs": result.get("aggregate_outputs"),
            "finding": result.get("finding"),
            "suppression_count": result.get("suppression_count"),
            "provenance": result.get("provenance"),
        }
        return screen(
            payload,
            EgressBoundary.for_plan(plan, Capability.MODEL_CONTEXT),
            where="runtime.execute",
        )

    # Terminal operator authority surface; none of these methods are exposed by MCP.

    def approve_repair(
        self,
        proposal_hash: str,
        reviewer_label: str,
        rationale: str,
    ) -> RepairApproval:
        proposal = self.store.get(RepairProposal, proposal_hash)
        capability = self._validated_capability(proposal.capability_hash)
        _session, plan = self._session_plan(capability.session_id)
        reviewer = self._submitted_text(reviewer_label, "reviewer_label")
        reason = self._submitted_text(rationale, "rationale")
        if reviewer not in plan.required_reviewers:
            raise PermissionError("Repair approval requires a plan reviewer")
        latest = self._latest_change(capability)
        if latest is None or latest.change_hash != proposal.change_hash:
            raise PermissionError("Repair proposal is stale")
        for existing in self.store.list(RepairApproval, proposal.analysis_id):
            if existing.proposal_hash == proposal.proposal_hash:
                if existing.reviewer_label == reviewer and existing.rationale == reason:
                    return existing
                raise PermissionError("Repair proposal already has another approval")
        approval = with_runtime_hash(
            RepairApproval,
            approval_id=f"runtime-repair-approval:{uuid4().hex[:16]}",
            analysis_id=proposal.analysis_id,
            proposal_hash=proposal.proposal_hash,
            change_hash=proposal.change_hash,
            target=proposal.target,
            expected_before_policy_properties_hash=(
                proposal.expected_before_policy_properties_hash
            ),
            expected_after_policy_properties_hash=(
                proposal.expected_after_policy_properties_hash
            ),
            replacement_value=proposal.replacement_value,
            replacement_session_id=f"agent:repair:{uuid4().hex[:16]}",
            reviewer_label=reviewer,
            rationale=reason,
            identity_authenticated=False,
            approved_at=self._now(),
        )
        self._save(approval, "RUNTIME_REPAIR_APPROVED")
        return approval

    def apply_repair(
        self, approval_hash: str, operator_label: str
    ) -> RepairApplication:
        if self.repair_control is None:
            raise RuntimeError("Registered repair control is not configured")
        approval = self.store.get(RepairApproval, approval_hash)
        proposal = self.store.get(RepairProposal, approval.proposal_hash)
        self._assert_approval_matches(proposal, approval)
        capability = self._validated_capability(proposal.capability_hash)
        for existing in self.store.list(RepairApplication, proposal.analysis_id):
            if existing.approval_hash == approval.approval_hash:
                return existing
        control_applied_before = self._repair_control_applied(approval)
        current = self.check_capability(capability.capability_hash)
        if not isinstance(current, ChangeSet) or current.change_hash != proposal.change_hash:
            raise PermissionError("Repair approval is stale")
        operator = self._submitted_text(operator_label, "operator_label")
        now = self._now()
        self.store.append_audit(
            analysis_id=proposal.analysis_id,
            event_type="RUNTIME_REPAIR_APPLICATION_STARTED",
            record_hash=approval.approval_hash,
            occurred_at=now,
        )
        before = self.repair_control.read(target=proposal.target, observed_at=now)
        observed_change = self.store.get(
            GovernanceSnapshot, current.after_snapshot_hash
        )
        if (
            before.policy_properties_hash
            == proposal.expected_after_policy_properties_hash
            and before.control_value == proposal.replacement_value
        ):
            if not control_applied_before:
                raise PermissionError("Repair precondition changed")
            approved = self.store.get(
                GovernanceSnapshot, capability.governance_snapshot_hash
            )
            self._assert_same_governance(approved, before)
            after = before
        else:
            self._assert_same_governance(observed_change, before)
            if (
                before.policy_properties_hash
                != proposal.expected_before_policy_properties_hash
            ):
                raise PermissionError("Repair precondition changed")
            self.repair_control.restore(
                target=proposal.target,
                expected_policy_properties_hash=(
                    proposal.expected_before_policy_properties_hash
                ),
                replacement_value=proposal.replacement_value,
                observed_at=now,
            )
            after = self.repair_control.read(
                target=proposal.target, observed_at=self._now()
            )
        if (
            after.policy_properties_hash
            != proposal.expected_after_policy_properties_hash
            or after.control_value != proposal.replacement_value
        ):
            raise PermissionError("Repair postcondition failed")
        if not control_applied_before:
            self.store.append_audit(
                analysis_id=proposal.analysis_id,
                event_type="RUNTIME_REPAIR_CONTROL_APPLIED",
                record_hash=approval.approval_hash,
                occurred_at=self._now(),
            )
        self._save(after, "RUNTIME_REPAIR_POSTCONDITION_VERIFIED")

        original_session = self.guided.store.load_agent_session(capability.session_id)
        question = self.guided._latest_user_message(capability.session_id)
        replacement_session_id = approval.replacement_session_id
        try:
            replacement_status = self.guided.get_session(replacement_session_id)
        except KeyError:
            replacement_status = self.guided.start(
                question, session_id=replacement_session_id
            )
        replacement_session, replacement_plan = self._session_plan(
            replacement_session_id
        )
        replacement_plan_approval = self.guided._approval(
            str(replacement_session["analysis_id"]), "PLAN"
        )
        if (
            replacement_status["state"]
            not in {
                AnalyticsState.PLAN_AWAITING_REVIEW.value,
                AnalyticsState.PLAN_APPROVED.value,
            }
            or replacement_status["selected_template"] != FITNESS_TEMPLATE_ID
            or replacement_session["analysis_id"] == original_session["analysis_id"]
            or replacement_session["question_hash"] != canonical_sha256(question)
            or (
                replacement_status["state"]
                == AnalyticsState.PLAN_AWAITING_REVIEW.value
                and replacement_plan_approval is not None
            )
            or (
                replacement_status["state"] == AnalyticsState.PLAN_APPROVED.value
                and (
                    replacement_plan_approval is None
                    or replacement_plan_approval.bound_hash
                    != replacement_plan.plan_hash
                )
            )
        ):
            raise PermissionError("Fresh replacement plan was not review-gated")

        application = with_runtime_hash(
            RepairApplication,
            application_id=f"runtime-repair-application:{uuid4().hex[:16]}",
            analysis_id=proposal.analysis_id,
            proposal_hash=proposal.proposal_hash,
            approval_hash=approval.approval_hash,
            target=proposal.target,
            expected_before_policy_properties_hash=(
                proposal.expected_before_policy_properties_hash
            ),
            expected_after_policy_properties_hash=(
                proposal.expected_after_policy_properties_hash
            ),
            resulting_governance_snapshot_hash=after.snapshot_hash,
            original_session_id=capability.session_id,
            original_analysis_id=capability.analysis_id,
            replacement_session_id=replacement_session_id,
            replacement_analysis_id=str(replacement_session["analysis_id"]),
            replacement_plan_hash=replacement_plan.plan_hash,
            replacement_state=str(replacement_status["state"]),
            verified=True,
            applied_by_label=operator,
            identity_authenticated=False,
            applied_at=now,
        )
        self._save(application, "RUNTIME_REPAIR_APPLIED")
        return application

    def publish_correction(
        self,
        application_hash: str,
        capability_hash: str,
        idempotency_key: str,
    ) -> CorrectionPublicationReceipt:
        if self.correction_publisher is None:
            raise RuntimeError("Correction publisher is not configured")
        application = self.store.get(RepairApplication, application_hash)
        capability = self._validated_capability(capability_hash)
        proposal = self.store.get(RepairProposal, application.proposal_hash)
        if (
            capability.session_id != application.replacement_session_id
            or capability.analysis_id != application.replacement_analysis_id
            or capability.plan_hash != application.replacement_plan_hash
            or capability.predecessor_capability_hash != proposal.capability_hash
            or not all(
                (
                    capability.manifest_hash,
                    capability.attestation_hash,
                    capability.result_approval_hash,
                )
            )
        ):
            raise PermissionError("Correction publication is not replacement-bound")
        session = self.guided.store.load_agent_session(capability.session_id)
        if session["state"] != AnalyticsState.PUBLISHED.value:
            raise PermissionError(
                "Correction requires independent result approval and base publication"
            )
        current = self.check_capability(capability.capability_hash)
        if isinstance(current, ChangeSet) and Capability.PUBLISH in (
            current.affected_operations
        ):
            raise PermissionError("Correction publication is suspended")

        key = self._submitted_text(idempotency_key, "idempotency_key")
        governance = self.store.get(
            GovernanceSnapshot, capability.governance_snapshot_hash
        )
        requested_at = self._now()
        candidate = with_runtime_hash(
            CorrectionPublicationRequest,
            request_id=f"runtime-correction-request:{uuid4().hex[:16]}",
            analysis_id=capability.analysis_id,
            idempotency_key=key,
            application_hash=application.application_hash,
            capability_hash=capability.capability_hash,
            governance_snapshot_hash=governance.snapshot_hash,
            payload_hash=self.correction_publisher.correction_payload_hash(
                application,
                capability,
                governance,
                published_at=requested_at,
            ),
            requested_at=requested_at,
        )
        request = self.store.claim_correction_request(
            candidate,
            event_type="RUNTIME_CORRECTION_PUBLICATION_REQUESTED",
            occurred_at=requested_at,
        )
        if (
            request.application_hash != application.application_hash
            or request.capability_hash != capability.capability_hash
            or request.governance_snapshot_hash != governance.snapshot_hash
            or request.payload_hash
            != self.correction_publisher.correction_payload_hash(
                application,
                capability,
                governance,
                published_at=request.requested_at,
            )
        ):
            raise PermissionError("Idempotency key belongs to another correction")
        existing = self.store.receipt_for_idempotency_key(key)
        if existing is not None:
            if (
                existing.application_hash != application.application_hash
                or existing.capability_hash != capability.capability_hash
                or existing.payload_hash != request.payload_hash
                or existing.published_at != request.requested_at
            ):
                raise PermissionError("Idempotency key belongs to another correction")
            fresh = self.correction_publisher.verify_for_inheritance(existing)
            if fresh != existing.read_back_fingerprint:
                raise PermissionError("Correction readback changed")
            return existing
        receipt = self.correction_publisher.publish_correction(
            application,
            capability,
            governance,
            idempotency_key=key,
            published_at=request.requested_at,
        )
        if (
            receipt.payload_hash != request.payload_hash
            or receipt.application_hash != request.application_hash
            or receipt.capability_hash != request.capability_hash
            or receipt.published_at != request.requested_at
        ):
            raise PermissionError("Correction publication receipt changed its request")
        self._save(receipt, "RUNTIME_CORRECTION_PUBLISHED")
        return receipt

    def build_handoff(self, receipt_hash: str) -> CorrectionHandoff:
        if self.correction_publisher is None:
            raise RuntimeError("Correction publisher is not configured")
        receipt = self.store.get(CorrectionPublicationReceipt, receipt_hash)
        application = self.store.get(RepairApplication, receipt.application_hash)
        predecessor = self.store.get(ScopedCapability, receipt.capability_hash)
        if (
            predecessor.session_id != application.replacement_session_id
            or predecessor.analysis_id != application.replacement_analysis_id
        ):
            raise PermissionError("Correction receipt is not replacement-bound")
        now = self._now()
        if now >= predecessor.expires_at:
            raise PermissionError("Correction capability has expired")
        current = self.check_capability(predecessor.capability_hash)
        if isinstance(current, ChangeSet) and set(
            current.affected_operations
        ).intersection(_INHERITED_OPERATIONS):
            raise PermissionError("Correction handoff evidence is stale")
        fresh = self.correction_publisher.verify_for_inheritance(receipt)
        if fresh != receipt.read_back_fingerprint:
            raise PermissionError("Correction readback changed")
        for existing in self.store.list(CorrectionHandoff, receipt.analysis_id):
            if existing.receipt_hash == receipt.receipt_hash:
                self._validated_handoff(existing.handoff_hash)
                return existing
        handoff = with_runtime_hash(
            CorrectionHandoff,
            handoff_id=f"runtime-handoff:{uuid4().hex[:16]}",
            analysis_id=predecessor.analysis_id,
            application_hash=application.application_hash,
            approval_hash=application.approval_hash,
            receipt_hash=receipt.receipt_hash,
            capability_hash=predecessor.capability_hash,
            governance_snapshot_hash=predecessor.governance_snapshot_hash,
            predecessor_capability_hash=predecessor.predecessor_capability_hash,
            original_session_id=application.original_session_id,
            replacement_session_id=application.replacement_session_id,
            allowed_next_operations=_INHERITED_OPERATIONS,
            created_at=now,
        )
        self._save(handoff, "RUNTIME_CORRECTION_HANDOFF_CREATED")
        self._validated_handoff(handoff.handoff_hash)
        return handoff

    # Internal deterministic evidence helpers.

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Runtime clock must be timezone-aware")
        return value

    @staticmethod
    def _submitted_text(value: str, name: str) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{name} is required")
        stripped = value.strip()
        clean = sanitize_text(value)
        if not clean or clean != stripped:
            raise ValueError(f"{name} contains unsafe or unsupported text")
        return clean

    def _save(self, record: object, event_type: str) -> str:
        return self.store.append_with_audit(
            record,
            event_type=event_type,
            occurred_at=self._now(),
        )

    def _session_plan(
        self, session_id: str
    ) -> tuple[dict[str, object], AnalysisPlan]:
        session = self.guided.store.load_agent_session(session_id)
        if session["analysis_id"] is None:
            raise PermissionError("Registered analysis plan is missing")
        if session["payload"].get("selected_template") != FITNESS_TEMPLATE_ID:
            raise PermissionError("Session is not the registered analysis")
        artifacts = self.guided._artifacts(session)
        plan = artifacts["plan"]
        if not isinstance(plan, AnalysisPlan):
            raise PermissionError("Registered analysis plan is invalid")
        return session, plan

    def _resolve_policy(self, session_id: str, plan: AnalysisPlan, now: datetime):
        return resolve_policy_documents(
            self.guided.catalog.search_context_documents(
                self.guided._latest_user_message(session_id), 100
            ),
            jurisdiction=plan.purpose_contract.jurisdiction,
            purpose=plan.purpose_contract.approved_purpose,
            requested_dataset_urns=plan.approved_datasets,
            requested_fields=tuple(item.identity for item in plan.field_decisions),
            requested_dimensions=plan.approved_grouping_dimensions,
            requested_output_class="AGGREGATE_ONLY",
            now=now,
        )

    def _read_metadata(
        self, plan: AnalysisPlan, now: datetime
    ) -> tuple[tuple[tuple[str, str], ...], str, str, tuple[str, ...]]:
        hashes, evidence = self.guided._read_metadata(plan, now)
        by_field = tuple(
            sorted(
                (
                    str(item["field"]),
                    str(item["metadata_snapshot_hash"]),
                )
                for item in evidence
            )
        )
        asset, field = REGISTERED_TARGET.rsplit("#", 1)
        passport = self.guided.metadata.get_field_passport(asset, field)
        if passport is None:
            raise PermissionError("Registered control metadata is missing")
        aspects = dict(passport.aspect_fingerprints)
        policy_hash = aspects.get("policyProperties") or (
            registered_policy_properties_hash(
                tuple(passport.allowed_processing_modes)
            )
        )
        field_mode = self.guided.metadata.capabilities().field_property_mode
        if not field_mode or field_mode == "unavailable":
            raise PermissionError("Registered field property mode is unavailable")
        return (
            by_field,
            policy_hash,
            field_mode,
            tuple(item.value for item in passport.allowed_processing_modes),
        )

    def _observe_current(
        self, plan: AnalysisPlan, analysis_id: str, now: datetime
    ) -> tuple[GovernanceSnapshot, tuple[tuple[str, int], ...]]:
        policy = self._resolve_policy(str(self._session_id_for_analysis(analysis_id)), plan, now)
        if (
            policy.evidence is None
            or policy.evidence.evidence_hash != plan.policy_evidence.evidence_hash
            or policy.resolution_set_fingerprint
            != plan.policy_evidence.policy_resolution_set_fingerprint
        ):
            raise PermissionError("Current policy evidence differs from the approved plan")
        metadata, policy_hash, field_mode, control_value = self._read_metadata(
            plan, now
        )
        before = self._telemetry()
        batch = self.guided.source_gateway.load(
            plan=plan,
            metadata=self.guided.metadata,
            tokenization_key=self.guided.tokenization_key,
        )
        delta = self._telemetry_delta(before, self._telemetry())
        sources = tuple(
            sorted(
                (item.asset_urn, item.content_hash)
                for item in batch.source_snapshots
            )
        )
        return (
            self._snapshot(
                analysis_id=analysis_id,
                policy_evidence_hash=policy.evidence.evidence_hash,
                policy_resolution_set_fingerprint=(
                    policy.resolution_set_fingerprint
                ),
                metadata_snapshot_hashes=metadata,
                source_snapshot_hashes=sources,
                policy_properties_hash=policy_hash,
                field_property_mode=field_mode,
                control_value=control_value,
                observed_at=now,
            ),
            delta,
        )

    def _read_source_state(
        self,
        baseline: GovernanceSnapshot,
        plan: AnalysisPlan,
        metadata_hashes: tuple[tuple[str, str], ...],
        policy_hash: str,
        field_mode: str,
        control_value: tuple[str, ...],
        now: datetime,
    ) -> tuple[GovernanceSnapshot, list[EvidenceChange]]:
        if not baseline.source_snapshot_hashes:
            return (
                self._snapshot(
                    analysis_id=baseline.analysis_id,
                    policy_evidence_hash=baseline.policy_evidence_hash,
                    policy_resolution_set_fingerprint=(
                        baseline.policy_resolution_set_fingerprint
                    ),
                    metadata_snapshot_hashes=metadata_hashes,
                    source_snapshot_hashes=(),
                    policy_properties_hash=policy_hash,
                    field_property_mode=field_mode,
                    control_value=control_value,
                    observed_at=now,
                ),
                [],
            )
        try:
            batch = self.guided.source_gateway.load(
                plan=plan,
                metadata=self.guided.metadata,
                tokenization_key=self.guided.tokenization_key,
            )
            current = tuple(
                sorted(
                    (item.asset_urn, item.content_hash)
                    for item in batch.source_snapshots
                )
            )
        except Exception:
            change = EvidenceChange(
                "SOURCE_SNAPSHOT",
                "registered_source_boundary",
                canonical_sha256(baseline.source_snapshot_hashes),
                None,
            )
            return self._fallback_snapshot(baseline, now), [change]
        before_map, after_map = dict(baseline.source_snapshot_hashes), dict(current)
        changes = [
            EvidenceChange(
                "SOURCE_SNAPSHOT",
                subject,
                before_map.get(subject),
                after_map.get(subject),
            )
            for subject in sorted(set(before_map) | set(after_map))
            if before_map.get(subject) != after_map.get(subject)
        ]
        return (
            self._snapshot(
                analysis_id=baseline.analysis_id,
                policy_evidence_hash=baseline.policy_evidence_hash,
                policy_resolution_set_fingerprint=(
                    baseline.policy_resolution_set_fingerprint
                ),
                metadata_snapshot_hashes=metadata_hashes,
                source_snapshot_hashes=current,
                policy_properties_hash=policy_hash,
                field_property_mode=field_mode,
                control_value=control_value,
                observed_at=now,
            ),
            changes,
        )

    def _snapshot(self, **values: Any) -> GovernanceSnapshot:
        return with_runtime_hash(
            GovernanceSnapshot,
            snapshot_id=f"runtime-governance:{uuid4().hex[:16]}",
            target=REGISTERED_TARGET,
            **values,
        )

    def _fallback_snapshot(
        self,
        baseline: GovernanceSnapshot,
        now: datetime,
        **overrides: object,
    ) -> GovernanceSnapshot:
        values: dict[str, object] = {
            "analysis_id": baseline.analysis_id,
            "policy_evidence_hash": baseline.policy_evidence_hash,
            "policy_resolution_set_fingerprint": (
                baseline.policy_resolution_set_fingerprint
            ),
            "metadata_snapshot_hashes": baseline.metadata_snapshot_hashes,
            "source_snapshot_hashes": baseline.source_snapshot_hashes,
            "policy_properties_hash": baseline.policy_properties_hash,
            "field_property_mode": baseline.field_property_mode,
            "control_value": baseline.control_value,
            "observed_at": now,
        }
        values.update(overrides)
        return self._snapshot(**values)

    @staticmethod
    def _metadata_changes(
        baseline: GovernanceSnapshot,
        current: tuple[tuple[str, str], ...],
        policy_hash: str,
        field_mode: str,
    ) -> list[EvidenceChange]:
        before, after = dict(baseline.metadata_snapshot_hashes), dict(current)
        changes = [
            EvidenceChange("METADATA", subject, before.get(subject), after.get(subject))
            for subject in sorted(set(before) | set(after))
            if before.get(subject) != after.get(subject)
        ]
        if policy_hash != baseline.policy_properties_hash and not any(
            item.subject == REGISTERED_TARGET for item in changes
        ):
            changes.append(
                EvidenceChange(
                    "METADATA_POLICY_PROPERTIES",
                    REGISTERED_TARGET,
                    baseline.policy_properties_hash,
                    policy_hash,
                )
            )
        if field_mode != baseline.field_property_mode:
            changes.append(
                EvidenceChange(
                    "METADATA_FIELD_MODE",
                    REGISTERED_TARGET,
                    canonical_sha256(baseline.field_property_mode),
                    canonical_sha256(field_mode),
                )
            )
        return changes

    @staticmethod
    def _operations_for_metadata(
        capability: ScopedCapability, change: EvidenceChange
    ) -> tuple[Capability, ...]:
        if change.component == "METADATA_FIELD_MODE":
            return CAPABILITY_ORDER
        affected = {
            scope.operation
            for scope in capability.scopes
            if change.subject in scope.allowed_fields
        }
        if capability.manifest_hash is not None and affected.intersection(
            _SOURCE_OPERATIONS
        ):
            affected.add(Capability.PUBLISH)
        return tuple(item for item in CAPABILITY_ORDER if item in affected)

    @staticmethod
    def _operations_for_source(
        capability: ScopedCapability, asset: str
    ) -> tuple[Capability, ...]:
        if asset == "registered_source_boundary":
            return _SOURCE_OPERATIONS
        return tuple(
            operation
            for operation in _SOURCE_OPERATIONS
            if any(
                field.startswith(f"{asset}#")
                for field in capability.scope(operation).allowed_fields
            )
        )

    @staticmethod
    def _plan_scopes(plan: AnalysisPlan) -> tuple[OperationScope, ...]:
        decisions = tuple(sorted(plan.field_decisions, key=lambda item: item.identity))
        return tuple(
            OperationScope(
                operation=operation,
                allowed_fields=plan.fields_permitting(operation),
                denied_fields=plan.fields_denying(operation),
                field_grants=tuple(
                    (item.identity, item.grant(operation).grant_hash)
                    for item in decisions
                ),
            )
            for operation in CAPABILITY_ORDER
        )

    @staticmethod
    def _inherited_scopes(
        predecessor: ScopedCapability,
    ) -> tuple[OperationScope, ...]:
        scopes: list[OperationScope] = []
        for prior in predecessor.scopes:
            if prior.operation in _INHERITED_OPERATIONS:
                scopes.append(prior)
                continue
            all_fields = tuple(identity for identity, _digest in prior.field_grants)
            scopes.append(
                OperationScope(
                    operation=prior.operation,
                    allowed_fields=(),
                    denied_fields=all_fields,
                    field_grants=prior.field_grants,
                )
            )
        return tuple(scopes)

    def _validated_capability(self, capability_hash: str) -> ScopedCapability:
        capability = self.store.get(ScopedCapability, capability_hash)
        if self._now() >= capability.expires_at:
            raise PermissionError("Scoped capability has expired")
        session, plan = self._session_plan(capability.session_id)
        approval = self.guided._approval(capability.analysis_id, "PLAN")
        if (
            session["analysis_id"] != capability.analysis_id
            or capability.template_id != FITNESS_TEMPLATE_ID
            or capability.plan_hash != plan.plan_hash
            or approval is None
            or capability.plan_approval_hash != approval.approval_hash
        ):
            raise PermissionError("Scoped capability bindings are stale")
        expected = self._plan_scopes(plan)
        if capability.scopes != expected:
            if capability.predecessor_capability_hash is None:
                raise PermissionError("Scoped capability fields changed")
            predecessor = self.store.get(
                ScopedCapability, capability.predecessor_capability_hash
            )
            if not self._scopes_subset(capability, predecessor):
                raise PermissionError("Scoped capability widened its predecessor")
        if capability.result_approval_hash is not None:
            result = self.guided._approval(capability.analysis_id, "RESULT")
            if result is None or result.approval_hash != capability.result_approval_hash:
                raise PermissionError("Result approval binding changed")
            executed = self.guided._artifacts(session, executed=True)
            if (
                executed["manifest"].manifest_hash != capability.manifest_hash
                or executed["attestation"].attestation_hash
                != capability.attestation_hash
            ):
                raise PermissionError("Executed evidence binding changed")
        return capability

    def _repair_started_for_session(self, session_id: str) -> bool:
        for approval in self.store.list(RepairApproval):
            proposal = self.store.get(RepairProposal, approval.proposal_hash)
            capability = self.store.get(ScopedCapability, proposal.capability_hash)
            if capability.session_id != session_id:
                continue
            if self._repair_application_started(approval):
                return True
        return False

    def _repair_application_started(self, approval: RepairApproval) -> bool:
        return any(
            event.event_type == "RUNTIME_REPAIR_APPLICATION_STARTED"
            and event.record_hash == approval.approval_hash
            for event in self.store.list_audit(approval.analysis_id)
        )

    def _repair_control_applied(self, approval: RepairApproval) -> bool:
        return any(
            event.event_type == "RUNTIME_REPAIR_CONTROL_APPLIED"
            and event.record_hash == approval.approval_hash
            for event in self.store.list_audit(approval.analysis_id)
        )

    @staticmethod
    def _scopes_subset(
        successor: ScopedCapability, predecessor: ScopedCapability
    ) -> bool:
        if successor.expires_at > predecessor.expires_at:
            return False
        for child, parent in zip(successor.scopes, predecessor.scopes, strict=True):
            if child.operation != parent.operation:
                return False
            if not set(child.allowed_fields).issubset(parent.allowed_fields):
                return False
            parent_grants = dict(parent.field_grants)
            if any(parent_grants.get(field) != digest for field, digest in child.field_grants):
                return False
        return True

    def _validated_handoff(
        self, handoff_hash: str
    ) -> tuple[
        CorrectionHandoff,
        CorrectionPublicationReceipt,
        RepairApplication,
        ScopedCapability,
        str,
    ]:
        if self.correction_publisher is None:
            raise RuntimeError("Correction publisher is not configured")
        handoff = self.store.get(CorrectionHandoff, handoff_hash)
        receipt = self.store.get(CorrectionPublicationReceipt, handoff.receipt_hash)
        application = self.store.get(RepairApplication, handoff.application_hash)
        capability = self._validated_capability(handoff.capability_hash)
        proposal = self.store.get(RepairProposal, application.proposal_hash)
        approval = self.store.get(RepairApproval, application.approval_hash)
        self._assert_approval_matches(proposal, approval)
        if (
            handoff.analysis_id != receipt.analysis_id
            or handoff.analysis_id != application.replacement_analysis_id
            or handoff.analysis_id != capability.analysis_id
            or handoff.approval_hash != application.approval_hash
            or receipt.application_hash != application.application_hash
            or receipt.capability_hash != capability.capability_hash
            or handoff.governance_snapshot_hash
            != capability.governance_snapshot_hash
            or handoff.predecessor_capability_hash
            != capability.predecessor_capability_hash
            or handoff.original_session_id != application.original_session_id
            or handoff.replacement_session_id
            != application.replacement_session_id
            or handoff.replacement_session_id != capability.session_id
            or application.replacement_plan_hash != capability.plan_hash
            or application.analysis_id != proposal.analysis_id
            or application.original_analysis_id != proposal.analysis_id
            or application.proposal_hash != proposal.proposal_hash
            or application.replacement_session_id
            != approval.replacement_session_id
            or application.target != proposal.target
            or application.expected_before_policy_properties_hash
            != proposal.expected_before_policy_properties_hash
            or application.expected_after_policy_properties_hash
            != proposal.expected_after_policy_properties_hash
            or capability.predecessor_capability_hash != proposal.capability_hash
            or handoff.allowed_next_operations != _INHERITED_OPERATIONS
            or not all(
                (
                    capability.manifest_hash,
                    capability.attestation_hash,
                    capability.result_approval_hash,
                )
            )
        ):
            raise PermissionError("Correction handoff bindings changed")
        self.store.get(
            GovernanceSnapshot, handoff.governance_snapshot_hash
        )
        current = self.check_capability(capability.capability_hash)
        if isinstance(current, ChangeSet) and set(
            current.affected_operations
        ).intersection(handoff.allowed_next_operations):
            raise PermissionError("Correction handoff evidence is stale")
        fresh = self.correction_publisher.verify_for_inheritance(receipt)
        if fresh != receipt.read_back_fingerprint:
            raise PermissionError("Correction readback changed")
        return handoff, receipt, application, capability, fresh

    def _assert_inheritance_scope(
        self,
        inheritance: CorrectionInheritance,
        handoff: CorrectionHandoff,
        predecessor: ScopedCapability,
        successor: ScopedCapability,
    ) -> None:
        if (
            inheritance.analysis_id != handoff.analysis_id
            or inheritance.handoff_hash != handoff.handoff_hash
            or inheritance.application_hash != handoff.application_hash
            or inheritance.receipt_hash != handoff.receipt_hash
            or inheritance.predecessor_capability_hash != handoff.capability_hash
            or successor.predecessor_capability_hash != predecessor.capability_hash
            or successor.client_label != inheritance.client_label
            or successor.session_id != predecessor.session_id
            or successor.analysis_id != predecessor.analysis_id
            or successor.template_id != predecessor.template_id
            or successor.plan_hash != predecessor.plan_hash
            or successor.plan_approval_hash != predecessor.plan_approval_hash
            or successor.manifest_hash != predecessor.manifest_hash
            or successor.attestation_hash != predecessor.attestation_hash
            or successor.result_approval_hash != predecessor.result_approval_hash
            or successor.governance_snapshot_hash
            != predecessor.governance_snapshot_hash
            or successor.expires_at != inheritance.expires_at
            or inheritance.allowed_next_operations != _INHERITED_OPERATIONS
            or not self._scopes_subset(successor, predecessor)
            or any(
                successor.scope(item).allowed_fields
                for item in (
                    Capability.ACCESS,
                    Capability.COMPUTE,
                    Capability.PUBLISH,
                )
            )
        ):
            raise PermissionError("Inherited correction scope widened")

    def _assert_same_governance(
        self, expected: GovernanceSnapshot, observed: GovernanceSnapshot
    ) -> None:
        names = (
            "policy_evidence_hash",
            "policy_resolution_set_fingerprint",
            "metadata_snapshot_hashes",
            "source_snapshot_hashes",
            "target",
            "policy_properties_hash",
            "field_property_mode",
            "control_value",
        )
        if any(getattr(expected, name) != getattr(observed, name) for name in names):
            raise PermissionError("Replacement governance evidence changed")

    @staticmethod
    def _assert_approval_matches(
        proposal: RepairProposal, approval: RepairApproval
    ) -> None:
        names = (
            "analysis_id",
            "change_hash",
            "target",
            "expected_before_policy_properties_hash",
            "expected_after_policy_properties_hash",
            "replacement_value",
        )
        if approval.proposal_hash != proposal.proposal_hash or any(
            getattr(approval, name) != getattr(proposal, name) for name in names
        ):
            raise PermissionError("Repair approval does not match its proposal")

    def _application_for_replacement(
        self, session_id: str
    ) -> RepairApplication | None:
        matches = tuple(
            item
            for item in self.store.list(RepairApplication)
            if item.replacement_session_id == session_id
        )
        if len(matches) > 1:
            raise PermissionError("Replacement session has ambiguous repair evidence")
        return matches[0] if matches else None

    def _approval_for_replacement(
        self, session_id: str
    ) -> RepairApproval | None:
        matches = tuple(
            item
            for item in self.store.list(RepairApproval)
            if item.replacement_session_id == session_id
        )
        if len(matches) > 1:
            raise PermissionError("Replacement session has ambiguous repair approval")
        return matches[0] if matches else None

    def _latest_change(self, capability: ScopedCapability) -> ChangeSet | None:
        matches = tuple(
            item
            for item in self.store.list(ChangeSet, capability.analysis_id)
            if item.capability_hash == capability.capability_hash
        )
        return matches[-1] if matches else None

    def _is_suspended(self, capability_hash: str) -> bool:
        return any(
            item.capability_hash == capability_hash
            for item in self.store.list(OperationSuspension)
        )

    def _session_id_for_analysis(self, analysis_id: str) -> str:
        row = self.guided.store._conn.execute(
            "SELECT session_id FROM agent_sessions WHERE analysis_id = ? "
            "ORDER BY rowid DESC LIMIT 1",
            (analysis_id,),
        ).fetchone()
        if row is None:
            raise KeyError(analysis_id)
        return str(row["session_id"])

    def _telemetry(self) -> dict[str, int]:
        return dict(self.guided.source_gateway.telemetry)

    @staticmethod
    def _telemetry_delta(
        before: dict[str, int], after: dict[str, int]
    ) -> tuple[tuple[str, int], ...]:
        return tuple(
            (name, max(0, int(after.get(name, 0)) - int(before.get(name, 0))))
            for name in sorted(set(before) | set(after))
        )
