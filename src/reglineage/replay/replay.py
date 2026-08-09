"""Deterministic accelerated replay of checksum-verified historical taxi rows."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb

from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.replay.models import ReplayBatch, ReplayState, ReplayStatus, hashed
from reglineage.replay.provision import stage_content_hash
from reglineage.replay.registry import (
    GOVERNED_BOROUGH_VIEW,
    PERSISTED_BOROUGH_RELATION,
)
from reglineage.replay.store import SCHEMA, coordinated
from reglineage.runtime import TruthLabel


class ReplayError(RuntimeError):
    pass


def _sql_path(path: Path) -> str:
    return "'" + str(path.resolve()).replace("'", "''") + "'"


class TaxiReplay:
    """One writer plus coordinated readers over a persisted DuckDB replay."""

    def __init__(
        self,
        db_path: Path | str,
        stage_path: Path | str,
        *,
        speed: float = 3600.0,
        clock_started_at: datetime = datetime(2026, 8, 9, tzinfo=timezone.utc),
    ) -> None:
        if speed <= 0 or clock_started_at.tzinfo is None:
            raise ValueError("Replay speed must be positive and clock start timezone-aware")
        self.db_path = Path(db_path)
        self.stage_path = Path(stage_path)
        if not self.stage_path.is_file():
            raise ReplayError("Verified staged cache does not exist")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with coordinated(self.stage_path, write=False):
            source = duckdb.connect(str(self.stage_path), read_only=True)
            try:
                metadata = source.execute(
                    "SELECT manifest_hash, source_sha256, zones_sha256, "
                    "stage_content_hash, source_row_count, zone_row_count "
                    "FROM cache_metadata WHERE singleton"
                ).fetchone()
                if metadata is None or metadata[3] != stage_content_hash(
                    source,
                    manifest_hash=str(metadata[0]),
                    source_sha256=str(metadata[1]),
                    zones_sha256=str(metadata[2]),
                ):
                    raise ReplayError("Staged cache content hash differs")
                if source.execute("SELECT COUNT(*) FROM taxi_trips_stage").fetchone()[0] != metadata[4]:
                    raise ReplayError("Staged trip count differs")
                if source.execute("SELECT COUNT(*) FROM taxi_zones_stage").fetchone()[0] != metadata[5]:
                    raise ReplayError("Staged zone count differs")
                first_event = source.execute(
                    "SELECT MIN(pickup_at) FROM taxi_trips_stage"
                ).fetchone()[0]
            except duckdb.Error as exc:
                raise ReplayError("Stage database is not a verified NYC Taxi cache") from exc
            finally:
                source.close()
        with coordinated(self.db_path, write=True):
            connection = duckdb.connect(str(self.db_path))
            try:
                connection.execute(SCHEMA)
                current = connection.execute(
                    "SELECT manifest_hash, source_sha256, zones_sha256, "
                    "stage_content_hash, source_row_count, speed, clock_started_at "
                    "FROM replay_configuration WHERE singleton"
                ).fetchone()
                if current is None:
                    connection.execute(f"ATTACH {_sql_path(self.stage_path)} AS stage (READ_ONLY)")
                    connection.execute(
                        "INSERT INTO taxi_zones SELECT * FROM stage.taxi_zones_stage"
                    )
                    connection.execute("DETACH stage")
                    connection.execute(
                        "INSERT INTO replay_configuration "
                        "(singleton, manifest_hash, source_sha256, zones_sha256, "
                        "stage_content_hash, source_row_count, cursor, state, speed, "
                        "clock_started_at, source_first_event_at, source_watermark) "
                        "VALUES (TRUE, ?, ?, ?, ?, ?, 0, 'READY', ?, ?, ?, NULL)",
                        [
                            metadata[0],
                            metadata[1],
                            metadata[2],
                            metadata[3],
                            metadata[4],
                            speed,
                            clock_started_at.isoformat(),
                            first_event,
                        ],
                    )
                elif (
                    current[0] != metadata[0]
                    or current[1] != metadata[1]
                    or current[2] != metadata[2]
                    or current[3] != metadata[3]
                    or int(current[4]) != int(metadata[4])
                    or float(current[5]) != speed
                    or current[6] != clock_started_at.isoformat()
                ):
                    raise ReplayError(
                        "Replay database is bound to a different manifest, source, "
                        "lookup, stage, or clock"
                    )
            finally:
                connection.close()

    def status(self) -> ReplayStatus:
        with coordinated(self.db_path, write=False):
            connection = duckdb.connect(str(self.db_path), read_only=True)
            try:
                row = connection.execute(
                    "SELECT state, source_sha256, source_row_count, cursor, speed, "
                    "clock_started_at, source_watermark FROM replay_configuration "
                    "WHERE singleton"
                ).fetchone()
                batch_count = int(connection.execute("SELECT COUNT(*) FROM replay_batches").fetchone()[0])
                replayed = int(connection.execute("SELECT COUNT(*) FROM taxi_trips_replayed").fetchone()[0])
            finally:
                connection.close()
        return ReplayStatus(
            state=ReplayState(row[0]),
            source_sha256=str(row[1]),
            source_row_count=int(row[2]),
            replayed_row_count=replayed,
            batch_count=batch_count,
            cursor=int(row[3]),
            source_watermark=row[6],
            speed=float(row[4]),
            clock_started_at=datetime.fromisoformat(row[5]),
        )

    def start(self, *, batch_size: int, max_batches: int | None = None) -> ReplayStatus:
        if batch_size < 1 or (max_batches is not None and max_batches < 1):
            raise ValueError("Batch size and max_batches must be positive")
        current = self.status()
        if current.state == ReplayState.PAUSED:
            raise ReplayError("Paused replay must be resumed")
        if current.state == ReplayState.COMPLETE:
            return current
        return self._advance(batch_size=batch_size, max_batches=max_batches)

    def pause(self) -> ReplayStatus:
        with coordinated(self.db_path, write=True):
            connection = duckdb.connect(str(self.db_path))
            try:
                state = ReplayState(
                    connection.execute(
                        "SELECT state FROM replay_configuration WHERE singleton"
                    ).fetchone()[0]
                )
                if state == ReplayState.RUNNING:
                    connection.execute(
                        "UPDATE replay_configuration SET state = 'PAUSED' WHERE singleton"
                    )
                elif state not in {ReplayState.PAUSED, ReplayState.COMPLETE}:
                    raise ReplayError("Only a running replay can be paused")
            finally:
                connection.close()
        return self.status()

    def resume(self, *, batch_size: int, max_batches: int | None = None) -> ReplayStatus:
        if batch_size < 1 or (max_batches is not None and max_batches < 1):
            raise ValueError("Batch size and max_batches must be positive")
        state = self.status().state
        if state not in {ReplayState.PAUSED, ReplayState.RUNNING}:
            raise ReplayError("Only a paused or interrupted running replay can resume")
        if state == ReplayState.PAUSED:
            with coordinated(self.db_path, write=True):
                connection = duckdb.connect(str(self.db_path))
                try:
                    connection.execute(
                        "UPDATE replay_configuration SET state = 'RUNNING' "
                        "WHERE singleton AND state = 'PAUSED'"
                    )
                finally:
                    connection.close()
        return self._advance(batch_size=batch_size, max_batches=max_batches)

    def reset(self) -> ReplayStatus:
        with coordinated(self.db_path, write=True):
            connection = duckdb.connect(str(self.db_path))
            try:
                connection.execute("BEGIN TRANSACTION")
                connection.execute(f"DROP VIEW IF EXISTS {GOVERNED_BOROUGH_VIEW}")
                connection.execute(f"DROP TABLE IF EXISTS {PERSISTED_BOROUGH_RELATION}")
                for table in (
                    "registered_tool_activations",
                    "repair_candidates",
                    "quarantined_results",
                    "replay_batches",
                    "taxi_trips_replayed",
                ):
                    connection.execute(f"DELETE FROM {table}")
                connection.execute(
                    "UPDATE replay_configuration SET cursor = 0, state = 'READY', "
                    "source_watermark = NULL WHERE singleton"
                )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
            finally:
                connection.close()
        return self.status()

    def batches(self) -> tuple[ReplayBatch, ...]:
        with coordinated(self.db_path, write=False):
            connection = duckdb.connect(str(self.db_path), read_only=True)
            try:
                rows = connection.execute(
                    "SELECT payload_json FROM replay_batches ORDER BY ordinal"
                ).fetchall()
            finally:
                connection.close()
        result = []
        for (payload,) in rows:
            value = json.loads(payload)
            result.append(
                ReplayBatch(
                    batch_id=value["batch_id"],
                    ordinal=int(value["ordinal"]),
                    first_sequence=int(value["first_sequence"]),
                    last_sequence=int(value["last_sequence"]),
                    row_count=int(value["row_count"]),
                    source_watermark=value["source_watermark"],
                    first_event_at=value["first_event_at"],
                    last_event_at=value["last_event_at"],
                    emitted_at=datetime.fromisoformat(
                        value["emitted_at"].replace("Z", "+00:00")
                    ),
                    truth_label=TruthLabel(value["truth_label"]),
                    batch_hash=value["batch_hash"],
                )
            )
        return tuple(result)

    def _advance(self, *, batch_size: int, max_batches: int | None) -> ReplayStatus:
        completed = 0
        while max_batches is None or completed < max_batches:
            with coordinated(self.stage_path, write=False), coordinated(self.db_path, write=True):
                connection = duckdb.connect(str(self.db_path))
                try:
                    connection.execute(f"ATTACH {_sql_path(self.stage_path)} AS stage (READ_ONLY)")
                    config = connection.execute(
                        "SELECT source_sha256, source_row_count, cursor, speed, "
                        "clock_started_at, source_first_event_at FROM replay_configuration "
                        "WHERE singleton"
                    ).fetchone()
                    state = ReplayState(
                        connection.execute(
                            "SELECT state FROM replay_configuration WHERE singleton"
                        ).fetchone()[0]
                    )
                    if state == ReplayState.PAUSED:
                        connection.execute("DETACH stage")
                        break
                    cursor, total = int(config[2]), int(config[1])
                    if cursor >= total:
                        connection.execute(
                            "UPDATE replay_configuration SET state = 'COMPLETE' WHERE singleton"
                        )
                        connection.execute("DETACH stage")
                        break
                    first_sequence = cursor + 1
                    last_sequence = min(total, cursor + batch_size)
                    row = connection.execute(
                        "SELECT COUNT(*), MIN(pickup_at), MAX(pickup_at), "
                        "MAX(source_record_id) FROM stage.taxi_trips_stage "
                        "WHERE replay_sequence BETWEEN ? AND ?",
                        [first_sequence, last_sequence],
                    ).fetchone()
                    ordinal = int(
                        connection.execute("SELECT COUNT(*) + 1 FROM replay_batches").fetchone()[0]
                    )
                    watermark = canonical_sha256(
                        {
                            "source_sha256": config[0],
                            "last_sequence": last_sequence,
                            "last_event_at": row[2].isoformat(),
                            "last_source_record_id": int(row[3]),
                        }
                    )
                    batch_id = "taxi-batch-" + canonical_sha256(
                        {
                            "source_sha256": config[0],
                            "first_sequence": first_sequence,
                            "last_sequence": last_sequence,
                        }
                    )[:20]
                    elapsed = (row[2] - config[5]).total_seconds() / float(config[3])
                    emitted_at = datetime.fromisoformat(config[4]) + timedelta(seconds=elapsed)
                    batch = hashed(
                        ReplayBatch,
                        batch_id=batch_id,
                        ordinal=ordinal,
                        first_sequence=first_sequence,
                        last_sequence=last_sequence,
                        row_count=int(row[0]),
                        source_watermark=watermark,
                        first_event_at=row[1].isoformat(),
                        last_event_at=row[2].isoformat(),
                        emitted_at=emitted_at,
                        truth_label=TruthLabel.LIVE_REPLAYED,
                    )
                    connection.execute("BEGIN TRANSACTION")
                    try:
                        connection.execute(
                            """INSERT INTO taxi_trips_replayed
                            SELECT source_record_id, replay_sequence, pickup_at,
                                   PULocationID, total_amount, ?, 'LIVE_REPLAYED'
                            FROM stage.taxi_trips_stage
                            WHERE replay_sequence BETWEEN ? AND ?
                            ON CONFLICT DO NOTHING""",
                            [batch.batch_id, first_sequence, last_sequence],
                        )
                        connection.execute(
                            "INSERT INTO replay_batches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            [
                                batch.ordinal,
                                batch.batch_id,
                                batch.first_sequence,
                                batch.last_sequence,
                                batch.row_count,
                                batch.source_watermark,
                                batch.first_event_at,
                                batch.last_event_at,
                                batch.emitted_at.isoformat(),
                                batch.batch_hash,
                                canonical_json(batch),
                            ],
                        )
                        next_state = "COMPLETE" if last_sequence == total else "RUNNING"
                        connection.execute(
                            "UPDATE replay_configuration SET cursor = ?, state = ?, "
                            "source_watermark = ? WHERE singleton",
                            [last_sequence, next_state, watermark],
                        )
                        connection.execute("COMMIT")
                    except Exception:
                        connection.execute("ROLLBACK")
                        raise
                    completed += 1
                    connection.execute("DETACH stage")
                    if last_sequence == total:
                        break
                finally:
                    connection.close()
        return self.status()
