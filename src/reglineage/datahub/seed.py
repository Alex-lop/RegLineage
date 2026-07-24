"""Stable synthetic identifiers and admin interface for the demo graph."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


PREFIX = "reglineage_probe_"

OWNER_URN = f"urn:li:corpuser:{PREFIX}owner"
DOMAIN_URN = f"urn:li:domain:{PREFIX}privacy"
TAG_URN = f"urn:li:tag:{PREFIX}synthetic"

PI_TERM_URN = f"urn:li:glossaryTerm:{PREFIX}consumer_personal_information"
INFERENCE_TERM_URN = f"urn:li:glossaryTerm:{PREFIX}inference"
DELETION_TERM_URN = f"urn:li:glossaryTerm:{PREFIX}drop_deletion"

JURISDICTION_PROPERTY_URN = (
    f"urn:li:structuredProperty:{PREFIX}jurisdiction"
)
CONTAINS_PI_PROPERTY_URN = (
    f"urn:li:structuredProperty:{PREFIX}contains_consumer_pi"
)
CONTAINS_INFERENCES_PROPERTY_URN = (
    f"urn:li:structuredProperty:{PREFIX}contains_inferences"
)
LINEAGE_CONFIRMATION_PROPERTY_URN = (
    f"urn:li:structuredProperty:{PREFIX}lineage_confirmation"
)

CUSTOMER_EVENTS_URN = (
    f"urn:li:dataset:(urn:li:dataPlatform:snowflake,{PREFIX}customer_events,PROD)"
)
CUSTOMER_FEATURES_URN = (
    f"urn:li:dataset:(urn:li:dataPlatform:snowflake,{PREFIX}customer_features,PROD)"
)
FLOW_URN = f"urn:li:dataFlow:(airflow,{PREFIX}retention,PROD)"
JOB_URN = f"urn:li:dataJob:({FLOW_URN},{PREFIX}delete_customer_records)"
DASHBOARD_URN = f"urn:li:dashboard:(looker,{PREFIX}customer_retention)"
MLMODEL_URN = (
    f"urn:li:mlModel:(urn:li:dataPlatform:mlflow,{PREFIX}inference_model,PROD)"
)
DOCUMENT_URN = f"urn:li:document:{PREFIX}approved_analysis"

DEMO_ASSET_URNS = (
    CUSTOMER_EVENTS_URN,
    JOB_URN,
    CUSTOMER_FEATURES_URN,
    DASHBOARD_URN,
    MLMODEL_URN,
)

ALL_DEMO_URNS = (
    DASHBOARD_URN,
    MLMODEL_URN,
    JOB_URN,
    FLOW_URN,
    CUSTOMER_FEATURES_URN,
    CUSTOMER_EVENTS_URN,
    LINEAGE_CONFIRMATION_PROPERTY_URN,
    CONTAINS_INFERENCES_PROPERTY_URN,
    CONTAINS_PI_PROPERTY_URN,
    JURISDICTION_PROPERTY_URN,
    DELETION_TERM_URN,
    INFERENCE_TERM_URN,
    PI_TERM_URN,
    TAG_URN,
    DOMAIN_URN,
    OWNER_URN,
)


@dataclass(frozen=True, slots=True)
class DemoSeedReport:
    upserted_urns: tuple[str, ...]
    verified_relationships: tuple[str, ...]


class DemoGraphAdmin(Protocol):
    def seed_demo_graph(self) -> DemoSeedReport:
        ...

    def cleanup_demo_graph(self, *, hard: bool = False) -> tuple[str, ...]:
        ...
