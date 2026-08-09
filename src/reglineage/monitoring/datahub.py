"""DataHub graph representation and narrow adapter contracts for the taxi demo."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from reglineage.canonical import canonical_json

from .models import (
    ContextDocument,
    ContextPatch,
    FineGrainedLineage,
    GovernanceSnapshot,
    GovernanceTarget,
    GraphEntity,
    JobMembership,
    PublicationManifest,
    RegisteredToolDependency,
    RepairValidationApproval,
    RepairValidationEvidence,
    hashed,
)

PLATFORM = "urn:li:dataPlatform:duckdb"
OWNER_URN = "urn:li:corpuser:reglineage_probe_data_owner"
DOMAIN_URN = "urn:li:domain:reglineage_probe_nyc_taxi"
CLASSIFICATION = "urn:li:tag:reglineage_probe_historical_public_data"


TAXI_RAW_URN = "urn:li:dataset:(urn:li:dataPlatform:external,nyc_tlc.yellow_tripdata_2024_01,PROD)"
TAXI_LOOKUP_URN = "urn:li:dataset:(urn:li:dataPlatform:external,nyc_tlc.taxi_zone_lookup,PROD)"
TAXI_REPLAY_URN = "urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.replayed_yellow_trips,PROD)"
TAXI_REGISTERED_OUTPUT_URN = "urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.pickup_zone_revenue_v1,PROD)"
TAXI_OVERALL_OUTPUT_URN = "urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.overall_revenue_v1,PROD)"
TAXI_REPAIR_CANDIDATE_URN = "urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.pickup_borough_candidate_v2,PROD)"
TAXI_BOROUGH_OUTPUT_URN = "urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.pickup_borough_revenue_v2,PROD)"
TAXI_FLOW_URN = "urn:li:dataFlow:(duckdb,reglineage.nyc_taxi.replay_and_aggregate,PROD)"
TAXI_REPLAY_JOB_URN = f"urn:li:dataJob:({TAXI_FLOW_URN},replay_historical_rows)"
TAXI_ZONE_JOB_URN = f"urn:li:dataJob:({TAXI_FLOW_URN},taxi_revenue_by_pickup_zone_v1)"
TAXI_OVERALL_JOB_URN = f"urn:li:dataJob:({TAXI_FLOW_URN},taxi_revenue_overall_v1)"
TAXI_BOROUGH_CANDIDATE_JOB_URN = f"urn:li:dataJob:({TAXI_FLOW_URN},materialize_pickup_borough_candidate_v2)"
TAXI_BOROUGH_JOB_URN = f"urn:li:dataJob:({TAXI_FLOW_URN},taxi_revenue_by_pickup_borough_v2)"

ZONE_TOOL_ID = "taxi_revenue_by_pickup_zone_v1"
OVERALL_TOOL_ID = "taxi_revenue_overall_v1"
BOROUGH_TOOL_ID = "taxi_revenue_by_pickup_borough_v2"

PULOCATION_TARGET = GovernanceTarget(
    dataset_urn=TAXI_REPLAY_URN,
    field_path="PULocationID",
    stream_id="datahub-poll:nyc-taxi-replay:PULocationID",
    required_aspects=(
        "schemaMetadata",
        "ownership",
        "datasetProfile",
        "classification",
        "domains",
        "policyProperties",
        "lineage",
    ),
)

ENFORCING_ASPECTS = (
    "schemaMetadata",
    "datasetProfile",
    "classification",
    "domains",
    "policyProperties",
    "permissionProperties",
    "consentProperties",
    "lineage",
)


def field_urn(dataset_urn: str, field_path: str) -> str:
    return f"urn:li:schemaField:({dataset_urn},{field_path})"


TOOL_DEPENDENCIES = (
    hashed(
        RegisteredToolDependency,
        tool_id=ZONE_TOOL_ID,
        tool_version="v1",
        datasets=(TAXI_REPLAY_URN,),
        fields=(
            f"{TAXI_REPLAY_URN}#pickup_at",
            f"{TAXI_REPLAY_URN}#PULocationID",
            f"{TAXI_REPLAY_URN}#total_amount",
        ),
        operations=("READ", "FILTER", "GROUP", "COUNT", "SUM"),
        lineage_urns=(
            TAXI_RAW_URN,
            TAXI_REPLAY_URN,
            TAXI_ZONE_JOB_URN,
            TAXI_REGISTERED_OUTPUT_URN,
        ),
        enforcing_aspects=ENFORCING_ASPECTS,
    ),
    hashed(
        RegisteredToolDependency,
        tool_id=OVERALL_TOOL_ID,
        tool_version="v1",
        datasets=(TAXI_REPLAY_URN,),
        fields=(f"{TAXI_REPLAY_URN}#pickup_at", f"{TAXI_REPLAY_URN}#total_amount"),
        operations=("READ", "FILTER", "COUNT", "SUM"),
        lineage_urns=(TAXI_RAW_URN, TAXI_REPLAY_URN, TAXI_OVERALL_JOB_URN, TAXI_OVERALL_OUTPUT_URN),
        enforcing_aspects=ENFORCING_ASPECTS,
    ),
    hashed(
        RegisteredToolDependency,
        tool_id=BOROUGH_TOOL_ID,
        tool_version="v2",
        datasets=(TAXI_REPLAY_URN, TAXI_LOOKUP_URN),
        fields=(
            f"{TAXI_REPLAY_URN}#pickup_at",
            f"{TAXI_REPLAY_URN}#PULocationID",
            f"{TAXI_REPLAY_URN}#total_amount",
            f"{TAXI_LOOKUP_URN}#LocationID",
            f"{TAXI_LOOKUP_URN}#Borough",
            f"{TAXI_REPAIR_CANDIDATE_URN}#pickup_at",
            f"{TAXI_REPAIR_CANDIDATE_URN}#borough",
            f"{TAXI_REPAIR_CANDIDATE_URN}#total_amount",
        ),
        operations=("READ", "FILTER", "JOIN", "GROUP", "COUNT", "SUM"),
        lineage_urns=(
            TAXI_RAW_URN,
            TAXI_LOOKUP_URN,
            TAXI_REPLAY_URN,
            TAXI_REPAIR_CANDIDATE_URN,
            TAXI_BOROUGH_CANDIDATE_JOB_URN,
            TAXI_BOROUGH_JOB_URN,
            TAXI_BOROUGH_OUTPUT_URN,
        ),
        enforcing_aspects=ENFORCING_ASPECTS,
    ),
)


@runtime_checkable
class GovernanceAspectGateway(Protocol):
    """Exact complete-snapshot reads plus compare-and-set aspect replacement."""

    def read_governance_snapshot(self, target: GovernanceTarget) -> GovernanceSnapshot:
        ...

    def replace_governance_aspects(
        self,
        target: GovernanceTarget,
        aspects: tuple,
        *,
        expected_snapshot_hash: str,
        allowed_processing_modes: tuple[str, ...],
    ) -> GovernanceSnapshot:
        ...


@runtime_checkable
class ContextPatchGateway(Protocol):
    """Publish then freshly read the exact manifest; partial writes remain visible."""

    def publish_context_patch(self, manifest: PublicationManifest) -> None:
        ...

    def read_context_patch(self, manifest_id: str) -> dict[str, object]:
        ...


_SCHEMAS = {
    TAXI_RAW_URN: (
        ("VendorID", "INTEGER"),
        ("tpep_pickup_datetime", "TIMESTAMP"),
        ("tpep_dropoff_datetime", "TIMESTAMP"),
        ("passenger_count", "BIGINT"),
        ("trip_distance", "DOUBLE"),
        ("RatecodeID", "BIGINT"),
        ("store_and_fwd_flag", "VARCHAR"),
        ("PULocationID", "INTEGER"),
        ("DOLocationID", "INTEGER"),
        ("payment_type", "BIGINT"),
        ("fare_amount", "DOUBLE"),
        ("extra", "DOUBLE"),
        ("mta_tax", "DOUBLE"),
        ("tip_amount", "DOUBLE"),
        ("tolls_amount", "DOUBLE"),
        ("improvement_surcharge", "DOUBLE"),
        ("total_amount", "DOUBLE"),
        ("congestion_surcharge", "DOUBLE"),
        ("Airport_fee", "DOUBLE"),
    ),
    TAXI_LOOKUP_URN: (
        ("LocationID", "BIGINT"),
        ("Borough", "VARCHAR"),
        ("Zone", "VARCHAR"),
        ("service_zone", "VARCHAR"),
    ),
    TAXI_REPLAY_URN: (
        ("source_record_id", "BIGINT"),
        ("replay_sequence", "BIGINT"),
        ("pickup_at", "TIMESTAMP"),
        ("PULocationID", "INTEGER"),
        ("total_amount", "DECIMAL(18,2)"),
        ("batch_id", "VARCHAR"),
        ("truth_label", "VARCHAR"),
    ),
    TAXI_REGISTERED_OUTPUT_URN: (
        ("pickup_zone_id", "INTEGER"),
        ("trip_count", "BIGINT"),
        ("total_revenue", "DECIMAL(18,2)"),
    ),
    TAXI_OVERALL_OUTPUT_URN: (
        ("trip_count", "BIGINT"),
        ("total_revenue", "DECIMAL(18,2)"),
    ),
    TAXI_REPAIR_CANDIDATE_URN: (
        ("source_record_id", "BIGINT"),
        ("pickup_at", "TIMESTAMP"),
        ("borough", "VARCHAR"),
        ("total_amount", "DECIMAL(18,2)"),
    ),
    TAXI_BOROUGH_OUTPUT_URN: (
        ("borough", "VARCHAR"),
        ("trip_count", "BIGINT"),
        ("total_revenue", "DECIMAL(18,2)"),
    ),
}


def _entity(
    urn: str,
    entity_type: str,
    name: str,
    *,
    properties: tuple[tuple[str, str], ...] = (),
) -> GraphEntity:
    schema = _SCHEMAS.get(urn, ())
    truth_label = (
        "HISTORICAL"
        if urn in {TAXI_RAW_URN, TAXI_LOOKUP_URN}
        else "LIVE_REPLAYED"
        if urn == TAXI_REPLAY_URN
        else "INFERRED"
    )
    output_urns = {TAXI_REGISTERED_OUTPUT_URN, TAXI_OVERALL_OUTPUT_URN, TAXI_BOROUGH_OUTPUT_URN}
    if urn in output_urns:
        output_class = "AGGREGATE_ONLY"
        quality = (("schema_complete", "PASS"), ("aggregate_only_schema", "PASS"))
    elif urn == TAXI_REPAIR_CANDIDATE_URN:
        output_class = "INTERNAL_QUARANTINED"
        quality = (("schema_complete", "PASS"), ("quarantined_not_egress", "PASS"))
    else:
        output_class = "SOURCE"
        quality = (("schema_complete", "PASS"),) if schema else ()
    return hashed(
        GraphEntity,
        urn=urn,
        entity_type=entity_type,
        name=name,
        schema_fields=schema,
        owners=(OWNER_URN,),
        domain=DOMAIN_URN,
        classifications=(CLASSIFICATION,),
        quality_assertions=quality,
        structured_properties=(
            ("reglineage_truth_label", truth_label),
            ("reglineage_output_class", output_class),
            *properties,
        ),
    )


def _document(
    urn: str,
    kind: str,
    title: str,
    body: object,
    related: tuple[str, ...],
    properties: tuple[tuple[str, str], ...],
) -> ContextDocument:
    return hashed(
        ContextDocument,
        document_urn=urn,
        context_kind=kind,
        title=title,
        body_json=canonical_json(body),
        related_urns=related,
        custom_properties=properties,
    )


def build_publication_manifest(
    patch: ContextPatch,
    evidence: RepairValidationEvidence,
    repair_approval: RepairValidationApproval,
) -> PublicationManifest:
    """Build the exact graph and Context Documents a human authorizes."""

    if evidence.evidence_hash not in patch.evidence_hashes:
        raise ValueError("ContextPatch does not bind the repair-validation evidence")
    if repair_approval.approval_hash != patch.repair_approval_hash:
        raise ValueError("ContextPatch does not bind the repair validation approval")
    if repair_approval.repair_validation_hash != evidence.evidence_hash:
        raise ValueError("Repair validation approval does not bind this validation evidence")

    entities = (
        _entity(TAXI_RAW_URN, "DATASET", "NYC Taxi historical raw"),
        _entity(TAXI_LOOKUP_URN, "DATASET", "NYC Taxi zone lookup"),
        _entity(TAXI_REPLAY_URN, "DATASET", "NYC Taxi accelerated replay"),
        _entity(
            TAXI_REGISTERED_OUTPUT_URN,
            "DATASET",
            "reglineage.nyc_taxi.pickup_zone_revenue_v1",
            properties=(("reglineage_tool", f"{ZONE_TOOL_ID}@v1"),),
        ),
        _entity(
            TAXI_OVERALL_OUTPUT_URN,
            "DATASET",
            "reglineage.nyc_taxi.overall_revenue_v1",
            properties=(("reglineage_tool", f"{OVERALL_TOOL_ID}@v1"),),
        ),
        _entity(
            TAXI_REPAIR_CANDIDATE_URN,
            "DATASET",
            "reglineage.nyc_taxi.pickup_borough_candidate_v2",
            properties=(
                ("reglineage_tool", f"{BOROUGH_TOOL_ID}@v2"),
                ("reglineage_activation", "QUARANTINED_NOT_EGRESS"),
            ),
        ),
        _entity(
            TAXI_BOROUGH_OUTPUT_URN,
            "DATASET",
            "reglineage.nyc_taxi.pickup_borough_revenue_v2",
            properties=(
                ("reglineage_tool", f"{BOROUGH_TOOL_ID}@v2"),
                ("reglineage_activation", "PENDING_VERIFIED_READBACK"),
            ),
        ),
        _entity(TAXI_FLOW_URN, "DATA_FLOW", "NYC Taxi governed replay"),
        _entity(TAXI_REPLAY_JOB_URN, "DATA_JOB", "Replay historical taxi rows"),
        _entity(TAXI_ZONE_JOB_URN, "DATA_JOB", "Registered zone aggregation"),
        _entity(TAXI_OVERALL_JOB_URN, "DATA_JOB", "Registered overall aggregation"),
        _entity(TAXI_BOROUGH_CANDIDATE_JOB_URN, "DATA_JOB", "Materialize borough repair candidate"),
        _entity(TAXI_BOROUGH_JOB_URN, "DATA_JOB", "Borough repair aggregation"),
    )
    memberships = (
        hashed(
            JobMembership,
            job_urn=TAXI_REPLAY_JOB_URN,
            flow_urn=TAXI_FLOW_URN,
            input_urns=(TAXI_RAW_URN,),
            output_urns=(TAXI_REPLAY_URN,),
        ),
        hashed(
            JobMembership,
            job_urn=TAXI_ZONE_JOB_URN,
            flow_urn=TAXI_FLOW_URN,
            input_urns=(TAXI_REPLAY_URN,),
            output_urns=(TAXI_REGISTERED_OUTPUT_URN,),
        ),
        hashed(
            JobMembership,
            job_urn=TAXI_OVERALL_JOB_URN,
            flow_urn=TAXI_FLOW_URN,
            input_urns=(TAXI_REPLAY_URN,),
            output_urns=(TAXI_OVERALL_OUTPUT_URN,),
        ),
        hashed(
            JobMembership,
            job_urn=TAXI_BOROUGH_CANDIDATE_JOB_URN,
            flow_urn=TAXI_FLOW_URN,
            input_urns=(TAXI_REPLAY_URN, TAXI_LOOKUP_URN),
            output_urns=(TAXI_REPAIR_CANDIDATE_URN,),
        ),
        hashed(
            JobMembership,
            job_urn=TAXI_BOROUGH_JOB_URN,
            flow_urn=TAXI_FLOW_URN,
            input_urns=(TAXI_REPAIR_CANDIDATE_URN,),
            output_urns=(TAXI_BOROUGH_OUTPUT_URN,),
        ),
    )
    dataset_lineage = tuple(
        edge
        for membership in memberships
        for edge in (
            *((source, membership.job_urn) for source in membership.input_urns),
            *((membership.job_urn, output) for output in membership.output_urns),
        )
    )
    field_lineage = tuple(
        hashed(FineGrainedLineage, upstream_field_urn=upstream, downstream_field_urn=downstream, transformation=transformation)
        for upstream, downstream, transformation in (
            (field_urn(TAXI_RAW_URN, "tpep_pickup_datetime"), field_urn(TAXI_REPLAY_URN, "pickup_at"), "historical_replay"),
            (field_urn(TAXI_RAW_URN, "PULocationID"), field_urn(TAXI_REPLAY_URN, "PULocationID"), "historical_replay"),
            (field_urn(TAXI_RAW_URN, "total_amount"), field_urn(TAXI_REPLAY_URN, "total_amount"), "historical_replay"),
            (field_urn(TAXI_REPLAY_URN, "PULocationID"), field_urn(TAXI_REGISTERED_OUTPUT_URN, "pickup_zone_id"), "rename"),
            (field_urn(TAXI_REPLAY_URN, "pickup_at"), field_urn(TAXI_REGISTERED_OUTPUT_URN, "trip_count"), "count"),
            (field_urn(TAXI_REPLAY_URN, "source_record_id"), field_urn(TAXI_REGISTERED_OUTPUT_URN, "trip_count"), "count_rows"),
            (field_urn(TAXI_REPLAY_URN, "total_amount"), field_urn(TAXI_REGISTERED_OUTPUT_URN, "total_revenue"), "sum"),
            (field_urn(TAXI_REPLAY_URN, "pickup_at"), field_urn(TAXI_OVERALL_OUTPUT_URN, "trip_count"), "count"),
            (field_urn(TAXI_REPLAY_URN, "source_record_id"), field_urn(TAXI_OVERALL_OUTPUT_URN, "trip_count"), "count_rows"),
            (field_urn(TAXI_REPLAY_URN, "total_amount"), field_urn(TAXI_OVERALL_OUTPUT_URN, "total_revenue"), "sum"),
            (field_urn(TAXI_REPLAY_URN, "source_record_id"), field_urn(TAXI_REPAIR_CANDIDATE_URN, "source_record_id"), "deduplicate"),
            (field_urn(TAXI_REPLAY_URN, "pickup_at"), field_urn(TAXI_REPAIR_CANDIDATE_URN, "pickup_at"), "project"),
            (field_urn(TAXI_REPLAY_URN, "total_amount"), field_urn(TAXI_REPAIR_CANDIDATE_URN, "total_amount"), "project"),
            (field_urn(TAXI_REPLAY_URN, "PULocationID"), field_urn(TAXI_REPAIR_CANDIDATE_URN, "borough"), "join_then_borough_only"),
            (field_urn(TAXI_LOOKUP_URN, "LocationID"), field_urn(TAXI_REPAIR_CANDIDATE_URN, "borough"), "join_key"),
            (field_urn(TAXI_LOOKUP_URN, "Borough"), field_urn(TAXI_REPAIR_CANDIDATE_URN, "borough"), "borough_lookup"),
            (field_urn(TAXI_REPAIR_CANDIDATE_URN, "borough"), field_urn(TAXI_BOROUGH_OUTPUT_URN, "borough"), "group_by"),
            (field_urn(TAXI_REPAIR_CANDIDATE_URN, "pickup_at"), field_urn(TAXI_BOROUGH_OUTPUT_URN, "trip_count"), "count"),
            (field_urn(TAXI_REPAIR_CANDIDATE_URN, "source_record_id"), field_urn(TAXI_BOROUGH_OUTPUT_URN, "trip_count"), "count_rows"),
            (field_urn(TAXI_REPAIR_CANDIDATE_URN, "total_amount"), field_urn(TAXI_BOROUGH_OUTPUT_URN, "total_revenue"), "sum"),
        )
    )
    related = tuple(item.urn for item in entities)
    prefix = "urn:li:document:reglineage_probe_nyc_taxi_"
    documents = (
        _document(
            f"{prefix}policy",
            "DATA_USE_POLICY",
            "NYC Taxi registered aggregate policy",
            {"purpose": patch.purposes, "jurisdictions": patch.jurisdictions, "output": "AGGREGATE_ONLY"},
            related,
            (("reglineage_approval_status", "APPROVED"),),
        ),
        _document(
            f"{prefix}regulatory_evidence",
            "REGULATORY_EVIDENCE",
            "NYC Taxi demonstration restriction evidence",
            {"event_id": patch.event_id, "claim": "not_legal_advice"},
            related,
            (("reglineage_truth_label", "INJECTED"),),
        ),
        _document(
            f"{prefix}decision_{patch.patch_hash[:16]}",
            "DECISION",
            "Human-approved borough repair decision",
            {"repair_approval_hash": repair_approval.approval_hash, "patch_hash": patch.patch_hash},
            related,
            (("reglineage_approval_status", "APPROVED"),),
        ),
        _document(
            f"{prefix}repair_{patch.patch_hash[:16]}",
            "REPAIR",
            "Validated borough repair evidence",
            evidence,
            related,
            (("reglineage_evidence_hash", evidence.evidence_hash),),
        ),
        _document(
            f"{prefix}contextpatch_{patch.patch_hash[:16]}",
            "CONTEXT_PATCH",
            "Approved NYC Taxi borough ContextPatch",
            patch,
            related,
            (
                ("reglineage_patch_hash", patch.patch_hash),
                ("reglineage_patch_status", "APPROVED"),
                ("reglineage_changes_instructions", "false"),
            ),
        ),
    )
    return hashed(
        PublicationManifest,
        manifest_id=f"contextpatch-manifest:{patch.patch_hash[:24]}",
        patch_hash=patch.patch_hash,
        repair_validation_hash=evidence.evidence_hash,
        entities=entities,
        memberships=memberships,
        dataset_lineage=dataset_lineage,
        field_lineage=field_lineage,
        documents=documents,
    )


def expected_readback(manifest: PublicationManifest) -> dict[str, object]:
    """Canonical strict readback shape Agent 5's DataHub adapter must return."""

    return {
        "manifest_id": manifest.manifest_id,
        "patch_hash": manifest.patch_hash,
        "repair_validation_hash": manifest.repair_validation_hash,
        "entities": tuple((item.urn, item.entity_hash) for item in manifest.entities),
        "memberships": tuple(item.membership_hash for item in manifest.memberships),
        "dataset_lineage": manifest.dataset_lineage,
        "field_lineage": tuple(item.lineage_hash for item in manifest.field_lineage),
        "documents": tuple((item.document_urn, item.document_hash) for item in manifest.documents),
        "manifest_hash": manifest.manifest_hash,
    }
