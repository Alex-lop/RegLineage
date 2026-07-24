"""Canonical hashing for analysis approval binding."""

from __future__ import annotations

from typing import Sequence

from reglineage.canonical import canonical_sha256
from reglineage.models import (
    AssetSnapshot,
    CandidateImpact,
    EvidenceSpan,
    RegulatoryObligation,
    SourceManifest,
)
from reglineage.models.workflow import ImpactClaim


VALIDATOR_VERSIONS = (
    "citation_validator/1",
    "graph_path_validator/1",
    "analysis_validator/1",
)


def source_manifest_hash(source: SourceManifest) -> str:
    return canonical_sha256(source)


def evidence_spans_hash(spans: Sequence[EvidenceSpan]) -> str:
    return canonical_sha256(tuple(spans))


def lineage_paths_hash(claims: Sequence[ImpactClaim]) -> str:
    paths = tuple(
        claim.lineage_path for claim in claims if claim.lineage_path is not None
    )
    return canonical_sha256(paths)


def validator_manifest_hash() -> str:
    return canonical_sha256({"validators": VALIDATOR_VERSIONS})


def analysis_payload(
    *,
    analysis_id: str,
    analysis_version: int,
    source: SourceManifest,
    obligation: RegulatoryObligation,
    evidence_spans: Sequence[EvidenceSpan],
    asset_snapshots: Sequence[AssetSnapshot],
    candidate_impacts: Sequence[CandidateImpact],
    claims: Sequence[ImpactClaim],
    schema_version: str,
) -> dict[str, object]:
    """Stable fields included in the approval-bound analysis hash.

    Mutable presentation fields and publication timestamps are excluded.
    """

    return {
        "analysis_id": analysis_id,
        "analysis_version": analysis_version,
        "source_manifest_hash": source_manifest_hash(source),
        "obligation": obligation,
        "evidence_spans": tuple(evidence_spans),
        "asset_snapshots": tuple(
            {
                "urn": asset.urn,
                "asset_type": asset.asset_type,
                "name": asset.name,
                "owners": asset.owners,
                "domains": asset.domains,
                "glossary_terms": asset.glossary_terms,
                "structured_properties": dict(asset.structured_properties),
            }
            for asset in asset_snapshots
        ),
        "candidate_impacts": tuple(candidate_impacts),
        "claims": tuple(claims),
        "schema_version": schema_version,
        "validator_manifest_hash": validator_manifest_hash(),
    }


def compute_analysis_hash(
    *,
    analysis_id: str,
    analysis_version: int,
    source: SourceManifest,
    obligation: RegulatoryObligation,
    evidence_spans: Sequence[EvidenceSpan],
    asset_snapshots: Sequence[AssetSnapshot],
    candidate_impacts: Sequence[CandidateImpact],
    claims: Sequence[ImpactClaim],
    schema_version: str,
) -> str:
    return canonical_sha256(
        analysis_payload(
            analysis_id=analysis_id,
            analysis_version=analysis_version,
            source=source,
            obligation=obligation,
            evidence_spans=evidence_spans,
            asset_snapshots=asset_snapshots,
            candidate_impacts=candidate_impacts,
            claims=claims,
            schema_version=schema_version,
        )
    )
