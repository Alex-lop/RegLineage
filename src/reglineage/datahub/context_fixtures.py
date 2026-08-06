"""Canonical approved Context Documents for the deterministic demo."""

from __future__ import annotations

from reglineage.analytics.fixtures import (
    INPUT_URNS,
    PURPOSE,
    build_requested_fields,
)
from reglineage.analytics.policy_contract import (
    DataUsePolicyContract,
    PolicyStatus,
    RegulatoryDisposition,
    RegulatoryEvidenceReference,
    ReviewerRequirement,
    snapshot_context_document,
    with_policy_hash,
)
from reglineage.canonical import canonical_json, sha256_text

DATA_USE_POLICY_DOCUMENT_URN = (
    "urn:li:document:reglineage_probe_fitness_data_use_policy"
)
REGULATORY_IMPACT_DOCUMENT_URN = (
    "urn:li:document:reglineage_probe_delete_act_impact_reference"
)
REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"


def build_approved_context_documents() -> dict[str, dict[str, object]]:
    regulatory_text = (
        "Human-approved technical potential-impact reference for the California "
        "Delete Act demo. It is not legal advice and does not authorize analytics."
    )
    regulatory = {
        "type": "document",
        "title": (
            "California fitness week two abandonment privacy regulatory impact "
            "approved reference"
        ),
        "text": regulatory_text,
        "status": "PUBLISHED",
        "show_in_global_context": True,
        "related_asset_urns": INPUT_URNS,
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
            "reglineage_regulatory_disposition": (
                RegulatoryDisposition.NO_ADDITIONAL_RESTRICTION.value
            ),
            "not_legal_advice": "true",
            "synthetic_demo": "true",
        },
    }
    regulatory_snapshot = snapshot_context_document(
        REGULATORY_IMPACT_DOCUMENT_URN, regulatory
    )
    contract = with_policy_hash(
        DataUsePolicyContract,
        schema_version="1.0",
        policy_id="reglineage-fitness-product-improvement",
        version=1,
        status=PolicyStatus.ACTIVE,
        effective_at=regulatory_snapshot.effective_at,
        expires_at=regulatory_snapshot.expires_at,
        jurisdiction="US-CA",
        authorized_purposes=(PURPOSE,),
        covered_dataset_urns=INPUT_URNS,
        allowed_output_classes=("AGGREGATE_ONLY",),
        allowed_fields=tuple(sorted(item.identity for item in build_requested_fields())),
        allowed_dimensions=(
            "plan_difficulty",
            "workout_frequency_band",
            "subscription_tier",
            "recovery_trend_band",
        ),
        prohibited_fields=(
            "customer_level",
            "email_output",
            "raw_biometric_output",
        ),
        prohibited_dimensions=("age_band", "coarse_region"),
        minimum_cohort_size=20,
        plan_review=ReviewerRequirement("privacy_owner", (REVIEWER,)),
        result_review=ReviewerRequirement("privacy_owner", (REVIEWER,)),
        regulatory_evidence=(
            RegulatoryEvidenceReference(
                REGULATORY_IMPACT_DOCUMENT_URN,
                regulatory_snapshot.snapshot_hash,
            ),
        ),
    )
    policy_text = canonical_json(contract)
    policy = {
        "type": "document",
        "title": "California fitness week two abandonment data use policy",
        "text": policy_text,
        "status": "PUBLISHED",
        "show_in_global_context": True,
        "related_asset_urns": INPUT_URNS,
        "custom_properties": {
            "reglineage_context_kind": "DATA_USE_POLICY",
            "reglineage_approval_status": "APPROVED",
            "reglineage_jurisdiction": contract.jurisdiction,
            "reglineage_effective_at": contract.effective_at.isoformat(),
            "reglineage_expires_at": contract.expires_at.isoformat(),
            "reglineage_artifact_hash": sha256_text(policy_text),
            "reglineage_policy_id": contract.policy_id,
            "reglineage_policy_version": str(contract.version),
            "reglineage_policy_status": contract.status.value,
            "reglineage_contract_hash": contract.contract_hash,
            "synthetic_demo": "true",
        },
    }
    return {
        DATA_USE_POLICY_DOCUMENT_URN: policy,
        REGULATORY_IMPACT_DOCUMENT_URN: regulatory,
    }
