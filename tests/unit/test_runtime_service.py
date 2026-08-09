from __future__ import annotations

import hashlib
import tempfile
import unittest
from dataclasses import fields, replace
from pathlib import Path
from unittest.mock import patch

from reglineage.agent.models import ScriptedAgentModel
from reglineage.agent.service import GuidedAgentService
from reglineage.analytics.fixtures import (
    CUSTOMER_PROFILES_URN,
    INPUT_URNS,
    build_metadata_gateway,
    build_passports,
)
from reglineage.analytics.models import Capability, ProcessingMode
from reglineage.analytics.source_gateway import (
    FixtureSourceGateway,
    SourceBoundaryError,
)
from reglineage.analytics.store import AnalyticsStore
from reglineage.datahub.analytics_publisher import InMemoryAnalyticsPublisher
from reglineage.datahub.context_fixtures import build_approved_context_documents
from reglineage.datahub.discovery import InMemoryCatalogDiscoveryGateway
from reglineage.runtime.datahub import (
    InMemoryCorrectionPublisher,
    InMemoryRegisteredRepairControl,
)
from reglineage.runtime.models import (
    ChangeSet,
    CorrectionHandoff,
    CorrectionInheritance,
    CorrectionPublicationRequest,
    GovernanceSnapshot,
    OperationSuspension,
    RepairApplication,
    ScopedCapability,
    with_runtime_hash,
)
from reglineage.runtime.service import GovernedRuntime
from reglineage.runtime.store import RuntimeStore


QUESTION = (
    "Why are California fitness customers abandoning their plans in week two, "
    "and may we segment results by plan difficulty, workout frequency, "
    "subscription tier, and recovery trend?"
)
REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"


class GovernedRuntimeServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.metadata = build_metadata_gateway()
        self.source = FixtureSourceGateway()
        self.graph = InMemoryAnalyticsPublisher()
        self.guided = GuidedAgentService(
            store=AnalyticsStore(root / "analytics.db"),
            model=ScriptedAgentModel(),
            catalog=InMemoryCatalogDiscoveryGateway(
                build_passports(), build_approved_context_documents()
            ),
            metadata=self.metadata,
            publisher=self.graph,
            tokenization_key=hashlib.sha256(b"runtime-service-test").digest(),
            source_gateway=self.source,
        )
        self.runtime_store = RuntimeStore(root / "runtime.db")
        self.runtime = GovernedRuntime(
            self.guided,
            self.runtime_store,
            correction_publisher=InMemoryCorrectionPublisher(self.graph),
        )

    def tearDown(self) -> None:
        self.runtime_store.close()
        self.guided.close()
        self.temp.cleanup()

    def _approved_capability(
        self,
    ) -> tuple[str, ScopedCapability, GovernanceSnapshot]:
        session_id = str(self.guided.start(QUESTION)["session_id"])
        before = dict(self.source.telemetry)
        with self.assertRaisesRegex(PermissionError, "plan approval"):
            self.runtime.issue_capability(session_id, "codex-local")
        self.assertEqual(self.source.telemetry, before)

        self.guided.approve_plan(session_id, REVIEWER, "Reviewed plan")
        capability = self.runtime.issue_capability(session_id, "codex-local")
        snapshot = self.runtime_store.get(
            GovernanceSnapshot, capability.governance_snapshot_hash
        )
        self.assertEqual(set(dict(snapshot.source_snapshot_hashes)), set(INPUT_URNS))
        self.assertTrue(all(value for _, value in snapshot.source_snapshot_hashes))
        return session_id, capability, snapshot

    def test_plan_gate_and_keyed_source_baseline(self) -> None:
        _session_id, capability, snapshot = self._approved_capability()
        self.assertIsNone(capability.predecessor_capability_hash)
        self.assertEqual(len(snapshot.source_snapshot_hashes), len(INPUT_URNS))
        self.assertEqual(self.source.telemetry["successful_source_loads"], 1)

    def test_missing_policy_evidence_suspends_every_operation_before_source(self) -> None:
        _session, capability, _snapshot = self._approved_capability()
        self.guided.catalog._documents.clear()  # noqa: SLF001 - simulate removal
        telemetry_before = dict(self.source.telemetry)

        change = self.runtime.check_capability(capability.capability_hash)

        self.assertIsInstance(change, ChangeSet)
        assert isinstance(change, ChangeSet)
        self.assertEqual(change.affected_operations, tuple(Capability))
        self.assertEqual(self.source.telemetry, telemetry_before)
        self.assertTrue(all(value == 0 for _, value in change.source_telemetry_delta))
        self.assertTrue(
            any(item.component == "POLICY_EVIDENCE" for item in change.changes)
        )

    def test_repeated_check_returns_same_suspension_without_source_read(self) -> None:
        _session, capability, _snapshot = self._approved_capability()
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        first = self.runtime.check_capability(capability.capability_hash)
        assert isinstance(first, ChangeSet)
        telemetry_before = dict(self.source.telemetry)

        second = self.runtime.check_capability(capability.capability_hash)

        self.assertIsInstance(second, ChangeSet)
        assert isinstance(second, ChangeSet)
        self.assertEqual(second.change_hash, first.change_hash)
        self.assertEqual(
            len(self.runtime_store.list(ChangeSet, capability.analysis_id)), 1
        )
        self.assertEqual(
            len(self.runtime_store.list(OperationSuspension, capability.analysis_id)),
            1,
        )
        self.assertEqual(self.source.telemetry, telemetry_before)

    def test_source_change_suspends_source_operations_and_records_telemetry(self) -> None:
        session_id, capability, _snapshot = self._approved_capability()
        sources = self.source._sources
        changed_profile = dict(sources.customer_profiles[0])
        changed_profile["age"] = int(changed_profile["age"]) + 1
        self.source._sources = replace(
            sources,
            customer_profiles=(changed_profile, *sources.customer_profiles[1:]),
        )

        change = self.runtime.check_capability(capability.capability_hash)
        self.assertIsInstance(change, ChangeSet)
        assert isinstance(change, ChangeSet)
        self.assertEqual(
            change.affected_operations,
            (Capability.ACCESS, Capability.COMPUTE, Capability.PUBLISH),
        )
        self.assertTrue(
            any(item.component == "SOURCE_SNAPSHOT" for item in change.changes)
        )
        self.assertEqual(
            dict(change.source_telemetry_delta),
            {
                "gateway_invocation_attempts": 1,
                "source_open_attempts": 1,
                "successful_source_loads": 1,
            },
        )
        telemetry_after = dict(self.source.telemetry)
        repeated = self.runtime.check_capability(capability.capability_hash)
        self.assertIsInstance(repeated, ChangeSet)
        assert isinstance(repeated, ChangeSet)
        self.assertEqual(repeated.change_hash, change.change_hash)
        self.assertEqual(self.source.telemetry, telemetry_after)
        with self.assertRaisesRegex(PermissionError, "fresh independently approved plan"):
            self.runtime.issue_capability(session_id, "codex-bypass")
        self.assertEqual(self.source.telemetry, telemetry_after)

    def test_reissuance_detects_unchecked_source_drift(self) -> None:
        session_id, capability, _snapshot = self._approved_capability()
        sources = self.source._sources
        self.source._sources = replace(
            sources,
            customer_profiles=(
                {**sources.customer_profiles[0], "age": 99},
                *sources.customer_profiles[1:],
            ),
        )

        with self.assertRaisesRegex(PermissionError, "fresh independently approved plan"):
            self.runtime.issue_capability(session_id, "codex-bypass")

        self.assertEqual(
            len(self.runtime_store.list(ScopedCapability, capability.analysis_id)), 1
        )

    def test_drift_repair_replacement_and_verified_narrow_inheritance(self) -> None:
        original_session, original, approved = self._approved_capability()
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        telemetry_before = dict(self.source.telemetry)

        change = self.runtime.check_capability(original.capability_hash)
        self.assertIsInstance(change, ChangeSet)
        assert isinstance(change, ChangeSet)
        self.assertEqual(
            change.affected_operations,
            (Capability.ACCESS, Capability.COMPUTE),
        )
        self.assertEqual(self.source.telemetry, telemetry_before)
        self.assertTrue(all(value == 0 for _, value in change.source_telemetry_delta))
        denied = self.runtime_store.get(
            GovernanceSnapshot, change.after_snapshot_hash
        )
        self.assertEqual(denied.source_snapshot_hashes, approved.source_snapshot_hashes)

        proposal = self.runtime.get_repair_proposal(change.change_hash)
        self.assertEqual(
            self.runtime.get_repair_proposal(change.change_hash).proposal_hash,
            proposal.proposal_hash,
        )
        self.runtime.repair_control = InMemoryRegisteredRepairControl(
            approved, denied, metadata=self.metadata
        )
        approval = self.runtime.approve_repair(
            proposal.proposal_hash, REVIEWER, "Restore the registered tokenized control"
        )
        application = self.runtime.apply_repair(
            approval.approval_hash, "terminal-operator"
        )
        replacement = self.guided.store.load_agent_session(
            application.replacement_session_id
        )
        self.assertEqual(application.original_session_id, original_session)
        self.assertNotEqual(application.original_analysis_id, replacement["analysis_id"])
        self.assertEqual(replacement["state"], "PLAN_AWAITING_REVIEW")
        self.assertIsNone(
            self.guided._approval(str(replacement["analysis_id"]), "PLAN")
        )

        self.guided.approve_plan(
            application.replacement_session_id, REVIEWER, "Reviewed replacement plan"
        )
        replacement_capability = self.runtime.issue_capability(
            application.replacement_session_id, "codex-local"
        )
        self.assertEqual(
            replacement_capability.predecessor_capability_hash,
            original.capability_hash,
        )
        self._assert_no_broader(replacement_capability, original)

        self.runtime.execute(replacement_capability.capability_hash)
        self.guided.approve_result(
            application.replacement_session_id,
            REVIEWER,
            "Reviewed replacement aggregate",
        )
        self.guided.publish(
            application.replacement_session_id, REVIEWER, "replacement-base"
        )
        publish_capability = self.runtime.issue_capability(
            application.replacement_session_id, "codex-local"
        )
        receipt = self.runtime.publish_correction(
            application.application_hash,
            publish_capability.capability_hash,
            "correction-001",
        )
        duplicate = self.runtime.publish_correction(
            application.application_hash,
            publish_capability.capability_hash,
            "correction-001",
        )
        self.assertEqual(duplicate.receipt_hash, receipt.receipt_hash)
        self.assertEqual(
            len(
                self.runtime_store.list(
                    CorrectionPublicationRequest,
                    publish_capability.analysis_id,
                )
            ),
            1,
        )
        first, *rest = self.source._sources.customer_profiles  # noqa: SLF001
        self.source._sources = replace(  # noqa: SLF001
            self.source._sources,  # noqa: SLF001
            customer_profiles=({**first, "age": int(first["age"]) + 1}, *rest),
        )
        handoff = self.runtime.build_handoff(receipt.receipt_hash)
        verified = self.runtime.get_correction_handoff(handoff.handoff_hash)
        self.assertTrue(verified["fresh_read_back_verified"])
        forged_values = {
            item.name: getattr(handoff, item.name)
            for item in fields(handoff)
            if item.name != "handoff_hash"
        }
        forged_values.update(
            handoff_id="runtime-handoff:forged",
            capability_hash=original.capability_hash,
            governance_snapshot_hash=approved.snapshot_hash,
            predecessor_capability_hash=None,
        )
        forged = with_runtime_hash(CorrectionHandoff, **forged_values)
        self.runtime_store.append(forged)
        with self.assertRaisesRegex(PermissionError, "bindings changed"):
            self.runtime.get_correction_handoff(forged.handoff_hash)
        original_append_audit = self.runtime_store._append_audit  # noqa: SLF001

        def fail_inheritance_audit(**arguments):
            if arguments["event_type"] == "RUNTIME_CORRECTION_INHERITANCE_CREATED":
                raise RuntimeError("injected inheritance persistence failure")
            return original_append_audit(**arguments)

        with patch.object(
            self.runtime_store, "_append_audit", side_effect=fail_inheritance_audit
        ):
            with self.assertRaisesRegex(RuntimeError, "injected inheritance"):
                self.runtime.inherit_correction(handoff.handoff_hash, "codex-next")
        self.assertEqual(
            self.runtime_store.list(CorrectionInheritance, handoff.analysis_id), ()
        )
        self.assertFalse(
            any(
                item.capability_id.startswith("runtime-inherited-capability:")
                for item in self.runtime_store.list(
                    ScopedCapability, handoff.analysis_id
                )
            )
        )
        inherited_result = self.runtime.inherit_correction(
            handoff.handoff_hash, "codex-next"
        )
        inherited = self.runtime.get_capability(
            inherited_result["capability"]["capability_hash"]
        )
        self._assert_no_broader(inherited, publish_capability)
        for operation in (Capability.ACCESS, Capability.COMPUTE, Capability.PUBLISH):
            self.assertEqual(inherited.scope(operation).allowed_fields, ())
        telemetry_before = dict(self.source.telemetry)
        self.assertEqual(
            self.runtime.check_capability(inherited.capability_hash)["status"],
            "ACTIVE",
        )
        self.assertEqual(self.source.telemetry, telemetry_before)
        inherited_again = self.runtime.inherit_correction(
            handoff.handoff_hash, "codex-next"
        )
        self.assertEqual(
            inherited_again["inheritance"]["inheritance_hash"],
            inherited_result["inheritance"]["inheritance_hash"],
        )
        self.assertTrue(inherited_result["fresh_read_back_verified"])
        self.assertFalse(inherited_result["approval_transfer"])
        self.assertFalse(inherited_result["identity_authenticated"])
        self.assertEqual(
            len(
                self.runtime_store.list(
                    CorrectionInheritance, handoff.analysis_id
                )
            ),
            1,
        )
        with self.assertRaisesRegex(PermissionError, "scoped inheritance"):
            self.runtime.issue_capability(
                application.replacement_session_id, "codex-bypass"
            )
        with self.assertRaisesRegex(PermissionError, "no ACCESS scope"):
            self.runtime.execute(inherited.capability_hash)
        still_suspended = self.runtime.check_capability(original.capability_hash)
        self.assertIsInstance(still_suspended, ChangeSet)
        assert isinstance(still_suspended, ChangeSet)
        self.assertEqual(still_suspended.change_hash, change.change_hash)
        with self.assertRaisesRegex(PermissionError, "suspended"):
            self.runtime.execute(original.capability_hash)
        self.guided.catalog._documents.clear()  # noqa: SLF001 - simulate removal
        with self.assertRaisesRegex(PermissionError, "evidence is stale"):
            self.runtime.get_correction_handoff(handoff.handoff_hash)
        with self.assertRaisesRegex(PermissionError, "evidence is stale"):
            self.runtime.inherit_correction(handoff.handoff_hash, "codex-stale")

    def test_irrelevant_metadata_change_leaves_capability_active(self) -> None:
        _session, capability, _snapshot = self._approved_capability()
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "device_type", (ProcessingMode.DENY,)
        )
        status = self.runtime.check_capability(capability.capability_hash)
        self.assertEqual(status["status"], "ACTIVE")

    def test_mixed_metadata_drift_has_no_safe_repair(self) -> None:
        _session, capability, _snapshot = self._approved_capability()
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "age", (ProcessingMode.DENY,)
        )
        change = self.runtime.check_capability(capability.capability_hash)
        assert isinstance(change, ChangeSet)

        with self.assertRaisesRegex(
            PermissionError, "No registered deterministic repair applies"
        ):
            self.runtime.get_repair_proposal(change.change_hash)

    def test_applied_repair_permanently_blocks_original_session_issuance(self) -> None:
        original_session, capability, approved = self._approved_capability()
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        change = self.runtime.check_capability(capability.capability_hash)
        assert isinstance(change, ChangeSet)
        denied = self.runtime_store.get(
            GovernanceSnapshot, change.after_snapshot_hash
        )
        self.runtime.repair_control = InMemoryRegisteredRepairControl(
            approved, denied, metadata=self.metadata
        )
        proposal = self.runtime.get_repair_proposal(change.change_hash)
        approval = self.runtime.approve_repair(
            proposal.proposal_hash, REVIEWER, "Restore the registered control"
        )
        self.runtime.apply_repair(approval.approval_hash, "terminal-operator")
        telemetry_before = dict(self.source.telemetry)

        with self.assertRaisesRegex(PermissionError, "permanently superseded"):
            self.runtime.issue_capability(original_session, "codex-local")
        self.assertEqual(self.source.telemetry, telemetry_before)

    def test_repair_retry_recovers_after_verified_mutation(self) -> None:
        session, capability, approved = self._approved_capability()
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        change = self.runtime.check_capability(capability.capability_hash)
        assert isinstance(change, ChangeSet)
        denied = self.runtime_store.get(
            GovernanceSnapshot, change.after_snapshot_hash
        )
        self.runtime.repair_control = InMemoryRegisteredRepairControl(
            approved, denied, metadata=self.metadata
        )
        proposal = self.runtime.get_repair_proposal(change.change_hash)
        approval = self.runtime.approve_repair(
            proposal.proposal_hash, REVIEWER, "Restore the registered control"
        )
        with patch.object(
            self.guided, "start", side_effect=RuntimeError("injected failure")
        ):
            with self.assertRaisesRegex(RuntimeError, "injected failure"):
                self.runtime.apply_repair(approval.approval_hash, "terminal-operator")
        self.assertTrue(
            any(
                event.event_type == "RUNTIME_REPAIR_CONTROL_APPLIED"
                and event.record_hash == approval.approval_hash
                for event in self.runtime_store.list_audit(approval.analysis_id)
            )
        )
        with self.assertRaisesRegex(PermissionError, "permanently superseded"):
            self.runtime.issue_capability(session, "codex-local")
        application = self.runtime.apply_repair(
            approval.approval_hash, "terminal-operator"
        )
        self.assertEqual(application.original_analysis_id, capability.analysis_id)
        self.assertEqual(application.replacement_state, "PLAN_AWAITING_REVIEW")

    def test_repair_rechecks_policy_before_mutation(self) -> None:
        _session, capability, approved = self._approved_capability()
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        change = self.runtime.check_capability(capability.capability_hash)
        assert isinstance(change, ChangeSet)
        denied = self.runtime_store.get(
            GovernanceSnapshot, change.after_snapshot_hash
        )
        control = InMemoryRegisteredRepairControl(
            approved, denied, metadata=self.metadata
        )
        self.runtime.repair_control = control
        proposal = self.runtime.get_repair_proposal(change.change_hash)
        approval = self.runtime.approve_repair(
            proposal.proposal_hash, REVIEWER, "Restore the registered control"
        )
        self.guided.catalog._documents.clear()  # noqa: SLF001 - simulate removal

        with self.assertRaisesRegex(PermissionError, "stale"):
            self.runtime.apply_repair(approval.approval_hash, "terminal-operator")

        self.assertEqual(control.mutation_targets, [])
        self.assertEqual(
            self.runtime_store.list(RepairApplication, capability.analysis_id), ()
        )

    def test_repair_does_not_claim_an_external_restoration(self) -> None:
        _session, capability, approved = self._approved_capability()
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        change = self.runtime.check_capability(capability.capability_hash)
        assert isinstance(change, ChangeSet)
        denied = self.runtime_store.get(
            GovernanceSnapshot, change.after_snapshot_hash
        )
        control = InMemoryRegisteredRepairControl(
            approved, denied, metadata=self.metadata
        )
        self.runtime.repair_control = control
        proposal = self.runtime.get_repair_proposal(change.change_hash)
        approval = self.runtime.approve_repair(
            proposal.proposal_hash, REVIEWER, "Restore the registered control"
        )
        self.runtime_store.append_audit(
            analysis_id=proposal.analysis_id,
            event_type="RUNTIME_REPAIR_APPLICATION_STARTED",
            record_hash=approval.approval_hash,
            occurred_at=self.runtime._now(),  # noqa: SLF001
        )
        control.restore(
            target=proposal.target,
            expected_policy_properties_hash=proposal.expected_before_policy_properties_hash,
            replacement_value=proposal.replacement_value,
            observed_at=self.runtime._now(),  # noqa: SLF001
        )
        control.mutation_targets.clear()

        with self.assertRaisesRegex(PermissionError, "precondition changed"):
            self.runtime.apply_repair(approval.approval_hash, "terminal-operator")

        self.assertEqual(control.mutation_targets, [])
        self.assertEqual(
            self.runtime_store.list(RepairApplication, capability.analysis_id), ()
        )

    def test_orphan_replacement_cannot_bypass_repair_binding(self) -> None:
        _session, capability, approved = self._approved_capability()
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        change = self.runtime.check_capability(capability.capability_hash)
        assert isinstance(change, ChangeSet)
        denied = self.runtime_store.get(
            GovernanceSnapshot, change.after_snapshot_hash
        )
        self.runtime.repair_control = InMemoryRegisteredRepairControl(
            approved, denied, metadata=self.metadata
        )
        proposal = self.runtime.get_repair_proposal(change.change_hash)
        approval = self.runtime.approve_repair(
            proposal.proposal_hash, REVIEWER, "Restore the registered control"
        )
        original_session_plan = self.runtime._session_plan  # noqa: SLF001

        def crash_after_start(session_id: str):
            if session_id == approval.replacement_session_id:
                self.guided.store.load_agent_session(session_id)
                raise RuntimeError("injected post-start crash")
            return original_session_plan(session_id)

        with patch.object(
            self.runtime, "_session_plan", side_effect=crash_after_start
        ):
            with self.assertRaisesRegex(RuntimeError, "post-start crash"):
                self.runtime.apply_repair(
                    approval.approval_hash, "terminal-operator"
                )

        self.guided.approve_plan(
            approval.replacement_session_id, REVIEWER, "Reviewed replacement plan"
        )
        with self.assertRaisesRegex(PermissionError, "application is incomplete"):
            self.runtime.issue_capability(
                approval.replacement_session_id, "codex-bypass"
            )

        application = self.runtime.apply_repair(
            approval.approval_hash, "terminal-operator"
        )
        self.assertEqual(
            application.replacement_session_id, approval.replacement_session_id
        )
        self.assertEqual(application.replacement_state, "PLAN_APPROVED")

    def test_source_change_between_check_and_execution_fails_closed(self) -> None:
        _session, capability, _snapshot = self._approved_capability()
        original_load = self.source.load
        calls = 0

        def changing_load(**arguments):
            nonlocal calls
            batch = original_load(**arguments)
            calls += 1
            if calls == 1:
                first, *rest = self.source._sources.customer_profiles  # noqa: SLF001
                self.source._sources = replace(  # noqa: SLF001
                    self.source._sources,  # noqa: SLF001
                    customer_profiles=(
                        {**first, "age": int(first["age"]) + 1},
                        *rest,
                    ),
                )
            return batch

        self.source.load = changing_load  # type: ignore[method-assign]
        with self.assertRaisesRegex(PermissionError, "Source snapshot drift"):
            self.runtime.execute(capability.capability_hash)
        self.assertEqual(calls, 2)

    def test_runtime_issuance_blocks_unregistered_cohort_values(self) -> None:
        sources = self.source._sources  # noqa: SLF001
        self.source._sources = replace(  # noqa: SLF001
            sources,
            workout_sessions=tuple(
                {**row, "plan_difficulty": "customer-123"}
                for row in sources.workout_sessions
            ),
        )
        with self.assertRaisesRegex(SourceBoundaryError, "registered domain"):
            self._approved_capability()

    def test_capability_expiring_during_check_cannot_execute(self) -> None:
        session, capability, _snapshot = self._approved_capability()
        original_check = self.runtime.check_capability

        def expiring_check(capability_hash):
            result = original_check(capability_hash)
            self.runtime._clock = lambda: capability.expires_at  # noqa: SLF001
            return result

        self.runtime.check_capability = expiring_check  # type: ignore[method-assign]
        with self.assertRaisesRegex(PermissionError, "expired"):
            self.runtime.execute(capability.capability_hash)
        self.assertEqual(
            self.guided.get_session(session)["state"],
            "PLAN_APPROVED",
        )

    def test_result_bound_capability_rejects_fresh_source_drift(self) -> None:
        session, capability, _snapshot = self._approved_capability()
        self.runtime.execute(capability.capability_hash)
        self.guided.approve_result(session, REVIEWER, "Reviewed aggregate")
        first, *rest = self.source._sources.customer_profiles  # noqa: SLF001
        self.source._sources = replace(  # noqa: SLF001
            self.source._sources,  # noqa: SLF001
            customer_profiles=({**first, "age": int(first["age"]) + 1}, *rest),
        )
        with self.assertRaisesRegex(PermissionError, "fresh independently approved plan"):
            self.runtime.issue_capability(session, "codex-local")

    def test_result_bound_email_metadata_drift_also_suspends_publish(self) -> None:
        session, capability, _snapshot = self._approved_capability()
        self.runtime.execute(capability.capability_hash)
        self.guided.approve_result(session, REVIEWER, "Reviewed aggregate")
        result_bound = self.runtime.issue_capability(session, "codex-local")
        self.assertIsNotNone(result_bound.result_approval_hash)
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        telemetry_before = dict(self.source.telemetry)

        change = self.runtime.check_capability(result_bound.capability_hash)

        self.assertIsInstance(change, ChangeSet)
        assert isinstance(change, ChangeSet)
        self.assertEqual(
            change.affected_operations,
            (Capability.ACCESS, Capability.COMPUTE, Capability.PUBLISH),
        )
        self.assertEqual(self.source.telemetry, telemetry_before)
        self.assertTrue(all(value == 0 for _, value in change.source_telemetry_delta))

    def test_change_observation_and_suspension_roll_back_together(self) -> None:
        _session, capability, _snapshot = self._approved_capability()
        snapshot_count = len(
            self.runtime_store.list(GovernanceSnapshot, capability.analysis_id)
        )
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        original_append_audit = self.runtime_store._append_audit  # noqa: SLF001

        def fail_suspension_audit(**arguments):
            if arguments["event_type"] == "RUNTIME_OPERATIONS_SUSPENDED":
                raise RuntimeError("injected suspension persistence failure")
            return original_append_audit(**arguments)

        with patch.object(
            self.runtime_store, "_append_audit", side_effect=fail_suspension_audit
        ):
            with self.assertRaisesRegex(RuntimeError, "injected suspension"):
                self.runtime.check_capability(capability.capability_hash)
        self.assertEqual(
            len(self.runtime_store.list(GovernanceSnapshot, capability.analysis_id)),
            snapshot_count,
        )
        self.assertEqual(
            self.runtime_store.list(ChangeSet, capability.analysis_id), ()
        )
        self.assertEqual(
            self.runtime_store.list(OperationSuspension, capability.analysis_id), ()
        )
        self.metadata.reset_demo_governance(CUSTOMER_PROFILES_URN, "email")
        self.assertEqual(
            self.runtime.check_capability(capability.capability_hash)["status"],
            "ACTIVE",
        )

    def test_expired_capability_cannot_approve_or_apply_repair(self) -> None:
        _session, capability, approved = self._approved_capability()
        self.metadata.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )
        change = self.runtime.check_capability(capability.capability_hash)
        assert isinstance(change, ChangeSet)
        denied = self.runtime_store.get(
            GovernanceSnapshot, change.after_snapshot_hash
        )
        proposal = self.runtime.get_repair_proposal(change.change_hash)
        active_clock = self.runtime._clock  # noqa: SLF001
        self.runtime._clock = lambda: capability.expires_at  # noqa: SLF001
        with self.assertRaisesRegex(PermissionError, "expired"):
            self.runtime.approve_repair(
                proposal.proposal_hash, REVIEWER, "Reviewed repair"
            )

        self.runtime._clock = active_clock  # noqa: SLF001
        approval = self.runtime.approve_repair(
            proposal.proposal_hash, REVIEWER, "Reviewed repair"
        )
        control = InMemoryRegisteredRepairControl(
            approved, denied, metadata=self.metadata
        )
        self.runtime.repair_control = control
        self.runtime._clock = lambda: capability.expires_at  # noqa: SLF001
        with self.assertRaisesRegex(PermissionError, "expired"):
            self.runtime.apply_repair(
                approval.approval_hash, "terminal-operator"
            )
        self.assertEqual(control.mutation_targets, [])

    def _assert_no_broader(
        self, successor: ScopedCapability, predecessor: ScopedCapability
    ) -> None:
        self.assertLessEqual(successor.expires_at, predecessor.expires_at)
        for operation in Capability:
            self.assertLessEqual(
                set(successor.scope(operation).allowed_fields),
                set(predecessor.scope(operation).allowed_fields),
            )


if __name__ == "__main__":
    unittest.main()
