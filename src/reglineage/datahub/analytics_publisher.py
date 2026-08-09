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
from reglineage.analytics.output_schema import (
    DATASET_DESCRIPTION,
    FLOW_DESCRIPTION,
    JOB_DESCRIPTION,
    build_field_lineage,
    column_lineage_dict,
    field_lineage_summary,
    output_type,
    schema_triples,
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


def _urns(values: object) -> tuple[str, ...]:
    parsed: list[str] = []
    for item in values if isinstance(values, (list, tuple)) else ():
        if isinstance(item, dict):
            value = item.get("urn") or item.get("dataset") or item.get("string")
        else:
            value = item
        if value:
            parsed.append(str(value))
    return tuple(parsed)


def _schema_field(urn: str) -> tuple[str, str] | None:
    prefix = "urn:li:schemaField:("
    if not urn.startswith(prefix) or not urn.endswith(")"):
        return None
    try:
        dataset, field = urn[len(prefix) : -1].rsplit(",", 1)
    except ValueError:
        return None
    return dataset, field


def _fine_grained_lineage(aspect: dict[str, Any]) -> tuple[dict[str, object], ...]:
    mappings: dict[str, dict[str, set[str]]] = {}
    for item in aspect.get("fineGrainedLineages", ()) or ():
        if not isinstance(item, dict):
            continue
        upstreams = tuple(
            value
            for urn in _urns(item.get("upstreams", ()))
            for value in (_schema_field(urn),)
            if value is not None
        )
        downstreams = tuple(
            value
            for urn in _urns(item.get("downstreams", ()))
            for value in (_schema_field(urn),)
            if value is not None and value[0] == COHORT_OUTPUT_URN
        )
        for upstream_dataset, upstream_field in upstreams:
            columns = mappings.setdefault(upstream_dataset, {})
            for _, downstream_field in downstreams:
                columns.setdefault(downstream_field, set()).add(upstream_field)
    return tuple(
        {
            "upstream_dataset_urn": urn,
            "column_lineage": {
                downstream: sorted(upstreams)
                for downstream, upstreams in sorted(mappings.get(urn, {}).items())
            },
        }
        for urn in INPUT_URNS
        if mappings.get(urn)
    )


@runtime_checkable
class AnalyticsPublisher(Protocol):
    def publish_analytics_graph(
        self,
        request: AnalyticsPublicationRequest,
        payload: AnalyticsPublicationPayload,
    ) -> AnalyticsPublicationReceipt: ...

    def read_published_graph(self, document_urn: str) -> dict[str, object]:
        """Freshly read published DataHub graph evidence, never source tables."""
        ...


class InMemoryAnalyticsPublisher:
    """Deterministic graph fake with the same read-back and idempotency rules."""

    def __init__(self, *, force_read_back_mismatch: bool = False) -> None:
        self.entities: dict[str, dict[str, object]] = {}
        self.lineage: set[tuple[str, str]] = set()
        self.field_lineage: dict[str, dict[str, list[str]]] = {}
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
            "description": FLOW_DESCRIPTION,
        }
        self.entities[ANALYTICS_JOB_URN] = {
            "type": "dataJob",
            "flow": ANALYTICS_FLOW_URN,
            "status": "PUBLISHED",
            "description": JOB_DESCRIPTION,
            "inlets": payload.source_dataset_urns,
            "outlets": (COHORT_OUTPUT_URN,),
        }
        schema_meta = schema_triples(payload.approved_output_schema)
        self.entities[COHORT_OUTPUT_URN] = {
            "type": "dataset",
            "schema": payload.approved_output_schema,
            "schema_types": tuple((name, native) for name, native, _ in schema_meta),
            "schema_descriptions": {
                name: description for name, _, description in schema_meta
            },
            "description": DATASET_DESCRIPTION,
            "status": "PUBLISHED",
            "output_class": "AGGREGATE_ONLY",
        }
        self.lineage.update(payload.governed_lineage)
        for mapping in payload.field_lineage:
            self.field_lineage[mapping.upstream_dataset_urn] = column_lineage_dict(
                mapping
            )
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
            "dataflow_urn": ANALYTICS_FLOW_URN,
            "datajob_urn": ANALYTICS_JOB_URN,
            "output_dataset_urn": COHORT_OUTPUT_URN,
            "document": self.documents[document_urn],
            "output_schema": schema,
            "output_schema_types": tuple(
                self.entities[COHORT_OUTPUT_URN]["schema_types"]
            ),
            "lineage": edges,
            "job_inlets": self.entities[ANALYTICS_JOB_URN]["inlets"],
            "job_outlets": self.entities[ANALYTICS_JOB_URN]["outlets"],
            "field_lineage": tuple(
                {
                    "upstream_dataset_urn": urn,
                    "column_lineage": self.field_lineage[urn],
                }
                for urn in INPUT_URNS
                if urn in self.field_lineage
            ),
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
        flow = self.entities.get(ANALYTICS_FLOW_URN)
        job = self.entities.get(ANALYTICS_JOB_URN, {})
        output = self.entities.get(COHORT_OUTPUT_URN, {})
        document = self.documents.get(document_urn)
        schema = tuple(output.get("schema", ()))
        expected = {
            *((urn, ANALYTICS_JOB_URN) for urn in INPUT_URNS),
            (ANALYTICS_JOB_URN, COHORT_OUTPUT_URN),
        }
        return {
            "dataflow_urn": (
                ANALYTICS_FLOW_URN
                if flow and flow.get("type") == "dataFlow"
                else None
            ),
            "datajob_urn": (
                ANALYTICS_JOB_URN
                if job and job.get("type") == "dataJob"
                else None
            ),
            "output_dataset_urn": (
                COHORT_OUTPUT_URN
                if output and output.get("type") == "dataset"
                else None
            ),
            "document": document,
            "output_schema": schema,
            "output_schema_types": tuple(output.get("schema_types", ())),
            "lineage": tuple(sorted(self.lineage.intersection(expected))),
            "job_inlets": tuple(job.get("inlets", ())),
            "job_outlets": tuple(job.get("outlets", ())),
            "field_lineage": tuple(
                {
                    "upstream_dataset_urn": urn,
                    "column_lineage": self.field_lineage[urn],
                }
                for urn in INPUT_URNS
                if urn in self.field_lineage
            ),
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
            description=FLOW_DESCRIPTION,
            owners=[ANALYTICS_OWNER_URN],
            domain=ANALYTICS_DOMAIN_URN,
            tags=[ANALYTICS_SYNTHETIC_TAG_URN],
        )
        # Explicit source inlets — never slice related_asset_urns.
        job = DataJob(
            name="reglineage_probe_week_2_abandonment_analysis",
            flow=flow,
            display_name="Governed week-two abandonment analysis",
            description=JOB_DESCRIPTION,
            inlets=list(payload.source_dataset_urns),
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
            description=DATASET_DESCRIPTION,
            schema=list(schema_triples(payload.approved_output_schema)),
            owners=[ANALYTICS_OWNER_URN],
            domain=ANALYTICS_DOMAIN_URN,
            tags=[ANALYTICS_SYNTHETIC_TAG_URN],
            custom_properties={
                "reglineage_output_class": "AGGREGATE_ONLY",
                "reglineage_raw_identifier": "false",
                "synthetic_demo": "true",
            },
        )
        for entity in (flow, job, output):
            self._client.entities.upsert(entity)
        # Process lineage: dataset → DataJob → output (five governed edges).
        for upstream, downstream in payload.governed_lineage:
            self._client.lineage.add_lineage(upstream=upstream, downstream=downstream)
        # Field lineage: dataset → dataset CLL (SDK constraint; separate from process).
        for mapping in payload.field_lineage:
            self._client.lineage.add_lineage(
                upstream=mapping.upstream_dataset_urn,
                downstream=COHORT_OUTPUT_URN,
                column_lineage=column_lineage_dict(mapping),
            )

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
                read_back = self._read_back(
                    document_urn,
                    payload.governed_lineage,
                )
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
        read_back = self._read_back(document_urn, lineage)
        return read_back

    def _read_back(
        self,
        document_urn: str,
        governed_lineage: tuple[tuple[str, str], ...],
    ) -> dict[str, object]:
        flow = self._client.entities.get(ANALYTICS_FLOW_URN)
        output = self._client.entities.get(COHORT_OUTPUT_URN)
        document = self._client.entities.get(document_urn)
        job = self._client.entities.get(ANALYTICS_JOB_URN)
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
        settings = self._aspect(document, "documentSettings")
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
        status_raw = info.get("status")
        status = (
            str(status_raw.get("state") or "")
            if isinstance(status_raw, dict)
            else str(status_raw or "")
        )
        edges: list[tuple[str, str]] = []
        for upstream, downstream in governed_lineage:
            neighbors = self._client.lineage.get_lineage(
                source_urn=upstream, direction="downstream", max_hops=1
            )
            if downstream in {str(item.urn) for item in neighbors}:
                edges.append((upstream, downstream))
        job_input = self._aspect(job, "dataJobInputOutput")
        job_inlets = _urns(
            job_input.get("inputDatasets") or job_input.get("inputs") or []
        )
        job_outlets = _urns(
            job_input.get("outputDatasets") or job_input.get("outputs") or []
        )
        field_lineage_observed = _fine_grained_lineage(
            self._aspect(output, "upstreamLineage")
        )
        return {
            "dataflow_urn": ANALYTICS_FLOW_URN if flow is not None else None,
            "datajob_urn": ANALYTICS_JOB_URN if job is not None else None,
            "output_dataset_urn": COHORT_OUTPUT_URN if output is not None else None,
            "document": {
                "title": str(info.get("title") or ""),
                "text": text,
                "status": status,
                "show_in_global_context": settings.get("showInGlobalContext", True),
                "related_asset_urns": tuple(sorted(related)),
                "custom_properties": custom,
            } if document is not None else None,
            "output_schema": fields,
            "output_schema_types": field_types,
            "lineage": tuple(sorted(edges)),
            "job_inlets": job_inlets,
            "job_outlets": job_outlets,
            "field_lineage": field_lineage_observed,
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
        "metadata_evidence_hash": canonical_sha256(payload.metadata_snapshot_hashes),
        "context_snapshot_hashes": ",".join(payload.context_snapshot_hashes),
        "policy_document_urn": payload.policy_document_urn,
        "policy_id": payload.policy_id,
        "policy_version": str(payload.policy_version),
        "policy_contract_hash": payload.policy_contract_hash,
        "policy_resolution_set_fingerprint": (
            payload.policy_resolution_set_fingerprint
        ),
        "source_gateway_identity": payload.source_gateway_identity,
        "source_snapshot_anchors": canonical_sha256(payload.source_snapshot_anchors),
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
        "reglineage_output_class": "AGGREGATE_ONLY",
        "reglineage_show_in_global_context": "true",
        "reglineage_field_lineage_count": str(len(payload.field_lineage)),
        "synthetic_demo": "true",
    }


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
    if document.get("show_in_global_context") is not True:
        raise RuntimeError("Context Document is not globally visible")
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
    if custom.get("reglineage_show_in_global_context") != "true":
        raise RuntimeError("Context Document global-context evidence mismatch")
    expected_context = ",".join(payload.context_snapshot_hashes)
    if custom.get("context_snapshot_hashes") != expected_context:
        raise RuntimeError("Context Document context snapshot hash mismatch")
    if custom.get("metadata_evidence_hash") != canonical_sha256(
        payload.metadata_snapshot_hashes
    ):
        raise RuntimeError("Context Document metadata evidence hash mismatch")
    anchors = {
        "policy_document_urn": payload.policy_document_urn,
        "policy_id": payload.policy_id,
        "policy_version": str(payload.policy_version),
        "policy_contract_hash": payload.policy_contract_hash,
        "policy_resolution_set_fingerprint": (
            payload.policy_resolution_set_fingerprint
        ),
        "source_gateway_identity": payload.source_gateway_identity,
        "source_snapshot_anchors": canonical_sha256(
            payload.source_snapshot_anchors
        ),
    }
    if any(custom.get(name) != expected for name, expected in anchors.items()):
        raise RuntimeError("Context Document policy or source anchor mismatch")
    observed_schema = tuple(read_back.get("output_schema", ()))
    if len(observed_schema) != len(payload.approved_output_schema) or set(
        observed_schema
    ) != set(payload.approved_output_schema):
        raise RuntimeError("Published output schema mismatch")
    expected_types = {
        (field, output_type(field)) for field in payload.approved_output_schema
    }
    if set(read_back.get("output_schema_types", ())) != expected_types:
        raise RuntimeError("Published output schema type mismatch")
    if set(read_back.get("lineage", ())) != set(payload.governed_lineage):
        raise RuntimeError("Published lineage mismatch")
    if read_back.get("dataflow_urn") != ANALYTICS_FLOW_URN:
        raise RuntimeError("Published DataFlow missing")
    if read_back.get("datajob_urn") != ANALYTICS_JOB_URN:
        raise RuntimeError("Published DataJob missing")
    if read_back.get("output_dataset_urn") != COHORT_OUTPUT_URN:
        raise RuntimeError("Published output Dataset missing")
    job_inlets = tuple(read_back.get("job_inlets", ()))
    if set(job_inlets) != set(payload.source_dataset_urns):
        raise RuntimeError("Published DataJob inlets mismatch")
    if tuple(read_back.get("job_outlets", ())) != (COHORT_OUTPUT_URN,):
        raise RuntimeError("Published DataJob outlets mismatch")
    if canonical_sha256(read_back.get("field_lineage", ())) != canonical_sha256(
        field_lineage_summary(payload.field_lineage)
    ):
        raise RuntimeError("Published fine-grained lineage mismatch")
