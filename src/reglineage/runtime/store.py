"""Append-only SQLite persistence and a per-analysis evidence hash chain."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from reglineage.analytics.serialization import from_canonical
from reglineage.canonical import canonical_data, canonical_json, canonical_sha256
from reglineage.runtime.models import (
    CorrectionInheritance,
    CorrectionPublicationRequest,
    CorrectionPublicationReceipt,
    ScopedCapability,
    runtime_hash_field,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS runtime_records (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    record_hash TEXT NOT NULL UNIQUE,
    record_type TEXT NOT NULL,
    analysis_id TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runtime_records
    ON runtime_records (record_type, analysis_id, sequence);
CREATE TABLE IF NOT EXISTS correction_idempotency_claims (
    idempotency_key TEXT PRIMARY KEY,
    request_hash TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS correction_inheritance_claims (
    handoff_hash TEXT NOT NULL,
    client_label TEXT NOT NULL,
    inheritance_hash TEXT NOT NULL UNIQUE,
    successor_capability_hash TEXT NOT NULL UNIQUE,
    PRIMARY KEY (handoff_hash, client_label)
);
CREATE TABLE IF NOT EXISTS runtime_audit (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    analysis_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    record_hash TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    previous_event_hash TEXT,
    event_hash TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runtime_audit
    ON runtime_audit (analysis_id, sequence);
"""


@dataclass(frozen=True, slots=True)
class RuntimeAuditEvent:
    event_id: str
    analysis_id: str
    event_type: str
    record_hash: str
    occurred_at: datetime
    previous_event_hash: str | None
    event_hash: str

    def __post_init__(self) -> None:
        if not self.event_id.strip() or not self.analysis_id.strip() or not self.event_type.strip():
            raise ValueError("Runtime audit identity and type are required")
        for value in (self.record_hash, self.event_hash):
            if not _SHA256.fullmatch(value):
                raise ValueError("Runtime audit hashes must be SHA-256 hex")
        if self.previous_event_hash is not None and not _SHA256.fullmatch(
            self.previous_event_hash
        ):
            raise ValueError("Previous runtime audit hash must be SHA-256 hex")
        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() is None:
            raise ValueError("Runtime audit timestamp must be timezone-aware")
        body = {
            "event_id": self.event_id,
            "analysis_id": self.analysis_id,
            "event_type": self.event_type,
            "record_hash": self.record_hash,
            "occurred_at": self.occurred_at,
            "previous_event_hash": self.previous_event_hash,
        }
        if canonical_sha256(body) != self.event_hash:
            raise ValueError("Runtime audit hash does not match canonical content")


class RuntimeStore:
    """Persist immutable records; this API intentionally has no update/delete."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # ponytail: one connection fits the terminal-first single-process server.
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    @staticmethod
    def _decode(cls: type, payload_json: str):
        payload = json.loads(payload_json)
        expected = {item.name for item in fields(cls)}
        if not isinstance(payload, dict) or set(payload) != expected:
            raise ValueError("Persisted record fields do not match its type")
        record = from_canonical(cls, payload)
        if canonical_json(record) != canonical_json(payload):
            raise ValueError("Persisted record canonical content changed")
        return record

    def _append(self, record: object) -> str:
        record_hash = str(getattr(record, runtime_hash_field(type(record))))
        analysis_id = getattr(record, "analysis_id", None)
        if not isinstance(analysis_id, str) or not analysis_id.strip():
            raise ValueError("Runtime records must bind an analysis_id")
        record_type = type(record).__name__
        payload = canonical_json(record)
        identity_field = fields(record)[0].name
        identity = getattr(record, identity_field)
        if not identity_field.endswith("_id") or not isinstance(identity, str):
            raise ValueError("Runtime record identity is invalid")
        # ponytail: a linear identity check fits the single-process local runtime.
        for existing in self._conn.execute(
            "SELECT record_hash, payload_json FROM runtime_records "
            "WHERE record_type = ?",
            (record_type,),
        ).fetchall():
            if (
                json.loads(existing["payload_json"]).get(identity_field) == identity
                and existing["record_hash"] != record_hash
            ):
                raise ValueError("Runtime record identity conflicts with other content")
        self._conn.execute(
            "INSERT OR IGNORE INTO runtime_records "
            "(record_hash, record_type, analysis_id, payload_json) VALUES (?, ?, ?, ?)",
            (record_hash, record_type, analysis_id, payload),
        )
        row = self._conn.execute(
            "SELECT record_type, analysis_id, payload_json FROM runtime_records "
            "WHERE record_hash = ?",
            (record_hash,),
        ).fetchone()
        if row is None or (
            row["record_type"], row["analysis_id"], row["payload_json"]
        ) != (record_type, analysis_id, payload):
            raise ValueError("Runtime record hash conflicts with different content")
        return record_hash

    def append(self, record: object) -> str:
        with self._conn:
            return self._append(record)

    def get(self, cls: type, record_hash: str):
        runtime_hash_field(cls)
        if not _SHA256.fullmatch(record_hash):
            raise ValueError("record_hash must be SHA-256 hex")
        row = self._conn.execute(
            "SELECT record_type, analysis_id, payload_json FROM runtime_records "
            "WHERE record_hash = ?",
            (record_hash,),
        ).fetchone()
        if row is None:
            raise KeyError(record_hash)
        if row["record_type"] != cls.__name__:
            raise ValueError("Runtime record type does not match requested type")
        record = self._decode(cls, row["payload_json"])
        if getattr(record, runtime_hash_field(cls)) != record_hash:
            raise ValueError("Persisted runtime record hash mismatch")
        if row["analysis_id"] != getattr(record, "analysis_id"):
            raise ValueError("Runtime record analysis column changed")
        return record

    def list(self, cls: type, analysis_id: str | None = None) -> tuple[object, ...]:
        runtime_hash_field(cls)
        rows = self._conn.execute(
            "SELECT record_hash FROM runtime_records WHERE record_type = ? "
            "ORDER BY sequence",
            (cls.__name__,),
        ).fetchall()
        values = tuple(self.get(cls, str(row["record_hash"])) for row in rows)
        if analysis_id is None:
            return values
        return tuple(
            value for value in values if getattr(value, "analysis_id") == analysis_id
        )

    def latest(self, cls: type, analysis_id: str):
        values = self.list(cls, analysis_id)
        if not values:
            raise KeyError(f"{cls.__name__}:{analysis_id}")
        return values[-1]

    def receipt_for_idempotency_key(
        self, idempotency_key: str
    ) -> CorrectionPublicationReceipt | None:
        for receipt in self.list(CorrectionPublicationReceipt):
            if receipt.idempotency_key == idempotency_key:
                return receipt
        return None

    def request_for_idempotency_key(
        self, idempotency_key: str
    ) -> CorrectionPublicationRequest | None:
        row = self._conn.execute(
            "SELECT request_hash FROM correction_idempotency_claims "
            "WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if row is None:
            return None
        request = self.get(CorrectionPublicationRequest, str(row["request_hash"]))
        if request.idempotency_key != idempotency_key:
            raise ValueError("Correction idempotency claim changed")
        return request

    def claim_correction_request(
        self,
        request: CorrectionPublicationRequest,
        *,
        event_type: str,
        occurred_at: datetime,
    ) -> CorrectionPublicationRequest:
        """Atomically reserve an idempotency key and persist its request."""
        with self._conn:
            claimed = self._conn.execute(
                "INSERT OR IGNORE INTO correction_idempotency_claims "
                "(idempotency_key, request_hash) VALUES (?, ?)",
                (request.idempotency_key, request.request_hash),
            ).rowcount
            if claimed:
                self._append(request)
                self._append_audit(
                    analysis_id=request.analysis_id,
                    event_type=event_type,
                    record_hash=request.request_hash,
                    occurred_at=occurred_at,
                )
                return request
            existing = self.request_for_idempotency_key(request.idempotency_key)
            if existing is None:
                raise ValueError("Correction idempotency claim is inconsistent")
            return existing

    def claim_inheritance(
        self,
        successor: ScopedCapability,
        inheritance: CorrectionInheritance,
        *,
        occurred_at: datetime,
    ) -> tuple[CorrectionInheritance, ScopedCapability]:
        """Atomically persist one idempotent inheritance and its capability."""
        if inheritance.successor_capability_hash != successor.capability_hash:
            raise ValueError("Inheritance does not bind its successor capability")
        with self._conn:
            claimed = self._conn.execute(
                "INSERT OR IGNORE INTO correction_inheritance_claims "
                "(handoff_hash, client_label, inheritance_hash, "
                "successor_capability_hash) VALUES (?, ?, ?, ?)",
                (
                    inheritance.handoff_hash,
                    inheritance.client_label,
                    inheritance.inheritance_hash,
                    successor.capability_hash,
                ),
            ).rowcount
            if claimed:
                for record, event_type in (
                    (successor, "RUNTIME_INHERITED_CAPABILITY_ISSUED"),
                    (inheritance, "RUNTIME_CORRECTION_INHERITANCE_CREATED"),
                ):
                    record_hash = self._append(record)
                    self._append_audit(
                        analysis_id=inheritance.analysis_id,
                        event_type=event_type,
                        record_hash=record_hash,
                        occurred_at=occurred_at,
                    )
                return inheritance, successor
            row = self._conn.execute(
                "SELECT inheritance_hash, successor_capability_hash "
                "FROM correction_inheritance_claims "
                "WHERE handoff_hash = ? AND client_label = ?",
                (inheritance.handoff_hash, inheritance.client_label),
            ).fetchone()
            if row is None:
                raise ValueError("Correction inheritance claim is inconsistent")
            existing = self.get(
                CorrectionInheritance, str(row["inheritance_hash"])
            )
            existing_successor = self.get(
                ScopedCapability, str(row["successor_capability_hash"])
            )
            return existing, existing_successor

    def _append_audit(
        self,
        *,
        analysis_id: str,
        event_type: str,
        record_hash: str,
        occurred_at: datetime | None = None,
    ) -> RuntimeAuditEvent:
        if not _SHA256.fullmatch(record_hash):
            raise ValueError("record_hash must be SHA-256 hex")
        record = self._conn.execute(
            "SELECT analysis_id FROM runtime_records WHERE record_hash = ?",
            (record_hash,),
        ).fetchone()
        if record is None:
            raise ValueError("Runtime audit record does not exist")
        if record["analysis_id"] != analysis_id:
            raise ValueError("Runtime audit analysis does not match its record")
        clock = occurred_at or datetime.now(timezone.utc)
        previous = self._conn.execute(
            "SELECT event_hash FROM runtime_audit WHERE analysis_id = ? "
            "ORDER BY sequence DESC LIMIT 1",
            (analysis_id,),
        ).fetchone()
        body = {
            "event_id": f"runtime-audit:{uuid4().hex[:12]}",
            "analysis_id": analysis_id,
            "event_type": event_type,
            "record_hash": record_hash,
            "occurred_at": clock,
            "previous_event_hash": None if previous is None else previous["event_hash"],
        }
        event = RuntimeAuditEvent(**body, event_hash=canonical_sha256(body))
        self._conn.execute(
            "INSERT INTO runtime_audit VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                event.event_id,
                event.analysis_id,
                event.event_type,
                event.record_hash,
                canonical_data(event.occurred_at),
                event.previous_event_hash,
                event.event_hash,
                canonical_json(event),
            ),
        )
        return event

    def append_audit(
        self,
        *,
        analysis_id: str,
        event_type: str,
        record_hash: str,
        occurred_at: datetime | None = None,
    ) -> RuntimeAuditEvent:
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            event = self._append_audit(
                analysis_id=analysis_id,
                event_type=event_type,
                record_hash=record_hash,
                occurred_at=occurred_at,
            )
        except Exception:
            self._conn.rollback()
            raise
        self._conn.commit()
        return event

    def append_with_audit(
        self,
        record: object,
        *,
        event_type: str,
        occurred_at: datetime | None = None,
    ) -> str:
        """Atomically persist one immutable record and its evidence event."""
        with self._conn:
            record_hash = self._append(record)
            self._append_audit(
                analysis_id=str(getattr(record, "analysis_id")),
                event_type=event_type,
                record_hash=record_hash,
                occurred_at=occurred_at,
            )
        return record_hash

    def append_many_with_audit(
        self,
        records: tuple[tuple[object, str, datetime], ...],
    ) -> tuple[str, ...]:
        """Atomically persist related immutable records and evidence events."""
        if not records:
            raise ValueError("At least one runtime record is required")
        hashes: list[str] = []
        with self._conn:
            for record, event_type, occurred_at in records:
                record_hash = self._append(record)
                self._append_audit(
                    analysis_id=str(getattr(record, "analysis_id")),
                    event_type=event_type,
                    record_hash=record_hash,
                    occurred_at=occurred_at,
                )
                hashes.append(record_hash)
        return tuple(hashes)

    def list_audit(self, analysis_id: str) -> tuple[RuntimeAuditEvent, ...]:
        rows = self._conn.execute(
            "SELECT event_id, analysis_id, event_type, record_hash, occurred_at, "
            "previous_event_hash, event_hash, payload_json "
            "FROM runtime_audit WHERE analysis_id = ? "
            "ORDER BY sequence",
            (analysis_id,),
        ).fetchall()
        events = tuple(
            self._decode(RuntimeAuditEvent, row["payload_json"]) for row in rows
        )
        previous: str | None = None
        for row, event in zip(rows, events, strict=True):
            stored = (
                row["event_id"],
                row["analysis_id"],
                row["event_type"],
                row["record_hash"],
                row["occurred_at"],
                row["previous_event_hash"],
                row["event_hash"],
            )
            expected = (
                event.event_id,
                event.analysis_id,
                event.event_type,
                event.record_hash,
                canonical_data(event.occurred_at),
                event.previous_event_hash,
                event.event_hash,
            )
            if stored != expected:
                raise ValueError("Runtime audit columns do not match canonical event")
            if event.previous_event_hash != previous:
                raise ValueError("Runtime audit chain is broken")
            record = self._conn.execute(
                "SELECT analysis_id FROM runtime_records WHERE record_hash = ?",
                (event.record_hash,),
            ).fetchone()
            if record is None or record["analysis_id"] != event.analysis_id:
                raise ValueError("Runtime audit record binding changed")
            previous = event.event_hash
        return events
