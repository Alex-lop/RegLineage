"""Strict Verified DataHub Execution Receipt construction."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from typing import Mapping

from reglineage.analytics.execution_models import RuntimeAttestation
from reglineage.analytics.models import (
    AnalysisManifest,
    AnalysisPlan,
    AnalyticsApproval,
)
from reglineage.analytics.output_schema import (
    build_field_lineage,
    field_lineage_summary,
    output_type,
)
from reglineage.canonical import canonical_sha256

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class VerifiedDataHubExecutionReceipt:
    verification_id: str
    analysis_id: str
    document_urn: str
    status: str
    verification_basis: tuple[str, ...]
    failure_reasons: tuple[str, ...]
    verified_at: datetime
    policy_anchors: tuple[tuple[str, str], ...]
    metadata_anchors: tuple[str, ...]
    source_anchors: tuple[tuple[str, str, str], ...]
    observed_schema: tuple[tuple[str, str], ...]
    observed_lineage: tuple[tuple[str, str], ...]
    observed_field_lineage_hash: str
    raw_sensitive_fields_released: int
    permission_exclusion_count: int
    suppressed_group_count: int
    integrity_hashes: tuple[tuple[str, str], ...]
    proves: tuple[str, ...]
    does_not_prove: tuple[str, ...]
    read_back_fingerprint: str
    receipt_hash: str

    def __post_init__(self) -> None:
        if self.status not in {"VERIFIED", "FAILED"}:
            raise ValueError("Unsupported verification status")
        if self.verified_at.tzinfo is None or self.verified_at.utcoffset() is None:
            raise ValueError("Receipt verification time must be timezone-aware")
        if min(
            self.raw_sensitive_fields_released,
            self.permission_exclusion_count,
            self.suppressed_group_count,
        ) < 0:
            raise ValueError("Receipt counts cannot be negative")
        for digest in (
            self.observed_field_lineage_hash,
            self.read_back_fingerprint,
            self.receipt_hash,
        ):
            if not _SHA256.fullmatch(digest):
                raise ValueError("Receipt hashes must be SHA-256")
        payload = {
            field.name: getattr(self, field.name)
            for field in fields(self)
            if field.name != "receipt_hash"
        }
        if canonical_sha256(payload) != self.receipt_hash:
            raise ValueError("Receipt hash does not match canonical content")


def verify_datahub_execution(
    *,
    analysis_id: str,
    read_back: Mapping[str, object],
    publication_request: Mapping[str, object],
    publication_receipt: Mapping[str, object],
    plan: AnalysisPlan,
    manifest: AnalysisManifest,
    attestation: RuntimeAttestation,
    result_approval: AnalyticsApproval,
    metadata_failures: tuple[str, ...] = (),
    now: datetime | None = None,
) -> VerifiedDataHubExecutionReceipt:
    """Verify only observed DataHub state; missing evidence never gets a fallback."""

    from reglineage.analytics.fixtures import (
        ANALYTICS_FLOW_URN,
        ANALYTICS_JOB_URN,
        COHORT_OUTPUT_URN,
        INPUT_URNS,
    )

    failures = list(metadata_failures)
    if read_back.get("dataflow_urn") != ANALYTICS_FLOW_URN:
        failures.append("DATAFLOW_MISSING")
    if read_back.get("datajob_urn") != ANALYTICS_JOB_URN:
        failures.append("DATAJOB_MISSING")
    if read_back.get("output_dataset_urn") != COHORT_OUTPUT_URN:
        failures.append("OUTPUT_DATASET_MISSING")

    document = read_back.get("document")
    custom: Mapping[str, object] = {}
    if not isinstance(document, Mapping):
        failures.append("CONTEXT_DOCUMENT_UNREADABLE")
    else:
        value = document.get("custom_properties")
        if isinstance(value, Mapping):
            custom = value
        else:
            failures.append("POLICY_ANCHORS_MISSING")

    observed_names = tuple(str(item) for item in read_back.get("output_schema", ()))
    observed_types = tuple(
        (str(name), str(kind))
        for name, kind in read_back.get("output_schema_types", ())
    )
    expected_types = tuple(
        (field, output_type(field)) for field in plan.approved_output_schema
    )
    if observed_names != plan.approved_output_schema:
        failures.append("OUTPUT_SCHEMA_DRIFT")
    if observed_types != expected_types:
        failures.append("OUTPUT_SCHEMA_TYPE_DRIFT")

    expected_lineage = tuple(
        sorted(
            (
                *((urn, ANALYTICS_JOB_URN) for urn in INPUT_URNS),
                (ANALYTICS_JOB_URN, COHORT_OUTPUT_URN),
            )
        )
    )
    observed_lineage = tuple(sorted(tuple(item) for item in read_back.get("lineage", ())))
    if observed_lineage != expected_lineage:
        failures.append("DATASET_LINEAGE_DRIFT")
    if set(read_back.get("job_inlets", ())) != set(INPUT_URNS):
        failures.append("DATAJOB_INLETS_MISMATCH")
    if tuple(read_back.get("job_outlets", ())) != (COHORT_OUTPUT_URN,):
        failures.append("DATAJOB_OUTLETS_MISMATCH")

    observed_field_lineage = tuple(read_back.get("field_lineage", ()))
    expected_field_lineage = field_lineage_summary(build_field_lineage())
    field_lineage_hash = canonical_sha256(observed_field_lineage)
    if not observed_field_lineage:
        failures.append("FINE_GRAINED_LINEAGE_MISSING")
    elif field_lineage_hash != canonical_sha256(expected_field_lineage):
        failures.append("FINE_GRAINED_LINEAGE_DRIFT")

    source_anchors = tuple(
        (item.asset_urn, str(item.row_count), item.content_hash)
        for item in attestation.source_snapshots
    )
    policy_anchors = (
        ("policy_document_urn", plan.policy_evidence.policy_document_urn),
        ("policy_id", plan.policy_evidence.policy_id),
        ("policy_version", str(plan.policy_evidence.policy_version)),
        ("policy_contract_hash", plan.policy_evidence.policy_hash),
        (
            "policy_resolution_set_fingerprint",
            plan.policy_evidence.policy_resolution_set_fingerprint,
        ),
    )
    integrity = (
        ("approved_plan_hash", plan.plan_hash),
        ("metadata_evidence_hash", canonical_sha256(plan.metadata_snapshot_hashes)),
        ("manifest_hash", manifest.manifest_hash),
        ("attestation_hash", attestation.attestation_hash),
        ("result_approval_hash", result_approval.approval_hash),
        ("request_hash", str(publication_request.get("request_hash") or "")),
        ("source_gateway_identity", attestation.source_gateway_identity),
        ("source_snapshot_anchors", canonical_sha256(source_anchors)),
    )
    expected_custom = dict((*policy_anchors, *integrity))
    for name, expected in expected_custom.items():
        if str(custom.get(name) or "") != expected:
            failures.append(f"INTEGRITY_ANCHOR_MISMATCH:{name}")
    if str(custom.get("context_snapshot_hashes") or "") != ",".join(
        plan.context_snapshot_hashes
    ):
        failures.append("CONTEXT_SNAPSHOT_HASH_MISMATCH")

    forbidden = {"email", "identity_token", "tokenization_key", "raw_email"}
    released = len(forbidden.intersection(observed_names))
    if released:
        failures.append("RAW_SENSITIVE_FIELD_RELEASED")
    fingerprint = canonical_sha256(read_back)
    if fingerprint != str(publication_receipt.get("read_back_fingerprint") or ""):
        failures.append("READ_BACK_FINGERPRINT_CHANGED")

    failure_reasons = tuple(dict.fromkeys(failures))
    status = "FAILED" if failure_reasons else "VERIFIED"
    proves = (
        (
            "At verification time, fresh DataHub entity/aspect readback verified "
            "the published entities, approved Context Document, schema, lineage, "
            "and persistence of the execution-time source-anchor hash."
        ),
    ) if status == "VERIFIED" else (
        "Verification failed; this receipt makes no integrity claim.",
    )
    values = {
        "verification_id": (
            "verification:"
            + canonical_sha256((analysis_id, fingerprint, failure_reasons))[:16]
        ),
        "analysis_id": analysis_id,
        "document_urn": str(publication_receipt.get("document_urn") or ""),
        "status": status,
        "verification_basis": (
            "point-in-time DataHub entity/aspect readback",
            "canonical SHA-256 published-graph comparison",
            "persistence of the execution-time source-anchor hash",
        ),
        "failure_reasons": failure_reasons,
        "verified_at": now or datetime.now(timezone.utc),
        "policy_anchors": policy_anchors,
        "metadata_anchors": plan.metadata_snapshot_hashes,
        "source_anchors": source_anchors,
        "observed_schema": observed_types,
        "observed_lineage": observed_lineage,
        "observed_field_lineage_hash": field_lineage_hash,
        "raw_sensitive_fields_released": released,
        "permission_exclusion_count": attestation.permission_exclusion_count,
        "suppressed_group_count": attestation.suppressed_group_count,
        "integrity_hashes": integrity,
        "proves": proves,
        "does_not_prove": (
            "legal compliance or legal advice",
            "reviewer identity or non-repudiation",
            "source-data correctness or completeness",
            "current or post-execution source-table contents; verification did not "
            "reread source tables",
        ),
        "read_back_fingerprint": fingerprint,
    }
    return VerifiedDataHubExecutionReceipt(
        **values, receipt_hash=canonical_sha256(values)
    )
