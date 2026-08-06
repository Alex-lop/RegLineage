"""Immutable Phase 2C analytics publication contracts and safe payload gate."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from datetime import datetime, timezone

from reglineage.analytics.execution_models import (
    CompiledQuery,
    ResultReviewPackage,
    RuntimeAttestation,
    SourceSnapshot,
)
from reglineage.analytics.lifecycle import result_approval_is_current
from reglineage.analytics.models import (
    AnalysisManifest,
    AnalysisPlan,
    AnalyticsApproval,
    AnalyticsRun,
    AnalyticsState,
    Capability,
    PurposeContract,
    UserPermissionState,
)
from reglineage.analytics.policy import POLICY_ENGINE_VERSION
from reglineage.analytics.policy_contract import ApplicablePolicyEvidence
from reglineage.analytics.output_schema import (
    FieldLineageMapping,
    build_field_lineage,
    capability_violations,
)
from reglineage.analytics.validation import validate_manifest
from reglineage.canonical import canonical_json, canonical_sha256

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
ANALYTICS_DOCUMENT_URN_PREFIX = "urn:li:document:reglineage_probe_week_2_abandonment_"


class AnalyticsPublicationError(PermissionError):
    """The approved analytics result is not safe or current enough to publish."""


@dataclass(frozen=True, slots=True)
class AnalyticsPublicationRequest:
    request_id: str
    analysis_id: str
    analysis_version: int
    manifest_hash: str
    result_approval_hash: str
    payload_hash: str
    target_urns: tuple[str, ...]
    idempotency_key: str
    requested_by: str
    requested_at: datetime
    request_hash: str

    def __post_init__(self) -> None:
        if self.analysis_version < 1 or not all(
            value.strip()
            for value in (
                self.request_id,
                self.analysis_id,
                self.idempotency_key,
                self.requested_by,
            )
        ):
            raise ValueError("Publication request identity is required")
        if self.requested_at.tzinfo is None or self.requested_at.utcoffset() is None:
            raise ValueError("Publication request timestamp must be timezone-aware")
        if any(
            not _SHA256.fullmatch(value)
            for value in (
                self.manifest_hash,
                self.result_approval_hash,
                self.payload_hash,
            )
        ):
            raise ValueError("Publication request hashes must be SHA-256 hex")
        _validate_contract(self, "request_hash")


@dataclass(frozen=True, slots=True)
class AnalyticsPublicationPayload:
    title: str
    safe_markdown: str
    finding_id: str
    approved_finding: str
    recommendation: str
    limitations: tuple[str, ...]
    prohibited_interpretations: tuple[str, ...]
    aggregate_evidence: tuple[str, ...]
    suppression_count: int
    purpose_hash: str
    approved_plan_hash: str
    compiled_query_hash: str
    attestation_hash: str
    manifest_hash: str
    permission_snapshot_hash: str
    metadata_snapshot_hashes: tuple[str, ...]
    context_snapshot_hashes: tuple[str, ...]
    policy_document_urn: str
    policy_id: str
    policy_version: int
    policy_contract_hash: str
    policy_resolution_set_fingerprint: str
    policy_decision_hashes: tuple[str, ...]
    result_approval_hash: str
    result_review_package_hash: str
    policy_engine_version: str
    expires_at: datetime
    related_asset_urns: tuple[str, ...]
    source_dataset_urns: tuple[str, ...]
    governed_lineage: tuple[tuple[str, str], ...]
    field_lineage: tuple[FieldLineageMapping, ...]
    transformation_sql: str
    approved_output_schema: tuple[str, ...]
    source_gateway_identity: str
    source_snapshot_anchors: tuple[tuple[str, str, str], ...]
    publication_status: str
    payload_hash: str

    def __post_init__(self) -> None:
        if self.publication_status != AnalyticsState.RESULT_APPROVED.value:
            raise ValueError("Publishable analytics must be RESULT_APPROVED")
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError("Publication expiration must be timezone-aware")
        if not self.approved_output_schema or not self.governed_lineage:
            raise ValueError("Publication requires output schema and governed lineage")
        if not self.source_dataset_urns:
            raise ValueError("Publication requires explicit source dataset URNs")
        if not self.field_lineage:
            raise ValueError("Publication requires field lineage mappings")
        if not self.transformation_sql.strip():
            raise ValueError("Publication requires transformation SQL for field lineage")
        if self.policy_version < 1 or not self.source_gateway_identity.strip():
            raise ValueError("Publication policy and source identities are required")
        hash_values = (
            self.purpose_hash,
            self.approved_plan_hash,
            self.compiled_query_hash,
            self.attestation_hash,
            self.manifest_hash,
            self.permission_snapshot_hash,
            self.result_approval_hash,
            self.result_review_package_hash,
            *self.metadata_snapshot_hashes,
            *self.context_snapshot_hashes,
            self.policy_contract_hash,
            self.policy_resolution_set_fingerprint,
            *self.policy_decision_hashes,
            *(item[2] for item in self.source_snapshot_anchors),
        )
        if self.suppression_count < 0 or any(
            not _SHA256.fullmatch(value) for value in hash_values
        ):
            raise ValueError("Publication counts and hashes must be valid")
        _validate_contract(self, "payload_hash")


@dataclass(frozen=True, slots=True)
class AnalyticsPublicationReceipt:
    receipt_id: str
    request_hash: str
    created_urns: tuple[str, ...]
    updated_urns: tuple[str, ...]
    document_urn: str
    document_content_hash: str
    verified_lineage_edges: tuple[tuple[str, str], ...]
    read_back_fingerprint: str
    was_duplicate: bool
    published_at: datetime
    receipt_hash: str

    def __post_init__(self) -> None:
        if self.published_at.tzinfo is None or self.published_at.utcoffset() is None:
            raise ValueError("Publication receipt timestamp must be timezone-aware")
        if not self.document_urn.startswith("urn:li:document:"):
            raise ValueError("Publication receipt requires a Document URN")
        if any(
            not _SHA256.fullmatch(value)
            for value in (
                self.request_hash,
                self.document_content_hash,
                self.read_back_fingerprint,
            )
        ):
            raise ValueError("Publication receipt hashes must be SHA-256 hex")
        _validate_contract(self, "receipt_hash")


@dataclass(frozen=True, slots=True)
class AnalyticsPublicationPreview:
    """Phase 2B leakage-test artifact; this type is not accepted by publishers."""

    title: str
    summary: str
    related_asset_urns: tuple[str, ...]
    manifest_hash: str
    attestation_hash: str
    review_package_hash: str
    custom_properties: tuple[tuple[str, str], ...]
    payload_hash: str


def _hash_contract(value: object, hash_field: str) -> str:
    return canonical_sha256(
        {
            item.name: getattr(value, item.name)
            for item in fields(value)
            if item.name != hash_field
        }
    )


def _validate_contract(value: object, hash_field: str) -> None:
    actual = getattr(value, hash_field)
    if not _SHA256.fullmatch(actual) or actual != _hash_contract(value, hash_field):
        raise ValueError(f"{hash_field} does not match canonical content")


def make_publication_request(**values: object) -> AnalyticsPublicationRequest:
    request = AnalyticsPublicationRequest(
        **values,
        request_hash=canonical_sha256(values),  # type: ignore[arg-type]
    )
    _validate_contract(request, "request_hash")
    return request


def make_publication_receipt(**values: object) -> AnalyticsPublicationReceipt:
    receipt = AnalyticsPublicationReceipt(
        **values,
        receipt_hash=canonical_sha256(values),  # type: ignore[arg-type]
    )
    _validate_contract(receipt, "receipt_hash")
    return receipt


def duplicate_receipt(
    receipt: AnalyticsPublicationReceipt,
) -> AnalyticsPublicationReceipt:
    values = {
        item.name: getattr(receipt, item.name)
        for item in fields(receipt)
        if item.name != "receipt_hash"
    }
    values["was_duplicate"] = True
    return make_publication_receipt(**values)


def _safe_markdown(
    manifest: AnalysisManifest,
    attestation: RuntimeAttestation,
    anchors: tuple[tuple[str, str], ...],
) -> tuple[str, tuple[str, ...]]:
    finding = manifest.findings[0]
    aggregate_evidence = tuple(
        f"{output.cohort}: cohort_size={output.cohort_size}, "
        + ", ".join(f"{name}={value}" for name, value in output.metrics)
        for output in manifest.aggregate_outputs
        if not output.suppressed
    )
    evidence_lines = "\n".join(f"- {item}" for item in aggregate_evidence)
    limitation_lines = "\n".join(f"- {item}" for item in finding.limitations)
    prohibited_lines = "\n".join(
        f"- {item}" for item in finding.prohibited_interpretations
    )
    anchor_lines = "\n".join(f"- {name}: `{value}`" for name, value in anchors)
    markdown = (
        "# Week two abandonment governed analysis\n\n"
        "Status: RESULT_APPROVED (synthetic demo)\n\n"
        f"## Approved finding\n\n{finding.metric_value}\n\n"
        f"## Recommendation\n\n{finding.recommendation}\n\n"
        f"## Aggregate evidence\n\n{evidence_lines}\n\n"
        f"Suppressed cohort count: {attestation.suppressed_group_count}. "
        "No suppressed dimensions or cell values are published.\n\n"
        f"## Capability enforcement\n\n{_capability_lines(attestation)}\n\n"
        f"## Limitations\n\n{limitation_lines}\n\n"
        f"## Prohibited interpretations\n\n{prohibited_lines}\n\n"
        f"## Integrity anchors\n\n{anchor_lines}\n\n"
        "This document externally anchors the approved manifest and supports "
        "integrity checks. It is not cryptographic proof of reviewer identity or "
        "non-repudiation.\n"
    )
    return markdown, aggregate_evidence


def _capability_anchor(attestation: RuntimeAttestation) -> str:
    """A compact, hashable summary: how many fields each capability released."""

    return ";".join(
        f"{record.capability.value}="
        f"{len(record.fields_exercised)}/{len(record.fields_blocked)}"
        for record in attestation.capability_enforcement
    )


def _capability_lines(attestation: RuntimeAttestation) -> str:
    """Render what each capability permitted and refused during the run."""

    def names(identities: tuple[str, ...]) -> str:
        short = sorted({identity.rsplit("#", 1)[-1] for identity in identities})
        return ", ".join(short) if short else "none"

    return "\n".join(
        f"- {record.capability.value} at `{record.chokepoint}` — "
        f"exercised: {names(record.fields_exercised)}; "
        f"blocked: {names(record.fields_blocked)}"
        for record in attestation.capability_enforcement
    )


def _assert_no_leakage(payload: object) -> None:
    serialized = canonical_json(payload).lower()
    forbidden = (
        "sentinel.raw.email@example.test",
        "123.456",
        "identity_token",
        "tokenization_key",
        "hmac-sha256:",
        "customer row",
        "suppressed-cell",
    )
    matches = tuple(item for item in forbidden if item in serialized)
    if matches:
        raise AnalyticsPublicationError(
            f"Publication payload contains prohibited material: {', '.join(matches)}"
        )


def build_approved_publication_payload(
    *,
    run: AnalyticsRun,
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
    current_source_snapshots: tuple[SourceSnapshot, ...],
    now: datetime | None = None,
) -> AnalyticsPublicationPayload:
    """Build a publishable payload only after every approval snapshot is rechecked."""

    clock = now or datetime.now(timezone.utc)
    if run.state != AnalyticsState.RESULT_APPROVED:
        raise AnalyticsPublicationError("Publication requires RESULT_APPROVED")
    if run.manifest_hash != manifest.manifest_hash or not result_approval_is_current(
        result_approval, manifest, plan, current_policy_evidence
    ):
        raise AnalyticsPublicationError(
            "Result approval is not bound to the final manifest"
        )
    if result_approval.analysis_id != run.analysis_id:
        raise AnalyticsPublicationError(
            "Result approval belongs to a different analysis"
        )
    if (
        purpose.purpose_hash != manifest.purpose_hash
        or plan.purpose_contract.purpose_hash != purpose.purpose_hash
        or permission_state.permission_hash != manifest.permission_snapshot_hash
        or plan.permission_snapshot_hash != permission_state.permission_hash
    ):
        raise AnalyticsPublicationError("Purpose or permission snapshot drift detected")
    expected_metadata = set(manifest.metadata_snapshot_hashes)
    if (
        set(current_metadata_hashes) != expected_metadata
        or set(plan.metadata_snapshot_hashes) != expected_metadata
        or set(result_approval.metadata_snapshot_hashes) != expected_metadata
    ):
        raise AnalyticsPublicationError("Live DataHub metadata drift detected")
    if clock >= min(purpose.expires_at, plan.expires_at, manifest.expires_at):
        raise AnalyticsPublicationError("Approved publication context has expired")
    failures = validate_manifest(
        plan,
        manifest,
        attestation=attestation,
        compiled_query=compiled_query,
        current_source_snapshots=current_source_snapshots,
    )
    if failures:
        raise AnalyticsPublicationError(
            f"Manifest validation failed: {', '.join(failures)}"
        )
    if (
        review_package.manifest_hash != manifest.manifest_hash
        or review_package.attestation_hash != attestation.attestation_hash
        or review_package.aggregate_output_hash != attestation.output_hash
    ):
        raise AnalyticsPublicationError(
            "Result review package does not match runtime evidence"
        )
    if not manifest.findings:
        raise AnalyticsPublicationError("Approved manifest has no finding")

    # PUBLISH is decided per source field.  A column may leave the boundary only
    # when every upstream field whose value it exposes carries that grant.
    unpublishable = capability_violations(
        plan, Capability.PUBLISH, attestation.released_output_schema
    )
    if unpublishable:
        detail = ", ".join(
            f"{column} exposes {identity}" for column, identity in unpublishable
        )
        raise AnalyticsPublicationError(
            f"Released schema lacks PUBLISH grants: {detail}"
        )

    finding = manifest.findings[0]
    metadata_hashes = tuple(sorted(current_metadata_hashes))
    policy_hashes = tuple(
        sorted(
            {
                item.decision_hash
                for item in (*plan.field_decisions, *plan.join_decisions)
            }
        )
    )
    expiration = min(purpose.expires_at, plan.expires_at, manifest.expires_at)
    anchors = (
        ("policy_engine_version", POLICY_ENGINE_VERSION),
        ("purpose_hash", purpose.purpose_hash),
        ("approved_plan_hash", plan.plan_hash),
        ("compiled_query_hash", compiled_query.query_hash),
        ("permission_snapshot_hash", permission_state.permission_hash),
        ("metadata_snapshot_hashes", ",".join(metadata_hashes)),
        ("metadata_evidence_hash", canonical_sha256(metadata_hashes)),
        ("context_snapshot_hashes", ",".join(plan.context_snapshot_hashes)),
        ("policy_contract_hash", plan.policy_evidence.policy_hash),
        (
            "policy_resolution_set_fingerprint",
            current_policy_evidence.policy_resolution_set_fingerprint,
        ),
        ("policy_decision_hashes", ",".join(policy_hashes)),
        ("attestation_hash", attestation.attestation_hash),
        ("source_gateway_identity", attestation.source_gateway_identity),
        (
            "source_snapshot_anchors",
            canonical_sha256(
                tuple(
                    (item.asset_urn, str(item.row_count), item.content_hash)
                    for item in attestation.source_snapshots
                )
            ),
        ),
        ("manifest_hash", manifest.manifest_hash),
        ("result_review_package_hash", review_package.package_hash),
        ("result_approval_hash", result_approval.approval_hash),
        ("capability_enforcement", _capability_anchor(attestation)),
        ("expiration", expiration.isoformat()),
    )
    markdown, aggregate_evidence = _safe_markdown(manifest, attestation, anchors)
    source_datasets = tuple(sorted(manifest.concrete_assets))
    lineage = tuple(
        (source, attestation.expected_datajob_urn) for source in source_datasets
    ) + ((attestation.expected_datajob_urn, attestation.output_asset_urn),)
    # Deterministic related order: inputs → flow → job → output.
    related = (
        *source_datasets,
        attestation.expected_dataflow_urn,
        attestation.expected_datajob_urn,
        attestation.output_asset_urn,
    )
    # Publication surfaces must not carry internal linkage-column names.
    safe_sql = compiled_query.sql.replace("identity_token", "linkage_key")
    values = {
        "title": "Week two abandonment governed analysis",
        "safe_markdown": markdown,
        "finding_id": finding.finding_id,
        "approved_finding": finding.metric_value,
        "recommendation": finding.recommendation,
        "limitations": finding.limitations,
        "prohibited_interpretations": finding.prohibited_interpretations,
        "aggregate_evidence": aggregate_evidence,
        "suppression_count": attestation.suppressed_group_count,
        "purpose_hash": purpose.purpose_hash,
        "approved_plan_hash": plan.plan_hash,
        "compiled_query_hash": compiled_query.query_hash,
        "attestation_hash": attestation.attestation_hash,
        "manifest_hash": manifest.manifest_hash,
        "permission_snapshot_hash": permission_state.permission_hash,
        "metadata_snapshot_hashes": metadata_hashes,
        "context_snapshot_hashes": plan.context_snapshot_hashes,
        "policy_document_urn": plan.policy_evidence.policy_document_urn,
        "policy_id": plan.policy_evidence.policy_id,
        "policy_version": plan.policy_evidence.policy_version,
        "policy_contract_hash": plan.policy_evidence.policy_hash,
        "policy_resolution_set_fingerprint": (
            plan.policy_evidence.policy_resolution_set_fingerprint
        ),
        "policy_decision_hashes": policy_hashes,
        "result_approval_hash": result_approval.approval_hash,
        "result_review_package_hash": review_package.package_hash,
        "policy_engine_version": POLICY_ENGINE_VERSION,
        "expires_at": expiration,
        "related_asset_urns": related,
        "source_dataset_urns": source_datasets,
        "governed_lineage": lineage,
        "field_lineage": build_field_lineage(),
        "transformation_sql": safe_sql,
        "approved_output_schema": manifest.aggregate_output_schema,
        "source_gateway_identity": attestation.source_gateway_identity,
        "source_snapshot_anchors": tuple(
            (
                item.asset_urn,
                str(item.row_count),
                item.content_hash,
            )
            for item in attestation.source_snapshots
        ),
        "publication_status": AnalyticsState.RESULT_APPROVED.value,
    }
    payload = AnalyticsPublicationPayload(
        **values, payload_hash=canonical_sha256(values)
    )
    _validate_contract(payload, "payload_hash")
    _assert_no_leakage(payload)
    return payload


def build_publication_payload(
    manifest: AnalysisManifest,
    attestation: RuntimeAttestation,
    review_package: ResultReviewPackage,
) -> AnalyticsPublicationPreview:
    """Build a non-publishable Phase 2B preview retained for compatibility tests."""

    related = tuple(
        dict.fromkeys(
            (
                *manifest.concrete_assets,
                attestation.expected_dataflow_urn,
                attestation.expected_datajob_urn,
                attestation.output_asset_urn,
            )
        )
    )
    values = {
        "title": "Governed fitness week-two abandonment analysis preview",
        "summary": (
            "Safe aggregate preview. Publication remains blocked until a final "
            "result-bound approval is supplied to the Phase 2C gate."
        ),
        "related_asset_urns": related,
        "manifest_hash": manifest.manifest_hash,
        "attestation_hash": attestation.attestation_hash,
        "review_package_hash": review_package.package_hash,
        "custom_properties": (
            ("approved_plan_hash", manifest.approved_plan_hash),
            ("compiled_query_hash", manifest.query_hash),
            ("aggregate_output_hash", attestation.output_hash),
            ("result_state", AnalyticsState.RESULT_AWAITING_REVIEW.value),
            ("expiration", manifest.expires_at.isoformat()),
        ),
    }
    preview = AnalyticsPublicationPreview(
        **values, payload_hash=canonical_sha256(values)
    )
    _assert_no_leakage(preview)
    return preview
