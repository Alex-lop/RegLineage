"""Deterministic deliberately flawed draft builder. No LLM involvement."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Sequence
from uuid import uuid4

from reglineage.canonical import canonical_sha256
from reglineage.config import Settings
from reglineage.datahub.gateway import DataHubGateway
from reglineage.datahub.seed import (
    CUSTOMER_EVENTS_URN,
    CUSTOMER_FEATURES_URN,
    DASHBOARD_URN,
    DEMO_ASSET_URNS,
    JOB_URN,
    MLMODEL_URN,
)
from reglineage.ingestion import (
    extract_7613_b_1,
    load_obligation,
    load_source_manifest,
    verify_source,
)
from reglineage.matching import match_assets
from reglineage.models import (
    CandidateImpact,
    CandidateStatus,
    EvidenceSpan,
    LineageEdge,
    LineagePath,
)
from reglineage.models.workflow import (
    AnalysisState,
    ClaimKind,
    ImpactAnalysis,
    ImpactClaim,
)
from reglineage.workflow.hashing import compute_analysis_hash, validator_manifest_hash


SCHEMA_VERSION = "1.0"
ANALYSIS_ID_PREFIX = "reglineage_probe_analysis_"


def _path(
    urns: tuple[str, ...],
    edges: tuple[LineageEdge, ...],
    *,
    max_depth: int,
    now: datetime,
) -> LineagePath:
    return LineagePath(
        ordered_urns=urns,
        ordered_edges=edges,
        start_urn=urns[0],
        end_urn=urns[-1],
        max_depth_used=max_depth,
        snapshot_time=now,
        snapshot_fingerprint=canonical_sha256(
            {
                "urns": urns,
                "edges": [
                    {
                        "upstream": edge.upstream_urn,
                        "downstream": edge.downstream_urn,
                        "relationship_type": edge.relationship_type,
                        "source": edge.source,
                    }
                    for edge in edges
                ],
            }
        ),
    )


def _wrong_page_evidence(correct: EvidenceSpan) -> EvidenceSpan:
    return replace(correct, page_number=10)


def _fabricated_shortcut(now: datetime) -> LineagePath:
    edge = LineageEdge(
        CUSTOMER_EVENTS_URN,
        CUSTOMER_FEATURES_URN,
        "DATASET_TO_DATASET",
        "claimed",
        now,
    )
    return _path(
        (CUSTOMER_EVENTS_URN, CUSTOMER_FEATURES_URN),
        (edge,),
        max_depth=2,
        now=now,
    )


def _claim_for_candidate(
    candidate: CandidateImpact,
    *,
    evidence: EvidenceSpan | None,
    lineage_path: LineagePath | None,
) -> ImpactClaim:
    if candidate.status == CandidateStatus.CONTEXT_ONLY:
        kind = ClaimKind.CONTEXT_ONLY
        statement = (
            f"Asset {candidate.asset_urn} is related context only. "
            "No Dataset-to-MLModel lineage edge is recorded. "
            "Applicability remains unresolved and requires qualified human review."
        )
    elif candidate.status == CandidateStatus.UNKNOWN_REQUIRES_REVIEW:
        kind = ClaimKind.UNRESOLVED
        statement = (
            f"Recorded metadata for {candidate.asset_urn} is incomplete. "
            "Unknown dimensions are preserved. Potential impact cannot be resolved "
            "from available context and requires qualified human review."
        )
    elif candidate.status in (
        CandidateStatus.MATCHED_DIRECT,
        CandidateStatus.MATCHED_DOWNSTREAM,
    ):
        kind = ClaimKind.POTENTIAL_IMPACT
        statement = (
            f"Potential impact on {candidate.asset_urn}. "
            "Recorded lineage indicates downstream review scope. "
            "This is not a compliance determination."
        )
    else:
        kind = ClaimKind.UNRESOLVED
        statement = (
            f"Asset {candidate.asset_urn} is outside the current potential-impact "
            "mapping and remains unresolved."
        )

    return ImpactClaim(
        claim_id=f"claim_{candidate.candidate_id}",
        asset_urn=candidate.asset_urn,
        claim_kind=kind,
        statement=statement,
        evidence=evidence,
        lineage_path=lineage_path,
        candidate_status=candidate.status,
        unresolved_dimensions=candidate.unresolved_dimensions,
    )


def build_flawed_draft(
    gateway: DataHubGateway,
    settings: Settings,
    *,
    analysis_id: str | None = None,
    now: datetime | None = None,
) -> ImpactAnalysis:
    """Build a deterministic draft containing known citation and path defects."""

    clock = now or datetime.now(timezone.utc)
    source = load_source_manifest(
        settings.project_root / "fixtures/phase1a/cppa_source_manifest.json"
    )
    obligation = load_obligation(
        settings.project_root / "fixtures/phase1a/obligation_7613_b_1.json"
    )
    source_path = verify_source(source, settings)
    correct_evidence = extract_7613_b_1(source, source_path)
    flawed_evidence = _wrong_page_evidence(correct_evidence)

    assets = [gateway.get_asset(urn) for urn in DEMO_ASSET_URNS]
    paths = {
        urn: path
        for urn in (JOB_URN, CUSTOMER_FEATURES_URN, DASHBOARD_URN)
        if (
            path := gateway.get_lineage_path(CUSTOMER_EVENTS_URN, urn, max_depth=3)
        )
        is not None
    }
    candidates = match_assets(
        obligation,
        source,
        assets,
        paths,
        as_of_date=source.effective_date,
    )

    shortcut = _fabricated_shortcut(clock)
    claims: list[ImpactClaim] = []
    for candidate in candidates:
        if candidate.asset_urn == CUSTOMER_FEATURES_URN:
            claims.append(
                _claim_for_candidate(
                    candidate,
                    evidence=flawed_evidence,
                    lineage_path=shortcut,
                )
            )
        elif candidate.asset_urn == MLMODEL_URN:
            claims.append(
                _claim_for_candidate(
                    candidate,
                    evidence=None,
                    lineage_path=None,
                )
            )
        elif candidate.asset_urn in (CUSTOMER_EVENTS_URN, JOB_URN):
            claims.append(
                _claim_for_candidate(
                    candidate,
                    evidence=flawed_evidence,
                    lineage_path=paths.get(candidate.asset_urn)
                    or _path((candidate.asset_urn,), tuple(), max_depth=0, now=clock),
                )
            )
        else:
            claims.append(
                _claim_for_candidate(
                    candidate,
                    evidence=None,
                    lineage_path=paths.get(candidate.asset_urn),
                )
            )

    analysis_id = analysis_id or f"{ANALYSIS_ID_PREFIX}{uuid4().hex[:12]}"
    analysis_version = 1
    claims_tuple = tuple(claims)
    analysis_hash = compute_analysis_hash(
        analysis_id=analysis_id,
        analysis_version=analysis_version,
        source=source,
        obligation=obligation,
        evidence_spans=(flawed_evidence,),
        asset_snapshots=tuple(assets),
        candidate_impacts=candidates,
        claims=claims_tuple,
        schema_version=SCHEMA_VERSION,
    )
    return ImpactAnalysis(
        analysis_id=analysis_id,
        analysis_version=analysis_version,
        state=AnalysisState.DRAFT,
        source=source,
        obligation=obligation,
        evidence_spans=(flawed_evidence,),
        asset_snapshots=tuple(assets),
        candidate_impacts=candidates,
        claims=claims_tuple,
        schema_version=SCHEMA_VERSION,
        created_at=clock,
        updated_at=clock,
        analysis_hash=analysis_hash,
        validator_manifest_hash=validator_manifest_hash(),
    )


def supported_feature_claim_ids(claims: Sequence[ImpactClaim]) -> tuple[str, ...]:
    return tuple(
        claim.claim_id
        for claim in claims
        if claim.asset_urn == CUSTOMER_FEATURES_URN
        and claim.claim_kind == ClaimKind.POTENTIAL_IMPACT
    )
