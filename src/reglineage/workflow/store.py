"""SQLite persistence for workflow state and append-only audit events."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from reglineage.canonical import canonical_data, canonical_sha256
from reglineage.models.workflow import (
    AnalysisState,
    ApprovalRecord,
    AuditEvent,
    HumanReviewDecision,
    ImpactAnalysis,
    PublicationReceipt,
    PublicationRequest,
    RetryRecord,
    ReviewPackage,
    ValidationAttempt,
)


SCHEMA = """
CREATE TABLE IF NOT EXISTS analyses (
    analysis_id TEXT NOT NULL,
    analysis_version INTEGER NOT NULL,
    state TEXT NOT NULL,
    analysis_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (analysis_id, analysis_version)
);

CREATE TABLE IF NOT EXISTS validation_attempts (
    attempt_id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL,
    analysis_version INTEGER NOT NULL,
    attempt_number INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS retry_records (
    retry_id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL,
    analysis_version INTEGER NOT NULL,
    retry_number INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_packages (
    package_id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL,
    analysis_version INTEGER NOT NULL,
    package_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    frozen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS human_decisions (
    decision_id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL,
    analysis_version INTEGER NOT NULL,
    decision TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    decided_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL,
    analysis_version INTEGER NOT NULL,
    approved_analysis_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    approved_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS publication_requests (
    request_id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL,
    analysis_version INTEGER NOT NULL,
    idempotency_key TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    requested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS publication_receipts (
    receipt_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    analysis_id TEXT NOT NULL,
    analysis_version INTEGER NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    content_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    published_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    idempotency_key TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL,
    receipt_id TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL,
    analysis_version INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    previous_event_hash TEXT,
    event_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_analysis
    ON audit_events (analysis_id, created_at, event_id);
"""


def dumps_record(value: object) -> str:
    return json.dumps(canonical_data(value), ensure_ascii=False, separators=(",", ":"))


def _parse_dt(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value)


class WorkflowStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def save_analysis(self, analysis: ImpactAnalysis) -> None:
        self._conn.execute(
            """
            INSERT INTO analyses (
                analysis_id, analysis_version, state, analysis_hash,
                payload_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(analysis_id, analysis_version) DO UPDATE SET
                state=excluded.state,
                analysis_hash=excluded.analysis_hash,
                payload_json=excluded.payload_json,
                updated_at=excluded.updated_at
            """,
            (
                analysis.analysis_id,
                analysis.analysis_version,
                analysis.state.value,
                analysis.analysis_hash,
                dumps_record(analysis),
                analysis.updated_at.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            ),
        )
        self._conn.commit()

    def get_analysis(self, analysis_id: str) -> ImpactAnalysis:
        row = self._conn.execute(
            """
            SELECT payload_json FROM analyses
            WHERE analysis_id = ?
            ORDER BY analysis_version DESC
            LIMIT 1
            """,
            (analysis_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown analysis: {analysis_id}")
        return self._load_analysis(row["payload_json"])

    def list_analysis_ids(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT DISTINCT analysis_id FROM analyses ORDER BY analysis_id"
        ).fetchall()
        return [row["analysis_id"] for row in rows]

    def save_validation(self, attempt: ValidationAttempt) -> None:
        self._conn.execute(
            """
            INSERT INTO validation_attempts (
                attempt_id, analysis_id, analysis_version, attempt_number,
                payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                attempt.attempt_id,
                attempt.analysis_id,
                attempt.analysis_version,
                attempt.attempt_number,
                dumps_record(attempt),
                attempt.created_at.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            ),
        )
        self._conn.commit()

    def list_validations(self, analysis_id: str) -> list[ValidationAttempt]:
        rows = self._conn.execute(
            """
            SELECT payload_json FROM validation_attempts
            WHERE analysis_id = ?
            ORDER BY attempt_number ASC
            """,
            (analysis_id,),
        ).fetchall()
        return [self._load_validation(row["payload_json"]) for row in rows]

    def save_retry(self, retry: RetryRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO retry_records (
                retry_id, analysis_id, analysis_version, retry_number,
                payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                retry.retry_id,
                retry.analysis_id,
                retry.analysis_version,
                retry.retry_number,
                dumps_record(retry),
                retry.created_at.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            ),
        )
        self._conn.commit()

    def list_retries(self, analysis_id: str) -> list[RetryRecord]:
        rows = self._conn.execute(
            """
            SELECT payload_json FROM retry_records
            WHERE analysis_id = ?
            ORDER BY retry_number ASC
            """,
            (analysis_id,),
        ).fetchall()
        return [self._load_retry(row["payload_json"]) for row in rows]

    def save_review_package(self, package: ReviewPackage) -> None:
        self._conn.execute(
            """
            INSERT INTO review_packages (
                package_id, analysis_id, analysis_version, package_hash,
                payload_json, frozen_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                package.package_id,
                package.analysis_id,
                package.analysis_version,
                package.package_hash,
                dumps_record(package),
                package.frozen_at.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            ),
        )
        self._conn.commit()

    def get_review_package(self, analysis_id: str) -> ReviewPackage | None:
        row = self._conn.execute(
            """
            SELECT payload_json FROM review_packages
            WHERE analysis_id = ?
            ORDER BY frozen_at DESC
            LIMIT 1
            """,
            (analysis_id,),
        ).fetchone()
        if row is None:
            return None
        return self._load_review_package(row["payload_json"])

    def save_decision(self, decision: HumanReviewDecision) -> None:
        self._conn.execute(
            """
            INSERT INTO human_decisions (
                decision_id, analysis_id, analysis_version, decision,
                payload_json, decided_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                decision.decision_id,
                decision.analysis_id,
                decision.analysis_version,
                decision.decision.value,
                dumps_record(decision),
                decision.decided_at.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            ),
        )
        self._conn.commit()

    def get_latest_decision(self, analysis_id: str) -> HumanReviewDecision | None:
        row = self._conn.execute(
            """
            SELECT payload_json FROM human_decisions
            WHERE analysis_id = ?
            ORDER BY decided_at DESC
            LIMIT 1
            """,
            (analysis_id,),
        ).fetchone()
        if row is None:
            return None
        return self._load_decision(row["payload_json"])

    def save_approval(self, approval: ApprovalRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO approvals (
                approval_id, analysis_id, analysis_version, approved_analysis_hash,
                payload_json, approved_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                approval.approval_id,
                approval.analysis_id,
                approval.analysis_version,
                approval.approved_analysis_hash,
                dumps_record(approval),
                approval.approved_at.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            ),
        )
        self._conn.commit()

    def get_approval(self, analysis_id: str) -> ApprovalRecord | None:
        row = self._conn.execute(
            """
            SELECT payload_json FROM approvals
            WHERE analysis_id = ?
            ORDER BY approved_at DESC
            LIMIT 1
            """,
            (analysis_id,),
        ).fetchone()
        if row is None:
            return None
        return self._load_approval(row["payload_json"])

    def invalidate_approval(self, analysis_id: str) -> None:
        self._conn.execute("DELETE FROM approvals WHERE analysis_id = ?", (analysis_id,))
        self._conn.commit()

    def save_publication_request(self, request: PublicationRequest) -> None:
        self._conn.execute(
            """
            INSERT INTO publication_requests (
                request_id, analysis_id, analysis_version, idempotency_key,
                content_hash, payload_json, requested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request.request_id,
                request.analysis_id,
                request.analysis_version,
                request.idempotency_key,
                request.content_hash,
                dumps_record(request),
                request.requested_at.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            ),
        )
        self._conn.commit()

    def save_publication_receipt(self, receipt: PublicationReceipt) -> None:
        self._conn.execute(
            """
            INSERT INTO publication_receipts (
                receipt_id, request_id, analysis_id, analysis_version,
                idempotency_key, content_hash, payload_json, published_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(idempotency_key) DO UPDATE SET
                payload_json=excluded.payload_json
            """,
            (
                receipt.receipt_id,
                receipt.request_id,
                receipt.analysis_id,
                receipt.analysis_version,
                receipt.idempotency_key,
                receipt.content_hash,
                dumps_record(receipt),
                receipt.published_at.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
            ),
        )
        self._conn.execute(
            """
            INSERT INTO idempotency_keys (
                idempotency_key, content_hash, receipt_id, payload_json
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT(idempotency_key) DO UPDATE SET
                content_hash=excluded.content_hash,
                receipt_id=excluded.receipt_id,
                payload_json=excluded.payload_json
            """,
            (
                receipt.idempotency_key,
                receipt.content_hash,
                receipt.receipt_id,
                dumps_record(receipt),
            ),
        )
        self._conn.commit()

    def get_idempotency_record(
        self, idempotency_key: str
    ) -> tuple[str, PublicationReceipt] | None:
        row = self._conn.execute(
            """
            SELECT content_hash, payload_json FROM idempotency_keys
            WHERE idempotency_key = ?
            """,
            (idempotency_key,),
        ).fetchone()
        if row is None:
            return None
        return row["content_hash"], self._load_receipt(row["payload_json"])

    def get_publication_receipt(self, analysis_id: str) -> PublicationReceipt | None:
        row = self._conn.execute(
            """
            SELECT payload_json FROM publication_receipts
            WHERE analysis_id = ?
            ORDER BY published_at DESC
            LIMIT 1
            """,
            (analysis_id,),
        ).fetchone()
        if row is None:
            return None
        return self._load_receipt(row["payload_json"])

    def latest_event_hash(self, analysis_id: str) -> str | None:
        row = self._conn.execute(
            """
            SELECT event_hash FROM audit_events
            WHERE analysis_id = ?
            ORDER BY created_at DESC, event_id DESC
            LIMIT 1
            """,
            (analysis_id,),
        ).fetchone()
        return None if row is None else row["event_hash"]

    def append_audit(
        self,
        *,
        event_type: str,
        actor: str,
        analysis_id: str,
        analysis_version: int,
        previous_state: AnalysisState | None,
        new_state: AnalysisState | None,
        input_hash: str | None = None,
        output_hash: str | None = None,
        validation_result: str | None = None,
        retry_reason: str | None = None,
        review_rationale: str | None = None,
        publication_result: str | None = None,
        now: datetime | None = None,
    ) -> AuditEvent:
        clock = now or datetime.now(timezone.utc)
        previous_hash = self.latest_event_hash(analysis_id)
        event_id = f"audit_{uuid4().hex[:12]}"
        body = {
            "event_id": event_id,
            "event_type": event_type,
            "actor": actor,
            "analysis_id": analysis_id,
            "analysis_version": analysis_version,
            "previous_state": None if previous_state is None else previous_state.value,
            "new_state": None if new_state is None else new_state.value,
            "input_hash": input_hash,
            "output_hash": output_hash,
            "validation_result": validation_result,
            "retry_reason": retry_reason,
            "review_rationale": review_rationale,
            "publication_result": publication_result,
            "created_at": clock.astimezone(timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            "previous_event_hash": previous_hash,
        }
        event_hash = canonical_sha256(body)
        event = AuditEvent(
            event_id=event_id,
            event_type=event_type,
            actor=actor,
            analysis_id=analysis_id,
            analysis_version=analysis_version,
            previous_state=previous_state,
            new_state=new_state,
            input_hash=input_hash,
            output_hash=output_hash,
            validation_result=validation_result,
            retry_reason=retry_reason,
            review_rationale=review_rationale,
            publication_result=publication_result,
            created_at=clock,
            previous_event_hash=previous_hash,
            event_hash=event_hash,
        )
        self._conn.execute(
            """
            INSERT INTO audit_events (
                event_id, analysis_id, analysis_version, event_type,
                created_at, previous_event_hash, event_hash, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event.event_id,
                event.analysis_id,
                event.analysis_version,
                event.event_type,
                body["created_at"],
                previous_hash,
                event_hash,
                dumps_record(event),
            ),
        )
        self._conn.commit()
        return event

    def list_audit(self, analysis_id: str) -> list[AuditEvent]:
        rows = self._conn.execute(
            """
            SELECT payload_json FROM audit_events
            WHERE analysis_id = ?
            ORDER BY created_at ASC, event_id ASC
            """,
            (analysis_id,),
        ).fetchall()
        return [self._load_audit(row["payload_json"]) for row in rows]

    def _load_analysis(self, payload: str) -> ImpactAnalysis:
        from reglineage.workflow.serialization import analysis_from_dict

        return analysis_from_dict(json.loads(payload))

    def _load_validation(self, payload: str) -> ValidationAttempt:
        from reglineage.workflow.serialization import validation_from_dict

        return validation_from_dict(json.loads(payload))

    def _load_retry(self, payload: str) -> RetryRecord:
        from reglineage.workflow.serialization import retry_from_dict

        return retry_from_dict(json.loads(payload))

    def _load_review_package(self, payload: str) -> ReviewPackage:
        from reglineage.workflow.serialization import review_package_from_dict

        return review_package_from_dict(json.loads(payload))

    def _load_decision(self, payload: str) -> HumanReviewDecision:
        from reglineage.workflow.serialization import decision_from_dict

        return decision_from_dict(json.loads(payload))

    def _load_approval(self, payload: str) -> ApprovalRecord:
        from reglineage.workflow.serialization import approval_from_dict

        return approval_from_dict(json.loads(payload))

    def _load_receipt(self, payload: str) -> PublicationReceipt:
        from reglineage.workflow.serialization import receipt_from_dict

        return receipt_from_dict(json.loads(payload))

    def _load_audit(self, payload: str) -> AuditEvent:
        from reglineage.workflow.serialization import audit_from_dict

        return audit_from_dict(json.loads(payload))
