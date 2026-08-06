"""Pre-publication gate and resumable verified DataHub publication lifecycle."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

from reglineage.analytics.execution_models import (
    CompiledQuery,
    ResultReviewPackage,
    RuntimeAttestation,
)
from reglineage.analytics.lifecycle import transition_run
from reglineage.analytics.models import (
    AnalysisManifest,
    AnalysisPlan,
    AnalyticsApproval,
    AnalyticsRun,
    AnalyticsState,
    PurposeContract,
    UserPermissionState,
)
from reglineage.analytics.publication import (
    AnalyticsPublicationError,
    AnalyticsPublicationReceipt,
    build_approved_publication_payload,
    duplicate_receipt,
    make_publication_request,
)
from reglineage.analytics.serialization import from_canonical
from reglineage.analytics.policy_contract import ApplicablePolicyEvidence
from reglineage.analytics.store import AnalyticsStore
from reglineage.datahub.analytics_publisher import AnalyticsPublisher
from reglineage.datahub.publisher import IdempotencyConflictError


class AnalyticsPublicationService:
    def __init__(self, store: AnalyticsStore, publisher: AnalyticsPublisher) -> None:
        self.store = store
        self.publisher = publisher

    def publish(
        self,
        run: AnalyticsRun,
        *,
        purpose: PurposeContract,
        plan: AnalysisPlan,
        manifest: AnalysisManifest,
        attestation: RuntimeAttestation,
        compiled_query: CompiledQuery,
        review_package: ResultReviewPackage,
        result_approval: AnalyticsApproval,
        permission_state: UserPermissionState,
        current_metadata_hashes: tuple[str, ...],
        current_policy_evidence: ApplicablePolicyEvidence,
        requested_by: str,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> tuple[AnalyticsRun, AnalyticsPublicationReceipt]:
        clock = now or datetime.now(timezone.utc)
        if not requested_by.strip() or not idempotency_key.strip():
            raise ValueError("Requester and idempotency key are required")
        original_run = run
        if run.state == AnalyticsState.PUBLICATION_FAILED:
            run = transition_run(run, AnalyticsState.RESULT_APPROVED, now=clock)
        existing_at_start = self.store.publication_by_idempotency(idempotency_key)
        gate_run = run
        if (
            run.state == AnalyticsState.PUBLISHED
            and existing_at_start is not None
            and existing_at_start[1] is not None
        ):
            # A completed identical request performs validation but no new mutation.
            gate_run = replace(run, state=AnalyticsState.RESULT_APPROVED)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="PUBLICATION_REQUESTED",
            actor=requested_by,
            previous_state=run.state.value,
            input_hash=manifest.manifest_hash,
            detail=f"target_count={len(manifest.concrete_assets) + 4}",
            now=clock,
        )
        try:
            payload = build_approved_publication_payload(
                run=gate_run,
                purpose=purpose,
                plan=plan,
                manifest=manifest,
                attestation=attestation,
                compiled_query=compiled_query,
                review_package=review_package,
                result_approval=result_approval,
                permission_state=permission_state,
                current_metadata_hashes=current_metadata_hashes,
                current_policy_evidence=current_policy_evidence,
                current_source_snapshots=attestation.source_snapshots,
                now=clock,
            )
        except AnalyticsPublicationError as exc:
            message = str(exc)
            invalidating = any(
                marker in message.lower()
                for marker in ("drift", "not bound", "different analysis")
            )
            updated = run
            if invalidating and run.state == AnalyticsState.RESULT_APPROVED:
                updated = transition_run(
                    run, AnalyticsState.APPROVAL_INVALIDATED, now=clock
                )
                self.store.save_run(updated)
                self.store.append_audit(
                    analysis_id=run.analysis_id,
                    event_type="APPROVAL_INVALIDATED",
                    actor="analytics-publication-gate",
                    previous_state=run.state.value,
                    new_state=updated.state.value,
                    input_hash=result_approval.approval_hash,
                    detail="approval-bound snapshot changed",
                    now=clock,
                )
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="PRE_PUBLICATION_VALIDATION_FAILED",
                actor="analytics-publication-gate",
                previous_state=run.state.value,
                new_state=updated.state.value,
                input_hash=result_approval.approval_hash,
                detail=type(exc).__name__,
                now=clock,
            )
            raise

        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="PRE_PUBLICATION_VALIDATION_PASSED",
            actor="analytics-publication-gate",
            previous_state=run.state.value,
            new_state=run.state.value,
            input_hash=result_approval.approval_hash,
            output_hash=payload.payload_hash,
            detail=f"related_asset_count={len(payload.related_asset_urns)}",
            now=clock,
        )
        if original_run.state == AnalyticsState.PUBLICATION_FAILED:
            self.store.save_run(run)
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="PUBLICATION_RETRY_AUTHORIZED",
                actor="analytics-publication-gate",
                previous_state=original_run.state.value,
                new_state=run.state.value,
                input_hash=result_approval.approval_hash,
                output_hash=payload.payload_hash,
                detail="validation_passed=true",
                now=clock,
            )

        existing = self.store.publication_by_idempotency(idempotency_key)
        if existing is not None:
            prior_request, prior_receipt = existing
            if prior_request["payload_hash"] != payload.payload_hash:
                raise IdempotencyConflictError(
                    "Idempotency key reused with changed analytics content"
                )
            if prior_receipt is not None:
                receipt = duplicate_receipt(
                    from_canonical(AnalyticsPublicationReceipt, prior_receipt)
                )
                if run.state == AnalyticsState.RESULT_APPROVED:
                    publishing = transition_run(
                        run, AnalyticsState.PUBLISHING, now=clock
                    )
                    published = transition_run(
                        publishing, AnalyticsState.PUBLISHED, now=clock
                    )
                    self.store.save_run(published)
                else:
                    published = run
                self.store.append_audit(
                    analysis_id=run.analysis_id,
                    event_type="PUBLICATION_COMPLETED",
                    actor="analytics-publication-service",
                    previous_state=run.state.value,
                    new_state=published.state.value,
                    input_hash=payload.payload_hash,
                    output_hash=receipt.receipt_hash,
                    detail="duplicate=true",
                    now=clock,
                )
                return published, receipt

        document_urn = (
            "urn:li:document:reglineage_probe_week_2_abandonment_"
            f"{manifest.manifest_hash[:16]}"
        )
        target_urns = (*payload.related_asset_urns, document_urn)
        request = make_publication_request(
            request_id=f"analytics-publication:{run.analysis_id}:{idempotency_key}",
            analysis_id=run.analysis_id,
            analysis_version=run.version,
            manifest_hash=manifest.manifest_hash,
            result_approval_hash=result_approval.approval_hash,
            payload_hash=payload.payload_hash,
            target_urns=target_urns,
            idempotency_key=idempotency_key,
            requested_by=requested_by,
            requested_at=clock,
        )
        self.store.save_publication_request(request)
        publishing = transition_run(run, AnalyticsState.PUBLISHING, now=clock)
        self.store.save_run(publishing)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="GRAPH_WRITE_STARTED",
            actor="analytics-publication-service",
            previous_state=run.state.value,
            new_state=publishing.state.value,
            input_hash=request.request_hash,
            detail=f"target_count={len(target_urns)}",
            now=clock,
        )
        try:
            receipt = self.publisher.publish_analytics_graph(request, payload)
            for upstream, downstream in receipt.verified_lineage_edges:
                self.store.append_audit(
                    analysis_id=run.analysis_id,
                    event_type="LINEAGE_EDGE_VERIFIED",
                    actor="analytics-publication-service",
                    previous_state=publishing.state.value,
                    new_state=publishing.state.value,
                    output_hash=payload.payload_hash,
                    detail=f"upstream={upstream};downstream={downstream}",
                    now=clock,
                )
            for event_type, urn in (
                ("DATAFLOW_VERIFIED", attestation.expected_dataflow_urn),
                ("DATAJOB_VERIFIED", attestation.expected_datajob_urn),
                ("OUTPUT_DATASET_VERIFIED", attestation.output_asset_urn),
            ):
                self.store.append_audit(
                    analysis_id=run.analysis_id,
                    event_type=event_type,
                    actor="analytics-publication-service",
                    previous_state=publishing.state.value,
                    new_state=publishing.state.value,
                    output_hash=payload.payload_hash,
                    detail=f"verified_urn_count={int(urn in target_urns)}",
                    now=clock,
                )
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="CONTEXT_DOCUMENT_WRITTEN",
                actor="analytics-publication-service",
                previous_state=publishing.state.value,
                new_state=publishing.state.value,
                output_hash=receipt.document_content_hash,
                detail="document_count=1",
                now=clock,
            )
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="READ_BACK_PASSED",
                actor="analytics-publication-service",
                previous_state=publishing.state.value,
                new_state=publishing.state.value,
                input_hash=request.request_hash,
                output_hash=receipt.read_back_fingerprint,
                detail=f"lineage_edge_count={len(receipt.verified_lineage_edges)}",
                now=clock,
            )
            self.store.save_publication_receipt(
                run.analysis_id, idempotency_key, receipt
            )
            published = transition_run(
                publishing, AnalyticsState.PUBLISHED, now=clock
            )
            self.store.save_run(published)
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="PUBLICATION_COMPLETED",
                actor="analytics-publication-service",
                previous_state=publishing.state.value,
                new_state=published.state.value,
                input_hash=request.request_hash,
                output_hash=receipt.receipt_hash,
                detail="duplicate=false",
                now=clock,
            )
            return published, receipt
        except Exception as exc:
            failed = transition_run(
                publishing, AnalyticsState.PUBLICATION_FAILED, now=clock
            )
            self.store.save_run(failed)
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="READ_BACK_FAILED",
                actor="analytics-publication-service",
                previous_state=publishing.state.value,
                new_state=failed.state.value,
                input_hash=request.request_hash,
                detail=type(exc).__name__,
                now=clock,
            )
            self.store.append_audit(
                analysis_id=run.analysis_id,
                event_type="PUBLICATION_FAILED",
                actor="analytics-publication-service",
                previous_state=publishing.state.value,
                new_state=failed.state.value,
                input_hash=request.request_hash,
                detail=type(exc).__name__,
                now=clock,
            )
            raise
