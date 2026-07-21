"""Rule-based asset matching; no embeddings or model reasoning."""

from __future__ import annotations

from datetime import date
from typing import Mapping, Sequence

from reglineage.canonical import canonical_sha256
from reglineage.datahub.seed import (
    CONTAINS_INFERENCES_PROPERTY_URN,
    CONTAINS_PI_PROPERTY_URN,
    CUSTOMER_EVENTS_URN,
    CUSTOMER_FEATURES_URN,
    DASHBOARD_URN,
    DELETION_TERM_URN,
    INFERENCE_TERM_URN,
    JURISDICTION_PROPERTY_URN,
    JOB_URN,
    MLMODEL_URN,
    PI_TERM_URN,
)
from reglineage.models import (
    AssetSnapshot,
    CandidateImpact,
    CandidateStatus,
    LineagePath,
    RegulatoryObligation,
    SourceManifest,
)


_FINAL_STATUSES = frozenset({"final", "effective"})
_POLICY = {
    CUSTOMER_EVENTS_URN: ("direct_data", CandidateStatus.MATCHED_DIRECT),
    JOB_URN: ("direct_operation", CandidateStatus.MATCHED_DIRECT),
    CUSTOMER_FEATURES_URN: (
        "downstream_inference_data",
        CandidateStatus.MATCHED_DOWNSTREAM,
    ),
    DASHBOARD_URN: ("downstream_review_scope", CandidateStatus.MATCHED_DOWNSTREAM),
    MLMODEL_URN: ("related_model_context", CandidateStatus.CONTEXT_ONLY),
}
_RELEVANT_TERMS = frozenset({PI_TERM_URN, INFERENCE_TERM_URN, DELETION_TERM_URN})


def _candidate_id(obligation_id: str, asset_urn: str) -> str:
    return f"candidate_{canonical_sha256({'obligation': obligation_id, 'asset': asset_urn})[:16]}"


def match_assets(
    obligation: RegulatoryObligation,
    source: SourceManifest,
    assets: Sequence[AssetSnapshot],
    paths_by_asset: Mapping[str, LineagePath],
    *,
    as_of_date: date,
) -> tuple[CandidateImpact, ...]:
    results: list[CandidateImpact] = []
    for asset in assets:
        scope, intended_status = _POLICY.get(
            asset.urn, ("outside_demo_mapping", CandidateStatus.EXCLUDED)
        )
        rule_hits: list[str] = []
        unresolved: list[str] = []
        status = intended_status
        path = paths_by_asset.get(asset.urn)

        if source.legislative_status not in _FINAL_STATUSES:
            status = CandidateStatus.EXCLUDED
            rule_hits.append("excluded:legislative_status_not_final")
        else:
            rule_hits.append("legislative_status:final")

        if as_of_date < obligation.effective_date:
            status = CandidateStatus.EXCLUDED
            rule_hits.append("excluded:before_effective_date")
        else:
            rule_hits.append("effective_date:active")

        jurisdiction = asset.structured_properties.get(JURISDICTION_PROPERTY_URN)
        if jurisdiction is None or str(jurisdiction).lower() == "unknown":
            unresolved.append("jurisdiction")
        elif jurisdiction != obligation.jurisdiction:
            status = CandidateStatus.EXCLUDED
            rule_hits.append("excluded:jurisdiction_mismatch")
        else:
            rule_hits.append("jurisdiction:match")

        overlapping_terms = sorted(_RELEVANT_TERMS.intersection(asset.glossary_terms))
        if overlapping_terms:
            rule_hits.extend(f"glossary_term:{term}" for term in overlapping_terms)
        else:
            unresolved.append("glossary_terms")

        contains_pi = asset.structured_properties.get(CONTAINS_PI_PROPERTY_URN)
        if contains_pi == "true":
            rule_hits.append("classification:contains_consumer_pi")
        elif contains_pi is None or contains_pi == "unknown":
            unresolved.append("contains_consumer_pi")
        else:
            status = CandidateStatus.EXCLUDED
            rule_hits.append("excluded:no_consumer_pi")

        if asset.urn == CUSTOMER_FEATURES_URN:
            contains_inferences = asset.structured_properties.get(
                CONTAINS_INFERENCES_PROPERTY_URN
            )
            if contains_inferences == "true":
                rule_hits.append("classification:contains_inferences")
            elif contains_inferences is None or contains_inferences == "unknown":
                unresolved.append("contains_inferences")
            else:
                status = CandidateStatus.EXCLUDED
                rule_hits.append("excluded:no_inferences")

        if intended_status == CandidateStatus.MATCHED_DOWNSTREAM:
            if path is None:
                unresolved.append("recorded_lineage")
            else:
                rule_hits.append("lineage:recorded_path")
        if intended_status == CandidateStatus.MATCHED_DIRECT:
            rule_hits.append("policy_mapping:direct")
        elif intended_status == CandidateStatus.CONTEXT_ONLY:
            rule_hits.append("policy_mapping:context_only")

        if status != CandidateStatus.EXCLUDED and unresolved:
            if intended_status == CandidateStatus.CONTEXT_ONLY:
                status = CandidateStatus.CONTEXT_ONLY
            else:
                status = CandidateStatus.UNKNOWN_REQUIRES_REVIEW

        results.append(
            CandidateImpact(
                candidate_id=_candidate_id(obligation.obligation_id, asset.urn),
                obligation_id=obligation.obligation_id,
                asset_urn=asset.urn,
                impact_scope=scope,
                rule_hits=tuple(rule_hits),
                unresolved_dimensions=tuple(sorted(set(unresolved))),
                lineage_path=path,
                evidence_ids=obligation.source_evidence_ids,
                status=status,
            )
        )
    return tuple(results)
