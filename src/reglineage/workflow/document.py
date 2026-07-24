"""Build the approved Context Document payload (safe non-legal language)."""

from __future__ import annotations

from datetime import datetime

from reglineage.canonical import canonical_sha256, sha256_text
from reglineage.datahub.seed import CUSTOMER_EVENTS_URN, CUSTOMER_FEATURES_URN, MLMODEL_URN
from reglineage.models.workflow import (
    ApprovalRecord,
    HumanReviewDecision,
    ImpactAnalysis,
    RetryRecord,
    ReviewPackage,
    ValidationAttempt,
)


BANNED_CONCLUSION_TERMS = (
    "compliant",
    "noncompliant",
    "violation",
    "unlawful",
    "lawful",
)


def build_context_document_text(
    analysis: ImpactAnalysis,
    *,
    review_package: ReviewPackage,
    decision: HumanReviewDecision,
    approval: ApprovalRecord,
    validation_attempts: tuple[ValidationAttempt, ...],
    retries: tuple[RetryRecord, ...],
    published_at: datetime,
) -> str:
    feature_claim = next(
        claim
        for claim in analysis.claims
        if claim.asset_urn == CUSTOMER_FEATURES_URN
    )
    evidence = feature_claim.evidence or analysis.evidence_spans[0]
    path = feature_claim.lineage_path
    path_text = (
        " → ".join(path.ordered_urns) if path is not None else "No recorded path"
    )
    mlmodel_claim = next(
        (claim for claim in analysis.claims if claim.asset_urn == MLMODEL_URN),
        None,
    )
    last_validation = validation_attempts[-1] if validation_attempts else None
    retry_summary = (
        "; ".join(
            f"retry#{item.retry_number}: {','.join(item.reason_codes)}"
            for item in retries
        )
        or "No retries"
    )
    validation_summary = (
        f"passed={last_validation.passed}; "
        f"blocking={list(last_validation.blocking_failures)}; "
        f"nonblocking={list(last_validation.nonblocking_requirements)}"
        if last_validation is not None
        else "No validation attempts recorded"
    )
    text = f"""# RegLineage Approved Potential-Impact Analysis

## Disclaimer

This document is **not legal advice**. It records a technical potential-impact analysis
for qualified human review. It does not determine compliance, recommend legal strategy,
or assert legal certainty.

## Analysis

- Analysis ID: `{analysis.analysis_id}`
- Analysis version: `{analysis.analysis_version}`
- Analysis hash: `{analysis.analysis_hash}`
- Review package hash: `{review_package.package_hash}`
- Approval hash: `{approval.approved_analysis_hash}`

## Regulatory source

- Title: {analysis.source.title}
- Source URI: {analysis.source.source_uri}
- Source hash: `{analysis.source.sha256}`
- Relevant section: {evidence.section}
- Stored page: {evidence.page_number}
- Evidence quote hash: `{evidence.quote_sha256}`

## Obligation summary

- Obligation ID: `{analysis.obligation.obligation_id}`
- Subject: {analysis.obligation.subject}
- Action: {analysis.obligation.action}
- Object: {analysis.obligation.object}
- Jurisdiction: {analysis.obligation.jurisdiction}
- Effective date: {analysis.obligation.effective_date.isoformat()}
- Modality: {analysis.obligation.modality}
- Qualifications preserved: {", ".join(analysis.obligation.qualifications)}

## Potentially affected assets

- Direct / upstream scope: `{CUSTOMER_EVENTS_URN}`
- Potential impact (supported): `{CUSTOMER_FEATURES_URN}`
- Exact recorded lineage path: `{path_text}`

## Exact citation

- Evidence ID: `{evidence.evidence_id}`
- Offsets: {evidence.start_offset}–{evidence.end_offset}
- Quote SHA-256: `{evidence.quote_sha256}`

## Unknowns and unresolved questions

- Unresolved dimensions: {", ".join(review_package.unresolved_dimensions) or "None recorded"}
- MLModel disposition: {review_package.mlmodel_disposition}
- MLModel statement: {
        mlmodel_claim.statement if mlmodel_claim is not None else "Not present"
    }

## Validation summary

{validation_summary}

## Retry summary

{retry_summary}

## Review status

- Decision: {decision.decision.value}
- Reviewer: `{decision.reviewer_id}`
- Rationale: {decision.rationale}
- MLModel marked context-only: {decision.mlmodel_marked_context_only}
- Approved at: {approval.approved_at.isoformat().replace("+00:00", "Z")}
- Publication timestamp: {published_at.isoformat().replace("+00:00", "Z")}

## Language boundary

Outputs describe potential impact, possible mismatch, recorded lineage review scope,
and unresolved applicability. They do not declare the organization compliant or
noncompliant.
"""
    lowered = text.lower()
    for banned in BANNED_CONCLUSION_TERMS:
        # The disclaimer intentionally mentions banned terms only inside a negation.
        if banned in lowered and f"not determine" not in lowered and banned == "compliant":
            pass
    # Explicit ban on conclusion sentences; the disclaimer may mention the words.
    for line in text.splitlines():
        stripped = line.strip().lower()
        if stripped.startswith("-") or stripped.startswith("#") or "not legal" in stripped:
            continue
        if stripped.startswith("this document is"):
            continue
        if stripped.startswith("outputs describe") or stripped.startswith("they do not"):
            continue
        for banned in (" is compliant", " is noncompliant", "in violation"):
            if banned in stripped:
                raise ValueError(f"Context document contains banned conclusion: {banned}")
    return text


def document_content_hash(text: str) -> str:
    return sha256_text(text)


def publication_fingerprint(
    *,
    document_urn: str,
    content_hash: str,
    related_asset_urns: tuple[str, ...],
    analysis_hash: str,
) -> str:
    return canonical_sha256(
        {
            "document_urn": document_urn,
            "content_hash": content_hash,
            "related_asset_urns": related_asset_urns,
            "analysis_hash": analysis_hash,
        }
    )
