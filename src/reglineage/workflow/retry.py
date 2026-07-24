"""One bounded deterministic retry that repairs only known failure fields."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4

from reglineage.config import Settings
from reglineage.datahub.gateway import DataHubGateway
from reglineage.datahub.seed import CUSTOMER_EVENTS_URN, CUSTOMER_FEATURES_URN
from reglineage.models.workflow import ImpactAnalysis, ImpactClaim, RetryRecord
from reglineage.workflow.analysis_validation import load_correct_evidence
from reglineage.workflow.hashing import compute_analysis_hash


MAX_RETRIES = 1


class RetryBoundExceeded(RuntimeError):
    """Raised when a second retry is requested for the demonstration workflow."""


def apply_bounded_retry(
    analysis: ImpactAnalysis,
    gateway: DataHubGateway,
    settings: Settings,
    *,
    reason_codes: tuple[str, ...],
    retry_number: int = 1,
    now: datetime | None = None,
) -> tuple[ImpactAnalysis, RetryRecord]:
    if retry_number > MAX_RETRIES:
        raise RetryBoundExceeded(
            f"Maximum of {MAX_RETRIES} deterministic retry allowed; got {retry_number}"
        )

    clock = now or datetime.now(timezone.utc)
    original_values: list[tuple[str, str]] = []
    corrected_values: list[tuple[str, str]] = []

    correct_evidence = load_correct_evidence(settings, analysis)
    repaired_claims: list[ImpactClaim] = []
    for claim in analysis.claims:
        evidence = claim.evidence
        lineage_path = claim.lineage_path

        if evidence is not None and (
            "PAGE_MISMATCH" in reason_codes
            or evidence.page_number != correct_evidence.page_number
        ):
            original_values.append(
                (f"{claim.claim_id}.evidence.page_number", str(evidence.page_number))
            )
            evidence = correct_evidence
            corrected_values.append(
                (
                    f"{claim.claim_id}.evidence.page_number",
                    str(correct_evidence.page_number),
                )
            )

        if (
            claim.asset_urn == CUSTOMER_FEATURES_URN
            and lineage_path is not None
            and (
                "EDGE_NOT_FOUND" in reason_codes
                or "SHORTCUT_INFERRED" in reason_codes
                or len(lineage_path.ordered_edges) < 2
            )
        ):
            original_values.append(
                (
                    f"{claim.claim_id}.lineage_path",
                    "→".join(lineage_path.ordered_urns),
                )
            )
            repaired_path = gateway.get_lineage_path(
                CUSTOMER_EVENTS_URN,
                CUSTOMER_FEATURES_URN,
                max_depth=2,
            )
            if repaired_path is None:
                raise RuntimeError(
                    "Retry could not retrieve the verified customer_features path"
                )
            lineage_path = repaired_path
            corrected_values.append(
                (
                    f"{claim.claim_id}.lineage_path",
                    "→".join(repaired_path.ordered_urns),
                )
            )

        repaired_claims.append(
            replace(claim, evidence=evidence, lineage_path=lineage_path)
        )

    claims_tuple = tuple(repaired_claims)
    evidence_spans = (correct_evidence,)
    analysis_hash = compute_analysis_hash(
        analysis_id=analysis.analysis_id,
        analysis_version=analysis.analysis_version,
        source=analysis.source,
        obligation=analysis.obligation,
        evidence_spans=evidence_spans,
        asset_snapshots=analysis.asset_snapshots,
        candidate_impacts=analysis.candidate_impacts,
        claims=claims_tuple,
        schema_version=analysis.schema_version,
    )
    repaired = replace(
        analysis,
        evidence_spans=evidence_spans,
        claims=claims_tuple,
        analysis_hash=analysis_hash,
        updated_at=clock,
    )
    record = RetryRecord(
        retry_id=f"retry_{uuid4().hex[:12]}",
        analysis_id=analysis.analysis_id,
        analysis_version=analysis.analysis_version,
        retry_number=retry_number,
        reason_codes=reason_codes,
        original_values=tuple(original_values),
        corrected_values=tuple(corrected_values),
        created_at=clock,
    )
    return repaired, record
