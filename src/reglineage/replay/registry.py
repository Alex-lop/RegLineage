"""Typed allowlist for the three NYC Taxi analysis contracts."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Mapping

import duckdb

from reglineage.canonical import canonical_sha256
from reglineage.replay.models import (
    CompiledToolQuery,
    OutputField,
    ParameterSpec,
    RegisteredToolManifest,
    ToolField,
    ToolLifecycle,
    ToolRegistration,
    hashed,
)
from reglineage.replay.store import coordinated
from reglineage.runtime import LeaseScope, hashed as runtime_hashed

TRIPS_SOURCE_URN = (
    "urn:li:dataset:(urn:li:dataPlatform:external,"
    "nyc_tlc.yellow_tripdata_2024_01,PROD)"
)
ZONES_SOURCE_URN = (
    "urn:li:dataset:(urn:li:dataPlatform:external,nyc_tlc.taxi_zone_lookup,PROD)"
)
TRIPS_REPLAY_URN = (
    "urn:li:dataset:(urn:li:dataPlatform:duckdb,"
    "reglineage.nyc_taxi.replayed_yellow_trips,PROD)"
)
BOROUGH_CANDIDATE_URN = (
    "urn:li:dataset:(urn:li:dataPlatform:duckdb,"
    "reglineage.nyc_taxi.pickup_borough_candidate_v2,PROD)"
)
ZONE_OUTPUT_URN = (
    "urn:li:dataset:(urn:li:dataPlatform:duckdb,"
    "reglineage.nyc_taxi.pickup_zone_revenue_v1,PROD)"
)
OVERALL_OUTPUT_URN = (
    "urn:li:dataset:(urn:li:dataPlatform:duckdb,"
    "reglineage.nyc_taxi.overall_revenue_v1,PROD)"
)
BOROUGH_OUTPUT_URN = (
    "urn:li:dataset:(urn:li:dataPlatform:duckdb,"
    "reglineage.nyc_taxi.pickup_borough_revenue_v2,PROD)"
)

ZONE_TOOL_ID = "taxi_revenue_by_pickup_zone_v1"
OVERALL_TOOL_ID = "taxi_revenue_overall_v1"
BOROUGH_TOOL_ID = "taxi_revenue_by_pickup_borough_v2"
ZONE_VERSION = "v1"
OVERALL_VERSION = "v1"
BOROUGH_VERSION = "v2"
MINIMUM_COHORT_SIZE = 3
COMPILER_VERSION = "reglineage-nyc-taxi-sql-1"

TRIPS_RELATION = "taxi_trips_replayed"
PERSISTED_BOROUGH_RELATION = "taxi_pickup_borough_candidate_v2"
GOVERNED_BOROUGH_VIEW = "taxi_pickup_borough_candidate_v2_governed"

_WINDOW_PARAMETERS = (
    ParameterSpec("start_at", "TIMESTAMP", True, "Inclusive historical pickup time."),
    ParameterSpec("end_at", "TIMESTAMP", True, "Exclusive historical pickup time."),
)

_ZONE_SQL = f"""WITH grouped AS (
    SELECT PULocationID AS pickup_zone_id,
           COUNT(*)::BIGINT AS trip_count,
           SUM(total_amount)::DECIMAL(18,2) AS total_revenue
    FROM {TRIPS_RELATION}
    WHERE pickup_at >= ? AND pickup_at < ?
    GROUP BY PULocationID
)
SELECT pickup_zone_id, trip_count, total_revenue
FROM grouped
WHERE trip_count >= {MINIMUM_COHORT_SIZE}
ORDER BY pickup_zone_id"""

_ZONE_SUPPRESSION_SQL = f"""SELECT COUNT(*)::BIGINT
FROM (
    SELECT PULocationID
    FROM {TRIPS_RELATION}
    WHERE pickup_at >= ? AND pickup_at < ?
    GROUP BY PULocationID
    HAVING COUNT(*) < {MINIMUM_COHORT_SIZE}
) suppressed"""

_OVERALL_SQL = f"""SELECT COUNT(*)::BIGINT AS trip_count,
       SUM(total_amount)::DECIMAL(18,2) AS total_revenue
FROM {TRIPS_RELATION}
WHERE pickup_at >= ? AND pickup_at < ?
HAVING COUNT(*) >= {MINIMUM_COHORT_SIZE}"""

_OVERALL_SUPPRESSION_SQL = f"""SELECT CASE WHEN COUNT(*) < {MINIMUM_COHORT_SIZE}
       THEN 1::BIGINT ELSE 0::BIGINT END
FROM {TRIPS_RELATION}
WHERE pickup_at >= ? AND pickup_at < ?"""

_BOROUGH_SQL = f"""WITH grouped AS (
    SELECT borough,
           COUNT(*)::BIGINT AS trip_count,
           SUM(total_amount)::DECIMAL(18,2) AS total_revenue
    FROM {GOVERNED_BOROUGH_VIEW}
    WHERE pickup_at >= ? AND pickup_at < ?
    GROUP BY borough
)
SELECT borough, trip_count, total_revenue
FROM grouped
WHERE trip_count >= {MINIMUM_COHORT_SIZE}
ORDER BY borough"""

_BOROUGH_SUPPRESSION_SQL = f"""SELECT COUNT(*)::BIGINT
FROM (
    SELECT borough
    FROM {GOVERNED_BOROUGH_VIEW}
    WHERE pickup_at >= ? AND pickup_at < ?
    GROUP BY borough
    HAVING COUNT(*) < {MINIMUM_COHORT_SIZE}
) suppressed"""


def _scope(
    *,
    datasets: tuple[str, ...],
    fields: tuple[str, ...],
    operations: tuple[str, ...],
    transformations: tuple[str, ...],
    lineage_urns: tuple[str, ...],
) -> LeaseScope:
    return runtime_hashed(
        LeaseScope,
        datasets=datasets,
        fields=fields,
        operations=operations,
        transformations=transformations,
        row_constraints=(
            "pickup_at >= approved start_at",
            "pickup_at < approved end_at",
            "deduplicate exact source_record_id",
        ),
        cohort_constraints=(f"minimum_cohort_size={MINIMUM_COHORT_SIZE}",),
        output_class="AGGREGATE_ONLY",
        lineage_urns=lineage_urns,
    )


def _compiler_hash(sql: str, suppression_sql: str) -> str:
    return canonical_sha256(
        {
            "compiler_version": COMPILER_VERSION,
            "sql": sql,
            "suppression_sql": suppression_sql,
        }
    )


ZONE_SCOPE = _scope(
    datasets=(TRIPS_REPLAY_URN,),
    fields=(
        f"{TRIPS_REPLAY_URN}#pickup_at",
        f"{TRIPS_REPLAY_URN}#PULocationID",
        f"{TRIPS_REPLAY_URN}#total_amount",
    ),
    operations=("READ", "FILTER", "GROUP", "COUNT", "SUM"),
    transformations=("pickup-zone aggregation", "minimum-cohort suppression"),
    lineage_urns=(TRIPS_SOURCE_URN, TRIPS_REPLAY_URN),
)

OVERALL_SCOPE = _scope(
    datasets=(TRIPS_REPLAY_URN,),
    fields=(
        f"{TRIPS_REPLAY_URN}#pickup_at",
        f"{TRIPS_REPLAY_URN}#total_amount",
    ),
    operations=("READ", "FILTER", "COUNT", "SUM"),
    transformations=("overall revenue aggregation", "minimum-cohort suppression"),
    lineage_urns=(TRIPS_SOURCE_URN, TRIPS_REPLAY_URN),
)

BOROUGH_SCOPE = _scope(
    datasets=(TRIPS_REPLAY_URN, ZONES_SOURCE_URN, BOROUGH_CANDIDATE_URN),
    fields=(
        f"{TRIPS_REPLAY_URN}#pickup_at",
        f"{TRIPS_REPLAY_URN}#PULocationID",
        f"{TRIPS_REPLAY_URN}#total_amount",
        f"{ZONES_SOURCE_URN}#LocationID",
        f"{ZONES_SOURCE_URN}#Borough",
        f"{BOROUGH_CANDIDATE_URN}#pickup_at",
        f"{BOROUGH_CANDIDATE_URN}#borough",
        f"{BOROUGH_CANDIDATE_URN}#total_amount",
    ),
    operations=("READ", "FILTER", "JOIN", "GROUP", "COUNT", "SUM"),
    transformations=(
        "deduplicate exact source_record_id",
        "many-to-one pickup-zone-to-borough lookup",
        "pickup-borough aggregation",
        "minimum-cohort suppression",
    ),
    lineage_urns=(
        TRIPS_SOURCE_URN,
        ZONES_SOURCE_URN,
        TRIPS_REPLAY_URN,
        BOROUGH_CANDIDATE_URN,
    ),
)


def zone_tool_manifest() -> RegisteredToolManifest:
    return hashed(
        RegisteredToolManifest,
        tool_id=ZONE_TOOL_ID,
        version=ZONE_VERSION,
        lifecycle=ToolLifecycle.ACTIVE,
        source_relation=TRIPS_RELATION,
        persisted_relation=None,
        assets=(TRIPS_REPLAY_URN,),
        output_asset_urn=ZONE_OUTPUT_URN,
        fields=(
            ToolField(TRIPS_REPLAY_URN, "pickup_at", ("ACCESS", "COMPUTE")),
            ToolField(
                TRIPS_REPLAY_URN,
                "PULocationID",
                ("ACCESS", "COMPUTE", "DESCRIBE", "PUBLISH"),
            ),
            ToolField(TRIPS_REPLAY_URN, "total_amount", ("ACCESS", "COMPUTE")),
        ),
        operations=ZONE_SCOPE.operations,
        transformations=ZONE_SCOPE.transformations,
        row_constraints=ZONE_SCOPE.row_constraints,
        parameters=_WINDOW_PARAMETERS,
        minimum_cohort_size=MINIMUM_COHORT_SIZE,
        output_class="AGGREGATE_ONLY",
        output_schema=(
            OutputField("pickup_zone_id", "INTEGER"),
            OutputField("trip_count", "BIGINT"),
            OutputField("total_revenue", "DECIMAL(18,2)"),
        ),
        compiler_version=COMPILER_VERSION,
        compiler_hash=_compiler_hash(_ZONE_SQL, _ZONE_SUPPRESSION_SQL),
        field_dependencies=(
            ("pickup_zone_id", (f"{TRIPS_REPLAY_URN}#PULocationID",)),
            ("trip_count", (f"{TRIPS_REPLAY_URN}#pickup_at",)),
            ("total_revenue", (f"{TRIPS_REPLAY_URN}#total_amount",)),
        ),
        lease_scope=ZONE_SCOPE,
    )


def overall_tool_manifest() -> RegisteredToolManifest:
    return hashed(
        RegisteredToolManifest,
        tool_id=OVERALL_TOOL_ID,
        version=OVERALL_VERSION,
        lifecycle=ToolLifecycle.ACTIVE,
        source_relation=TRIPS_RELATION,
        persisted_relation=None,
        assets=(TRIPS_REPLAY_URN,),
        output_asset_urn=OVERALL_OUTPUT_URN,
        fields=(
            ToolField(TRIPS_REPLAY_URN, "pickup_at", ("ACCESS", "COMPUTE")),
            ToolField(TRIPS_REPLAY_URN, "total_amount", ("ACCESS", "COMPUTE")),
        ),
        operations=OVERALL_SCOPE.operations,
        transformations=OVERALL_SCOPE.transformations,
        row_constraints=OVERALL_SCOPE.row_constraints,
        parameters=_WINDOW_PARAMETERS,
        minimum_cohort_size=MINIMUM_COHORT_SIZE,
        output_class="AGGREGATE_ONLY",
        output_schema=(
            OutputField("trip_count", "BIGINT"),
            OutputField("total_revenue", "DECIMAL(18,2)"),
        ),
        compiler_version=COMPILER_VERSION,
        compiler_hash=_compiler_hash(_OVERALL_SQL, _OVERALL_SUPPRESSION_SQL),
        field_dependencies=(
            ("trip_count", (f"{TRIPS_REPLAY_URN}#pickup_at",)),
            ("total_revenue", (f"{TRIPS_REPLAY_URN}#total_amount",)),
        ),
        lease_scope=OVERALL_SCOPE,
    )


def borough_candidate_manifest() -> RegisteredToolManifest:
    return hashed(
        RegisteredToolManifest,
        tool_id=BOROUGH_TOOL_ID,
        version=BOROUGH_VERSION,
        lifecycle=ToolLifecycle.CANDIDATE,
        source_relation=GOVERNED_BOROUGH_VIEW,
        persisted_relation=PERSISTED_BOROUGH_RELATION,
        assets=(TRIPS_REPLAY_URN, ZONES_SOURCE_URN, BOROUGH_CANDIDATE_URN),
        output_asset_urn=BOROUGH_OUTPUT_URN,
        fields=(
            ToolField(TRIPS_REPLAY_URN, "pickup_at", ("ACCESS", "COMPUTE")),
            ToolField(TRIPS_REPLAY_URN, "PULocationID", ("ACCESS", "COMPUTE")),
            ToolField(TRIPS_REPLAY_URN, "total_amount", ("ACCESS", "COMPUTE")),
            ToolField(ZONES_SOURCE_URN, "LocationID", ("ACCESS", "COMPUTE")),
            ToolField(ZONES_SOURCE_URN, "Borough", ("ACCESS", "COMPUTE")),
            ToolField(
                BOROUGH_CANDIDATE_URN,
                "borough",
                ("ACCESS", "COMPUTE", "DESCRIBE", "PUBLISH"),
            ),
        ),
        operations=BOROUGH_SCOPE.operations,
        transformations=BOROUGH_SCOPE.transformations,
        row_constraints=BOROUGH_SCOPE.row_constraints,
        parameters=_WINDOW_PARAMETERS,
        minimum_cohort_size=MINIMUM_COHORT_SIZE,
        output_class="AGGREGATE_ONLY",
        output_schema=(
            OutputField("borough", "VARCHAR"),
            OutputField("trip_count", "BIGINT"),
            OutputField("total_revenue", "DECIMAL(18,2)"),
        ),
        compiler_version=COMPILER_VERSION,
        compiler_hash=_compiler_hash(_BOROUGH_SQL, _BOROUGH_SUPPRESSION_SQL),
        field_dependencies=(
            (
                "borough",
                (
                    f"{TRIPS_REPLAY_URN}#PULocationID",
                    f"{ZONES_SOURCE_URN}#LocationID",
                    f"{ZONES_SOURCE_URN}#Borough",
                ),
            ),
            ("trip_count", (f"{TRIPS_REPLAY_URN}#pickup_at",)),
            ("total_revenue", (f"{TRIPS_REPLAY_URN}#total_amount",)),
        ),
        lease_scope=BOROUGH_SCOPE,
    )


_ACTIVE = (zone_tool_manifest(), overall_tool_manifest())
_CANDIDATE = borough_candidate_manifest()
_SQL = {
    (ZONE_TOOL_ID, ZONE_VERSION): (_ZONE_SQL, _ZONE_SUPPRESSION_SQL),
    (OVERALL_TOOL_ID, OVERALL_VERSION): (_OVERALL_SQL, _OVERALL_SUPPRESSION_SQL),
    (BOROUGH_TOOL_ID, BOROUGH_VERSION): (_BOROUGH_SQL, _BOROUGH_SUPPRESSION_SQL),
}


class RegistryError(ValueError):
    pass


class ToolRegistry:
    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    @property
    def candidate(self) -> RegisteredToolManifest:
        return _CANDIDATE

    def discover(self) -> tuple[ToolRegistration, ...]:
        tools = [
            hashed(
                ToolRegistration,
                manifest=manifest,
                lifecycle=ToolLifecycle.ACTIVE,
                activation_evidence_hash=None,
            )
            for manifest in _ACTIVE
        ]
        activation = self._candidate_activation()
        if activation:
            tools.append(
                hashed(
                    ToolRegistration,
                    manifest=_CANDIDATE,
                    lifecycle=ToolLifecycle.ACTIVE,
                    activation_evidence_hash=activation,
                )
            )
        return tuple(tools)

    def resolve(self, tool_id: str, version: str) -> RegisteredToolManifest:
        for registration in self.discover():
            if registration.key == (tool_id, version):
                return registration.manifest
        if (tool_id, version) == _CANDIDATE.key:
            raise RegistryError("Borough v2 is quarantined and not executable")
        raise RegistryError("Tool and version are not registered")

    def _candidate_activation(self) -> str | None:
        if not self.db_path.is_file():
            return None
        with coordinated(self.db_path, write=False):
            connection = duckdb.connect(str(self.db_path), read_only=True)
            try:
                exists = connection.execute(
                    "SELECT COUNT(*) FROM information_schema.tables "
                    "WHERE table_name = 'registered_tool_activations'"
                ).fetchone()[0]
                if not exists:
                    return None
                row = connection.execute(
                    "SELECT publication_evidence_hash FROM registered_tool_activations "
                    "WHERE candidate_manifest_hash = ?",
                    [_CANDIDATE.manifest_hash],
                ).fetchone()
                return None if row is None else str(row[0])
            finally:
                connection.close()


def _parse_window(parameters: Mapping[str, str]) -> tuple[tuple[str, str], ...]:
    if set(parameters) != {"start_at", "end_at"}:
        raise RegistryError("Parameters must be exactly start_at and end_at")
    try:
        start = datetime.fromisoformat(parameters["start_at"])
        end = datetime.fromisoformat(parameters["end_at"])
    except (TypeError, ValueError) as exc:
        raise RegistryError("Parameters must be ISO-8601 local timestamps") from exc
    if start.tzinfo is not None or end.tzinfo is not None:
        raise RegistryError("NYC TLC source timestamps are timezone-naive local times")
    month_start = datetime(2024, 1, 1)
    month_end = datetime(2024, 2, 1)
    if not month_start <= start < end <= month_end:
        raise RegistryError("Requested window is outside the pinned 2024-01 dataset")
    return (("start_at", start.isoformat()), ("end_at", end.isoformat()))


def compile_registered(
    tool: RegisteredToolManifest, parameters: Mapping[str, str]
) -> CompiledToolQuery:
    try:
        sql, suppression_sql = _SQL[tool.key]
    except KeyError as exc:
        raise RegistryError("No fixed compiler exists for this tool") from exc
    expected = _compiler_hash(sql, suppression_sql)
    if tool.compiler_version != COMPILER_VERSION or tool.compiler_hash != expected:
        raise RegistryError("Registered compiler evidence is inconsistent")
    normalized = _parse_window(parameters)
    return hashed(
        CompiledToolQuery,
        tool_id=tool.tool_id,
        version=tool.version,
        manifest_hash=tool.manifest_hash,
        parameters=normalized,
        sql=sql,
        suppression_sql=suppression_sql,
    )
