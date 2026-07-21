#!/usr/bin/env python3
"""Inspect the deterministic spine without mutation or model calls."""

from __future__ import annotations

from datetime import date

from reglineage.canonical import canonical_json
from reglineage.config import Settings
from reglineage.datahub.sdk_gateway import SDKDataHubGateway
from reglineage.datahub.seed import (
    CUSTOMER_EVENTS_URN,
    CUSTOMER_FEATURES_URN,
    DASHBOARD_URN,
    DEMO_ASSET_URNS,
    JOB_URN,
)
from reglineage.ingestion import (
    extract_7613_b_1,
    load_obligation,
    load_source_manifest,
    verify_source,
)
from reglineage.ingestion.pdf_evidence import extract_page_text
from reglineage.matching import match_assets
from reglineage.validation import validate_citation, validate_graph_path


def main() -> int:
    settings = Settings.from_env()
    manifest = load_source_manifest(
        settings.resolve_project_path(
            "fixtures/phase1a/cppa_source_manifest.json"
        )
    )
    source_path = verify_source(manifest, settings)
    evidence = extract_7613_b_1(manifest, source_path)
    obligation = load_obligation(
        settings.resolve_project_path("fixtures/phase1a/obligation_7613_b_1.json")
    )
    if evidence.evidence_id not in obligation.source_evidence_ids:
        raise RuntimeError("Fixed obligation does not reference extracted evidence")

    gateway = SDKDataHubGateway(
        settings.datahub_gms_url,
        settings.datahub_gms_token,
    )
    assets = [gateway.get_asset(urn) for urn in DEMO_ASSET_URNS]
    paths = {
        urn: path
        for urn in (JOB_URN, CUSTOMER_FEATURES_URN, DASHBOARD_URN)
        if (
            path := gateway.get_lineage_path(
                CUSTOMER_EVENTS_URN,
                urn,
                max_depth=3,
            )
        )
        is not None
    }
    candidates = match_assets(
        obligation,
        manifest,
        assets,
        paths,
        as_of_date=date(2026, 1, 1),
    )
    page_text = extract_page_text(source_path, evidence.page_number)
    citation_result = validate_citation(
        evidence,
        evidence,
        manifest,
        page_text,
    )
    path_result = validate_graph_path(
        paths[CUSTOMER_FEATURES_URN],
        gateway,
        max_depth=2,
    )
    print(
        canonical_json(
            {
                "source": manifest,
                "evidence": evidence,
                "obligation": obligation,
                "assets": assets,
                "candidates": candidates,
                "citation_validation": citation_result,
                "feature_path_validation": path_result,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
