"""Approved, metadata-only Context Documents for the hosted synthetic demo."""

from __future__ import annotations

from reglineage.analytics.fixtures import INPUT_URNS
from reglineage.canonical import sha256_text

DATA_USE_POLICY_DOCUMENT_URN = (
    "urn:li:document:reglineage_probe_fitness_data_use_policy"
)
REGULATORY_IMPACT_DOCUMENT_URN = (
    "urn:li:document:reglineage_probe_delete_act_impact_reference"
)


def build_approved_context_documents() -> dict[str, dict[str, object]]:
    policy_text = (
        "Approved synthetic data-use policy for California fitness-product "
        "improvement. Direct identifiers require tokenized linkage, biometrics "
        "remain secure-compute-only, outputs are aggregate-only, and advertising, "
        "eligibility, ranking, and individual targeting are prohibited."
    )
    regulatory_text = (
        "Human-approved technical potential-impact reference for the California "
        "Delete Act demo. It is not legal advice and does not authorize analytics."
    )
    common = {
        "status": "PUBLISHED",
        "show_in_global_context": True,
        "related_asset_urns": INPUT_URNS,
    }
    return {
        DATA_USE_POLICY_DOCUMENT_URN: {
            **common,
            "type": "document",
            "title": "California fitness week two abandonment data use policy",
            "text": policy_text,
            "custom_properties": {
                "reglineage_context_kind": "DATA_USE_POLICY",
                "reglineage_approval_status": "APPROVED",
                "reglineage_jurisdiction": "US-CA",
                "reglineage_effective_at": "2026-01-01T00:00:00+00:00",
                "reglineage_expires_at": "2027-01-01T00:00:00+00:00",
                "reglineage_artifact_hash": sha256_text(policy_text),
                "synthetic_demo": "true",
            },
        },
        REGULATORY_IMPACT_DOCUMENT_URN: {
            **common,
            "type": "document",
            "title": (
                "California fitness week two abandonment privacy "
                "regulatory impact approved reference"
            ),
            "text": regulatory_text,
            "custom_properties": {
                "reglineage_context_kind": "REGULATORY_IMPACT",
                "reglineage_approval_status": "APPROVED",
                "reglineage_jurisdiction": "US-CA",
                "reglineage_effective_at": "2026-01-01T00:00:00+00:00",
                "reglineage_expires_at": "2027-01-01T00:00:00+00:00",
                "reglineage_artifact_hash": sha256_text(regulatory_text),
                "reglineage_source_hash": (
                    "bc9c39b2b0d70abbeda23fa5c3edeee21024612ccbbccb8532821699a1bd8ec7"
                ),
                "not_legal_advice": "true",
                "synthetic_demo": "true",
            },
        },
    }
