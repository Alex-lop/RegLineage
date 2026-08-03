"""Dedicated DataHub graph publisher for approved analytics results."""

from __future__ import annotations

import time
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4

from reglineage.analytics.fixtures import (
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    COHORT_OUTPUT_URN,
    INPUT_URNS,
)
from reglineage.analytics.publication import (
    AnalyticsPublicationPayload,
    AnalyticsPublicationReceipt,
    AnalyticsPublicationRequest,
    duplicate_receipt,
    make_publication_receipt,
)
from reglineage.canonical import canonical_sha256, sha256_text
from reglineage.datahub.publisher import IdempotencyConflictError

ANALYTICS_OWNER_URN = "urn:li:corpuser:reglineage_probe_data_owner"
ANALYTICS_DOMAIN_URN = "urn:li:domain:reglineage_probe_fitness_analytics"
ANALYTICS_SYNTHETIC_TAG_URN = "urn:li:tag:reglineage_probe_synthetic"


@runtime_checkable
class AnalyticsPublisher(Protocol):
    def publish_analytics_graph(
        self,
        request: AnalyticsPublicationRequest,
        payload: AnalyticsPublicationPayload,
    ) -> AnalyticsPublicationReceipt: ...

    def read_published_graph(self, document_urn: str) -> dict[str, object]:
        """Perform a fresh read of the evidence a trust receipt must verify."""
        ...


class InMemoryAnalyticsPublisher:
    """Deterministic graph fake with the same read-back and idempotency rules."""

    def __init__(self, *, force_read_back_mismatch: bool = False) -> None:
        self.entities: dict[str, dict[str, object]] = {}
        self.lineage: set[tuple[str, str]] = set()
        self.documents: dict[str, dict[str, object]] = {}
        self._idempotency: dict[str, tuple[str, AnalyticsPublicationReceipt]] = {}
        self.force_read_back_mismatch = force_read_back_mismatch

    def publish_analytics_graph(
        self,
        request: AnalyticsPublicationRequest,
        payload: AnalyticsPublicationPayload,
    ) -> AnalyticsPublicationReceipt:
        if request.payload_hash != payload.payload_hash:
            raise ValueError("Publication request does not match payload")
        existing = self._idempotency.get(request.idempotency_key)
        if existing is not None:
            previous_hash, receipt = existing
            if previous_hash != payload.payload_hash:
                raise IdempotencyConflictError(
                    "Idempotency key reused with changed analytics content"
                )
            return duplicate_receipt(receipt)

        document_urn = next(
            urn for urn in request.target_urns if urn.startswith("urn:li:document:")
        )
        graph_urns = (ANALYTICS_FLOW_URN, ANALYTICS_JOB_URN, COHORT_OUTPUT_URN)
        existed = {urn for urn in (*graph_urns, document_urn) if urn in self.entities}
        self.entities[ANALYTICS_FLOW_URN] = {
            "type": "dataFlow",
            "status": "PUBLISHED",
        }
        self.entities[ANALYTICS_JOB_URN] = {
            "type": "dataJob",
            "flow": ANALYTICS_FLOW_URN,
            "status": "PUBLISHED",
        }
        self.entities[COHORT_OUTPUT_URN] = {
            "type": "dataset",
            "schema": payload.approved_output_schema,
            "status": "PUBLISHED",
        }
        self.lineage.update(payload.governed_lineage)
        document = {
            "type": "document",
            "title": payload.title,
            "text": payload.safe_markdown,
            "status": "PUBLISHED",
            "show_in_global_context": True,
            "related_asset_urns": payload.related_asset_urns,
            "custom_properties": _custom_properties(request, payload),
        }
        self.entities[document_urn] = document
        self.documents[document_urn] = document

        schema = self.entities[COHORT_OUTPUT_URN]["schema"]
        edges = tuple(sorted(self.lineage.intersection(payload.governed_lineage)))
        read_back = {
            "document": self.documents[document_urn],
            "output_schema": schema,
            "output_schema_types": tuple(
                (field, _output_type(field)) for field in schema
            ),
            "lineage": edges,
        }
        if self.force_read_back_mismatch:
            read_back["output_schema"] = (*payload.approved_output_schema, "raw_email")
        _verify_read_back(read_back, request, payload)
        fingerprint = canonical_sha256(read_back)
        receipt = make_publication_receipt(
            receipt_id=f"analytics-receipt:{uuid4().hex[:12]}",
            request_hash=request.request_hash,
            created_urns=tuple(
                urn for urn in (*graph_urns, document_urn) if urn not in existed
            ),
            updated_urns=tuple(
                urn for urn in (*graph_urns, document_urn) if urn in existed
            ),
            document_urn=document_urn,
            document_content_hash=sha256_text(payload.safe_markdown),
            verified_lineage_edges=edges,
            read_back_fingerprint=fingerprint,
            was_duplicate=False,
            published_at=request.requested_at,
        )
        self._idempotency[request.idempotency_key] = (payload.payload_hash, receipt)
        return receipt

    def search_documents(self, query: str) -> tuple[str, ...]:
        terms = query.lower().split()
        return tuple(
            urn
            for urn, document in self.documents.items()
            if all(
                term in f"{document['title']} {document['text']}".lower()
                for term in terms
            )
        )

    def read_published_graph(self, document_urn: str) -> dict[str, object]:
        if document_urn not in self.documents or COHORT_OUTPUT_URN not in self.entities:
            raise KeyError("Published DataHub graph is not readable")
        schema = tuple(self.entities[COHORT_OUTPUT_URN].get("schema", ()))
        expected = {
            *((urn, ANALYTICS_JOB_URN) for urn in INPUT_URNS),
            (ANALYTICS_JOB_URN, COHORT_OUTPUT_URN),
        }
        return {
            "document": self.documents[document_urn],
            "output_schema": schema,
            "output_schema_types": tuple(
                (field, _output_type(field)) for field in schema
            ),
            "lineage": tuple(sorted(self.lineage.intersection(expected))),
        }


class SDKAnalyticsPublisher:
    """Pinned SDK implementation of the verified analytics publication graph."""

    def __init__(
        self,
        server: str,
        token: str | None = None,
        *,
        client: Any | None = None,
    ) -> None:
        if client is None:
            from datahub.sdk import DataHubClient

            client = DataHubClient(server=server, token=token)
            client.test_connection()
        self._client = client
        self._idempotency: dict[str, tuple[str, AnalyticsPublicationReceipt]] = {}

    @staticmethod
    def _aspect(entity: Any, name: str) -> dict[str, Any]:
        aspects = (
            getattr(entity, "_aspects", None) or getattr(entity, "aspects", None) or {}
        )
        aspect = aspects.get(name) if isinstance(aspects, dict) else None
        if aspect is None:
            return {}
        value = aspect.to_obj() if hasattr(aspect, "to_obj") else aspect
        return value if isinstance(value, dict) else {}

    def publish_analytics_graph(
        self,
        request: AnalyticsPublicationRequest,
        payload: AnalyticsPublicationPayload,
    ) -> AnalyticsPublicationReceipt:
        from datahub.sdk.dataflow import DataFlow
        from datahub.sdk.datajob import DataJob
        from datahub.sdk.dataset import Dataset
        from datahub.sdk.document import Document

        if request.payload_hash != payload.payload_hash:
            raise ValueError("Publication request does not match payload")
        existing = self._idempotency.get(request.idempotency_key)
        if existing is not None:
            previous_hash, receipt = existing
            if previous_hash != payload.payload_hash:
                raise IdempotencyConflictError(
                    "Idempotency key reused with changed analytics content"
                )
            return duplicate_receipt(receipt)

        document_urn = next(
            urn for urn in request.target_urns if urn.startswith("urn:li:document:")
        )
        graph_urns = (ANALYTICS_FLOW_URN, ANALYTICS_JOB_URN, COHORT_OUTPUT_URN)
        existed: set[str] = set()
        for urn in (*graph_urns, document_urn):
            try:
                if self._client.entities.get(urn) is not None:
                    existed.add(urn)
            except Exception:
                pass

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
            description="Policy-gated aggregate analysis; no arbitrary SQL.",
            inlets=list(payload.related_asset_urns[:4]),
            outlets=[COHORT_OUTPUT_URN],
            owners=[ANALYTICS_OWNER_URN],
            domain=ANALYTICS_DOMAIN_URN,
            tags=[ANALYTICS_SYNTHETIC_TAG_URN],
        )
        output = Dataset(
            platform="duckdb",
            name="reglineage_probe_week_2_abandonment_cohorts",
            env="PROD",
            display_name="Approved week-two abandonment cohorts",
            description="Approved aggregate-only output from RegLineage.",
            schema=[
                (field, _output_type(field)) for field in payload.approved_output_schema
            ],
            owners=[ANALYTICS_OWNER_URN],
            domain=ANALYTICS_DOMAIN_URN,
            tags=[ANALYTICS_SYNTHETIC_TAG_URN],
        )
        for entity in (flow, job, output):
            self._client.entities.upsert(entity)
        for upstream, downstream in payload.governed_lineage:
            self._client.lineage.add_lineage(upstream=upstream, downstream=downstream)

        document = Document.create_document(
            id=document_urn.removeprefix("urn:li:document:"),
            title=payload.title,
            text=payload.safe_markdown,
            status="PUBLISHED",
            show_in_global_context=True,
            subtype="RegLineageGovernedAnalysis",
            related_assets=list(payload.related_asset_urns),
            owners=[ANALYTICS_OWNER_URN],
            domain=ANALYTICS_DOMAIN_URN,
            tags=[ANALYTICS_SYNTHETIC_TAG_URN],
            custom_properties=_custom_properties(request, payload),
        )
        self._client.entities.upsert(document)

        read_back: dict[str, object] | None = None
        last_error: Exception | None = None
        for _ in range(12):
            try:
                read_back = self._read_back(document_urn, payload.governed_lineage)
                _verify_read_back(read_back, request, payload)
                break
            except (KeyError, RuntimeError, ValueError) as exc:
                last_error = exc
                time.sleep(0.5)
        else:
            raise RuntimeError(f"DataHub analytics read-back failed: {last_error}")
        assert read_back is not None
        edges = tuple(read_back["lineage"])  # type: ignore[arg-type]
        receipt = make_publication_receipt(
            receipt_id=f"analytics-receipt:{uuid4().hex[:12]}",
            request_hash=request.request_hash,
            created_urns=tuple(
                urn for urn in (*graph_urns, document_urn) if urn not in existed
            ),
            updated_urns=tuple(
                urn for urn in (*graph_urns, document_urn) if urn in existed
            ),
            document_urn=document_urn,
            document_content_hash=sha256_text(payload.safe_markdown),
            verified_lineage_edges=edges,
            read_back_fingerprint=canonical_sha256(read_back),
            was_duplicate=False,
            published_at=request.requested_at,
        )
        self._idempotency[request.idempotency_key] = (payload.payload_hash, receipt)
        return receipt

    def read_published_graph(self, document_urn: str) -> dict[str, object]:
        lineage = (
            *((urn, ANALYTICS_JOB_URN) for urn in INPUT_URNS),
            (ANALYTICS_JOB_URN, COHORT_OUTPUT_URN),
        )
        return self._read_back(document_urn, lineage)

    def _read_back(
        self, document_urn: str, governed_lineage: tuple[tuple[str, str], ...]
    ) -> dict[str, object]:
        output = self._client.entities.get(COHORT_OUTPUT_URN)
        document = self._client.entities.get(document_urn)
        if output is None or document is None:
            raise KeyError("Published DataHub entities are not readable")
        schema_fields = self._aspect(output, "schemaMetadata").get("fields", []) or []
        fields = tuple(
            str(item.get("fieldPath"))
            for item in schema_fields
            if isinstance(item, dict) and item.get("fieldPath")
        )
        field_types = tuple(
            (str(item.get("fieldPath")), str(item.get("nativeDataType")))
            for item in schema_fields
            if isinstance(item, dict) and item.get("fieldPath")
        )
        info = self._aspect(document, "documentInfo")
        contents = info.get("contents") or {}
        text = str(contents.get("text") or info.get("text") or "")
        related: list[str] = []
        for item in info.get("relatedAssets", []) or []:
            if isinstance(item, dict):
                urn = item.get("asset") or item.get("urn") or item.get("destinationUrn")
                if urn:
                    related.append(str(urn))
            elif item:
                related.append(str(item))
        custom = {
            str(key): str(value)
            for key, value in (info.get("customProperties") or {}).items()
        }
        status_raw = info.get("status") or "PUBLISHED"
        status = (
            str(status_raw.get("state") or "PUBLISHED")
            if isinstance(status_raw, dict)
            else str(status_raw)
        )
        edges: list[tuple[str, str]] = []
        for upstream, downstream in governed_lineage:
            neighbors = self._client.lineage.get_lineage(
                source_urn=upstream, direction="downstream", max_hops=1
            )
            if downstream in {str(item.urn) for item in neighbors}:
                edges.append((upstream, downstream))
        return {
            "document": {
                "title": str(info.get("title") or ""),
                "text": text,
                "status": status,
                "show_in_global_context": bool(info.get("showInGlobalContext", True)),
                "related_asset_urns": tuple(sorted(related)),
                "custom_properties": custom,
            },
            "output_schema": fields,
            "output_schema_types": field_types,
            "lineage": tuple(sorted(edges)),
        }


def _custom_properties(
    request: AnalyticsPublicationRequest,
    payload: AnalyticsPublicationPayload,
) -> dict[str, str]:
    return {
        "publication_status": payload.publication_status,
        "purpose_hash": payload.purpose_hash,
        "approved_plan_hash": payload.approved_plan_hash,
        "compiled_query_hash": payload.compiled_query_hash,
        "attestation_hash": payload.attestation_hash,
        "manifest_hash": payload.manifest_hash,
        "permission_snapshot_hash": payload.permission_snapshot_hash,
        "metadata_snapshot_hashes": ",".join(payload.metadata_snapshot_hashes),
        "context_snapshot_hashes": ",".join(payload.context_snapshot_hashes),
        "policy_decision_hashes": ",".join(payload.policy_decision_hashes),
        "result_approval_hash": payload.result_approval_hash,
        "result_review_package_hash": payload.result_review_package_hash,
        "policy_engine_version": payload.policy_engine_version,
        "payload_hash": payload.payload_hash,
        "request_hash": request.request_hash,
        "idempotency_key": request.idempotency_key,
        "expiration": payload.expires_at.isoformat(),
        "reglineage_context_kind": "GOVERNED_ANALYSIS",
        "reglineage_approval_status": "APPROVED",
        "reglineage_jurisdiction": "US-CA",
        "reglineage_effective_at": request.requested_at.isoformat(),
        "reglineage_expires_at": payload.expires_at.isoformat(),
        "reglineage_artifact_hash": sha256_text(payload.safe_markdown),
        "synthetic_demo": "true",
    }


def _output_type(field: str) -> str:
    if field in {"cohort_size", "abandonment_count"}:
        return "BIGINT"
    if field == "week_2_abandonment_rate":
        return "DOUBLE"
    return "VARCHAR"


def _verify_read_back(
    read_back: dict[str, object],
    request: AnalyticsPublicationRequest,
    payload: AnalyticsPublicationPayload,
) -> None:
    document = read_back.get("document")
    if not isinstance(document, dict):
        raise RuntimeError("Context Document did not read back")
    if document.get("text") != payload.safe_markdown:
        raise RuntimeError("Context Document content mismatch")
    if str(document.get("status")) != "PUBLISHED":
        raise RuntimeError("Context Document is not published")
    if set(document.get("related_asset_urns", ())) != set(payload.related_asset_urns):
        raise RuntimeError("Context Document related assets mismatch")
    custom = document.get("custom_properties")
    if (
        not isinstance(custom, dict)
        or custom.get("payload_hash") != payload.payload_hash
    ):
        raise RuntimeError("Context Document payload hash mismatch")
    if custom.get("request_hash") != request.request_hash:
        raise RuntimeError("Context Document request hash mismatch")
    observed_schema = tuple(read_back.get("output_schema", ()))
    if len(observed_schema) != len(payload.approved_output_schema) or set(
        observed_schema
    ) != set(payload.approved_output_schema):
        raise RuntimeError("Published output schema mismatch")
    expected_types = {
        (field, _output_type(field)) for field in payload.approved_output_schema
    }
    if set(read_back.get("output_schema_types", ())) != expected_types:
        raise RuntimeError("Published output schema type mismatch")
    if set(read_back.get("lineage", ())) != set(payload.governed_lineage):
        raise RuntimeError("Published lineage mismatch")
