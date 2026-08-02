"""Safe Phase 2C publication payload boundary; no DataHub mutation occurs here."""

from __future__ import annotations

from dataclasses import dataclass

from reglineage.analytics.execution_models import ResultReviewPackage, RuntimeAttestation
from reglineage.analytics.models import AnalysisManifest
from reglineage.canonical import canonical_sha256


@dataclass(frozen=True, slots=True)
class AnalyticsPublicationPayload:
    title: str
    summary: str
    related_asset_urns: tuple[str, ...]
    manifest_hash: str
    attestation_hash: str
    review_package_hash: str
    custom_properties: tuple[tuple[str, str], ...]
    payload_hash: str


def build_publication_payload(
    manifest: AnalysisManifest,
    attestation: RuntimeAttestation,
    review_package: ResultReviewPackage,
) -> AnalyticsPublicationPayload:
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
        "title": "Governed fitness week-two abandonment analysis",
        "summary": (
            "Human-reviewed cohort product analytics with policy-gated inputs, "
            "HMAC-tokenized linkage, secure biometric derivation, and small-cell "
            "suppression."
        ),
        "related_asset_urns": related,
        "manifest_hash": manifest.manifest_hash,
        "attestation_hash": attestation.attestation_hash,
        "review_package_hash": review_package.package_hash,
        "custom_properties": (
            ("approved_plan_hash", manifest.approved_plan_hash),
            ("compiled_query_hash", manifest.query_hash),
            ("aggregate_output_hash", attestation.output_hash),
            ("result_state", "AWAITING_HUMAN_REVIEW"),
            ("expiration", manifest.expires_at.isoformat()),
        ),
    }
    return AnalyticsPublicationPayload(
        **values, payload_hash=canonical_sha256(values)
    )
