"""Allowlisted fixture and read-only DuckDB source boundary."""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

import duckdb

from reglineage.analytics.execution_models import SourceSnapshot, SyntheticSources
from reglineage.analytics.fixtures import (
    BIOMETRIC_SUMMARIES_URN,
    CUSTOMER_PROFILES_URN,
    INPUT_URNS,
    JURISDICTION,
    POPULATION,
    PURPOSE,
    SUBSCRIPTION_EVENTS_URN,
    WORKOUT_SESSIONS_URN,
)
from reglineage.analytics.models import (
    AnalysisPlan,
    Capability,
    PermissionCategory,
    PermissionGrant,
    UserPermissionState,
    with_canonical_hash,
)
from reglineage.canonical import canonical_json
from reglineage.datahub.analytics_gateway import AnalyticsMetadataGateway


@dataclass(frozen=True, slots=True)
class SourceTable:
    asset_urn: str
    table_name: str
    batch_attribute: str
    columns: tuple[tuple[str, str], ...]


SOURCE_LAYOUT: tuple[SourceTable, ...] = (
    SourceTable(
        CUSTOMER_PROFILES_URN,
        "customer_profiles",
        "customer_profiles",
        (
            ("email", "VARCHAR"),
            ("age", "BIGINT"),
            ("device_type", "VARCHAR"),
            ("time_zone", "VARCHAR"),
            ("analytics_permission", "BOOLEAN"),
        ),
    ),
    SourceTable(
        WORKOUT_SESSIONS_URN,
        "workout_sessions",
        "workout_sessions",
        (
            ("email", "VARCHAR"),
            ("week_number", "BIGINT"),
            ("workout_frequency", "BIGINT"),
            ("plan_difficulty", "VARCHAR"),
        ),
    ),
    SourceTable(
        SUBSCRIPTION_EVENTS_URN,
        "subscription_events",
        "subscription_events",
        (
            ("email", "VARCHAR"),
            ("subscription_tier", "VARCHAR"),
            ("plan_abandoned", "BOOLEAN"),
        ),
    ),
    SourceTable(
        BIOMETRIC_SUMMARIES_URN,
        "biometric_summaries",
        "biometric_summaries",
        (
            ("email", "VARCHAR"),
            ("baseline_resting_heart_rate", "DOUBLE"),
            ("resting_heart_rate", "DOUBLE"),
            ("resting_heart_rate_trend", "VARCHAR"),
            ("sensitive_permission", "BOOLEAN"),
        ),
    ),
)

_EXECUTION_FIELDS = frozenset(
    {
        f"{CUSTOMER_PROFILES_URN}#email",
        f"{CUSTOMER_PROFILES_URN}#age",
        f"{CUSTOMER_PROFILES_URN}#analytics_permission",
        f"{WORKOUT_SESSIONS_URN}#email",
        f"{WORKOUT_SESSIONS_URN}#week_number",
        f"{WORKOUT_SESSIONS_URN}#workout_frequency",
        f"{WORKOUT_SESSIONS_URN}#plan_difficulty",
        f"{SUBSCRIPTION_EVENTS_URN}#email",
        f"{SUBSCRIPTION_EVENTS_URN}#subscription_tier",
        f"{SUBSCRIPTION_EVENTS_URN}#plan_abandoned",
        f"{BIOMETRIC_SUMMARIES_URN}#email",
        f"{BIOMETRIC_SUMMARIES_URN}#baseline_resting_heart_rate",
        f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate",
        f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate_trend",
        f"{BIOMETRIC_SUMMARIES_URN}#sensitive_permission",
    }
)


class SourceBoundaryError(PermissionError):
    pass


class SourceBatch:
    """Raw rows are deliberately opaque outside the execution boundary."""

    __slots__ = (
        "_sources",
        "source_snapshots",
        "gateway_identity",
        "input_row_count",
        "permission_exclusion_count",
    )

    def __init__(
        self,
        sources: SyntheticSources,
        *,
        source_snapshots: tuple[SourceSnapshot, ...],
        gateway_identity: str,
        input_row_count: int,
        permission_exclusion_count: int,
    ) -> None:
        self._sources = sources
        self.source_snapshots = source_snapshots
        self.gateway_identity = gateway_identity
        self.input_row_count = input_row_count
        self.permission_exclusion_count = permission_exclusion_count

    def __repr__(self) -> str:
        return "<SourceBatch raw rows withheld>"

    def __reduce_ex__(self, _protocol: int):
        raise TypeError("SourceBatch is not serializable")

    def _consume(self) -> SyntheticSources:
        return self._sources


@runtime_checkable
class SourceGateway(Protocol):
    @property
    def identity(self) -> str: ...

    @property
    def telemetry(self) -> dict[str, int]: ...

    def permission_state(self, *, observed_at: datetime) -> UserPermissionState: ...

    def load(
        self,
        *,
        plan: AnalysisPlan,
        metadata: AnalyticsMetadataGateway,
        tokenization_key: bytes,
    ) -> SourceBatch: ...


def _permission_state(observed_at: datetime, source: str) -> UserPermissionState:
    expires = datetime.fromisoformat("2027-01-01T00:00:00+00:00")
    if observed_at >= expires:
        raise SourceBoundaryError("Source permission evidence has expired")
    grants = (
        PermissionGrant(
            PermissionCategory.ANALYTICS_USE,
            True,
            (PURPOSE,),
            ("demographics", "product_usage", "subscription", "identifier", "biometric"),
            observed_at,
            expires,
            f"{source}:analytics_permission=TRUE",
        ),
        PermissionGrant(
            PermissionCategory.SENSITIVE_DATA_USE,
            True,
            (PURPOSE,),
            ("biometric",),
            observed_at,
            expires,
            f"{source}:sensitive_permission=TRUE",
        ),
        PermissionGrant(
            PermissionCategory.ADULT_POPULATION,
            True,
            (PURPOSE,),
            ("demographics",),
            observed_at,
            expires,
            f"{source}:age>=18",
        ),
    )
    return with_canonical_hash(
        UserPermissionState,
        permission_state_id=f"source-permission:{source}",
        population=POPULATION,
        jurisdiction=JURISDICTION,
        grants=grants,
        observed_at=observed_at,
    )


def _keyed_snapshots(
    sources: SyntheticSources, tokenization_key: bytes
) -> tuple[SourceSnapshot, ...]:
    snapshots: list[SourceSnapshot] = []
    for table in SOURCE_LAYOUT:
        rows = getattr(sources, table.batch_attribute)
        digest = hmac.new(
            tokenization_key,
            canonical_json(rows).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        snapshots.append(SourceSnapshot(table.asset_urn, len(rows), digest))
    return tuple(snapshots)


def _project_execution_fields(sources: SyntheticSources) -> SyntheticSources:
    values: dict[str, tuple[dict[str, object], ...]] = {}
    for table in SOURCE_LAYOUT:
        names = tuple(
            field
            for field, _native_type in table.columns
            if f"{table.asset_urn}#{field}" in _EXECUTION_FIELDS
        )
        values[table.batch_attribute] = tuple(
            {name: row[name] for name in names}
            for row in getattr(sources, table.batch_attribute)
        )
    return SyntheticSources(**values)


def _validate_plan_and_metadata(
    plan: AnalysisPlan, metadata: AnalyticsMetadataGateway
) -> None:
    if set(plan.approved_datasets) != set(INPUT_URNS):
        raise SourceBoundaryError("Source datasets differ from the approved policy")
    missing = sorted(
        identity
        for identity in _EXECUTION_FIELDS
        if not plan.permits(identity, Capability.ACCESS)
    )
    if missing:
        raise SourceBoundaryError(f"Source query requested unapproved fields: {missing}")
    for table in SOURCE_LAYOUT:
        for field, native_type in table.columns:
            passport = metadata.get_field_passport(table.asset_urn, field)
            if passport is None:
                raise SourceBoundaryError(f"DataHub schema metadata missing: {table.asset_urn}#{field}")
            if passport.schema_field_type.upper() != native_type:
                raise SourceBoundaryError(
                    f"DataHub schema mismatch: {table.asset_urn}#{field}"
                )
            identity = f"{table.asset_urn}#{field}"
            if identity in _EXECUTION_FIELDS and (
                passport.metadata_snapshot_hash
                != plan.field_decision(identity).passport_snapshot_hash
            ):
                raise SourceBoundaryError(
                    f"DataHub governance changed before source access: {identity}"
                )


def _filter_permissions(sources: SyntheticSources) -> tuple[SyntheticSources, int]:
    if any(
        row["plan_difficulty"] not in {"HIGH", "MODERATE", "EXPERIMENTAL"}
        for row in sources.workout_sessions
    ) or any(
        row["subscription_tier"] not in {"PREMIUM", "STANDARD", "TRIAL"}
        for row in sources.subscription_events
    ):
        raise SourceBoundaryError("Source cohort value is outside the registered domain")
    profiles = {str(row["email"]): row for row in sources.customer_profiles}
    biometrics = {str(row["email"]): row for row in sources.biometric_summaries}
    table_emails = (
        set(profiles),
        {str(row["email"]) for row in sources.workout_sessions},
        {str(row["email"]) for row in sources.subscription_events},
        set(biometrics),
    )
    if any(values != table_emails[0] for values in table_emails[1:]):
        raise SourceBoundaryError("Source tables do not contain the same identities")
    permitted = {
        email
        for email, profile in profiles.items()
        if int(profile["age"]) >= 18
        and bool(profile["analytics_permission"])
        and bool(biometrics[email]["sensitive_permission"])
    }
    excluded = len(profiles) - len(permitted)

    def keep(rows: tuple[dict[str, object], ...]) -> tuple[dict[str, object], ...]:
        return tuple(row for row in rows if str(row["email"]) in permitted)

    return (
        SyntheticSources(
            customer_profiles=keep(sources.customer_profiles),
            workout_sessions=keep(sources.workout_sessions),
            subscription_events=keep(sources.subscription_events),
            biometric_summaries=keep(sources.biometric_summaries),
        ),
        excluded,
    )


class FixtureSourceGateway:
    def __init__(self, sources: SyntheticSources | None = None) -> None:
        if sources is None:
            from reglineage.analytics.synthetic_data import build_synthetic_sources

            sources = build_synthetic_sources()
        self._sources = sources
        self._gateway_invocation_attempts = 0
        self._source_open_attempts = 0
        self._successful_source_loads = 0

    @property
    def identity(self) -> str:
        return "fixture-source-gateway:v1"

    @property
    def telemetry(self) -> dict[str, int]:
        return {
            "gateway_invocation_attempts": self._gateway_invocation_attempts,
            "source_open_attempts": self._source_open_attempts,
            "successful_source_loads": self._successful_source_loads,
        }

    def permission_state(self, *, observed_at: datetime) -> UserPermissionState:
        return _permission_state(observed_at, self.identity)

    def load(
        self,
        *,
        plan: AnalysisPlan,
        metadata: AnalyticsMetadataGateway,
        tokenization_key: bytes,
    ) -> SourceBatch:
        self._gateway_invocation_attempts += 1
        _validate_plan_and_metadata(plan, metadata)
        self._source_open_attempts += 1
        sources = _project_execution_fields(self._sources)
        snapshots = _keyed_snapshots(sources, tokenization_key)
        filtered, exclusions = _filter_permissions(sources)
        batch = SourceBatch(
            filtered,
            source_snapshots=snapshots,
            gateway_identity=self.identity,
            input_row_count=len(self._sources.customer_profiles),
            permission_exclusion_count=exclusions,
        )
        self._successful_source_loads += 1
        return batch


class DuckDBSourceGateway:
    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)
        if not self._path.is_file():
            raise SourceBoundaryError("Configured DuckDB source does not exist")
        self._gateway_invocation_attempts = 0
        self._source_open_attempts = 0
        self._successful_source_loads = 0

    @property
    def identity(self) -> str:
        return f"duckdb-source-gateway:{duckdb.__version__}"

    @property
    def telemetry(self) -> dict[str, int]:
        return {
            "gateway_invocation_attempts": self._gateway_invocation_attempts,
            "source_open_attempts": self._source_open_attempts,
            "successful_source_loads": self._successful_source_loads,
        }

    def permission_state(self, *, observed_at: datetime) -> UserPermissionState:
        return _permission_state(observed_at, self.identity)

    def load(
        self,
        *,
        plan: AnalysisPlan,
        metadata: AnalyticsMetadataGateway,
        tokenization_key: bytes,
    ) -> SourceBatch:
        self._gateway_invocation_attempts += 1
        _validate_plan_and_metadata(plan, metadata)
        self._source_open_attempts += 1
        connection = duckdb.connect(str(self._path), read_only=True)
        try:
            tables = {str(row[0]) for row in connection.execute("SHOW TABLES").fetchall()}
            expected_tables = {item.table_name for item in SOURCE_LAYOUT}
            if tables != expected_tables:
                raise SourceBoundaryError("DuckDB table set does not match the allowlist")
            values: dict[str, tuple[dict[str, object], ...]] = {}
            for table in SOURCE_LAYOUT:
                observed = tuple(
                    (str(row[1]), str(row[2]).upper())
                    for row in connection.execute(
                        f"PRAGMA table_info('{table.table_name}')"
                    ).fetchall()
                )
                if observed != table.columns:
                    raise SourceBoundaryError(
                        f"DuckDB schema mismatch for {table.table_name}"
                    )
                names = tuple(
                    name
                    for name, _native_type in table.columns
                    if f"{table.asset_urn}#{name}" in _EXECUTION_FIELDS
                )
                rows = connection.execute(
                    f"SELECT {', '.join(names)} FROM {table.table_name} ORDER BY email"
                ).fetchall()
                values[table.batch_attribute] = tuple(
                    dict(zip(names, row, strict=True)) for row in rows
                )
        finally:
            connection.close()
        sources = SyntheticSources(**values)
        snapshots = _keyed_snapshots(sources, tokenization_key)
        filtered, exclusions = _filter_permissions(sources)
        batch = SourceBatch(
            filtered,
            source_snapshots=snapshots,
            gateway_identity=self.identity,
            input_row_count=len(sources.customer_profiles),
            permission_exclusion_count=exclusions,
        )
        self._successful_source_loads += 1
        return batch


def bootstrap_duckdb(path: Path | str, *, replace: bool = False) -> dict[str, int]:
    """Create only the configured demo database; application startup never seeds."""

    target = Path(path)
    if target.exists():
        if not replace:
            raise FileExistsError("DuckDB source exists; pass --replace explicitly")
        if not target.is_file():
            raise IsADirectoryError("DuckDB source path is not a file")
        target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    from reglineage.analytics.synthetic_data import build_synthetic_sources

    sources = build_synthetic_sources()
    connection = duckdb.connect(str(target))
    try:
        counts: dict[str, int] = {}
        for table in SOURCE_LAYOUT:
            definition = ", ".join(f"{name} {kind} NOT NULL" for name, kind in table.columns)
            connection.execute(f"CREATE TABLE {table.table_name} ({definition})")
            names = tuple(name for name, _ in table.columns)
            rows = getattr(sources, table.batch_attribute)
            connection.executemany(
                f"INSERT INTO {table.table_name} VALUES ({', '.join('?' for _ in names)})",
                [tuple(row[name] for name in names) for row in rows],
            )
            counts[table.table_name] = len(rows)
        return counts
    finally:
        connection.close()
