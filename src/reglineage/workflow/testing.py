"""Shared in-memory demo graph helpers for unit and end-to-end tests."""

from __future__ import annotations

from datetime import datetime, timezone

from reglineage.datahub.gateway import InMemoryDataHubGateway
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
from reglineage.models import AssetSnapshot, LineageEdge


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def demo_asset(
    urn: str,
    asset_type: str,
    *,
    jurisdiction: str | None = "US-CA",
    contains_pi: str = "true",
    contains_inferences: str = "unknown",
) -> AssetSnapshot:
    properties = {
        CONTAINS_PI_PROPERTY_URN: contains_pi,
        CONTAINS_INFERENCES_PROPERTY_URN: contains_inferences,
    }
    if jurisdiction is not None:
        properties[JURISDICTION_PROPERTY_URN] = jurisdiction
    return AssetSnapshot(
        urn=urn,
        asset_type=asset_type,
        name=urn.rsplit(",", 1)[-1].rstrip(")"),
        owners=("urn:li:corpuser:reglineage_probe_owner",),
        domains=("urn:li:domain:reglineage_probe_privacy",),
        glossary_terms=(PI_TERM_URN, INFERENCE_TERM_URN, DELETION_TERM_URN),
        structured_properties=properties,
        snapshot_time=NOW,
    )


def build_demo_gateway() -> InMemoryDataHubGateway:
    assets = [
        demo_asset(CUSTOMER_EVENTS_URN, "dataset", contains_inferences="false"),
        demo_asset(JOB_URN, "dataJob"),
        demo_asset(CUSTOMER_FEATURES_URN, "dataset", contains_inferences="true"),
        demo_asset(DASHBOARD_URN, "dashboard", contains_pi="unknown"),
        demo_asset(MLMODEL_URN, "mlModel", contains_pi="unknown"),
    ]
    edges = [
        LineageEdge(CUSTOMER_EVENTS_URN, JOB_URN, "DATASET_TO_DATAJOB", "fake", NOW),
        LineageEdge(
            JOB_URN, CUSTOMER_FEATURES_URN, "DATAJOB_TO_DATASET", "fake", NOW
        ),
        LineageEdge(
            CUSTOMER_FEATURES_URN,
            DASHBOARD_URN,
            "DATASET_TO_DASHBOARD",
            "fake",
            NOW,
        ),
    ]
    return InMemoryDataHubGateway(assets, edges, snapshot_time=NOW)
