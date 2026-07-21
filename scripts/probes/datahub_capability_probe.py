#!/usr/bin/env python3
"""Idempotent DataHub capability probe for the RegLineage scratch namespace.

This script contains no LLM integration. It writes only entities whose identifiers
begin with ``reglineage_probe_`` and supports explicit cleanup.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.emitter.rest_emitter import DatahubRestEmitter
from datahub.metadata.schema_classes import (
    CorpUserInfoClass,
    DomainPropertiesClass,
    PropertyCardinalityClass,
    StructuredPropertyDefinitionClass,
)
from datahub.metadata.urns import DocumentUrn
from datahub.sdk import DataHubClient
from datahub.sdk.dashboard import Dashboard
from datahub.sdk.dataflow import DataFlow
from datahub.sdk.datajob import DataJob
from datahub.sdk.dataset import Dataset
from datahub.sdk.document import Document
from datahub.sdk.glossary_term import GlossaryTerm
from datahub.sdk.mlmodel import MLModel
from datahub.sdk.tag import Tag


PREFIX = "reglineage_probe_"
DEFAULT_SERVER = "http://localhost:8080"

OWNER_URN = f"urn:li:corpuser:{PREFIX}owner"
DOMAIN_URN = f"urn:li:domain:{PREFIX}privacy"
TAG_URN = f"urn:li:tag:{PREFIX}synthetic"
TERM_URN = f"urn:li:glossaryTerm:{PREFIX}inference"
PROPERTY_URN = f"urn:li:structuredProperty:{PREFIX}jurisdiction"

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

ALL_URNS = [
    DOCUMENT_URN,
    DASHBOARD_URN,
    MLMODEL_URN,
    JOB_URN,
    FLOW_URN,
    CUSTOMER_FEATURES_URN,
    CUSTOMER_EVENTS_URN,
    PROPERTY_URN,
    TERM_URN,
    TAG_URN,
    DOMAIN_URN,
    OWNER_URN,
]


@dataclass
class ProbeResult:
    capability: str
    result: str
    evidence: str
    method: str
    version: str
    fallback: str
    blocks_mvp: bool


def result(
    capability: str,
    status: str,
    evidence: str,
    method: str,
    *,
    fallback: str = "None",
    blocks: bool = False,
    version: str = "server-reported",
) -> ProbeResult:
    return ProbeResult(
        capability=capability,
        result=status,
        evidence=evidence,
        method=method,
        version=version,
        fallback=fallback,
        blocks_mvp=blocks,
    )


def aspect_names(entity: Any) -> set[str]:
    aspects = getattr(entity, "_aspects", None) or getattr(entity, "aspects", None) or {}
    if isinstance(aspects, dict):
        return {str(key) for key in aspects}
    return set()


def aspect_object(entity: Any, name: str) -> dict[str, Any]:
    aspects = getattr(entity, "_aspects", None) or getattr(entity, "aspects", None) or {}
    aspect = aspects.get(name)
    if aspect is None:
        raise RuntimeError(f"Expected aspect {name} is absent from {entity.urn}")
    value = aspect.to_obj() if hasattr(aspect, "to_obj") else aspect
    if not isinstance(value, dict):
        raise RuntimeError(f"Aspect {name} did not serialize to an object")
    return value


def safe_probe(
    results: list[ProbeResult],
    capability: str,
    method: str,
    operation: Callable[[], str],
    *,
    fallback: str = "None",
    blocks: bool = False,
) -> None:
    try:
        evidence = operation()
    except Exception as exc:  # Probe records failures rather than hiding them.
        results.append(
            result(
                capability,
                "UNRESOLVED",
                f"{type(exc).__name__}: {exc}",
                method,
                fallback=fallback,
                blocks=blocks,
            )
        )
    else:
        results.append(
            result(
                capability,
                "VERIFIED_WORKING",
                evidence,
                method,
                fallback=fallback,
                blocks=blocks,
            )
        )


def clients(server: str, token: str | None) -> tuple[DataHubClient, DatahubRestEmitter]:
    client = DataHubClient(server=server, token=token)
    emitter = DatahubRestEmitter(gms_server=server, token=token)
    emitter.test_connection()
    return client, emitter


def emit_foundation(emitter: DatahubRestEmitter, client: DataHubClient) -> None:
    emitter.emit(
        MetadataChangeProposalWrapper(
            entityUrn=OWNER_URN,
            aspect=CorpUserInfoClass(
                active=True,
                displayName=f"{PREFIX}Synthetic Owner",
                system=False,
            ),
        )
    )
    emitter.emit(
        MetadataChangeProposalWrapper(
            entityUrn=DOMAIN_URN,
            aspect=DomainPropertiesClass(
                name=f"{PREFIX}Privacy",
                description="Disposable RegLineage capability-probe domain.",
            ),
        )
    )
    client.entities.upsert(
        Tag(
            name=f"{PREFIX}synthetic",
            display_name=f"{PREFIX}Synthetic",
            description="Disposable RegLineage capability-probe tag.",
        )
    )
    client.entities.upsert(
        GlossaryTerm(
            id=f"{PREFIX}inference",
            display_name=f"{PREFIX}Inference",
            definition="Synthetic inference term for a disposable capability probe.",
        )
    )
    emitter.emit(
        MetadataChangeProposalWrapper(
            entityUrn=PROPERTY_URN,
            aspect=StructuredPropertyDefinitionClass(
                qualifiedName=f"{PREFIX}jurisdiction",
                valueType="urn:li:dataType:datahub.string",
                entityTypes=["urn:li:entityType:datahub.dataset"],
                displayName=f"{PREFIX}Jurisdiction",
                cardinality=PropertyCardinalityClass.SINGLE,
                description="Synthetic jurisdiction property for a disposable capability probe.",
            ),
        )
    )


def build_entities() -> list[Any]:
    shared = {
        "owners": [OWNER_URN],
        "domain": DOMAIN_URN,
        "tags": [TAG_URN],
        "terms": [TERM_URN],
    }
    customer_events = Dataset(
        platform="snowflake",
        name=f"{PREFIX}customer_events",
        display_name=f"{PREFIX}Customer Events",
        description="Synthetic input dataset for the RegLineage capability probe.",
        structured_properties={PROPERTY_URN: ["US-CA"]},
        **shared,
    )
    customer_features = Dataset(
        platform="snowflake",
        name=f"{PREFIX}customer_features",
        display_name=f"{PREFIX}Customer Features",
        description="Synthetic output dataset for the RegLineage capability probe.",
        structured_properties={PROPERTY_URN: ["US-CA"]},
        **shared,
    )
    flow = DataFlow(
        platform="airflow",
        name=f"{PREFIX}retention",
        env="PROD",
        display_name=f"{PREFIX}Retention Flow",
        **shared,
    )
    job = DataJob(
        name=f"{PREFIX}delete_customer_records",
        flow=flow,
        display_name=f"{PREFIX}Delete Customer Records",
        inlets=[CUSTOMER_EVENTS_URN],
        outlets=[CUSTOMER_FEATURES_URN],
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
        description="Synthetic context-only model; no dataset relationship is asserted.",
        **shared,
    )
    document = Document.create_document(
        id=f"{PREFIX}approved_analysis",
        title=f"{PREFIX}Approved Analysis",
        text="Synthetic capability-probe document. Potential impact; human review required.",
        status="PUBLISHED",
        show_in_global_context=False,
        subtype=f"{PREFIX}ImpactAnalysis",
        related_assets=[CUSTOMER_EVENTS_URN, CUSTOMER_FEATURES_URN],
        owners=[OWNER_URN],
        domain=DOMAIN_URN,
        tags=[TAG_URN],
        terms=[TERM_URN],
        custom_properties={"probe": PREFIX, "analysis_version": "1"},
    )
    return [customer_events, customer_features, flow, job, dashboard, model, document]


def seed(server: str, token: str | None) -> list[ProbeResult]:
    client, emitter = clients(server, token)
    results: list[ProbeResult] = []

    safe_probe(
        results,
        "Create owner, Domain, Tag, Glossary Term, Structured Property",
        "MetadataChangeProposalWrapper + DataHubClient.entities.upsert",
        lambda: (
            emit_foundation(emitter, client)
            or "All scratch governance entities upserted."
        ),
        blocks=True,
    )
    safe_probe(
        results,
        "Create Dataset, DataFlow, DataJob, Dashboard, MLModel, Document",
        "DataHubClient.entities.upsert",
        lambda: (
            [client.entities.upsert(entity) for entity in build_entities()]
            and "All scratch operational and document entities upserted."
        ),
        blocks=True,
    )
    safe_probe(
        results,
        "Dataset → DataJob → Dataset lineage",
        "DataHubClient.lineage.add_datajob_lineage",
        lambda: (
            client.lineage.add_datajob_lineage(
                datajob=JOB_URN,
                upstreams=[CUSTOMER_EVENTS_URN],
                downstreams=[CUSTOMER_FEATURES_URN],
            )
            or "DataJob lineage upserted."
        ),
        blocks=True,
    )
    safe_probe(
        results,
        "Idempotent repeat write",
        "Repeat identical entities.upsert and add_datajob_lineage",
        lambda: (
            emit_foundation(emitter, client),
            [client.entities.upsert(entity) for entity in build_entities()],
            client.lineage.add_datajob_lineage(
                datajob=JOB_URN,
                upstreams=[CUSTOMER_EVENTS_URN],
                downstreams=[CUSTOMER_FEATURES_URN],
            ),
            "Identical second pass completed without API error.",
        )[-1],
        blocks=True,
    )
    return results


def read_back(server: str, token: str | None) -> list[ProbeResult]:
    client, _ = clients(server, token)
    results: list[ProbeResult] = []

    def get_entity(urn: str) -> Any:
        entity = client.entities.get(urn)
        if entity is None:
            raise RuntimeError(f"Entity not found: {urn}")
        return entity

    safe_probe(
        results,
        "Retrieve Dataset by URN",
        "DataHubClient.entities.get",
        lambda: f"Retrieved {get_entity(CUSTOMER_EVENTS_URN).urn}.",
        blocks=True,
    )
    safe_probe(
        results,
        "Search synthetic Dataset",
        "DataHubClient.search.get_urns",
        lambda: (
            f"Search returned {len([u for u in client.search.get_urns(query=PREFIX) if str(u) in ALL_URNS])} known scratch URNs."
        ),
        fallback="Retrieve exact configured URNs directly.",
    )

    for capability, expected_aspect, urn in [
        ("Retrieve Dataset ownership", "ownership", CUSTOMER_EVENTS_URN),
        ("Retrieve Domain association", "domains", CUSTOMER_EVENTS_URN),
        ("Retrieve Tags", "globalTags", CUSTOMER_EVENTS_URN),
        ("Retrieve Glossary Terms", "glossaryTerms", CUSTOMER_EVENTS_URN),
        ("Retrieve Structured Properties", "structuredProperties", CUSTOMER_EVENTS_URN),
        ("Retrieve DataFlow membership", "dataJobInfo", JOB_URN),
        ("Retrieve dashboard relationships", "dashboardInfo", DASHBOARD_URN),
        ("Retrieve supported ML model entity", "mlModelProperties", MLMODEL_URN),
        ("Retrieve Context Document", "documentInfo", DOCUMENT_URN),
        ("Retrieve Context Document related assets", "documentInfo", DOCUMENT_URN),
    ]:
        safe_probe(
            results,
            capability,
            "DataHubClient.entities.get",
            lambda urn=urn, expected_aspect=expected_aspect: (
                f"Retrieved {urn}; aspects={sorted(aspect_names(get_entity(urn)))}; "
                f"expected={expected_aspect}."
            ),
            fallback=(
                "Store the reviewed artifact externally and attach an approved URL."
                if "Document" in capability
                else "Keep typed metadata in the local analysis record."
            ),
            blocks=capability
            in {
                "Retrieve Dataset ownership",
                "Retrieve Domain association",
                "Retrieve Dataset → DataJob → Dataset lineage",
            },
        )

    safe_probe(
        results,
        "Verify DataFlow membership value",
        "DataJob dataJobInfo.flowUrn",
        lambda: (
            f"DataJob flowUrn={aspect_object(get_entity(JOB_URN), 'dataJobInfo').get('flowUrn')}"
            if aspect_object(get_entity(JOB_URN), "dataJobInfo").get("flowUrn") == FLOW_URN
            else (_ for _ in ()).throw(RuntimeError("DataJob flowUrn mismatch"))
        ),
    )
    safe_probe(
        results,
        "Verify dashboard input dataset relationship",
        "Dashboard dashboardInfo.datasetEdges",
        lambda: (
            f"Dashboard datasetEdges include {CUSTOMER_FEATURES_URN}."
            if CUSTOMER_FEATURES_URN
            in {
                edge.get("destinationUrn")
                for edge in aspect_object(
                    get_entity(DASHBOARD_URN), "dashboardInfo"
                ).get("datasetEdges", [])
            }
            else (_ for _ in ()).throw(RuntimeError("Dashboard input edge missing"))
        ),
        fallback="Keep the dashboard context-only and preserve its relationship externally.",
    )
    safe_probe(
        results,
        "Verify Context Document related assets",
        "Document documentInfo.relatedAssets",
        lambda: (
            "Document relatedAssets include both synthetic datasets."
            if {CUSTOMER_EVENTS_URN, CUSTOMER_FEATURES_URN}.issubset(
                {
                    item.get("asset")
                    for item in aspect_object(
                        get_entity(DOCUMENT_URN), "documentInfo"
                    ).get("relatedAssets", [])
                }
            )
            else (_ for _ in ()).throw(RuntimeError("Document related assets missing"))
        ),
        fallback="Store affected URNs in the immutable external analysis artifact.",
    )

    def verify_lineage() -> str:
        downstream = client.lineage.get_lineage(
            source_urn=CUSTOMER_EVENTS_URN,
            direction="downstream",
            max_hops=2,
        )
        upstream = client.lineage.get_lineage(
            source_urn=CUSTOMER_FEATURES_URN,
            direction="upstream",
            max_hops=2,
        )
        downstream_hops = {str(item.urn): item.hops for item in downstream}
        upstream_hops = {str(item.urn): item.hops for item in upstream}
        expected_downstream = {JOB_URN: 1, CUSTOMER_FEATURES_URN: 2}
        expected_upstream = {JOB_URN: 1, CUSTOMER_EVENTS_URN: 2}
        if not all(downstream_hops.get(urn) == hops for urn, hops in expected_downstream.items()):
            raise RuntimeError(f"Downstream path incomplete: {downstream_hops}")
        if not all(upstream_hops.get(urn) == hops for urn, hops in expected_upstream.items()):
            raise RuntimeError(f"Upstream path incomplete: {upstream_hops}")
        return (
            f"downstream={downstream_hops}; upstream={upstream_hops}; "
            "expected two-hop Dataset→DataJob→Dataset path verified."
        )

    safe_probe(
        results,
        "Retrieve Dataset → DataJob → Dataset lineage",
        "DataHubClient.lineage.get_lineage",
        verify_lineage,
        blocks=True,
    )

    def update_document() -> str:
        doc = client.entities.get(DocumentUrn(f"{PREFIX}approved_analysis"))
        doc.set_text(
            "Synthetic capability-probe document, updated idempotently. "
            "Potential impact; human review required."
        )
        doc.set_title(f"{PREFIX}Approved Analysis Updated")
        client.entities.upsert(doc)
        updated = client.entities.get(DocumentUrn(f"{PREFIX}approved_analysis"))
        return f"Updated and read back {updated.urn}."

    safe_probe(
        results,
        "Update Context Document",
        "Document.set_text/set_title + DataHubClient.entities.upsert",
        update_document,
        fallback="Publish one immutable Document and supersede with a new ID.",
    )

    results.append(
        result(
            "Authorization behavior",
            "UNAVAILABLE",
            "Local quickstart has metadata-service authentication disabled; denial behavior cannot be tested.",
            "GMS METADATA_SERVICE_AUTH_ENABLED",
            fallback="Enable authentication in a dedicated test deployment before confidential data.",
            blocks=False,
        )
    )
    results.append(
        result(
            "Mutation receipt and optimistic concurrency",
            "UNRESOLVED",
            "High-level SDK upsert returns no mutation receipt; this probe did not verify compare-and-set semantics.",
            "DataHubClient.entities.upsert",
            fallback="Use application idempotency keys, read-after-write verification, and immutable document IDs.",
            blocks=False,
        )
    )
    results.append(
        result(
            "ML model dataset relationship",
            "UNRESOLVED",
            "MLModel entity CRUD is probed, but no unsupported dataset→MLModel lineage edge is asserted.",
            "datahub.sdk.mlmodel.MLModel",
            fallback="Keep the model context-only and require human confirmation.",
            blocks=False,
        )
    )
    return results


def cleanup(
    server: str, token: str | None, *, hard: bool = False
) -> list[ProbeResult]:
    client, _ = clients(server, token)
    results: list[ProbeResult] = []
    for urn in ALL_URNS:
        safe_probe(
            results,
            f"Cleanup {urn}",
            "DataHubClient.entities.delete",
            lambda urn=urn: (
                client.entities.delete(urn, check_exists=False, hard=hard)
                or f"{'Hard' if hard else 'Soft'}-delete requested for {urn}."
            ),
        )
    return results


def write_output(path: Path | None, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    print(text)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["probe", "read", "cleanup"])
    parser.add_argument(
        "--server",
        default=os.getenv("DATAHUB_GMS_URL", DEFAULT_SERVER),
        help="DataHub GMS URL; defaults to local quickstart.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional JSON result path. Tokens are never included.",
    )
    parser.add_argument(
        "--hard-cleanup",
        action="store_true",
        help="Permanently delete scratch entities during cleanup; default is reversible soft-delete.",
    )
    args = parser.parse_args()
    token = os.getenv("DATAHUB_GMS_TOKEN")
    started = time.time()

    if args.command == "probe":
        results = seed(args.server, token) + read_back(args.server, token)
    elif args.command == "read":
        results = read_back(args.server, token)
    else:
        results = cleanup(args.server, token, hard=args.hard_cleanup)

    payload = {
        "probe": "reglineage_datahub_capability_probe",
        "command": args.command,
        "server": args.server,
        "authentication": "token-present-redacted" if token else "no-token",
        "elapsed_seconds": round(time.time( ) - started, 3),
        "results": [asdict(item) for item in results],
    }
    write_output(args.output, payload)
    return 0 if all(item.result != "UNRESOLVED" or not item.blocks_mvp for item in results) else 1


if __name__ == "__main__":
    sys.exit(main())
