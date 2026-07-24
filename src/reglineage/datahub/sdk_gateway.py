"""Pinned DataHub 1.5 SDK adapter.

All experimental ``datahub.sdk`` usage is isolated in this module.
"""

from __future__ import annotations

import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.emitter.rest_emitter import DatahubRestEmitter
from datahub.metadata.schema_classes import (
    CorpUserInfoClass,
    DomainPropertiesClass,
    GlossaryTermInfoClass,
    PropertyCardinalityClass,
    StatusClass,
    StructuredPropertiesClass,
    StructuredPropertyDefinitionClass,
    StructuredPropertyValueAssignmentClass,
)
from datahub.metadata.urns import DocumentUrn
from datahub.sdk import DataHubClient
from datahub.sdk.dashboard import Dashboard
from datahub.sdk.dataflow import DataFlow
from datahub.sdk.datajob import DataJob
from datahub.sdk.dataset import Dataset
from datahub.sdk.document import Document
from datahub.sdk.mlmodel import MLModel
from datahub.sdk.tag import Tag

from reglineage.canonical import canonical_sha256, sha256_text
from reglineage.datahub.gateway import DataHubGateway
from reglineage.datahub.publisher import (
    IdempotencyConflictError,
    PublishedDocument,
)
from reglineage.datahub.seed import (
    ALL_DEMO_URNS,
    CONTAINS_INFERENCES_PROPERTY_URN,
    CONTAINS_PI_PROPERTY_URN,
    CUSTOMER_EVENTS_URN,
    CUSTOMER_FEATURES_URN,
    DASHBOARD_URN,
    DELETION_TERM_URN,
    DEMO_ASSET_URNS,
    DOCUMENT_URN,
    DemoSeedReport,
    DOMAIN_URN,
    FLOW_URN,
    INFERENCE_TERM_URN,
    JURISDICTION_PROPERTY_URN,
    JOB_URN,
    LINEAGE_CONFIRMATION_PROPERTY_URN,
    MLMODEL_URN,
    OWNER_URN,
    PI_TERM_URN,
    PREFIX,
    TAG_URN,
)
from reglineage.models import AssetSnapshot, LineageEdge, LineagePath
from reglineage.models.workflow import PublicationReceipt, PublicationRequest


_ENTITY_TYPES = [
    "urn:li:entityType:datahub.dataset",
    "urn:li:entityType:datahub.dataJob",
    "urn:li:entityType:datahub.dataFlow",
    "urn:li:entityType:datahub.dashboard",
    "urn:li:entityType:datahub.mlModel",
]


class SDKDataHubGateway(DataHubGateway):
    def __init__(self, server: str, token: str | None = None) -> None:
        self._client = DataHubClient(server=server, token=token)
        self._emitter = DatahubRestEmitter(gms_server=server, token=token)
        self._emitter.test_connection()
        # Application-level idempotency map for the local demo publisher.
        self._publication_idempotency: dict[str, tuple[str, PublicationReceipt]] = {}

    @staticmethod
    def _aspect_object(entity: Any, name: str) -> dict[str, Any]:
        aspects = getattr(entity, "_aspects", None) or getattr(entity, "aspects", None) or {}
        aspect = aspects.get(name)
        if aspect is None:
            return {}
        value = aspect.to_obj() if hasattr(aspect, "to_obj") else aspect
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _asset_type(urn: str) -> str:
        for marker, asset_type in (
            ("urn:li:dataset:", "dataset"),
            ("urn:li:dataJob:", "dataJob"),
            ("urn:li:dataFlow:", "dataFlow"),
            ("urn:li:dashboard:", "dashboard"),
            ("urn:li:mlModel:", "mlModel"),
        ):
            if urn.startswith(marker):
                return asset_type
        return "unknown"

    def get_asset(self, urn: str) -> AssetSnapshot:
        entity = self._client.entities.get(urn)
        if entity is None:
            raise KeyError(f"DataHub entity not found: {urn}")

        asset_type = self._asset_type(urn)
        name_aspects = {
            "dataset": ("datasetProperties", "name"),
            "dataJob": ("dataJobInfo", "name"),
            "dataFlow": ("dataFlowInfo", "name"),
            "dashboard": ("dashboardInfo", "title"),
            "mlModel": ("mlModelProperties", "name"),
        }
        aspect_name, field_name = name_aspects.get(asset_type, ("", ""))
        properties = self._aspect_object(entity, aspect_name) if aspect_name else {}
        name = str(properties.get(field_name) or urn)

        ownership = self._aspect_object(entity, "ownership")
        owners = tuple(
            sorted(
                str(owner["owner"])
                for owner in ownership.get("owners", [])
                if owner.get("owner")
            )
        )
        domains_aspect = self._aspect_object(entity, "domains")
        domains = tuple(sorted(str(item) for item in domains_aspect.get("domains", [])))
        terms_aspect = self._aspect_object(entity, "glossaryTerms")
        glossary_terms = tuple(
            sorted(
                str(term["urn"])
                for term in terms_aspect.get("terms", [])
                if term.get("urn")
            )
        )
        structured_aspect = self._aspect_object(entity, "structuredProperties")
        structured_properties: dict[str, Any] = {}
        for assignment in structured_aspect.get("properties", []):
            property_urn = assignment.get("propertyUrn")
            values = [
                self._unwrap_property_value(value)
                for value in assignment.get("values", [])
            ]
            if property_urn:
                structured_properties[str(property_urn)] = (
                    values[0] if len(values) == 1 else tuple(values)
                )

        return AssetSnapshot(
            urn=str(entity.urn),
            asset_type=asset_type,
            name=name,
            owners=owners,
            domains=domains,
            glossary_terms=glossary_terms,
            structured_properties=structured_properties,
            snapshot_time=datetime.now(timezone.utc),
        )

    def get_lineage_path(
        self,
        start_urn: str,
        end_urn: str,
        max_depth: int,
    ) -> LineagePath | None:
        for path in self.list_downstream_paths(start_urn, max_depth):
            if path.end_urn == end_urn:
                return path
        return None

    def list_downstream_paths(
        self,
        start_urn: str,
        max_depth: int,
    ) -> list[LineagePath]:
        if max_depth < 1:
            return []
        observed_at = datetime.now(timezone.utc)
        paths: list[LineagePath] = []
        queue = deque([(start_urn, (start_urn,), tuple())])
        while queue:
            current, urns, edges = queue.popleft()
            if len(edges) >= max_depth:
                continue
            neighbors = self._client.lineage.get_lineage(
                source_urn=current,
                direction="downstream",
                max_hops=1,
            )
            for neighbor in sorted(neighbors, key=lambda item: str(item.urn)):
                downstream = str(neighbor.urn)
                if downstream in urns:
                    continue
                edge = LineageEdge(
                    upstream_urn=current,
                    downstream_urn=downstream,
                    relationship_type=self._relationship_type(current, downstream),
                    source="datahub",
                    observed_at=observed_at,
                )
                next_urns = (*urns, downstream)
                next_edges = (*edges, edge)
                path = LineagePath(
                    ordered_urns=next_urns,
                    ordered_edges=next_edges,
                    start_urn=start_urn,
                    end_urn=downstream,
                    max_depth_used=max_depth,
                    snapshot_time=observed_at,
                    snapshot_fingerprint=canonical_sha256(
                        {
                            "urns": next_urns,
                            "edges": [
                                {
                                    "upstream": item.upstream_urn,
                                    "downstream": item.downstream_urn,
                                    "relationship_type": item.relationship_type,
                                    "source": item.source,
                                }
                                for item in next_edges
                            ],
                        }
                    ),
                )
                paths.append(path)
                queue.append((downstream, next_urns, next_edges))
        return paths

    def seed_demo_graph(self) -> DemoSeedReport:
        self._emit_governance_foundation()
        for entity in self._build_demo_entities():
            self._client.entities.upsert(entity)

        self._client.lineage.add_lineage(
            upstream=CUSTOMER_EVENTS_URN,
            downstream=JOB_URN,
        )
        self._client.lineage.add_lineage(
            upstream=JOB_URN,
            downstream=CUSTOMER_FEATURES_URN,
        )
        for urn in (*DEMO_ASSET_URNS, FLOW_URN):
            self._emitter.emit(
                MetadataChangeProposalWrapper(
                    entityUrn=urn,
                    aspect=StatusClass(removed=False),
                )
            )

        for urn in (
            CUSTOMER_EVENTS_URN,
            JOB_URN,
            CUSTOMER_FEATURES_URN,
            DASHBOARD_URN,
            MLMODEL_URN,
        ):
            self.get_asset(urn)

        path = self._wait_for_path(
            CUSTOMER_EVENTS_URN,
            CUSTOMER_FEATURES_URN,
            max_depth=2,
        )
        if path is None or path.ordered_urns != (
            CUSTOMER_EVENTS_URN,
            JOB_URN,
            CUSTOMER_FEATURES_URN,
        ):
            raise RuntimeError("Seeded Dataset→DataJob→Dataset path did not read back")

        job = self._client.entities.get(JOB_URN)
        flow_urn = self._aspect_object(job, "dataJobInfo").get("flowUrn")
        if flow_urn != FLOW_URN:
            raise RuntimeError("Seeded DataJob membership did not read back")

        dashboard = self._client.entities.get(DASHBOARD_URN)
        dashboard_edges = {
            edge.get("destinationUrn")
            for edge in self._aspect_object(dashboard, "dashboardInfo").get(
                "datasetEdges", []
            )
        }
        if CUSTOMER_FEATURES_URN not in dashboard_edges:
            raise RuntimeError("Seeded dashboard input relationship did not read back")

        return DemoSeedReport(
            upserted_urns=ALL_DEMO_URNS,
            verified_relationships=(
                f"{JOB_URN} MEMBER_OF {FLOW_URN}",
                f"{CUSTOMER_EVENTS_URN} -> {JOB_URN}",
                f"{JOB_URN} -> {CUSTOMER_FEATURES_URN}",
                f"{CUSTOMER_FEATURES_URN} -> {DASHBOARD_URN}",
            ),
        )

    def cleanup_demo_graph(self, *, hard: bool = False) -> tuple[str, ...]:
        deleted: list[str] = []
        for urn in (*ALL_DEMO_URNS, DOCUMENT_URN):
            self._client.entities.delete(urn, check_exists=False, hard=hard)
            deleted.append(urn)
        return tuple(deleted)

    def publish_context_document(
        self,
        request: PublicationRequest,
        *,
        title: str,
        text: str,
        custom_properties: dict[str, str],
    ) -> PublicationReceipt:
        content_hash = sha256_text(text)
        if content_hash != request.content_hash:
            raise ValueError("Publication request content hash does not match text")

        existing = self._publication_idempotency.get(request.idempotency_key)
        if existing is not None:
            prior_hash, prior_receipt = existing
            if prior_hash != content_hash:
                raise IdempotencyConflictError(
                    "Idempotency key reused with a changed publication payload"
                )
            return PublicationReceipt(
                receipt_id=prior_receipt.receipt_id,
                request_id=request.request_id,
                analysis_id=request.analysis_id,
                analysis_version=request.analysis_version,
                document_urn=prior_receipt.document_urn,
                content_hash=prior_receipt.content_hash,
                related_asset_urns=prior_receipt.related_asset_urns,
                idempotency_key=request.idempotency_key,
                published_at=prior_receipt.published_at,
                was_duplicate=True,
                read_back_verified=True,
            )

        document_id = request.document_urn.removeprefix("urn:li:document:")
        document = Document.create_document(
            id=document_id,
            title=title,
            text=text,
            status="PUBLISHED",
            show_in_global_context=False,
            subtype=f"{PREFIX}ImpactAnalysis",
            related_assets=list(request.related_asset_urns),
            owners=[OWNER_URN],
            domain=DOMAIN_URN,
            tags=[TAG_URN],
            custom_properties={
                **custom_properties,
                "content_hash": content_hash,
                "idempotency_key": request.idempotency_key,
            },
        )
        self._client.entities.upsert(document)
        receipt = PublicationReceipt(
            receipt_id=f"receipt_{request.requested_at.strftime('%Y%m%d%H%M%S')}",
            request_id=request.request_id,
            analysis_id=request.analysis_id,
            analysis_version=request.analysis_version,
            document_urn=request.document_urn,
            content_hash=content_hash,
            related_asset_urns=request.related_asset_urns,
            idempotency_key=request.idempotency_key,
            published_at=request.requested_at,
            was_duplicate=False,
            read_back_verified=False,
        )
        self._publication_idempotency[request.idempotency_key] = (
            content_hash,
            receipt,
        )
        return receipt

    def get_context_document(self, document_urn: str) -> PublishedDocument:
        document_id = document_urn.removeprefix("urn:li:document:")
        entity = self._client.entities.get(DocumentUrn(document_id))
        if entity is None:
            raise KeyError(f"Published document not found: {document_urn}")
        info = self._aspect_object(entity, "documentInfo")
        contents = info.get("contents") or {}
        text = str(contents.get("text") or info.get("text") or "")
        title = str(info.get("title") or document_urn)
        related_raw = info.get("relatedAssets") or []
        related: list[str] = []
        for item in related_raw:
            if isinstance(item, dict):
                urn = (
                    item.get("asset")
                    or item.get("urn")
                    or item.get("destinationUrn")
                )
                if urn:
                    related.append(str(urn))
            elif item:
                related.append(str(item))
        custom = {
            str(key): str(value)
            for key, value in (info.get("customProperties") or {}).items()
        }
        content_hash = custom.get("content_hash") or sha256_text(text)
        status_raw = info.get("status") or "PUBLISHED"
        if isinstance(status_raw, dict):
            status = str(status_raw.get("state") or "PUBLISHED")
        else:
            status = str(status_raw)
        return PublishedDocument(
            document_urn=document_urn,
            title=title,
            text=text,
            content_hash=content_hash,
            related_asset_urns=tuple(related),
            custom_properties=custom,
            status=status,
        )

    def _wait_for_path(
        self, start_urn: str, end_urn: str, max_depth: int
    ) -> LineagePath | None:
        for _ in range(20):
            path = self.get_lineage_path(start_urn, end_urn, max_depth)
            if path is not None:
                return path
            time.sleep(0.5)
        return None

    @classmethod
    def _relationship_type(cls, upstream: str, downstream: str) -> str:
        return f"{cls._asset_type(upstream)}_TO_{cls._asset_type(downstream)}".upper()

    @staticmethod
    def _unwrap_property_value(value: Any) -> Any:
        if isinstance(value, dict):
            for key in ("string", "double"):
                if key in value:
                    return value[key]
        return value

    def _emit_governance_foundation(self) -> None:
        for urn, aspect in (
            (
                OWNER_URN,
                CorpUserInfoClass(
                    active=True,
                    displayName=f"{PREFIX}Synthetic Owner",
                    system=False,
                ),
            ),
            (
                DOMAIN_URN,
                DomainPropertiesClass(
                    name=f"{PREFIX}Privacy",
                    description="Disposable RegLineage Phase 1A demo domain.",
                ),
            ),
            (
                PI_TERM_URN,
                GlossaryTermInfoClass(
                    definition="Synthetic consumer personal information concept.",
                    termSource="INTERNAL",
                    id=f"{PREFIX}consumer_personal_information",
                    name=f"{PREFIX}Consumer Personal Information",
                ),
            ),
            (
                INFERENCE_TERM_URN,
                GlossaryTermInfoClass(
                    definition="Synthetic derived inference concept.",
                    termSource="INTERNAL",
                    id=f"{PREFIX}inference",
                    name=f"{PREFIX}Inference",
                ),
            ),
            (
                DELETION_TERM_URN,
                GlossaryTermInfoClass(
                    definition="Synthetic DROP deletion concept.",
                    termSource="INTERNAL",
                    id=f"{PREFIX}drop_deletion",
                    name=f"{PREFIX}DROP Deletion",
                ),
            ),
        ):
            self._emitter.emit(
                MetadataChangeProposalWrapper(entityUrn=urn, aspect=aspect)
            )
        self._client.entities.upsert(
            Tag(
                name=f"{PREFIX}synthetic",
                display_name=f"{PREFIX}Synthetic",
                description="Disposable RegLineage Phase 1A tag.",
            )
        )

        for urn, name in (
            (JURISDICTION_PROPERTY_URN, "jurisdiction"),
            (CONTAINS_PI_PROPERTY_URN, "contains_consumer_pi"),
            (CONTAINS_INFERENCES_PROPERTY_URN, "contains_inferences"),
            (LINEAGE_CONFIRMATION_PROPERTY_URN, "lineage_confirmation"),
        ):
            self._emitter.emit(
                MetadataChangeProposalWrapper(
                    entityUrn=urn,
                    aspect=StructuredPropertyDefinitionClass(
                        qualifiedName=f"{PREFIX}{name}",
                        valueType="urn:li:dataType:datahub.string",
                        entityTypes=_ENTITY_TYPES,
                        displayName=f"{PREFIX}{name}",
                        cardinality=PropertyCardinalityClass.SINGLE,
                        description="Disposable RegLineage Phase 1A property.",
                    ),
                )
            )

    @staticmethod
    def _structured_properties(
        *, contains_pi: str, contains_inferences: str
    ) -> StructuredPropertiesClass:
        return StructuredPropertiesClass(
            properties=[
                StructuredPropertyValueAssignmentClass(
                    propertyUrn=JURISDICTION_PROPERTY_URN,
                    values=["US-CA"],
                ),
                StructuredPropertyValueAssignmentClass(
                    propertyUrn=CONTAINS_PI_PROPERTY_URN,
                    values=[contains_pi],
                ),
                StructuredPropertyValueAssignmentClass(
                    propertyUrn=CONTAINS_INFERENCES_PROPERTY_URN,
                    values=[contains_inferences],
                ),
                StructuredPropertyValueAssignmentClass(
                    propertyUrn=LINEAGE_CONFIRMATION_PROPERTY_URN,
                    values=["SYNTHETIC_CONFIRMED"],
                ),
            ]
        )

    def _build_demo_entities(self) -> list[Any]:
        shared = {
            "owners": [OWNER_URN],
            "domain": DOMAIN_URN,
            "tags": [TAG_URN],
            "terms": [PI_TERM_URN, INFERENCE_TERM_URN, DELETION_TERM_URN],
        }
        customer_events = Dataset(
            platform="snowflake",
            name=f"{PREFIX}customer_events",
            display_name=f"{PREFIX}Customer Events",
            description="Synthetic direct candidate containing customer event data.",
            structured_properties={
                JURISDICTION_PROPERTY_URN: ["US-CA"],
                CONTAINS_PI_PROPERTY_URN: ["true"],
                CONTAINS_INFERENCES_PROPERTY_URN: ["false"],
                LINEAGE_CONFIRMATION_PROPERTY_URN: ["SYNTHETIC_CONFIRMED"],
            },
            **shared,
        )
        customer_features = Dataset(
            platform="snowflake",
            name=f"{PREFIX}customer_features",
            display_name=f"{PREFIX}Customer Features",
            description="Synthetic downstream dataset containing modeled attributes.",
            structured_properties={
                JURISDICTION_PROPERTY_URN: ["US-CA"],
                CONTAINS_PI_PROPERTY_URN: ["true"],
                CONTAINS_INFERENCES_PROPERTY_URN: ["true"],
                LINEAGE_CONFIRMATION_PROPERTY_URN: ["SYNTHETIC_CONFIRMED"],
            },
            **shared,
        )
        flow = DataFlow(
            platform="airflow",
            name=f"{PREFIX}retention",
            env="PROD",
            display_name=f"{PREFIX}Retention Flow",
            structured_properties={
                JURISDICTION_PROPERTY_URN: ["US-CA"],
                CONTAINS_PI_PROPERTY_URN: ["true"],
                CONTAINS_INFERENCES_PROPERTY_URN: ["unknown"],
                LINEAGE_CONFIRMATION_PROPERTY_URN: ["SYNTHETIC_CONFIRMED"],
            },
            **shared,
        )
        job = DataJob(
            name=f"{PREFIX}delete_customer_records",
            flow=flow,
            display_name=f"{PREFIX}Delete Customer Records",
            inlets=[CUSTOMER_EVENTS_URN],
            outlets=[CUSTOMER_FEATURES_URN],
            structured_properties={
                JURISDICTION_PROPERTY_URN: ["US-CA"],
                CONTAINS_PI_PROPERTY_URN: ["true"],
                CONTAINS_INFERENCES_PROPERTY_URN: ["unknown"],
                LINEAGE_CONFIRMATION_PROPERTY_URN: ["SYNTHETIC_CONFIRMED"],
            },
            **shared,
        )
        dashboard = Dashboard(
            name=f"{PREFIX}customer_retention",
            platform="looker",
            display_name=f"{PREFIX}Customer Retention",
            input_datasets=[CUSTOMER_FEATURES_URN],
            **shared,
        )
        model = MLModel(
            id=f"{PREFIX}inference_model",
            platform="mlflow",
            env="PROD",
            name=f"{PREFIX}Inference Model",
            description="Synthetic context-only model with no asserted dataset lineage.",
            structured_properties={
                JURISDICTION_PROPERTY_URN: ["US-CA"],
                CONTAINS_PI_PROPERTY_URN: ["unknown"],
                CONTAINS_INFERENCES_PROPERTY_URN: ["unknown"],
                LINEAGE_CONFIRMATION_PROPERTY_URN: ["UNRESOLVED"],
            },
            **shared,
        )
        self._emitter.emit(
            MetadataChangeProposalWrapper(
                entityUrn=DASHBOARD_URN,
                aspect=self._structured_properties(
                    contains_pi="unknown",
                    contains_inferences="unknown",
                ),
            )
        )
        return [customer_events, customer_features, flow, job, dashboard, model]
