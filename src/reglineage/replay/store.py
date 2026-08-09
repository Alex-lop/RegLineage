"""DuckDB schema and explicit process/thread coordination for replay readers/writers."""

from __future__ import annotations

import fcntl
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import duckdb

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


@contextmanager
def coordinated(path: Path | str, *, write: bool) -> Iterator[None]:
    """Serialize DuckDB opens and add a cross-process shared/exclusive file lock."""

    resolved = str(Path(path).resolve())
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(resolved, threading.RLock())
    lock_path = f"{resolved}.reglineage.lock"
    Path(lock_path).parent.mkdir(parents=True, exist_ok=True)
    with lock:
        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)


SCHEMA = """
CREATE TABLE IF NOT EXISTS replay_configuration (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    manifest_hash VARCHAR NOT NULL,
    source_sha256 VARCHAR NOT NULL,
    zones_sha256 VARCHAR NOT NULL,
    stage_content_hash VARCHAR NOT NULL,
    source_row_count BIGINT NOT NULL,
    cursor BIGINT NOT NULL,
    state VARCHAR NOT NULL,
    speed DOUBLE NOT NULL,
    clock_started_at VARCHAR NOT NULL,
    source_first_event_at TIMESTAMP NOT NULL,
    source_watermark VARCHAR
);
CREATE TABLE IF NOT EXISTS taxi_trips_replayed (
    source_record_id BIGINT PRIMARY KEY,
    replay_sequence BIGINT UNIQUE NOT NULL,
    pickup_at TIMESTAMP NOT NULL,
    PULocationID INTEGER NOT NULL,
    total_amount DECIMAL(18,2) NOT NULL,
    batch_id VARCHAR NOT NULL,
    truth_label VARCHAR NOT NULL CHECK (truth_label = 'LIVE_REPLAYED')
);
CREATE TABLE IF NOT EXISTS taxi_zones (
    LocationID BIGINT PRIMARY KEY,
    Borough VARCHAR NOT NULL,
    Zone VARCHAR NOT NULL,
    service_zone VARCHAR
);
CREATE TABLE IF NOT EXISTS replay_batches (
    ordinal BIGINT PRIMARY KEY,
    batch_id VARCHAR UNIQUE NOT NULL,
    first_sequence BIGINT NOT NULL,
    last_sequence BIGINT NOT NULL,
    row_count BIGINT NOT NULL,
    source_watermark VARCHAR NOT NULL,
    first_event_at TIMESTAMP NOT NULL,
    last_event_at TIMESTAMP NOT NULL,
    emitted_at VARCHAR NOT NULL,
    batch_hash VARCHAR NOT NULL,
    payload_json VARCHAR NOT NULL
);
CREATE TABLE IF NOT EXISTS quarantined_results (
    execution_id VARCHAR PRIMARY KEY,
    lease_id VARCHAR NOT NULL,
    pending_hash VARCHAR UNIQUE NOT NULL,
    output_hash VARCHAR NOT NULL,
    output_json VARCHAR NOT NULL,
    state VARCHAR NOT NULL CHECK (state IN ('PENDING_POST_CHECK', 'SEALED')),
    result_id VARCHAR UNIQUE,
    result_hash VARCHAR,
    payload_json VARCHAR NOT NULL
);
CREATE TABLE IF NOT EXISTS repair_candidates (
    proposal_hash VARCHAR PRIMARY KEY,
    candidate_manifest_hash VARCHAR UNIQUE NOT NULL,
    validation_hash VARCHAR UNIQUE NOT NULL,
    status VARCHAR NOT NULL CHECK (status = 'QUARANTINED'),
    payload_json VARCHAR NOT NULL
);
CREATE TABLE IF NOT EXISTS registered_tool_activations (
    candidate_manifest_hash VARCHAR PRIMARY KEY,
    proposal_hash VARCHAR NOT NULL,
    validation_hash VARCHAR NOT NULL,
    replacement_lease_id VARCHAR NOT NULL,
    publication_evidence_hash VARCHAR UNIQUE NOT NULL,
    activated_at VARCHAR NOT NULL
);
"""


def initialize(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute(SCHEMA)
