"""Deterministic polling, mutation recovery, and ContextPatch publication gates."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from time import monotonic_ns
from typing import Callable, Protocol

from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.runtime import (
    Boundary,
    ChangeEffect,
    ChangeEvent,
    ChangeKind,
    ImpactAssessment,
    TruthLabel,
    hashed as runtime_hashed,
)

from .datahub import (
    PULOCATION_TARGET,
    TOOL_DEPENDENCIES,
    ZONE_TOOL_ID,
    ContextPatchGateway,
    GovernanceAspectGateway,
    expected_readback,
)
from .models import (
    AspectSnapshot,
    ContextPatch,
    ContextPatchStatus,
    GovernanceMutation,
    GovernanceMutationIntent,
    GovernanceSnapshot,
    GovernanceTarget,
    PatchPublicationApproval,
    PollDisposition,
    PollObservation,
    PublicationManifest,
    PublicationReceipt,
    RegisteredToolDependency,
    RepairValidationApproval,
    RepairValidationEvidence,
    RestorationReceipt,
    hashed,
)
from .store import MonitoringConflict, MonitoringStore

_BOUNDARIES = tuple(Boundary)
_BOROUGH_ONLY = ("ALLOW_TRANSFORMED: borough_only",)
_KNOWN_MODES = {"ALLOW", "ALLOW_RAW", "ALLOW_TRANSFORMED: borough_only", "DENY"}


def _change_kind(changed_aspects: tuple[str, ...]) -> ChangeKind:
    for aspect, kind in (
        ("consentProperties", ChangeKind.CONSENT),
        ("permissionProperties", ChangeKind.PERMISSION),
        ("policyProperties", ChangeKind.POLICY),
        ("schemaMetadata", ChangeKind.SCHEMA),
        ("lineage", ChangeKind.LINEAGE),
        ("datasetProfile", ChangeKind.QUALITY),
    ):
        if aspect in changed_aspects:
            return kind
    return ChangeKind.SCHEMA


class EventRuntime(Protocol):
    def assess_event(
        self, event: ChangeEvent, *, actor: str = "change-monitor"
    ) -> tuple[ImpactAssessment, ...]:
        ...


@dataclass(frozen=True, slots=True)
class PollResult:
    observation: PollObservation
    event: ChangeEvent | None


def _content_equal(left: GovernanceSnapshot, right: GovernanceSnapshot) -> bool:
    return (
        left.aspect_fingerprints == right.aspect_fingerprints
        and left.allowed_processing_modes == right.allowed_processing_modes
        and left.lineage_urns == right.lineage_urns
    )


def _invalid_snapshot_aspects(snapshot: GovernanceSnapshot) -> tuple[str, ...]:
    aspects = {item.name: json.loads(item.payload_json) for item in snapshot.aspects}
    invalid = set(snapshot.target.required_aspects) - set(aspects)
    policy = aspects.get("policyProperties")
    if policy is not None and (
        not isinstance(policy, dict)
        or tuple(policy.get("allowed_processing_modes", ()))
        != snapshot.allowed_processing_modes
    ):
        invalid.add("policyProperties")
    lineage = aspects.get("lineage")
    if lineage is not None and (
        not isinstance(lineage, dict)
        or tuple(lineage.get("downstream_urns", ())) != snapshot.lineage_urns
    ):
        invalid.add("lineage")
    return tuple(sorted(invalid))


def _borough_only_aspects(snapshot: GovernanceSnapshot) -> tuple[AspectSnapshot, ...]:
    aspects = []
    for aspect in snapshot.aspects:
        if aspect.name != "policyProperties":
            aspects.append(aspect)
            continue
        payload = json.loads(aspect.payload_json)
        if not isinstance(payload, dict):
            raise ValueError("policyProperties must be a JSON object")
        payload["allowed_processing_modes"] = list(_BOROUGH_ONLY)
        aspects.append(
            AspectSnapshot(
                name=aspect.name,
                payload_json=canonical_json(payload),
                fingerprint=canonical_sha256(payload),
            )
        )
    if not any(item.name == "policyProperties" for item in aspects):
        raise ValueError("Cannot inject without policyProperties evidence")
    return tuple(aspects)


def _matches_borough_injection(
    previous: GovernanceSnapshot, current: GovernanceSnapshot
) -> bool:
    return (
        current.aspect_fingerprints
        == tuple(sorted((item.name, item.fingerprint) for item in _borough_only_aspects(previous)))
        and current.allowed_processing_modes == _BOROUGH_ONLY
        and current.lineage_urns == previous.lineage_urns
    )


def is_fixed_borough_event(event: ChangeEvent) -> bool:
    dependency = next(item for item in TOOL_DEPENDENCIES if item.tool_id == ZONE_TOOL_ID)
    return (
        event.source == "datahub-complete-snapshot-poll"
        and event.kind == ChangeKind.POLICY
        and event.effect == ChangeEffect.REPAIRABLE_RESTRICTION
        and event.truth_label == TruthLabel.INJECTED
        and event.stream_id == PULOCATION_TARGET.stream_id
        and event.affected_datasets == (PULOCATION_TARGET.dataset_urn,)
        and event.affected_fields == (PULOCATION_TARGET.identity,)
        and event.affected_operations == tuple(sorted(dependency.operations))
        and event.affected_tools == (ZONE_TOOL_ID,)
        and event.affected_lineage_urns == tuple(sorted(dependency.lineage_urns))
        and event.affected_boundaries == tuple(Boundary)
    )


class GovernancePoller:
    """A measured complete-snapshot poller, deliberately not CDC."""

    def __init__(
        self,
        store: MonitoringStore,
        gateway: GovernanceAspectGateway,
        dependencies: tuple[RegisteredToolDependency, ...],
    ) -> None:
        self.store = store
        self.gateway = gateway
        self.dependencies = dependencies

    def poll(self, target: GovernanceTarget = PULOCATION_TARGET) -> PollResult:
        started = monotonic_ns()
        current = self.gateway.read_governance_snapshot(target)
        elapsed_ms = (monotonic_ns() - started) / 1_000_000
        if current.target != target:
            raise ValueError("DataHub returned a snapshot for the wrong target")
        previous = self.store.snapshot(target.stream_id)
        invalid = _invalid_snapshot_aspects(current)
        missing = tuple(
            sorted(
                set(current.target.required_aspects)
                - {item.name for item in current.aspects}
            )
        )
        if missing:
            prefix = "Initial " if previous is None else ""
            raise ValueError(
                f"{prefix}governance snapshot is incomplete: {', '.join(missing)}"
            )
        if previous is None and invalid:
            raise ValueError(
                f"Initial governance snapshot is incomplete or inconsistent: {', '.join(invalid)}"
            )
        event = None
        changed: tuple[str, ...] = ()
        advance = True
        if previous is None:
            disposition = PollDisposition.BASELINE
        elif current.source_version < previous.source_version or (
            current.source_version == previous.source_version
            and not _content_equal(previous, current)
        ):
            disposition = PollDisposition.OUT_OF_ORDER
            advance = False
        elif _content_equal(previous, current):
            disposition = PollDisposition.UNCHANGED
        else:
            before = dict(previous.aspect_fingerprints)
            after = dict(current.aspect_fingerprints)
            changed = tuple(
                sorted(
                    {
                        name
                        for name in set(before) | set(after)
                        if before.get(name) != after.get(name)
                    }
                    | set(invalid)
                )
            )
            impacted = tuple(
                dependency
                for dependency in self.dependencies
                if target.dataset_urn in dependency.datasets
                and target.identity in dependency.fields
                and set(changed) & set(dependency.enforcing_aspects)
            )
            if impacted:
                disposition = PollDisposition.CHANGED_RELEVANT
                event = self._event(previous, current, changed, impacted, invalid)
            else:
                disposition = PollDisposition.CHANGED_IRRELEVANT
        observation_values = {
            "stream_id": target.stream_id,
            "target_identity": target.identity,
            "source_version": current.source_version,
            "disposition": disposition,
            "previous_snapshot_hash": None if previous is None else previous.snapshot_hash,
            "current_snapshot_hash": current.snapshot_hash,
            "changed_aspects": changed,
            "event_id": None if event is None else event.event_id,
            "truth_label": TruthLabel.OBSERVED,
            "observed_at": current.observed_at,
            "elapsed_ms": elapsed_ms,
        }
        observation = hashed(
            PollObservation,
            observation_id=f"poll:{canonical_sha256(observation_values)[:24]}",
            **observation_values,
        )
        self.store.record_poll(current, observation, event, advance_snapshot=advance)
        return PollResult(observation, event)

    @staticmethod
    def _event(
        previous: GovernanceSnapshot,
        current: GovernanceSnapshot,
        changed_aspects: tuple[str, ...],
        dependencies: tuple[RegisteredToolDependency, ...],
        invalid_aspects: tuple[str, ...] = (),
    ) -> ChangeEvent:
        missing = set(current.target.required_aspects) - {
            item.name for item in current.aspects
        }
        modes = current.allowed_processing_modes
        if invalid_aspects or missing or len(modes) != 1 or modes[0] not in _KNOWN_MODES:
            effect = ChangeEffect.AMBIGUOUS
        elif modes == _BOROUGH_ONLY:
            effect = ChangeEffect.REPAIRABLE_RESTRICTION
        elif modes == ("DENY",):
            effect = ChangeEffect.EXPLICIT_PROHIBITION
        else:
            effect = ChangeEffect.AMBIGUOUS
        tools = tuple(sorted({item.tool_id for item in dependencies}))
        operations = tuple(sorted({value for item in dependencies for value in item.operations}))
        lineage = tuple(sorted({value for item in dependencies for value in item.lineage_urns}))
        seed = {
            "stream_id": current.target.stream_id,
            "previous_snapshot_hash": previous.snapshot_hash,
            "current_snapshot_hash": current.snapshot_hash,
            "changed_aspects": changed_aspects,
            "tools": tools,
        }
        return runtime_hashed(
            ChangeEvent,
            event_id=f"datahub-change:{canonical_sha256(seed)[:24]}",
            stream_id=current.target.stream_id,
            source="datahub-complete-snapshot-poll",
            kind=_change_kind(changed_aspects),
            effect=effect,
            policy_epoch=current.source_version,
            affected_datasets=(current.target.dataset_urn,),
            affected_fields=(current.target.identity,),
            affected_operations=operations,
            affected_tools=tools,
            affected_lineage_urns=lineage,
            affected_boundaries=_BOUNDARIES,
            observed_at=current.observed_at,
            truth_label=current.truth_label,
        )

    def deliver_pending(
        self, runtime: EventRuntime, *, actor: str = "datahub-poll-monitor"
    ) -> tuple[tuple[ChangeEvent, tuple[ImpactAssessment, ...]], ...]:
        delivered = []
        for event in self.store.pending_events():
            assessments = runtime.assess_event(event, actor=actor)
            if self.store.mark_event_delivered(event.event_id):
                delivered.append((event, assessments))
        return tuple(delivered)

    def poll_and_assess(
        self,
        runtime: EventRuntime,
        target: GovernanceTarget = PULOCATION_TARGET,
    ) -> tuple[PollResult, tuple[tuple[ChangeEvent, tuple[ImpactAssessment, ...]], ...]]:
        result = self.poll(target)
        return result, self.deliver_pending(runtime)


class DemoGovernanceMutator:
    """Separate inject, observation, and exact idempotent emergency restore steps."""

    def __init__(self, store: MonitoringStore, gateway: GovernanceAspectGateway) -> None:
        self.store = store
        self.gateway = gateway

    def inject_borough_only(
        self,
        mutation_id: str,
        *,
        actor: str,
        target: GovernanceTarget = PULOCATION_TARGET,
        now: datetime | None = None,
    ) -> GovernanceMutation:
        try:
            return self.store.mutation(mutation_id)
        except KeyError:
            pass
        clock = now or datetime.now(timezone.utc)
        try:
            intent = self.store.mutation_intent(mutation_id)
        except KeyError:
            before = self.gateway.read_governance_snapshot(target)
            baseline = self.store.snapshot(target.stream_id)
            if (
                baseline is None
                or baseline.snapshot_hash != before.snapshot_hash
                or before.allowed_processing_modes != ("ALLOW_RAW",)
            ):
                raise MonitoringConflict("Injection requires a current persisted polling baseline")
            intent = hashed(
                GovernanceMutationIntent,
                mutation_id=mutation_id,
                target_identity=target.identity,
                previous_snapshot=before,
                actor_attribution=actor,
                created_at=clock,
            )
            self.store.save_mutation_intent(intent)
        if intent.target_identity != target.identity or intent.actor_attribution != actor:
            raise MonitoringConflict("Mutation retry differs from its durable recovery intent")
        before = intent.previous_snapshot
        current = self.gateway.read_governance_snapshot(target)
        if _content_equal(current, before):
            injected = self.gateway.replace_governance_aspects(
                target,
                _borough_only_aspects(before),
                expected_snapshot_hash=current.snapshot_hash,
                allowed_processing_modes=_BOROUGH_ONLY,
            )
        elif _matches_borough_injection(before, current):
            injected = current
        else:
            raise MonitoringConflict("Governance changed after the durable mutation intent")
        if injected.allowed_processing_modes != _BOROUGH_ONLY:
            raise RuntimeError("Injected governance did not read back as borough_only")
        mutation = hashed(
            GovernanceMutation,
            mutation_id=mutation_id,
            target_identity=target.identity,
            previous_snapshot=before,
            injected_snapshot_hash=injected.snapshot_hash,
            actor_attribution=actor,
            injected_at=intent.created_at,
            truth_label=TruthLabel.INJECTED,
        )
        self.store.save_mutation(mutation)
        return mutation

    def await_observation(
        self,
        mutation_id: str,
        poller: GovernancePoller,
        runtime: EventRuntime,
        *,
        attempts: int = 12,
        wait: Callable[[], None] = lambda: None,
    ) -> str:
        existing = self.store.mutation_event(mutation_id)
        if existing is not None:
            return self.bind_observation(mutation_id, existing)
        mutation = self.store.mutation(mutation_id)
        for _ in range(attempts):
            poller.poll_and_assess(runtime, mutation.previous_snapshot.target)
            for observation in reversed(
                self.store.observations(mutation.previous_snapshot.target.stream_id)
            ):
                if (
                    observation.current_snapshot_hash != mutation.injected_snapshot_hash
                    or observation.target_identity != mutation.target_identity
                    or observation.event_id is None
                ):
                    continue
                try:
                    return self.bind_observation(mutation_id, observation.event_id)
                except (KeyError, MonitoringConflict, ValueError):
                    continue
            wait()
        raise TimeoutError("Injected governance was not observed by polling")

    def bind_observation(self, mutation_id: str, event_id: str) -> str:
        mutation = self.store.mutation(mutation_id)
        observations = tuple(
            item
            for item in self.store.observations(PULOCATION_TARGET.stream_id)
            if item.event_id == event_id
        )
        if len(observations) != 1:
            raise MonitoringConflict("Mutation requires one exact durable observation")
        observation = observations[0]
        event = self.store.event(event_id)
        expected_event_id = "datahub-change:" + canonical_sha256(
            {
                "stream_id": PULOCATION_TARGET.stream_id,
                "previous_snapshot_hash": observation.previous_snapshot_hash,
                "current_snapshot_hash": observation.current_snapshot_hash,
                "changed_aspects": observation.changed_aspects,
                "tools": event.affected_tools,
            }
        )[:24]
        current = self.store.snapshot(PULOCATION_TARGET.stream_id)
        if (
            mutation.mutation_id != mutation_id
            or mutation.target_identity != PULOCATION_TARGET.identity
            or observation.truth_label != TruthLabel.OBSERVED
            or observation.target_identity != mutation.target_identity
            or observation.current_snapshot_hash != mutation.injected_snapshot_hash
            or observation.previous_snapshot_hash
            != mutation.previous_snapshot.snapshot_hash
            or observation.changed_aspects != ("policyProperties",)
            or observation.source_version != event.policy_epoch
            or observation.previous_snapshot_hash is None
            or event.event_id != expected_event_id
            or not is_fixed_borough_event(event)
            or current is None
            or current.snapshot_hash != observation.current_snapshot_hash
            or not self.store.event_delivered(event_id)
        ):
            raise MonitoringConflict("Mutation observation does not bind the injected change")
        self.store.mark_mutation_observed(mutation_id, event_id)
        return event_id

    def emergency_restore(
        self,
        mutation_id: str,
        *,
        actor: str,
        now: datetime | None = None,
    ) -> RestorationReceipt:
        prior = self.store.restoration(mutation_id)
        if prior is not None:
            return prior
        intent = self.store.mutation_intent(mutation_id)
        try:
            mutation = self.store.mutation(mutation_id)
        except KeyError:
            mutation = None
        target = intent.previous_snapshot.target
        current = self.gateway.read_governance_snapshot(target)
        same_as_previous = _content_equal(current, intent.previous_snapshot)
        expected_injected = (
            current.snapshot_hash == mutation.injected_snapshot_hash
            if mutation is not None
            else _matches_borough_injection(intent.previous_snapshot, current)
        )
        if not same_as_previous and not expected_injected:
            raise MonitoringConflict("Refusing to overwrite governance changed after injection")
        restored = current if same_as_previous else self.gateway.replace_governance_aspects(
            target,
            intent.previous_snapshot.aspects,
            expected_snapshot_hash=current.snapshot_hash,
            allowed_processing_modes=intent.previous_snapshot.allowed_processing_modes,
        )
        if not _content_equal(restored, intent.previous_snapshot):
            raise RuntimeError("Emergency restore did not exactly restore captured aspects")
        receipt = hashed(
            RestorationReceipt,
            restoration_id=f"restore:{mutation_id}",
            mutation_id=mutation_id,
            restored_snapshot_hash=restored.snapshot_hash,
            observed_event_id=self.store.mutation_event(mutation_id),
            actor_attribution=actor,
            restored_at=now or datetime.now(timezone.utc),
        )
        self.store.save_restoration(receipt)
        return receipt


class PatchAuthorizationError(PermissionError):
    pass


class ContextPatchService:
    def __init__(self, store: MonitoringStore, gateway: ContextPatchGateway) -> None:
        self.store = store
        self.gateway = gateway

    def record_repair_validation(self, evidence: RepairValidationEvidence) -> None:
        self.store.save_repair_evidence(evidence)

    def approve_repair_validation(
        self,
        evidence_hash: str,
        *,
        reviewer: str,
        rationale: str,
        approved_at: datetime,
        expires_at: datetime,
    ) -> RepairValidationApproval:
        evidence = self.store.repair_evidence(evidence_hash)
        if reviewer == evidence.validator_attribution:
            raise PatchAuthorizationError("Repair validator cannot approve the repair")
        approval = hashed(
            RepairValidationApproval,
            approval_id=f"repair-approval:{evidence_hash[:24]}",
            event_id=evidence.event_id,
            repair_validation_hash=evidence.evidence_hash,
            reviewer_attribution=reviewer,
            rationale=rationale,
            approved_at=approved_at,
            expires_at=expires_at,
        )
        self.store.save_repair_approval(approval)
        return approval

    def draft_patch(
        self,
        patch: ContextPatch,
        *,
        actor: str,
        idempotency_key: str,
        now: datetime,
    ) -> None:
        approval = self.store.repair_approval(patch.repair_approval_hash)
        evidence = self.store.repair_evidence(approval.repair_validation_hash)
        if approval.event_id != patch.event_id or evidence.evidence_hash not in patch.evidence_hashes:
            raise PatchAuthorizationError("ContextPatch is not bound to the approved repair")
        if not approval.approved_at <= now < approval.expires_at:
            raise PatchAuthorizationError("Repair validation approval is missing or stale")
        self.store.save_patch(patch, actor=actor, idempotency_key=idempotency_key, now=now)

    def validate_patch(self, patch_hash: str, *, actor: str, now: datetime) -> None:
        patch = self.store.patch(patch_hash)
        approval = self.store.repair_approval(patch.repair_approval_hash)
        evidence = self.store.repair_evidence(approval.repair_validation_hash)
        if (
            not patch.correction.strip()
            or not patch.evaluation_results
            or patch.evaluation_results != evidence.evaluation_results
            or any(result != "PASS" for _, result in patch.evaluation_results)
        ):
            raise ValueError(
                "ContextPatch evaluation results must match the repair evidence and all PASS"
            )
        self.store.transition_patch(
            patch_hash,
            ContextPatchStatus.VALIDATED,
            reason="Required ContextPatch fields and bound repair evidence validated",
            actor=actor,
            idempotency_key=f"validate:{patch_hash}",
            now=now,
        )

    def request_review(self, patch_hash: str, *, actor: str, now: datetime) -> None:
        self.store.transition_patch(
            patch_hash,
            ContextPatchStatus.AWAITING_REVIEW,
            reason="ContextPatch awaits separate human publication approval",
            actor=actor,
            idempotency_key=f"review:{patch_hash}",
            now=now,
        )

    def approve_publication(
        self,
        patch_hash: str,
        manifest: PublicationManifest,
        *,
        reviewer: str,
        rationale: str,
        approved_at: datetime,
        expires_at: datetime,
    ) -> PatchPublicationApproval:
        patch = self.store.patch(patch_hash)
        if manifest.patch_hash != patch_hash:
            raise PatchAuthorizationError("Publication manifest does not bind this ContextPatch")
        repair_approval = self.store.repair_approval(patch.repair_approval_hash)
        if (
            repair_approval.event_id != patch.event_id
            or repair_approval.repair_validation_hash not in patch.evidence_hashes
            or manifest.repair_validation_hash != repair_approval.repair_validation_hash
        ):
            raise PatchAuthorizationError(
                "Publication manifest does not bind the ContextPatch's exact approved repair evidence"
            )
        repair_evidence = self.store.repair_evidence(manifest.repair_validation_hash)
        if repair_evidence.event_id != patch.event_id:
            raise PatchAuthorizationError("Repair-validation evidence belongs to another event")
        if reviewer in {
            patch.submitter_attribution,
            repair_approval.reviewer_attribution,
            repair_evidence.validator_attribution,
        }:
            raise PatchAuthorizationError(
                "Publication reviewer must differ from the patch submitter, repair approver, and repair validator"
            )
        approval = hashed(
            PatchPublicationApproval,
            approval_id=f"patch-publication-approval:{manifest.manifest_hash[:24]}",
            patch_hash=patch_hash,
            repair_validation_hash=manifest.repair_validation_hash,
            publication_manifest_hash=manifest.manifest_hash,
            reviewer_attribution=reviewer,
            rationale=rationale,
            approved_at=approved_at,
            expires_at=expires_at,
        )
        status = self.store.patch_status(patch_hash)
        if status in {ContextPatchStatus.APPROVED, ContextPatchStatus.ACTIVE}:
            try:
                return self.store.publication_approval(approval.approval_hash)
            except KeyError as exc:
                raise PatchAuthorizationError("Approved patch is missing its immutable approval") from exc
        if status != ContextPatchStatus.AWAITING_REVIEW:
            raise PatchAuthorizationError("ContextPatch is not awaiting review")
        self.store.approve_patch(
            approval,
            reason="Exact ContextPatch and publication manifest approved by a separate human boundary",
            idempotency_key=f"approve:{approval.approval_hash}",
        )
        return approval

    def reject_patch(
        self, patch_hash: str, *, reviewer: str, rationale: str, now: datetime
    ) -> None:
        self.store.transition_patch(
            patch_hash,
            ContextPatchStatus.REJECTED,
            reason=rationale,
            actor=reviewer,
            idempotency_key=f"reject:{patch_hash}:{canonical_sha256(rationale)[:16]}",
            now=now,
        )

    def expire_patch(self, patch_hash: str, *, actor: str, now: datetime) -> None:
        patch = self.store.patch(patch_hash)
        if now < patch.expires_at:
            raise ValueError("ContextPatch has not expired")
        self.store.transition_patch(
            patch_hash,
            ContextPatchStatus.EXPIRED,
            reason="ContextPatch expiry reached",
            actor=actor,
            idempotency_key=f"expire:{patch_hash}:{patch.expires_at.isoformat()}",
            now=now,
        )

    def publish(
        self,
        manifest: PublicationManifest,
        approval_hash: str,
        *,
        now: datetime,
    ) -> PublicationReceipt:
        patch = self.store.patch(manifest.patch_hash)
        status = self.store.patch_status(patch.patch_hash)
        if status == ContextPatchStatus.ACTIVE:
            for prior in self.store.publication_receipts(patch.patch_hash):
                if (
                    prior.verified
                    and prior.publication_manifest_hash == manifest.manifest_hash
                    and prior.publication_approval_hash == approval_hash
                ):
                    return prior
            raise PatchAuthorizationError("Active ContextPatch cannot be republished with changed content")
        if status != ContextPatchStatus.APPROVED:
            raise PatchAuthorizationError("Unapproved ContextPatch changes nothing")
        try:
            approval = self.store.publication_approval(approval_hash)
        except KeyError as exc:
            raise PatchAuthorizationError("Publication approval is missing") from exc
        expected = (
            patch.patch_hash,
            manifest.repair_validation_hash,
            manifest.manifest_hash,
        )
        observed = (
            approval.patch_hash,
            approval.repair_validation_hash,
            approval.publication_manifest_hash,
        )
        if observed != expected:
            raise PatchAuthorizationError("Publication approval does not bind exact evidence and manifest hashes")
        for prior in self.store.publication_receipts(patch.patch_hash):
            if (
                prior.verified
                and prior.publication_manifest_hash == manifest.manifest_hash
                and prior.publication_approval_hash == approval_hash
            ):
                self.store.transition_patch(
                    patch.patch_hash,
                    ContextPatchStatus.ACTIVE,
                    reason="DataHub graph and ContextPatch freshly read back with exact hashes",
                    actor="datahub-publication-verifier",
                    idempotency_key=f"activate:{prior.receipt_hash}",
                    now=prior.published_at,
                )
                return prior
        if not approval.approved_at <= now < approval.expires_at:
            raise PatchAuthorizationError("Publication approval is stale")
        if not patch.effective_at <= now < patch.expires_at:
            raise PatchAuthorizationError("ContextPatch is not currently effective")

        failures = []
        readback = None
        try:
            self.gateway.publish_context_patch(manifest)
        except Exception as exc:
            failures.append(f"PUBLICATION_FAILED:{type(exc).__name__}")
        try:
            readback = self.gateway.read_context_patch(manifest.manifest_id)
            if canonical_sha256(readback) != canonical_sha256(expected_readback(manifest)):
                failures.append("FRESH_READBACK_MISMATCH")
        except Exception as exc:
            failures.append(f"FRESH_READBACK_FAILED:{type(exc).__name__}")
        receipt = hashed(
            PublicationReceipt,
            receipt_id=f"contextpatch-receipt:{canonical_sha256((manifest.manifest_hash, approval_hash, now))[:24]}",
            patch_hash=patch.patch_hash,
            repair_validation_hash=manifest.repair_validation_hash,
            publication_manifest_hash=manifest.manifest_hash,
            publication_approval_hash=approval.approval_hash,
            readback_fingerprint=None if readback is None else canonical_sha256(readback),
            verified=not failures,
            failure_reasons=tuple(failures),
            published_at=now,
        )
        self.store.save_publication_receipt(receipt)
        if receipt.verified:
            self.store.transition_patch(
                patch.patch_hash,
                ContextPatchStatus.ACTIVE,
                reason="DataHub graph and ContextPatch freshly read back with exact hashes",
                actor="datahub-publication-verifier",
                idempotency_key=f"activate:{receipt.receipt_hash}",
                now=now,
            )
        return receipt

    def supersede_patch(
        self, patch_hash: str, *, replacement_patch_hash: str, actor: str, now: datetime
    ) -> None:
        if self.store.patch_status(replacement_patch_hash) != ContextPatchStatus.ACTIVE:
            raise PatchAuthorizationError("Replacement ContextPatch is not active")
        self.store.transition_patch(
            patch_hash,
            ContextPatchStatus.SUPERSEDED,
            reason=f"Superseded by active ContextPatch {replacement_patch_hash}",
            actor=actor,
            idempotency_key=f"supersede:{patch_hash}:{replacement_patch_hash}",
            now=now,
        )

    def discover_durable_context(self, manifest: PublicationManifest) -> dict[str, object]:
        """Fresh client-neutral read; it does not consult the local patch store."""

        readback = self.gateway.read_context_patch(manifest.manifest_id)
        if canonical_sha256(readback) != canonical_sha256(expected_readback(manifest)):
            raise RuntimeError("Durable ContextPatch readback mismatch")
        return readback


class InMemoryMonitoringDataHub(GovernanceAspectGateway, ContextPatchGateway):
    """Strict deterministic fake used by tests; it exposes partial writes."""

    def __init__(
        self,
        snapshots: tuple[GovernanceSnapshot, ...],
        *,
        clock: Callable[[], datetime] | None = None,
        fail_publication_after: int | None = None,
        force_readback_mismatch: bool = False,
    ) -> None:
        self._snapshots = {item.target.identity: item for item in snapshots}
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.fail_publication_after = fail_publication_after
        self.force_readback_mismatch = force_readback_mismatch
        self.publication_calls = 0
        self.readback_calls = 0
        self._readbacks: dict[str, dict[str, object]] = {}

    def read_governance_snapshot(self, target: GovernanceTarget) -> GovernanceSnapshot:
        try:
            return self._snapshots[target.identity]
        except KeyError as exc:
            raise KeyError(f"No DataHub governance snapshot for {target.identity}") from exc

    def replace_governance_aspects(
        self,
        target: GovernanceTarget,
        aspects: tuple[AspectSnapshot, ...],
        *,
        expected_snapshot_hash: str,
        allowed_processing_modes: tuple[str, ...],
    ) -> GovernanceSnapshot:
        current = self.read_governance_snapshot(target)
        if current.snapshot_hash != expected_snapshot_hash:
            raise MonitoringConflict("DataHub governance changed before compare-and-set")
        replacement = hashed(
            GovernanceSnapshot,
            target=target,
            source_version=current.source_version + 1,
            aspects=aspects,
            allowed_processing_modes=allowed_processing_modes,
            lineage_urns=current.lineage_urns,
            observed_at=self._clock(),
            truth_label=TruthLabel.INJECTED,
        )
        self._snapshots[target.identity] = replacement
        return replacement

    def set_snapshot(self, snapshot: GovernanceSnapshot) -> None:
        self._snapshots[snapshot.target.identity] = snapshot

    def publish_context_patch(self, manifest: PublicationManifest) -> None:
        self.publication_calls += 1
        expected = expected_readback(manifest)
        if self.fail_publication_after is not None:
            partial = dict(expected)
            partial["entities"] = expected["entities"][: self.fail_publication_after]
            partial["documents"] = ()
            self._readbacks[manifest.manifest_id] = partial
            raise RuntimeError("Injected partial DataHub publication failure")
        if self.force_readback_mismatch:
            expected = dict(expected)
            expected["patch_hash"] = "0" * 64
        self._readbacks[manifest.manifest_id] = expected

    def read_context_patch(self, manifest_id: str) -> dict[str, object]:
        self.readback_calls += 1
        try:
            return self._readbacks[manifest_id]
        except KeyError as exc:
            raise KeyError(f"ContextPatch manifest not found: {manifest_id}") from exc
