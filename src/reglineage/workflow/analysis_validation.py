"""Unified analysis validation composing citation and graph validators."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from reglineage.config import Settings
from reglineage.datahub.gateway import DataHubGateway
from reglineage.datahub.seed import CUSTOMER_FEATURES_URN, MLMODEL_URN
from reglineage.ingestion import extract_7613_b_1, verify_source
from reglineage.ingestion.pdf_evidence import extract_page_text
from reglineage.models.workflow import (
    ClaimKind,
    ImpactAnalysis,
    ValidationAttempt,
)
from reglineage.validation import validate_citation, validate_graph_path
from reglineage.workflow.hashing import VALIDATOR_VERSIONS


MAX_LINEAGE_DEPTH = 3
CITATION_BLOCKING = frozenset(
    {
        "SOURCE_ID_MISMATCH",
        "SOURCE_HASH_MISMATCH",
        "PAGE_MISMATCH",
        "SECTION_MISMATCH",
        "QUOTE_MISMATCH",
        "QUOTE_HASH_INVALID",
        "QUOTE_HASH_MISMATCH",
        "OFFSET_RANGE_INVALID",
        "OFFSET_TEXT_MISMATCH",
        "EXTRACTOR_VERSION_MISSING",
    }
)
GRAPH_BLOCKING = frozenset(
    {
        "START_MISMATCH",
        "END_MISMATCH",
        "EDGE_COUNT_MISMATCH",
        "MAX_DEPTH_EXCEEDED",
        "DUPLICATE_EDGE",
        "DUPLICATE_NODE",
        "DISCONTINUOUS_EDGE",
        "EDGE_NOT_FOUND",
        "SHORTCUT_INFERRED",
    }
)


@dataclass(frozen=True, slots=True)
class AnalysisValidationResult:
    attempt: ValidationAttempt
    blocking_failures: tuple[str, ...]
    nonblocking_requirements: tuple[str, ...]
    retry_permitted: bool


def load_correct_evidence(settings: Settings, analysis: ImpactAnalysis):
    source_path = verify_source(analysis.source, settings)
    return extract_7613_b_1(analysis.source, source_path)


def validate_analysis(
    analysis: ImpactAnalysis,
    gateway: DataHubGateway,
    settings: Settings,
    *,
    attempt_number: int = 1,
    max_retries: int = 1,
) -> AnalysisValidationResult:
    source_path = verify_source(analysis.source, settings)
    expected = load_correct_evidence(settings, analysis)
    page_text = extract_page_text(source_path, expected.page_number)

    claimed_evidence = None
    for claim in analysis.claims:
        if claim.evidence is not None:
            claimed_evidence = claim.evidence
            break
    if claimed_evidence is None:
        claimed_evidence = analysis.evidence_spans[0]

    blocking: list[str] = []
    nonblocking: list[str] = []
    checked: list[str] = []

    citation = validate_citation(
        claimed_evidence,
        expected,
        analysis.source,
        page_text,
    )
    checked.append("citation")
    for code in citation.failure_codes:
        if code in CITATION_BLOCKING:
            blocking.append(code)
        else:
            nonblocking.append(code)

    for claim in analysis.claims:
        checked.append(claim.claim_id)
        if claim.claim_kind == ClaimKind.CONTEXT_ONLY:
            if claim.asset_urn == MLMODEL_URN:
                nonblocking.append("MLMODEL_CONTEXT_ONLY")
            if claim.lineage_path is not None:
                blocking.append("CONTEXT_ONLY_LINEAGE_CLAIMED")
            continue
        if claim.claim_kind == ClaimKind.UNRESOLVED:
            nonblocking.append(f"UNRESOLVED:{claim.asset_urn}")
            continue
        if claim.lineage_path is not None and len(claim.lineage_path.ordered_edges) > 0:
            graph = validate_graph_path(
                claim.lineage_path,
                gateway,
                max_depth=MAX_LINEAGE_DEPTH,
            )
            checked.append(f"graph:{claim.claim_id}")
            for code in graph.failure_codes:
                if code == "UNKNOWN_COVERAGE":
                    nonblocking.append(code)
                elif code in GRAPH_BLOCKING:
                    blocking.append(code)
                else:
                    nonblocking.append(code)
            # Feature-dataset potential impact specifically requires a verified path.
            if (
                claim.asset_urn == CUSTOMER_FEATURES_URN
                and claim.claim_kind == ClaimKind.POTENTIAL_IMPACT
                and not graph.passed
            ):
                for code in graph.failure_codes:
                    if code not in blocking and code != "UNKNOWN_COVERAGE":
                        blocking.append(code)

        for dimension in claim.unresolved_dimensions:
            nonblocking.append(f"UNRESOLVED_DIMENSION:{dimension}")

    blocking_unique = tuple(dict.fromkeys(blocking))
    nonblocking_unique = tuple(dict.fromkeys(nonblocking))
    passed = not blocking_unique
    retries_used = max(0, attempt_number - 1)
    retry_permitted = (not passed) and retries_used < max_retries

    attempt = ValidationAttempt(
        attempt_id=f"validation_{uuid4().hex[:12]}",
        analysis_id=analysis.analysis_id,
        analysis_version=analysis.analysis_version,
        attempt_number=attempt_number,
        passed=passed,
        blocking_failures=blocking_unique,
        nonblocking_requirements=nonblocking_unique,
        checked_claims=tuple(dict.fromkeys(checked)),
        validator_versions=VALIDATOR_VERSIONS,
        analysis_hash_before=analysis.analysis_hash,
        analysis_hash_after=analysis.analysis_hash,
        retry_permitted=retry_permitted,
        created_at=datetime.now(timezone.utc),
    )
    return AnalysisValidationResult(
        attempt=attempt,
        blocking_failures=blocking_unique,
        nonblocking_requirements=nonblocking_unique,
        retry_permitted=retry_permitted,
    )
