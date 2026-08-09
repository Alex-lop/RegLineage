"""Checksum-verified provisioning for the pinned official NYC TLC cache."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import urllib.request
from importlib.resources import files
from pathlib import Path
from typing import Any, Mapping

import duckdb

from reglineage.canonical import canonical_sha256
from reglineage.replay.store import coordinated


class CacheProvisionError(RuntimeError):
    pass


def load_cache_manifest(path: Path | str | None = None) -> dict[str, Any]:
    source = Path(path) if path else Path(str(files("reglineage.replay") / "cache_manifest.json"))
    with source.open(encoding="utf-8") as handle:
        value = json.load(handle)
    if value.get("manifest_version") != 1 or len(value.get("artifacts", ())) != 2:
        raise CacheProvisionError("Unsupported NYC Taxi cache manifest")
    return value


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=target.parent, prefix=f".{target.name}.", suffix=".download"
    )
    try:
        with os.fdopen(descriptor, "wb") as output, urllib.request.urlopen(
            url, timeout=60
        ) as response:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
        os.replace(temporary_name, target)
    except Exception:
        Path(temporary_name).unlink(missing_ok=True)
        raise


def _artifact(manifest: Mapping[str, Any], role: str) -> Mapping[str, Any]:
    for artifact in manifest["artifacts"]:
        if artifact["role"] == role:
            return artifact
    raise CacheProvisionError(f"Cache manifest is missing {role}")


def _verify_artifact(path: Path, artifact: Mapping[str, Any]) -> None:
    if not path.is_file():
        raise CacheProvisionError(f"Cache artifact is missing: {path.name}")
    if path.stat().st_size != int(artifact["size_bytes"]):
        raise CacheProvisionError(f"Cache artifact size differs: {path.name}")
    if sha256_file(path) != artifact["sha256"]:
        raise CacheProvisionError(f"Cache artifact checksum differs: {path.name}")


def _schema(connection: duckdb.DuckDBPyConnection, sql: str, path: Path) -> tuple[tuple[str, str], ...]:
    return tuple(
        (str(row[0]), str(row[1]).upper())
        for row in connection.execute(f"DESCRIBE {sql}", [str(path)]).fetchall()
    )


def _validate_schema(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    artifact: Mapping[str, Any],
) -> None:
    reader = "SELECT * FROM read_parquet(?)" if artifact["format"] == "parquet" else "SELECT * FROM read_csv_auto(?)"
    expected = tuple((str(name), str(kind).upper()) for name, kind in artifact["original_schema"])
    if _schema(connection, reader, path) != expected:
        raise CacheProvisionError(f"Original schema differs: {path.name}")


def stage_content_hash(
    connection: duckdb.DuckDBPyConnection,
    *,
    manifest_hash: str,
    source_sha256: str,
    zones_sha256: str,
) -> str:
    """Hash deterministic in-engine chunks without returning source rows to Python."""

    trips = tuple(
        str(row[1])
        for row in connection.execute(
            """SELECT (replay_sequence - 1) // 10000 AS chunk_id,
                      sha256(string_agg(to_json(struct_pack(
                          replay_sequence := replay_sequence,
                          source_record_id := source_record_id,
                          pickup_at := pickup_at,
                          PULocationID := PULocationID,
                          total_amount := total_amount
                      )), chr(10) ORDER BY replay_sequence)) AS chunk_hash
               FROM taxi_trips_stage
               GROUP BY chunk_id ORDER BY chunk_id"""
        ).fetchall()
    )
    zones = tuple(
        str(row[1])
        for row in connection.execute(
            """SELECT (LocationID - 1) // 10000 AS chunk_id,
                      sha256(string_agg(to_json(struct_pack(
                          LocationID := LocationID,
                          Borough := Borough,
                          Zone := Zone,
                          service_zone := service_zone
                      )), chr(10) ORDER BY LocationID)) AS chunk_hash
               FROM taxi_zones_stage
               GROUP BY chunk_id ORDER BY chunk_id"""
        ).fetchall()
    )
    return canonical_sha256(
        {
            "manifest_hash": manifest_hash,
            "source_sha256": source_sha256,
            "zones_sha256": zones_sha256,
            "trip_chunk_hashes": trips,
            "zone_chunk_hashes": zones,
        }
    )


def _stage(
    target: Path,
    trips_path: Path,
    zones_path: Path,
    manifest: Mapping[str, Any],
) -> dict[str, int]:
    trip_artifact = _artifact(manifest, "trip_records")
    zone_artifact = _artifact(manifest, "taxi_zones")
    descriptor, temporary_name = tempfile.mkstemp(
        dir=target.parent, prefix=f".{target.name}.", suffix=".tmp"
    )
    os.close(descriptor)
    Path(temporary_name).unlink()
    connection = duckdb.connect(temporary_name)
    try:
        _validate_schema(connection, trips_path, trip_artifact)
        _validate_schema(connection, zones_path, zone_artifact)
        if trip_artifact["format"] == "parquet":
            source_id = "file_row_number"
            reader = "read_parquet(?, file_row_number=true)"
        elif trip_artifact["format"] == "csv":
            source_id = "source_row_number"
            reader = "read_csv_auto(?)"
        else:
            raise CacheProvisionError("Trip cache must be Parquet or CSV")
        connection.execute(
            f"""CREATE TABLE projected AS
            SELECT {source_id}::BIGINT AS source_record_id,
                   tpep_pickup_datetime::TIMESTAMP AS pickup_at,
                   PULocationID::INTEGER AS PULocationID,
                   total_amount::DECIMAL(18,2) AS total_amount
            FROM {reader}
            WHERE tpep_pickup_datetime >= TIMESTAMP '2024-01-01'
              AND tpep_pickup_datetime < TIMESTAMP '2024-02-01'
              AND PULocationID IS NOT NULL
              AND total_amount IS NOT NULL""",
            [str(trips_path)],
        )
        connection.execute(
            """CREATE TABLE taxi_trips_stage AS
            SELECT ROW_NUMBER() OVER (
                       ORDER BY pickup_at, source_record_id
                   )::BIGINT AS replay_sequence,
                   source_record_id, pickup_at, PULocationID, total_amount
            FROM projected"""
        )
        connection.execute("DROP TABLE projected")
        connection.execute("ALTER TABLE taxi_trips_stage ADD PRIMARY KEY(source_record_id)")
        connection.execute(
            """CREATE TABLE taxi_zones_stage AS
            SELECT LocationID::BIGINT AS LocationID,
                   Borough::VARCHAR AS Borough,
                   Zone::VARCHAR AS Zone,
                   service_zone::VARCHAR AS service_zone
            FROM read_csv_auto(?)""",
            [str(zones_path)],
        )
        duplicate_zones = int(
            connection.execute(
                "SELECT COUNT(*) FROM (SELECT LocationID FROM taxi_zones_stage "
                "GROUP BY LocationID HAVING COUNT(*) <> 1)"
            ).fetchone()[0]
        )
        if duplicate_zones:
            raise CacheProvisionError("Taxi-zone lookup is not one row per LocationID")
        connection.execute("ALTER TABLE taxi_zones_stage ADD PRIMARY KEY(LocationID)")
        row_count = int(connection.execute("SELECT COUNT(*) FROM taxi_trips_stage").fetchone()[0])
        zone_count = int(connection.execute("SELECT COUNT(*) FROM taxi_zones_stage").fetchone()[0])
        if row_count < 1 or zone_count < 1:
            raise CacheProvisionError("Staged cache is empty")
        content_hash = stage_content_hash(
            connection,
            manifest_hash=canonical_sha256(manifest),
            source_sha256=str(trip_artifact["sha256"]),
            zones_sha256=str(zone_artifact["sha256"]),
        )
        connection.execute(
            """CREATE TABLE cache_metadata (
                singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK(singleton),
                manifest_hash VARCHAR NOT NULL,
                source_sha256 VARCHAR NOT NULL,
                zones_sha256 VARCHAR NOT NULL,
                selected_month VARCHAR NOT NULL,
                source_row_count BIGINT NOT NULL,
                zone_row_count BIGINT NOT NULL,
                stage_content_hash VARCHAR NOT NULL
            )"""
        )
        connection.execute(
            "INSERT INTO cache_metadata VALUES (TRUE, ?, ?, ?, ?, ?, ?, ?)",
            [
                canonical_sha256(manifest),
                trip_artifact["sha256"],
                zone_artifact["sha256"],
                manifest["selected_month"],
                row_count,
                zone_count,
                content_hash,
            ],
        )
    except Exception:
        connection.close()
        Path(temporary_name).unlink(missing_ok=True)
        raise
    else:
        connection.close()
        os.replace(temporary_name, target)
        return {
            "source_rows": row_count,
            "zone_rows": zone_count,
            "stage_content_hash": content_hash,
        }


def provision_cache(
    cache_dir: Path | str,
    *,
    offline: bool = False,
    manifest_path: Path | str | None = None,
) -> dict[str, object]:
    """Fetch if allowed, verify exact bytes, and stage only approved columns."""

    manifest = load_cache_manifest(manifest_path)
    cache = Path(cache_dir)
    raw = cache / str(manifest["cache_paths"]["raw_directory"])
    raw.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    network_used = False
    for artifact in manifest["artifacts"]:
        target = raw / str(artifact["filename"])
        try:
            _verify_artifact(target, artifact)
        except CacheProvisionError:
            if offline:
                raise
            _download(str(artifact["url"]), target)
            network_used = True
            _verify_artifact(target, artifact)
        paths[str(artifact["role"])] = target
    stage = cache / str(manifest["cache_paths"]["stage_database"])
    stage.parent.mkdir(parents=True, exist_ok=True)
    with coordinated(stage, write=True):
        # The stage is derived and cheap to reproduce compared with trusting a
        # mutable DuckDB file. Rebuild it atomically from the checksum-verified
        # raw artifacts on every provision, including offline provision.
        counts = _stage(
            stage, paths["trip_records"], paths["taxi_zones"], manifest
        )
    return {
        "truth_label": "HISTORICAL",
        "network_used": network_used,
        "manifest_hash": canonical_sha256(manifest),
        "source_sha256": _artifact(manifest, "trip_records")["sha256"],
        "zones_sha256": _artifact(manifest, "taxi_zones")["sha256"],
        "stage_path": str(stage),
        **counts,
    }
