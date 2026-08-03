"""Additive SQLite persistence and hash-chained audit for analytics contracts."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from reglineage.canonical import canonical_data, canonical_sha256

ANALYTICS_SCHEMA = """
CREATE TABLE IF NOT EXISTS analytics_runs (
    analysis_id TEXT NOT NULL, version INTEGER NOT NULL, state TEXT NOT NULL,
    payload_json TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (analysis_id, version)
);
CREATE TABLE IF NOT EXISTS analytics_purposes (
    purpose_id TEXT NOT NULL, version INTEGER NOT NULL, content_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (purpose_id, version)
);
CREATE TABLE IF NOT EXISTS analytics_permission_states (
    permission_hash TEXT PRIMARY KEY, analysis_id TEXT NOT NULL,
    payload_json TEXT NOT NULL, observed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analytics_plans (
    plan_id TEXT NOT NULL, version INTEGER NOT NULL, plan_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (plan_id, version)
);
CREATE TABLE IF NOT EXISTS analytics_manifests (
    manifest_id TEXT NOT NULL, version INTEGER NOT NULL, manifest_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (manifest_id, version)
);
CREATE TABLE IF NOT EXISTS analytics_approvals (
    approval_id TEXT PRIMARY KEY, analysis_id TEXT NOT NULL, boundary TEXT NOT NULL,
    bound_hash TEXT NOT NULL, payload_json TEXT NOT NULL, approved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analytics_compiled_queries (
    query_hash TEXT PRIMARY KEY, analysis_id TEXT NOT NULL, plan_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analytics_runtime_attestations (
    attestation_hash TEXT PRIMARY KEY, analysis_id TEXT NOT NULL,
    plan_hash TEXT NOT NULL, query_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL, executed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analytics_aggregate_outputs (
    output_hash TEXT PRIMARY KEY, analysis_id TEXT NOT NULL,
    payload_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analytics_result_review_packages (
    package_hash TEXT PRIMARY KEY, analysis_id TEXT NOT NULL,
    manifest_hash TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analytics_publication_requests (
    request_hash TEXT PRIMARY KEY, analysis_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL, payload_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL, requested_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analytics_publication_idempotency
    ON analytics_publication_requests (idempotency_key);
CREATE TABLE IF NOT EXISTS analytics_publication_receipts (
    receipt_hash TEXT PRIMARY KEY, request_hash TEXT NOT NULL,
    analysis_id TEXT NOT NULL, idempotency_key TEXT NOT NULL,
    payload_json TEXT NOT NULL, published_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analytics_publication_receipt_analysis
    ON analytics_publication_receipts (analysis_id, published_at);
CREATE TABLE IF NOT EXISTS analytics_audit_events (
    event_id TEXT PRIMARY KEY, analysis_id TEXT NOT NULL, event_type TEXT NOT NULL,
    created_at TEXT NOT NULL, previous_event_hash TEXT, event_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analytics_audit
    ON analytics_audit_events (analysis_id, created_at, event_id);
CREATE TABLE IF NOT EXISTS agent_sessions (
    session_id TEXT PRIMARY KEY, analysis_id TEXT, state TEXT NOT NULL,
    question_hash TEXT NOT NULL, payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_messages (
    message_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, role TEXT NOT NULL,
    text_hash TEXT NOT NULL, sanitized_text TEXT NOT NULL, created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES agent_sessions(session_id)
);
CREATE INDEX IF NOT EXISTS idx_agent_messages
    ON agent_messages (session_id, created_at);
CREATE TABLE IF NOT EXISTS agent_tool_events (
    event_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
    directive_type TEXT NOT NULL, input_hash TEXT NOT NULL,
    output_hash TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES agent_sessions(session_id)
);
CREATE INDEX IF NOT EXISTS idx_agent_tool_events
    ON agent_tool_events (session_id, created_at);
"""


@dataclass(frozen=True, slots=True)
class AnalyticsAuditEvent:
    event_id: str
    analysis_id: str
    event_type: str
    actor: str
    previous_state: str | None
    new_state: str | None
    input_hash: str | None
    output_hash: str | None
    detail: str | None
    created_at: datetime
    previous_event_hash: str | None
    event_hash: str


def _json(value: object) -> str:
    return json.dumps(
        canonical_data(value), ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )


class AnalyticsStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # ponytail: one process/connection; add a connection pool with multi-user mode.
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(ANALYTICS_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def save_purpose(self, purpose: object) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO analytics_purposes VALUES (?, ?, ?, ?, ?)",
            (
                purpose.purpose_id,
                purpose.version,
                purpose.purpose_hash,
                _json(purpose),
                canonical_data(purpose.created_at),
            ),
        )
        self._conn.commit()

    def save_run(self, run: object) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO analytics_runs VALUES (?, ?, ?, ?, ?)",
            (
                run.analysis_id,
                run.version,
                run.state.value,
                _json(run),
                canonical_data(run.updated_at),
            ),
        )
        self._conn.commit()

    def save_permission_state(self, analysis_id: str, permission_state: object) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO analytics_permission_states VALUES (?, ?, ?, ?)",
            (
                permission_state.permission_hash,
                analysis_id,
                _json(permission_state),
                canonical_data(permission_state.observed_at),
            ),
        )
        self._conn.commit()

    def save_plan(self, plan: object) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO analytics_plans VALUES (?, ?, ?, ?, ?)",
            (
                plan.plan_id,
                plan.version,
                plan.plan_hash,
                _json(plan),
                canonical_data(plan.created_at),
            ),
        )
        self._conn.commit()

    def save_manifest(self, manifest: object) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO analytics_manifests VALUES (?, ?, ?, ?, ?)",
            (
                manifest.manifest_id,
                manifest.version,
                manifest.manifest_hash,
                _json(manifest),
                canonical_data(manifest.created_at),
            ),
        )
        self._conn.commit()

    def save_approval(self, approval: object) -> None:
        self._conn.execute(
            "INSERT INTO analytics_approvals VALUES (?, ?, ?, ?, ?, ?)",
            (
                approval.approval_id,
                approval.analysis_id,
                approval.boundary.value,
                approval.bound_hash,
                _json(approval),
                canonical_data(approval.approved_at),
            ),
        )
        self._conn.commit()

    def save_compiled_query(
        self, analysis_id: str, compiled_query: object, *, created_at: datetime
    ) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO analytics_compiled_queries VALUES (?, ?, ?, ?, ?)",
            (
                compiled_query.query_hash,
                analysis_id,
                compiled_query.approved_plan_hash,
                _json(compiled_query),
                canonical_data(created_at),
            ),
        )
        self._conn.commit()

    def save_runtime_attestation(self, analysis_id: str, attestation: object) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO analytics_runtime_attestations "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                attestation.attestation_hash,
                analysis_id,
                attestation.approved_plan_hash,
                attestation.compiled_query_hash,
                _json(attestation),
                canonical_data(attestation.executed_at),
            ),
        )
        self._conn.commit()

    def save_aggregate_outputs(
        self,
        analysis_id: str,
        output_hash: str,
        outputs: object,
        *,
        created_at: datetime,
    ) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO analytics_aggregate_outputs VALUES (?, ?, ?, ?)",
            (output_hash, analysis_id, _json(outputs), canonical_data(created_at)),
        )
        self._conn.commit()

    def save_result_review_package(self, package: object) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO analytics_result_review_packages "
            "VALUES (?, ?, ?, ?, ?)",
            (
                package.package_hash,
                package.analysis_id,
                package.manifest_hash,
                _json(package),
                canonical_data(package.created_at),
            ),
        )
        self._conn.commit()

    def save_publication_request(self, request: object) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO analytics_publication_requests "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                request.request_hash,
                request.analysis_id,
                request.idempotency_key,
                request.payload_hash,
                _json(request),
                canonical_data(request.requested_at),
            ),
        )
        self._conn.commit()

    def save_publication_receipt(
        self,
        analysis_id: str,
        idempotency_key: str,
        receipt: object,
    ) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO analytics_publication_receipts "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                receipt.receipt_hash,
                receipt.request_hash,
                analysis_id,
                idempotency_key,
                _json(receipt),
                canonical_data(receipt.published_at),
            ),
        )
        self._conn.commit()

    def publication_by_idempotency(
        self, idempotency_key: str
    ) -> tuple[dict[str, object], dict[str, object] | None] | None:
        request = self._conn.execute(
            "SELECT request_hash, payload_json FROM analytics_publication_requests "
            "WHERE idempotency_key = ? ORDER BY rowid DESC LIMIT 1",
            (idempotency_key,),
        ).fetchone()
        if request is None:
            return None
        receipt = self._conn.execute(
            "SELECT payload_json FROM analytics_publication_receipts "
            "WHERE request_hash = ? ORDER BY rowid DESC LIMIT 1",
            (request["request_hash"],),
        ).fetchone()
        return (
            json.loads(request["payload_json"]),
            None if receipt is None else json.loads(receipt["payload_json"]),
        )

    def latest_publication(
        self, analysis_id: str
    ) -> tuple[dict[str, object], dict[str, object] | None]:
        request = self._conn.execute(
            "SELECT request_hash, payload_json FROM analytics_publication_requests "
            "WHERE analysis_id = ? ORDER BY rowid DESC LIMIT 1",
            (analysis_id,),
        ).fetchone()
        if request is None:
            raise KeyError(analysis_id)
        receipt = self._conn.execute(
            "SELECT payload_json FROM analytics_publication_receipts "
            "WHERE request_hash = ? ORDER BY rowid DESC LIMIT 1",
            (request["request_hash"],),
        ).fetchone()
        return (
            json.loads(request["payload_json"]),
            None if receipt is None else json.loads(receipt["payload_json"]),
        )

    def latest_for_analysis(
        self,
        table: str,
        analysis_id: str,
        *,
        boundary: str | None = None,
    ) -> dict[str, object]:
        allowed = {
            "analytics_runs",
            "analytics_approvals",
            "analytics_compiled_queries",
            "analytics_runtime_attestations",
            "analytics_result_review_packages",
            "analytics_aggregate_outputs",
            "analytics_permission_states",
        }
        if table not in allowed:
            raise ValueError("Unsupported analytics lookup")
        sql = f"SELECT payload_json FROM {table} WHERE analysis_id = ?"
        params: list[object] = [analysis_id]
        if boundary is not None:
            if table != "analytics_approvals":
                raise ValueError("Boundary is supported only for approvals")
            sql += " AND boundary = ?"
            params.append(boundary)
        sql += " ORDER BY rowid DESC LIMIT 1"
        row = self._conn.execute(sql, params).fetchone()
        if row is None:
            raise KeyError(f"{table}:{analysis_id}")
        return json.loads(row["payload_json"])

    def load_payload(
        self, table: str, identity_column: str, identity: str
    ) -> dict[str, object]:
        allowed = {
            ("analytics_runs", "analysis_id"),
            ("analytics_purposes", "purpose_id"),
            ("analytics_permission_states", "permission_hash"),
            ("analytics_plans", "plan_id"),
            ("analytics_manifests", "manifest_id"),
            ("analytics_approvals", "approval_id"),
            ("analytics_compiled_queries", "query_hash"),
            ("analytics_runtime_attestations", "attestation_hash"),
            ("analytics_aggregate_outputs", "output_hash"),
            ("analytics_result_review_packages", "package_hash"),
            ("analytics_publication_requests", "request_hash"),
            ("analytics_publication_receipts", "receipt_hash"),
        }
        if (table, identity_column) not in allowed:
            raise ValueError("Unsupported analytics persistence target")
        row = self._conn.execute(
            f"SELECT payload_json FROM {table} WHERE {identity_column} = ? "
            "ORDER BY rowid DESC LIMIT 1",
            (identity,),
        ).fetchone()
        if row is None:
            raise KeyError(identity)
        return json.loads(row["payload_json"])

    def _latest_hash(self, analysis_id: str) -> str | None:
        row = self._conn.execute(
            "SELECT event_hash FROM analytics_audit_events "
            "WHERE analysis_id = ? ORDER BY rowid DESC LIMIT 1",
            (analysis_id,),
        ).fetchone()
        return None if row is None else str(row["event_hash"])

    def append_audit(
        self,
        *,
        analysis_id: str,
        event_type: str,
        actor: str,
        previous_state: str | None = None,
        new_state: str | None = None,
        input_hash: str | None = None,
        output_hash: str | None = None,
        detail: str | None = None,
        now: datetime | None = None,
    ) -> AnalyticsAuditEvent:
        clock = now or datetime.now(timezone.utc)
        previous_hash = self._latest_hash(analysis_id)
        body = {
            "event_id": f"analytics-audit:{uuid4().hex[:12]}",
            "analysis_id": analysis_id,
            "event_type": event_type,
            "actor": actor,
            "previous_state": previous_state,
            "new_state": new_state,
            "input_hash": input_hash,
            "output_hash": output_hash,
            "detail": detail,
            "created_at": canonical_data(clock),
            "previous_event_hash": previous_hash,
        }
        event_hash = canonical_sha256(body)
        event = AnalyticsAuditEvent(
            event_id=body["event_id"],
            analysis_id=analysis_id,
            event_type=event_type,
            actor=actor,
            previous_state=previous_state,
            new_state=new_state,
            input_hash=input_hash,
            output_hash=output_hash,
            detail=detail,
            created_at=clock,
            previous_event_hash=previous_hash,
            event_hash=event_hash,
        )
        self._conn.execute(
            "INSERT INTO analytics_audit_events VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                event.event_id,
                analysis_id,
                event_type,
                canonical_data(clock),
                previous_hash,
                event_hash,
                _json(event),
            ),
        )
        self._conn.commit()
        return event

    def list_audit(self, analysis_id: str) -> list[dict[str, object]]:
        rows = self._conn.execute(
            "SELECT payload_json FROM analytics_audit_events WHERE analysis_id = ? "
            "ORDER BY rowid ASC",
            (analysis_id,),
        ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]

    def save_agent_session(
        self,
        *,
        session_id: str,
        analysis_id: str | None,
        state: str,
        question_hash: str,
        payload: object,
        created_at: datetime,
        updated_at: datetime,
    ) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO agent_sessions VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                session_id,
                analysis_id,
                state,
                question_hash,
                _json(payload),
                canonical_data(created_at),
                canonical_data(updated_at),
            ),
        )
        self._conn.commit()

    def load_agent_session(self, session_id: str) -> dict[str, object]:
        row = self._conn.execute(
            "SELECT session_id, analysis_id, state, question_hash, payload_json, "
            "created_at, updated_at FROM agent_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            raise KeyError(session_id)
        return {
            "session_id": row["session_id"],
            "analysis_id": row["analysis_id"],
            "state": row["state"],
            "question_hash": row["question_hash"],
            "payload": json.loads(row["payload_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def append_agent_message(
        self,
        *,
        session_id: str,
        role: str,
        sanitized_text: str,
        created_at: datetime,
    ) -> dict[str, str]:
        if role not in {"user", "assistant", "system"}:
            raise ValueError("Unsupported agent message role")
        message = {
            "message_id": f"agent-message:{uuid4().hex[:12]}",
            "session_id": session_id,
            "role": role,
            "text_hash": canonical_sha256(sanitized_text),
            "sanitized_text": sanitized_text,
            "created_at": canonical_data(created_at),
        }
        self._conn.execute(
            "INSERT INTO agent_messages VALUES (?, ?, ?, ?, ?, ?)",
            (
                message["message_id"],
                session_id,
                role,
                message["text_hash"],
                sanitized_text,
                message["created_at"],
            ),
        )
        self._conn.commit()
        return message

    def list_agent_messages(self, session_id: str) -> list[dict[str, object]]:
        rows = self._conn.execute(
            "SELECT message_id, role, text_hash, sanitized_text, created_at "
            "FROM agent_messages WHERE session_id = ? ORDER BY rowid ASC",
            (session_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def append_agent_tool_event(
        self,
        *,
        session_id: str,
        directive_type: str,
        input_hash: str,
        output_hash: str,
        state: str,
        created_at: datetime,
    ) -> dict[str, str]:
        event = {
            "event_id": f"agent-tool:{uuid4().hex[:12]}",
            "session_id": session_id,
            "directive_type": directive_type,
            "input_hash": input_hash,
            "output_hash": output_hash,
            "state": state,
            "created_at": canonical_data(created_at),
        }
        self._conn.execute(
            "INSERT INTO agent_tool_events VALUES (?, ?, ?, ?, ?, ?, ?)",
            tuple(event.values()),
        )
        self._conn.commit()
        return event

    def list_agent_tool_events(self, session_id: str) -> list[dict[str, object]]:
        rows = self._conn.execute(
            "SELECT event_id, directive_type, input_hash, output_hash, state, "
            "created_at FROM agent_tool_events WHERE session_id = ? ORDER BY rowid ASC",
            (session_id,),
        ).fetchall()
        return [dict(row) for row in rows]
