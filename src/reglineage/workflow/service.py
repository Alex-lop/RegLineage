"""Orchestrates the Phase 1B deterministic workflow."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from reglineage.config import Settings
from reglineage.datahub.gateway import DataHubGateway
from reglineage.datahub.publisher import DataHubPublisher, IdempotencyConflictError
from reglineage.datahub.seed import CUSTOMER_FEATURES_URN, MLMODEL_URN
from reglineage.models.workflow import (
    AnalysisState,
    ApprovalRecord,
    ClaimKind,
    ImpactAnalysis,
    PublicationReceipt,
    PublicationRequest,
    ReviewDecisionType,
)
from reglineage.workflow.analysis_validation import validate_analysis
from reglineage.workflow.document import build_context_document_text, document_content_hash
from reglineage.workflow.draft import build_flawed_draft
from reglineage.workflow.hashing import (
    compute_analysis_hash,
    lineage_paths_hash,
    source_manifest_hash,
    validator_manifest_hash,
)
from reglineage.workflow.publication_gate import (
    DOCUMENT_URN,
    SYNTHETIC_NAMESPACE,
    SUPPORTED_RELATED_ASSETS,
    evaluate_publication_gate,
)
from reglineage.workflow.retry import MAX_RETRIES, apply_bounded_retry
from reglineage.workflow.review import build_human_decision, freeze_review_package
from reglineage.workflow.states import InvalidStateTransition, assert_transition
from reglineage.workflow.store import WorkflowStore


class PublicationDenied(RuntimeError):
    def __init__(self, reasons: tuple[str, ...]) -> None:
        self.reasons = reasons
        super().__init__(f"Publication denied: {', '.join(reasons)}")


class WorkflowService:
    def __init__(
        self,
        store: WorkflowStore,
        gateway: DataHubGateway,
        publisher: DataHubPublisher,
        settings: Settings | None = None,
    ) -> None:
        self.store = store
        self.gateway = gateway
        self.publisher = publisher
        self.settings = settings or Settings.from_env()

    def analyze(self, *, analysis_id: str | None = None) -> ImpactAnalysis:
        draft = build_flawed_draft(
            self.gateway,
            self.settings,
            analysis_id=analysis_id,
        )
        self.store.save_analysis(draft)
        self.store.append_audit(
            event_type="ANALYSIS_CREATED",
            actor="system",
            analysis_id=draft.analysis_id,
            analysis_version=draft.analysis_version,
            previous_state=None,
            new_state=AnalysisState.DRAFT,
            output_hash=draft.analysis_hash,
        )

        first = validate_analysis(
            draft,
            self.gateway,
            self.settings,
            attempt_number=1,
            max_retries=MAX_RETRIES,
        )
        assert_transition(draft.state, AnalysisState.VALIDATION_FAILED)
        failed = replace(
            draft,
            state=AnalysisState.VALIDATION_FAILED,
            updated_at=datetime.now(timezone.utc),
        )
        attempt = replace(
            first.attempt,
            analysis_hash_after=failed.analysis_hash,
        )
        self.store.save_analysis(failed)
        self.store.save_validation(attempt)
        self.store.append_audit(
            event_type="VALIDATION_FAILED",
            actor="system",
            analysis_id=failed.analysis_id,
            analysis_version=failed.analysis_version,
            previous_state=AnalysisState.DRAFT,
            new_state=AnalysisState.VALIDATION_FAILED,
            input_hash=draft.analysis_hash,
            output_hash=failed.analysis_hash,
            validation_result=",".join(first.blocking_failures) or "PASS",
        )

        if not first.retry_permitted:
            return failed

        assert_transition(failed.state, AnalysisState.RETRYING)
        retrying = replace(
            failed,
            state=AnalysisState.RETRYING,
            updated_at=datetime.now(timezone.utc),
        )
        self.store.save_analysis(retrying)
        self.store.append_audit(
            event_type="RETRY_STARTED",
            actor="system",
            analysis_id=retrying.analysis_id,
            analysis_version=retrying.analysis_version,
            previous_state=AnalysisState.VALIDATION_FAILED,
            new_state=AnalysisState.RETRYING,
            retry_reason=",".join(first.blocking_failures),
        )

        repaired, retry_record = apply_bounded_retry(
            retrying,
            self.gateway,
            self.settings,
            reason_codes=first.blocking_failures,
            retry_number=1,
        )
        self.store.save_retry(retry_record)

        second = validate_analysis(
            repaired,
            self.gateway,
            self.settings,
            attempt_number=2,
            max_retries=MAX_RETRIES,
        )
        if not second.attempt.passed:
            assert_transition(AnalysisState.RETRYING, AnalysisState.VALIDATION_FAILED)
            still_failed = replace(
                repaired,
                state=AnalysisState.VALIDATION_FAILED,
                updated_at=datetime.now(timezone.utc),
            )
            self.store.save_analysis(still_failed)
            self.store.save_validation(
                replace(second.attempt, analysis_hash_after=still_failed.analysis_hash)
            )
            self.store.append_audit(
                event_type="VALIDATION_FAILED_AFTER_RETRY",
                actor="system",
                analysis_id=still_failed.analysis_id,
                analysis_version=still_failed.analysis_version,
                previous_state=AnalysisState.RETRYING,
                new_state=AnalysisState.VALIDATION_FAILED,
                validation_result=",".join(second.blocking_failures),
                retry_reason=",".join(retry_record.reason_codes),
            )
            return still_failed

        assert_transition(AnalysisState.RETRYING, AnalysisState.MACHINE_VALIDATED)
        validated = replace(
            repaired,
            state=AnalysisState.MACHINE_VALIDATED,
            updated_at=datetime.now(timezone.utc),
        )
        self.store.save_analysis(validated)
        self.store.save_validation(
            replace(second.attempt, analysis_hash_after=validated.analysis_hash)
        )
        self.store.append_audit(
            event_type="MACHINE_VALIDATED",
            actor="system",
            analysis_id=validated.analysis_id,
            analysis_version=validated.analysis_version,
            previous_state=AnalysisState.RETRYING,
            new_state=AnalysisState.MACHINE_VALIDATED,
            output_hash=validated.analysis_hash,
            validation_result="PASS",
            retry_reason=",".join(retry_record.reason_codes),
        )

        package = freeze_review_package(validated)
        assert_transition(
            AnalysisState.MACHINE_VALIDATED,
            AnalysisState.AWAITING_HUMAN_REVIEW,
        )
        awaiting = replace(
            validated,
            state=AnalysisState.AWAITING_HUMAN_REVIEW,
            updated_at=datetime.now(timezone.utc),
        )
        self.store.save_analysis(awaiting)
        self.store.save_review_package(package)
        self.store.append_audit(
            event_type="REVIEW_PACKAGE_FROZEN",
            actor="system",
            analysis_id=awaiting.analysis_id,
            analysis_version=awaiting.analysis_version,
            previous_state=AnalysisState.MACHINE_VALIDATED,
            new_state=AnalysisState.AWAITING_HUMAN_REVIEW,
            input_hash=validated.analysis_hash,
            output_hash=package.package_hash,
        )
        return awaiting

    def show_review(self, analysis_id: str) -> dict[str, object]:
        analysis = self.store.get_analysis(analysis_id)
        package = self.store.get_review_package(analysis_id)
        validations = self.store.list_validations(analysis_id)
        retries = self.store.list_retries(analysis_id)
        feature = next(
            claim
            for claim in analysis.claims
            if claim.asset_urn == CUSTOMER_FEATURES_URN
        )
        mlmodel = next(
            (claim for claim in analysis.claims if claim.asset_urn == MLMODEL_URN),
            None,
        )
        return {
            "analysis_id": analysis.analysis_id,
            "state": analysis.state.value,
            "analysis_hash": analysis.analysis_hash,
            "source_evidence": feature.evidence,
            "lineage_path": None
            if feature.lineage_path is None
            else feature.lineage_path.ordered_urns,
            "validation_attempts": validations,
            "retries": retries,
            "review_package": package,
            "unresolved_dimensions": package.unresolved_dimensions if package else (),
            "mlmodel": None
            if mlmodel is None
            else {
                "claim_kind": mlmodel.claim_kind.value,
                "statement": mlmodel.statement,
            },
            "notes": analysis.notes,
        }

    def approve(
        self,
        analysis_id: str,
        *,
        reviewer_id: str,
        rationale: str,
    ) -> ImpactAnalysis:
        analysis = self.store.get_analysis(analysis_id)
        if analysis.state != AnalysisState.AWAITING_HUMAN_REVIEW:
            raise InvalidStateTransition(
                f"Cannot approve from state {analysis.state.value}"
            )
        decision = build_human_decision(
            analysis,
            decision=ReviewDecisionType.APPROVE,
            reviewer_id=reviewer_id,
            rationale=rationale,
            mlmodel_marked_context_only=True,
        )
        package = self.store.get_review_package(analysis_id)
        if package is None:
            raise RuntimeError("Review package missing")
        if package.analysis_hash != analysis.analysis_hash:
            raise RuntimeError("Review package is stale relative to analysis hash")

        approval = ApprovalRecord(
            approval_id=f"approval_{uuid4().hex[:12]}",
            analysis_id=analysis.analysis_id,
            analysis_version=analysis.analysis_version,
            approved_analysis_hash=analysis.analysis_hash,
            source_manifest_hash=source_manifest_hash(analysis.source),
            graph_path_hash=lineage_paths_hash(analysis.claims),
            validator_manifest_hash=validator_manifest_hash(),
            reviewer_id=reviewer_id,
            decision_id=decision.decision_id,
            approved_at=decision.decided_at,
        )
        mlmodel = next(
            (claim for claim in analysis.claims if claim.asset_urn == MLMODEL_URN),
            None,
        )
        if mlmodel is None or mlmodel.claim_kind != ClaimKind.CONTEXT_ONLY:
            raise RuntimeError(
                "Approval requires the MLModel claim to remain CONTEXT_ONLY"
            )
        if not decision.mlmodel_marked_context_only:
            raise RuntimeError("Reviewer must mark the MLModel as context-only")

        assert_transition(analysis.state, AnalysisState.APPROVED)
        approved = replace(
            analysis,
            state=AnalysisState.APPROVED,
            updated_at=datetime.now(timezone.utc),
        )
        self.store.save_decision(decision)
        self.store.save_approval(approval)
        self.store.save_analysis(approved)
        self.store.append_audit(
            event_type="HUMAN_APPROVED",
            actor=reviewer_id,
            analysis_id=approved.analysis_id,
            analysis_version=approved.analysis_version,
            previous_state=AnalysisState.AWAITING_HUMAN_REVIEW,
            new_state=AnalysisState.APPROVED,
            input_hash=package.package_hash,
            output_hash=approval.approved_analysis_hash,
            review_rationale=rationale,
        )
        return approved

    def reject(
        self,
        analysis_id: str,
        *,
        reviewer_id: str,
        rationale: str,
    ) -> ImpactAnalysis:
        return self._decide(
            analysis_id,
            decision_type=ReviewDecisionType.REJECT,
            target_state=AnalysisState.REJECTED,
            reviewer_id=reviewer_id,
            rationale=rationale,
            event_type="HUMAN_REJECTED",
        )

    def request_changes(
        self,
        analysis_id: str,
        *,
        reviewer_id: str,
        rationale: str,
    ) -> ImpactAnalysis:
        return self._decide(
            analysis_id,
            decision_type=ReviewDecisionType.REQUEST_CHANGES,
            target_state=AnalysisState.ESCALATED,
            reviewer_id=reviewer_id,
            rationale=rationale,
            event_type="HUMAN_REQUESTED_CHANGES",
        )

    def _decide(
        self,
        analysis_id: str,
        *,
        decision_type: ReviewDecisionType,
        target_state: AnalysisState,
        reviewer_id: str,
        rationale: str,
        event_type: str,
    ) -> ImpactAnalysis:
        analysis = self.store.get_analysis(analysis_id)
        if analysis.state != AnalysisState.AWAITING_HUMAN_REVIEW:
            raise InvalidStateTransition(
                f"Cannot record {decision_type.value} from state {analysis.state.value}"
            )
        decision = build_human_decision(
            analysis,
            decision=decision_type,
            reviewer_id=reviewer_id,
            rationale=rationale,
            mlmodel_marked_context_only=True,
        )
        assert_transition(analysis.state, target_state)
        updated = replace(
            analysis,
            state=target_state,
            updated_at=datetime.now(timezone.utc),
        )
        self.store.save_decision(decision)
        self.store.save_analysis(updated)
        self.store.append_audit(
            event_type=event_type,
            actor=reviewer_id,
            analysis_id=updated.analysis_id,
            analysis_version=updated.analysis_version,
            previous_state=AnalysisState.AWAITING_HUMAN_REVIEW,
            new_state=target_state,
            review_rationale=rationale,
        )
        return updated

    def publish(
        self,
        analysis_id: str,
        *,
        requested_by: str,
        idempotency_key: str | None = None,
    ) -> PublicationReceipt:
        analysis = self.store.get_analysis(analysis_id)
        approval = self.store.get_approval(analysis_id)
        package = self.store.get_review_package(analysis_id)
        validations = self.store.list_validations(analysis_id)
        retries = tuple(self.store.list_retries(analysis_id))
        decision = self.store.get_latest_decision(analysis_id)
        last_validation = validations[-1] if validations else None
        key = idempotency_key or (
            f"reglineage_probe_pub_{analysis.analysis_id}_"
            f"v{analysis.analysis_version}_{analysis.analysis_hash[:16]}"
        )

        early_denials: list[str] = []
        if analysis.state not in {
            AnalysisState.APPROVED,
            AnalysisState.PUBLISHED,
        }:
            early_denials.append("STATE_NOT_APPROVED")
        if decision is None or approval is None or package is None:
            early_denials.append("APPROVAL_OR_REVIEW_MISSING")
        if early_denials:
            denial = tuple(dict.fromkeys(early_denials))
            self.store.append_audit(
                event_type="PUBLICATION_DENIED",
                actor=requested_by,
                analysis_id=analysis.analysis_id,
                analysis_version=analysis.analysis_version,
                previous_state=analysis.state,
                new_state=analysis.state,
                publication_result=",".join(denial),
            )
            raise PublicationDenied(denial)

        assert approval is not None
        assert package is not None
        assert decision is not None

        existing = self.store.get_idempotency_record(key)
        if existing is not None:
            prior_hash, prior_receipt = existing
            replay_text = build_context_document_text(
                analysis,
                review_package=package,
                decision=decision,
                approval=approval,
                validation_attempts=tuple(validations),
                retries=retries,
                published_at=prior_receipt.published_at,
            )
            replay_hash = document_content_hash(replay_text)
            if replay_hash != prior_hash:
                self.store.append_audit(
                    event_type="PUBLICATION_IDEMPOTENCY_CONFLICT",
                    actor=requested_by,
                    analysis_id=analysis.analysis_id,
                    analysis_version=analysis.analysis_version,
                    previous_state=analysis.state,
                    new_state=analysis.state,
                    publication_result="IDEMPOTENCY_CONFLICT",
                )
                raise IdempotencyConflictError(
                    "Idempotency key reused with a changed publication payload"
                )
            self.store.append_audit(
                event_type="PUBLICATION_IDEMPOTENT_REPLAY",
                actor=requested_by,
                analysis_id=analysis.analysis_id,
                analysis_version=analysis.analysis_version,
                previous_state=analysis.state,
                new_state=analysis.state,
                publication_result=prior_receipt.receipt_id,
                output_hash=prior_receipt.content_hash,
            )
            return replace(prior_receipt, was_duplicate=True)

        if analysis.state == AnalysisState.PUBLISHED:
            denial = ("ALREADY_PUBLISHED_WITHOUT_IDEMPOTENCY_MATCH",)
            self.store.append_audit(
                event_type="PUBLICATION_DENIED",
                actor=requested_by,
                analysis_id=analysis.analysis_id,
                analysis_version=analysis.analysis_version,
                previous_state=analysis.state,
                new_state=analysis.state,
                publication_result=",".join(denial),
            )
            raise PublicationDenied(denial)

        published_at = datetime.now(timezone.utc)
        text = build_context_document_text(
            analysis,
            review_package=package,
            decision=decision,
            approval=approval,
            validation_attempts=tuple(validations),
            retries=retries,
            published_at=published_at,
        )
        content_hash = document_content_hash(text)
        request = PublicationRequest(
            request_id=f"pubreq_{uuid4().hex[:12]}",
            analysis_id=analysis.analysis_id,
            analysis_version=analysis.analysis_version,
            approved_analysis_hash=approval.approved_analysis_hash,
            idempotency_key=key,
            destination_namespace=SYNTHETIC_NAMESPACE,
            document_urn=DOCUMENT_URN,
            related_asset_urns=SUPPORTED_RELATED_ASSETS,
            requested_by=requested_by,
            requested_at=published_at,
            content_hash=content_hash,
        )
        self.store.save_publication_request(request)

        gate = evaluate_publication_gate(
            analysis,
            approval=approval,
            review_package=package,
            last_validation=last_validation,
            request=request,
            gateway=self.gateway,
            settings=self.settings,
        )
        if not gate.allowed:
            self.store.append_audit(
                event_type="PUBLICATION_DENIED",
                actor=requested_by,
                analysis_id=analysis.analysis_id,
                analysis_version=analysis.analysis_version,
                previous_state=analysis.state,
                new_state=analysis.state,
                publication_result=",".join(gate.denial_reasons),
            )
            raise PublicationDenied(gate.denial_reasons)

        assert_transition(analysis.state, AnalysisState.PUBLISHING)
        publishing = replace(
            analysis,
            state=AnalysisState.PUBLISHING,
            updated_at=datetime.now(timezone.utc),
        )
        self.store.save_analysis(publishing)
        self.store.append_audit(
            event_type="PUBLICATION_STARTED",
            actor=requested_by,
            analysis_id=publishing.analysis_id,
            analysis_version=publishing.analysis_version,
            previous_state=AnalysisState.APPROVED,
            new_state=AnalysisState.PUBLISHING,
            input_hash=approval.approved_analysis_hash,
        )

        try:
            receipt = self.publisher.publish_context_document(
                request,
                title=f"{SYNTHETIC_NAMESPACE}Approved Potential-Impact Analysis",
                text=text,
                custom_properties={
                    "analysis_id": analysis.analysis_id,
                    "analysis_version": str(analysis.analysis_version),
                    "analysis_hash": analysis.analysis_hash,
                    "review_status": "APPROVED",
                    "source_sha256": analysis.source.sha256,
                    "not_legal_advice": "true",
                },
            )
            read_back = self.publisher.get_context_document(request.document_urn)
            verified = (
                read_back.content_hash == content_hash
                and tuple(read_back.related_asset_urns) == SUPPORTED_RELATED_ASSETS
            )
            receipt = replace(receipt, read_back_verified=verified)
            if not verified:
                raise RuntimeError("Published Context Document failed read-back checks")
        except Exception as exc:
            assert_transition(AnalysisState.PUBLISHING, AnalysisState.PUBLICATION_FAILED)
            failed = replace(
                publishing,
                state=AnalysisState.PUBLICATION_FAILED,
                updated_at=datetime.now(timezone.utc),
            )
            self.store.save_analysis(failed)
            self.store.append_audit(
                event_type="PUBLICATION_FAILED",
                actor=requested_by,
                analysis_id=failed.analysis_id,
                analysis_version=failed.analysis_version,
                previous_state=AnalysisState.PUBLISHING,
                new_state=AnalysisState.PUBLICATION_FAILED,
                publication_result=str(exc),
            )
            raise

        assert_transition(AnalysisState.PUBLISHING, AnalysisState.PUBLISHED)
        published = replace(
            publishing,
            state=AnalysisState.PUBLISHED,
            updated_at=datetime.now(timezone.utc),
        )
        self.store.save_analysis(published)
        self.store.save_publication_receipt(receipt)
        self.store.append_audit(
            event_type="PUBLICATION_SUCCEEDED",
            actor=requested_by,
            analysis_id=published.analysis_id,
            analysis_version=published.analysis_version,
            previous_state=AnalysisState.PUBLISHING,
            new_state=AnalysisState.PUBLISHED,
            output_hash=receipt.content_hash,
            publication_result=receipt.receipt_id,
        )
        return receipt

    def invalidate_after_edit(
        self,
        analysis_id: str,
        *,
        actor: str,
        mutate,
    ) -> ImpactAnalysis:
        """Apply a mutation after approval and invalidate the bound approval."""

        analysis = self.store.get_analysis(analysis_id)
        if analysis.state != AnalysisState.APPROVED:
            raise InvalidStateTransition(
                f"Cannot invalidate approval from state {analysis.state.value}"
            )
        assert_transition(analysis.state, AnalysisState.APPROVAL_INVALIDATED)
        mutated = mutate(analysis)
        new_hash = compute_analysis_hash(
            analysis_id=mutated.analysis_id,
            analysis_version=mutated.analysis_version,
            source=mutated.source,
            obligation=mutated.obligation,
            evidence_spans=mutated.evidence_spans,
            asset_snapshots=mutated.asset_snapshots,
            candidate_impacts=mutated.candidate_impacts,
            claims=mutated.claims,
            schema_version=mutated.schema_version,
        )
        updated = replace(
            mutated,
            state=AnalysisState.APPROVAL_INVALIDATED,
            analysis_hash=new_hash,
            updated_at=datetime.now(timezone.utc),
        )
        self.store.invalidate_approval(analysis_id)
        self.store.save_analysis(updated)
        self.store.append_audit(
            event_type="APPROVAL_INVALIDATED",
            actor=actor,
            analysis_id=updated.analysis_id,
            analysis_version=updated.analysis_version,
            previous_state=AnalysisState.APPROVED,
            new_state=AnalysisState.APPROVAL_INVALIDATED,
            input_hash=analysis.analysis_hash,
            output_hash=updated.analysis_hash,
        )
        return updated

    def show_analysis(self, analysis_id: str) -> ImpactAnalysis:
        return self.store.get_analysis(analysis_id)

    def show_audit(self, analysis_id: str):
        return self.store.list_audit(analysis_id)


def default_db_path(settings: Settings) -> Path:
    return settings.project_root / "var" / "reglineage_workflow.db"
