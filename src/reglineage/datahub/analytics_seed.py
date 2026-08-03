"""Idempotent live DataHub seed for the synthetic Phase 2C analytics graph."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.emitter.rest_emitter import DatahubRestEmitter
from datahub.metadata.schema_classes import (
    AuditStampClass,
    BooleanTypeClass,
    CorpUserInfoClass,
    DomainPropertiesClass,
    GlobalTagsClass,
    GlossaryTermAssociationClass,
    GlossaryTermInfoClass,
    GlossaryTermsClass,
    NumberTypeClass,
    SchemaFieldClass,
    SchemaFieldDataTypeClass,
    StringTypeClass,
    TagAssociationClass,
)
from datahub.sdk import DataHubClient
from datahub.sdk.dataflow import DataFlow
from datahub.sdk.datajob import DataJob
from datahub.sdk.dataset import Dataset
from datahub.sdk.document import Document
from datahub.sdk.tag import Tag

from reglineage.analytics.fixtures import (
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    BIOMETRIC_SUMMARIES_URN,
    COHORT_OUTPUT_URN,
    CUSTOMER_PROFILES_URN,
    INPUT_URNS,
    SUBSCRIPTION_EVENTS_URN,
    WORKOUT_SESSIONS_URN,
    build_passports,
)
from reglineage.analytics.models import DataUsePassport, ProcessingMode
from reglineage.canonical import canonical_data
from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway
from reglineage.datahub.context_fixtures import build_approved_context_documents

ANALYTICS_OWNER_URN = "urn:li:corpuser:reglineage_probe_data_owner"
ANALYTICS_REVIEWER_URN = "urn:li:corpuser:reglineage_probe_privacy_owner"
ANALYTICS_DOMAIN_URN = "urn:li:domain:reglineage_probe_fitness_analytics"
ANALYTICS_SYNTHETIC_TAG_URN = "urn:li:tag:reglineage_probe_synthetic"

SOURCE_SCHEMA: dict[str, tuple[tuple[str, str], ...]] = {
    CUSTOMER_PROFILES_URN: (
        ("email", "VARCHAR"),
        ("age", "BIGINT"),
        ("device_type", "VARCHAR"),
        ("time_zone", "VARCHAR"),
    ),
    WORKOUT_SESSIONS_URN: (
        ("email", "VARCHAR"),
        ("week_number", "BIGINT"),
        ("workout_frequency", "BIGINT"),
        ("plan_difficulty", "VARCHAR"),
    ),
    SUBSCRIPTION_EVENTS_URN: (
        ("email", "VARCHAR"),
        ("subscription_tier", "VARCHAR"),
        ("plan_abandoned", "BOOLEAN"),
    ),
    BIOMETRIC_SUMMARIES_URN: (
        ("email", "VARCHAR"),
        ("baseline_resting_heart_rate", "DOUBLE"),
        ("resting_heart_rate", "DOUBLE"),
        # A documented secure-boundary derived feature, not a raw warehouse column.
        ("resting_heart_rate_trend", "VARCHAR"),
        ("sensitive_permission", "BOOLEAN"),
    ),
}


@dataclass(frozen=True, slots=True)
class AnalyticsSeedReport:
    upserted_urns: tuple[str, ...]
    verified_passport_count: int
    field_property_mode: str
    synthetic_observations: tuple[str, ...]


def _entity_name(urn: str) -> str:
    marker = "reglineage_probe_"
    return urn.split(marker, 1)[1].split(",", 1)[0].rstrip(")")


def _field_type(native_type: str) -> SchemaFieldDataTypeClass:
    if native_type == "BOOLEAN":
        return SchemaFieldDataTypeClass(BooleanTypeClass())
    if native_type in {"BIGINT", "DOUBLE"}:
        return SchemaFieldDataTypeClass(NumberTypeClass())
    return SchemaFieldDataTypeClass(StringTypeClass())


def _governance(passport: DataUsePassport) -> dict[str, Any]:
    return {
        "data_category": passport.data_category,
        "sensitivity": passport.sensitivity,
        "permitted_purposes": list(passport.permitted_purposes),
        "prohibited_purposes": list(passport.prohibited_purposes),
        "allowed_processing_modes": [
            item.value for item in passport.allowed_processing_modes
        ],
        "required_permissions": [item.value for item in passport.required_permissions],
        "jurisdictions": list(passport.jurisdictions),
        "retention_expires_at": canonical_data(passport.retention_expires_at),
        "quality_score": passport.quality_score,
        "freshness_observed_at": canonical_data(passport.freshness_observed_at),
        "allowed_join_targets": list(passport.allowed_join_targets),
        "required_reviewers": list(passport.required_reviewers),
        "provenance": list(passport.provenance),
        "source_system": passport.source_system,
    }


class SDKAnalyticsDataHubSeeder:
    """Seed only disposable ``reglineage_probe_`` entities and verify read-back."""

    def __init__(
        self,
        server: str,
        token: str | None = None,
        *,
        client: Any | None = None,
        emitter: Any | None = None,
    ) -> None:
        self._client = client or DataHubClient(server=server, token=token)
        self._emitter = emitter or DatahubRestEmitter(gms_server=server, token=token)
        if client is None:
            self._client.test_connection()
        if emitter is None:
            self._emitter.test_connection()

    def seed(
        self,
        *,
        processing_overrides: dict[tuple[str, str], tuple[ProcessingMode, ...]]
        | None = None,
    ) -> AnalyticsSeedReport:
        overrides = processing_overrides or {}
        passports = {
            (item.asset_urn, item.field_path): item for item in build_passports()
        }
        selected = {
            key: passports[key]
            for asset_urn, fields in SOURCE_SCHEMA.items()
            for field_path, _ in fields
            for key in [(asset_urn, field_path)]
        }
        self._emit_foundation(tuple(selected.values()))

        datasets: list[Dataset] = []
        for asset_urn, schema in SOURCE_SCHEMA.items():
            fields: list[SchemaFieldClass] = []
            for field_path, native_type in schema:
                passport = selected[(asset_urn, field_path)]
                governance = _governance(passport)
                if (asset_urn, field_path) in overrides:
                    governance["allowed_processing_modes"] = [
                        item.value for item in overrides[(asset_urn, field_path)]
                    ]
                classification_urns = tuple(
                    f"urn:li:tag:reglineage_probe_{item}"
                    for item in passport.classifications
                )
                term_urn = (
                    f"urn:li:glossaryTerm:reglineage_probe_"
                    f"{passport.classifications[0]}"
                )
                fields.append(
                    SchemaFieldClass(
                        fieldPath=field_path,
                        type=_field_type(native_type),
                        nativeDataType=native_type,
                        nullable=False,
                        description=(
                            "Synthetic governed demo field. Quality and freshness "
                            "are seeded metadata, not warehouse-native observations."
                        ),
                        globalTags=GlobalTagsClass(
                            tags=[
                                TagAssociationClass(tag=urn)
                                for urn in classification_urns
                            ]
                        ),
                        glossaryTerms=GlossaryTermsClass(
                            terms=[GlossaryTermAssociationClass(urn=term_urn)],
                            auditStamp=AuditStampClass(
                                time=0, actor=ANALYTICS_OWNER_URN
                            ),
                        ),
                        jsonProps=json.dumps(
                            {"reglineage": governance},
                            ensure_ascii=False,
                            separators=(",", ":"),
                            sort_keys=True,
                        ),
                    )
                )
            datasets.append(
                Dataset(
                    platform="duckdb",
                    name=f"reglineage_probe_{_entity_name(asset_urn)}",
                    env="PROD",
                    display_name=f"RegLineage synthetic {_entity_name(asset_urn)}",
                    description=(
                        "Synthetic Phase 2C source. Governance is authoritative for "
                        "the demo; quality and freshness values are synthetic."
                    ),
                    schema=fields,
                    owners=[ANALYTICS_OWNER_URN],
                    domain=ANALYTICS_DOMAIN_URN,
                    tags=[ANALYTICS_SYNTHETIC_TAG_URN],
                )
            )
        for dataset in datasets:
            self._client.entities.upsert(dataset)

        flow = DataFlow(
            platform="duckdb",
            name="reglineage_probe_fitness_retention",
            env="PROD",
            display_name="RegLineage secure fitness retention",
            description="Deterministic governed DuckDB analysis flow.",
            owners=[ANALYTICS_OWNER_URN],
            domain=ANALYTICS_DOMAIN_URN,
            tags=[ANALYTICS_SYNTHETIC_TAG_URN],
        )
        job = DataJob(
            name="reglineage_probe_week_2_abandonment_analysis",
            flow=flow,
            display_name="Governed week-two abandonment analysis",
            description="Policy-gated aggregate analysis; no arbitrary SQL input.",
            inlets=list(INPUT_URNS),
            owners=[ANALYTICS_OWNER_URN],
            domain=ANALYTICS_DOMAIN_URN,
            tags=[ANALYTICS_SYNTHETIC_TAG_URN],
        )
        self._client.entities.upsert(flow)
        self._client.entities.upsert(job)
        context_documents = build_approved_context_documents()
        for urn, values in context_documents.items():
            self._client.entities.upsert(
                Document.create_document(
                    id=urn.removeprefix("urn:li:document:"),
                    title=str(values["title"]),
                    text=str(values["text"]),
                    status="PUBLISHED",
                    show_in_global_context=True,
                    subtype=str(values["custom_properties"]["reglineage_context_kind"]),
                    related_assets=list(values["related_asset_urns"]),
                    owners=[ANALYTICS_REVIEWER_URN],
                    domain=ANALYTICS_DOMAIN_URN,
                    tags=[ANALYTICS_SYNTHETIC_TAG_URN],
                    custom_properties={
                        str(key): str(value)
                        for key, value in values["custom_properties"].items()
                    },
                )
            )

        reader = SDKAnalyticsMetadataGateway(client=self._client)
        for asset_urn, field_path in selected:
            passport = None
            for _ in range(12):
                passport = reader.get_field_passport(asset_urn, field_path)
                if passport is not None:
                    break
                time.sleep(0.5)
            if passport is None:
                raise RuntimeError(
                    f"Seeded governance did not read back: {asset_urn}#{field_path}"
                )
        return AnalyticsSeedReport(
            upserted_urns=(
                ANALYTICS_OWNER_URN,
                ANALYTICS_REVIEWER_URN,
                ANALYTICS_DOMAIN_URN,
                ANALYTICS_SYNTHETIC_TAG_URN,
                *tuple(
                    f"urn:li:tag:reglineage_probe_{item}"
                    for item in sorted(
                        {
                            value
                            for passport in selected.values()
                            for value in passport.classifications
                        }
                    )
                ),
                *tuple(
                    f"urn:li:glossaryTerm:reglineage_probe_{item}"
                    for item in sorted(
                        {
                            value
                            for passport in selected.values()
                            for value in passport.classifications
                        }
                    )
                ),
                *INPUT_URNS,
                ANALYTICS_FLOW_URN,
                ANALYTICS_JOB_URN,
                *context_documents,
            ),
            verified_passport_count=len(selected),
            field_property_mode=reader.capabilities().field_property_mode,
            synthetic_observations=("quality_score", "freshness_observed_at"),
        )

    def _emit_foundation(self, passports: tuple[DataUsePassport, ...]) -> None:
        for urn, name in (
            (ANALYTICS_OWNER_URN, "RegLineage synthetic data owner"),
            (ANALYTICS_REVIEWER_URN, "RegLineage synthetic privacy owner"),
        ):
            self._emitter.emit(
                MetadataChangeProposalWrapper(
                    entityUrn=urn,
                    aspect=CorpUserInfoClass(
                        active=True, displayName=name, system=False
                    ),
                )
            )
        self._emitter.emit(
            MetadataChangeProposalWrapper(
                entityUrn=ANALYTICS_DOMAIN_URN,
                aspect=DomainPropertiesClass(
                    name="RegLineage synthetic fitness analytics",
                    description="Disposable Phase 2C governance domain.",
                ),
            )
        )
        self._client.entities.upsert(
            Tag(
                name="reglineage_probe_synthetic",
                display_name="RegLineage synthetic",
                description="Disposable synthetic Phase 2C metadata.",
            )
        )
        classifications = sorted(
            {value for passport in passports for value in passport.classifications}
        )
        for classification in classifications:
            self._client.entities.upsert(
                Tag(
                    name=f"reglineage_probe_{classification}",
                    display_name=f"RegLineage {classification}",
                    description="Synthetic field classification for Phase 2C.",
                )
            )
            self._emitter.emit(
                MetadataChangeProposalWrapper(
                    entityUrn=(
                        f"urn:li:glossaryTerm:reglineage_probe_{classification}"
                    ),
                    aspect=GlossaryTermInfoClass(
                        definition="Synthetic field classification for Phase 2C.",
                        termSource="INTERNAL",
                        id=f"reglineage_probe_{classification}",
                        name=f"RegLineage {classification}",
                    ),
                )
            )


ANALYTICS_PUBLICATION_URNS = (
    *INPUT_URNS,
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    COHORT_OUTPUT_URN,
)
