"""Idempotent live DataHub seed for the synthetic Phase 2C analytics graph."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.emitter.rest_emitter import DatahubRestEmitter
from datahub.metadata.schema_classes import (
    AuditStampClass,
    BooleanTypeClass,
    CorpUserInfoClass,
    DatasetFieldProfileClass,
    DatasetProfileClass,
    DomainPropertiesClass,
    GlobalTagsClass,
    GlossaryTermAssociationClass,
    GlossaryTermInfoClass,
    GlossaryTermsClass,
    NumberTypeClass,
    PropertyValueClass,
    SchemaFieldClass,
    SchemaFieldDataTypeClass,
    StringTypeClass,
    StructuredPropertiesClass,
    StructuredPropertyDefinitionClass,
    StructuredPropertyValueAssignmentClass,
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
from reglineage.analytics.models import (
    CAPABILITY_ORDER,
    Capability,
    CapabilityDecision,
    DataUsePassport,
    ProcessingMode,
    capability_property_name,
)
from reglineage.analytics.policy import catalog_capability_ceiling
from reglineage.analytics.synthetic_data import build_synthetic_sources, source_snapshots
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


def capability_property_urn(capability: Capability) -> str:
    return (
        "urn:li:structuredProperty:"
        f"reglineage_probe_{capability_property_name(capability)}"
    )


def schema_field_urn(asset_urn: str, field_path: str) -> str:
    return f"urn:li:schemaField:({asset_urn},{field_path})"


@dataclass(frozen=True, slots=True)
class _PropertySpec:
    """A governance property as DataHub should declare it for a schema field."""

    name: str
    value_type: str
    cardinality: str
    description: str
    allowed_values: tuple[str, ...] = ()


def governance_property_urn(name: str) -> str:
    return f"urn:li:structuredProperty:reglineage_probe_{name}"


def _multi(name: str, description: str) -> _PropertySpec:
    return _PropertySpec(name, "datahub.string", "MULTIPLE", description)


def _single(name: str, description: str) -> _PropertySpec:
    return _PropertySpec(name, "datahub.string", "SINGLE", description)


# The full field passport, declared so DataHub owns it rather than jsonProps.
GOVERNANCE_PROPERTY_SPECS: tuple[_PropertySpec, ...] = (
    _single("data_category", "Business category of the field's contents."),
    _single("sensitivity", "Sensitivity tier assigned by the data owner."),
    _single("source_system", "System of record that produced the field."),
    _multi("permitted_purposes", "Purposes this field may be used for."),
    _multi("prohibited_purposes", "Purposes this field may never serve."),
    _multi("allowed_processing_modes", "Processing modes the owner permits."),
    _multi("required_permissions", "User permissions required before any use."),
    _multi("jurisdictions", "Jurisdictions whose rules govern this field."),
    _multi("allowed_join_targets", "Fields this field may be joined against."),
    _multi("required_reviewers", "Reviewers who must approve use of this field."),
    _multi("provenance", "Upstream provenance chain for this field."),
    _single("retention_expires_at", "When retention for this field expires."),
)

# Empty is meaningful for these, and DataHub does not store empty assignments.
OPTIONAL_EMPTY_PROPERTIES: frozenset[str] = frozenset(
    {"required_reviewers", "allowed_join_targets"}
)

_CAPABILITY_DESCRIPTIONS: dict[Capability, str] = {
    Capability.ACCESS: (
        "May the governed runtime read this column from the source at all."
    ),
    Capability.COMPUTE: (
        "May this column be joined, filtered, or aggregated inside the secure "
        "boundary."
    ),
    Capability.MODEL_CONTEXT: (
        "May values of this column enter an AI model's context window."
    ),
    Capability.DESCRIBE: (
        "May a cohort or individual narrative reference this column."
    ),
    Capability.PUBLISH: (
        "May a value derived from this column leave the governed boundary."
    ),
}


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
        "allowed_join_targets": list(passport.allowed_join_targets),
        "required_reviewers": list(passport.required_reviewers),
        "provenance": list(passport.provenance),
        "source_system": passport.source_system,
        **{
            capability_property_name(Capability(name)): decision
            for name, decision in catalog_capability_ceiling(passport)
        },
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
        observed_at: datetime | None = None,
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
        self._emit_field_property_definitions()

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
                            "Synthetic governed demo field. Health is measured in "
                            "DataHub's native datasetProfile time-series aspect."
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
                        "Synthetic source with durable governance aspects and a "
                        "native aggregate-only DataHub profile."
                    ),
                    schema=fields,
                    owners=[ANALYTICS_OWNER_URN],
                    domain=ANALYTICS_DOMAIN_URN,
                    tags=[ANALYTICS_SYNTHETIC_TAG_URN],
                )
            )
        for dataset in datasets:
            self._client.entities.upsert(dataset)
        # Assignments target schemaField URNs, so the schemas must exist first.
        capability_urns = self._emit_field_property_assignments(
            tuple(selected.values()), overrides
        )
        self._emit_profiles(observed_at or datetime.now(timezone.utc))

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
                *tuple(
                    capability_property_urn(item) for item in CAPABILITY_ORDER
                ),
                *tuple(
                    governance_property_urn(spec.name)
                    for spec in GOVERNANCE_PROPERTY_SPECS
                ),
                *INPUT_URNS,
                *capability_urns,
                ANALYTICS_FLOW_URN,
                ANALYTICS_JOB_URN,
                *context_documents,
            ),
            verified_passport_count=len(selected),
            field_property_mode=reader.capabilities().field_property_mode,
            synthetic_observations=(),
        )

    def _emit_profiles(self, observed_at: datetime) -> None:
        """Emit aggregate-only native profiles; never include sample values."""
        if observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise ValueError("Profile observation time must be timezone-aware")
        observed_at = observed_at.astimezone(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        timestamp_ms = int(observed_at.timestamp() * 1000)
        sources = build_synthetic_sources()
        rows_by_urn = {
            CUSTOMER_PROFILES_URN: sources.customer_profiles,
            WORKOUT_SESSIONS_URN: sources.workout_sessions,
            SUBSCRIPTION_EVENTS_URN: sources.subscription_events,
            BIOMETRIC_SUMMARIES_URN: sources.biometric_summaries,
        }
        snapshot_by_urn = {
            item.asset_urn: item.content_hash for item in source_snapshots(sources)
        }
        graph = getattr(self._client, "_graph", None)
        for asset_urn, schema in SOURCE_SCHEMA.items():
            rows = rows_by_urn[asset_urn]
            message_id = (
                f"reglineage:{snapshot_by_urn[asset_urn]}:{observed_at.date()}"
            )
            latest = None
            if graph is not None:
                latest = graph.get_latest_timeseries_value(
                    asset_urn, DatasetProfileClass, {}
                )
            if latest is not None and getattr(latest, "messageId", None) == message_id:
                continue
            field_profiles: list[DatasetFieldProfileClass] = []
            for field_path, _ in schema:
                if field_path == "resting_heart_rate_trend":
                    values = [
                        None
                        if row.get("baseline_resting_heart_rate") is None
                        or row.get("resting_heart_rate") is None
                        else (
                            "ELEVATED"
                            if float(row["resting_heart_rate"])
                            - float(row["baseline_resting_heart_rate"])
                            >= 5
                            else "IMPROVING"
                            if float(row["resting_heart_rate"])
                            - float(row["baseline_resting_heart_rate"])
                            <= -5
                            else "STABLE"
                        )
                        for row in rows
                    ]
                else:
                    values = [row.get(field_path) for row in rows]
                null_count = sum(value is None for value in values)
                field_profiles.append(
                    DatasetFieldProfileClass(
                        fieldPath=field_path,
                        nullCount=null_count,
                        nullProportion=null_count / len(values) if values else 1.0,
                    )
                )
            self._emitter.emit(
                MetadataChangeProposalWrapper(
                    entityUrn=asset_urn,
                    aspect=DatasetProfileClass(
                        timestampMillis=timestamp_ms,
                        messageId=message_id,
                        rowCount=len(rows),
                        columnCount=len(schema),
                        fieldProfiles=field_profiles,
                    ),
                )
            )

    def _emit_field_property_definitions(self) -> None:
        """Declare every field-governance property against schemaField.

        The ``entityTypes`` entry is the part that matters: without
        ``datahub.schemaField`` an assignment is accepted but never resolves on
        a column, which is why an earlier phase fell back to ``jsonProps``.
        """

        decisions = [
            PropertyValueClass(value=item.value, description=item.value)
            for item in CapabilityDecision
        ]
        specs = [
            _PropertySpec(
                capability_property_name(capability),
                "datahub.string",
                "SINGLE",
                _CAPABILITY_DESCRIPTIONS[capability],
                tuple(item.value for item in CapabilityDecision),
            )
            for capability in CAPABILITY_ORDER
        ] + list(GOVERNANCE_PROPERTY_SPECS)
        for spec in specs:
            self._emitter.emit(
                MetadataChangeProposalWrapper(
                    entityUrn=governance_property_urn(spec.name),
                    aspect=StructuredPropertyDefinitionClass(
                        qualifiedName=f"reglineage_probe_{spec.name}",
                        displayName=f"RegLineage {spec.name}",
                        description=spec.description,
                        valueType=f"urn:li:dataType:{spec.value_type}",
                        cardinality=spec.cardinality,
                        entityTypes=["urn:li:entityType:datahub.schemaField"],
                        allowedValues=decisions if spec.allowed_values else None,
                        immutable=False,
                    ),
                )
            )

    def _emit_field_property_assignments(
        self,
        passports: tuple[DataUsePassport, ...],
        processing_overrides: dict[
            tuple[str, str], tuple[ProcessingMode, ...]
        ] | None = None,
    ) -> tuple[str, ...]:
        """Attach each field's governance and capability ceiling to its column."""

        assigned: list[str] = []
        overrides = processing_overrides or {}
        for passport in passports:
            urn = schema_field_urn(passport.asset_urn, passport.field_path)
            governance = _governance(passport)
            override = overrides.get((passport.asset_urn, passport.field_path))
            if override is not None:
                governance["allowed_processing_modes"] = [
                    item.value for item in override
                ]
            properties = []
            for name, value in sorted(governance.items()):
                values = value if isinstance(value, list) else [value]
                if not values:
                    # DataHub drops empty assignments; the reader defaults these.
                    continue
                properties.append(
                    StructuredPropertyValueAssignmentClass(
                        propertyUrn=governance_property_urn(name),
                        values=[
                            item if isinstance(item, (int, float)) else str(item)
                            for item in values
                        ],
                    )
                )
            self._emitter.emit(
                MetadataChangeProposalWrapper(
                    entityUrn=urn,
                    aspect=StructuredPropertiesClass(properties=properties),
                )
            )
            assigned.append(urn)
        return tuple(assigned)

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
