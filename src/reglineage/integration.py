"""Minimal durable composition records for the NYC Taxi vertical slice."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, fields
from datetime import datetime
from pathlib import Path
from typing import Any

from reglineage.canonical import canonical_data, canonical_json, canonical_sha256


@dataclass(frozen=True, slots=True)
class AnalysisPlan:
    plan_id: str
    tool_id: str
    tool_version: str
    manifest_hash: str
    parameters: tuple[tuple[str, str], ...]
    source_watermark: str
    policy_hash: str
    permission_hash: str
    metadata_hashes: tuple[str, ...]
    lineage_hashes: tuple[str, ...]
    policy_epoch: int
    client_id: str
    client_kind: str
    created_at: datetime
    plan_hash: str

    def __post_init__(self) -> None:
        expected = canonical_sha256(
            {
                field.name: getattr(self, field.name)
                for field in fields(self)
                if field.name != "plan_hash"
            }
        )
        if self.plan_hash != expected:
            raise ValueError("plan_hash does not bind the registered manifest and snapshots")
        if set(name for name, _ in self.parameters) != {"start_at", "end_at"}:
            raise ValueError("Analysis plan requires the fixed registered window")


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    request_id: str
    approval_kind: str
    subject_id: str
    subject_hash: str
    client_id: str
    requested_at: datetime
    request_hash: str


@dataclass(frozen=True, slots=True)
class HumanApproval:
    approval_id: str
    approval_kind: str
    request_id: str
    request_hash: str
    subject_id: str
    subject_hash: str
    reviewer_attribution: str
    client_id: str
    rationale: str
    approved_at: datetime
    channel: str
    approval_hash: str

    def __post_init__(self) -> None:
        if self.reviewer_attribution == self.client_id:
            raise PermissionError("A client cannot approve its own request")
        if self.channel not in {
            "HUMAN_CLI",
            "LOCAL_DEMO_BROWSER_UNAUTHENTICATED",
        }:
            raise PermissionError("Approvals require a separate human review boundary")
        expected = canonical_sha256(
            {
                field.name: getattr(self, field.name)
                for field in fields(self)
                if field.name != "approval_hash"
            }
        )
        if self.approval_hash != expected:
            raise ValueError("approval_hash does not bind the exact subject")


@dataclass(frozen=True, slots=True)
class HumanRejection:
    rejection_id: str
    approval_kind: str
    request_id: str
    request_hash: str
    subject_id: str
    subject_hash: str
    reviewer_attribution: str
    client_id: str
    rationale: str
    rejected_at: datetime
    channel: str
    rejection_hash: str

    def __post_init__(self) -> None:
        if self.reviewer_attribution == self.client_id:
            raise PermissionError("A client cannot reject its own request")
        if self.channel not in {
            "HUMAN_CLI",
            "LOCAL_DEMO_BROWSER_UNAUTHENTICATED",
        }:
            raise PermissionError("Rejections require a separate human review boundary")
        expected = canonical_sha256(
            {
                field.name: getattr(self, field.name)
                for field in fields(self)
                if field.name != "rejection_hash"
            }
        )
        if self.rejection_hash != expected:
            raise ValueError("rejection_hash does not bind the exact request and subject")


def hashed(cls: type, /, **values: Any):
    name = fields(cls)[-1].name
    return cls(**values, **{name: canonical_sha256(values)})


class IntegrationStore:
    """One append-only record table; semantic IDs reject changed retries."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS integration_records ("
                "kind TEXT NOT NULL, record_id TEXT NOT NULL, payload_json TEXT NOT NULL, "
                "record_hash TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL, "
                "PRIMARY KEY (kind, record_id))"
            )

    @staticmethod
    def _identity(value: object) -> tuple[str, str]:
        payload = canonical_data(value)
        if not isinstance(payload, dict):
            raise TypeError("Integration records must be objects")
        record_id = next(
            str(payload[name]) for name in payload if name.endswith("_id")
        )
        record_hash = next(
            str(payload[name])
            for name in reversed(tuple(payload))
            if name.endswith("_hash")
        )
        return record_id, record_hash

    def save(self, kind: str, value: object, *, actor: str, created_at: datetime) -> None:
        record_id, record_hash = self._identity(value)
        payload = canonical_json(value)
        with sqlite3.connect(self.path) as connection:
            prior = connection.execute(
                "SELECT payload_json, record_hash FROM integration_records "
                "WHERE kind = ? AND record_id = ?",
                (kind, record_id),
            ).fetchone()
            if prior:
                if prior != (payload, record_hash):
                    raise ValueError("Integration record identity reused with changed content")
                return
            connection.execute(
                "INSERT INTO integration_records VALUES (?, ?, ?, ?, ?, ?)",
                (kind, record_id, payload, record_hash, actor, created_at.isoformat()),
            )

    @staticmethod
    def _load_record(
        connection: sqlite3.Connection, kind: str, record_id: str
    ) -> dict[str, object]:
        row = connection.execute(
            "SELECT payload_json, record_hash FROM integration_records "
            "WHERE kind = ? AND record_id = ?",
            (kind, record_id),
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown {kind}: {record_id}")
        payload = json.loads(row[0])
        hash_name = next(
            name
            for name, value in payload.items()
            if name.endswith("_hash") and value == row[1]
        )
        if payload[hash_name] != row[1] or canonical_sha256(
            {name: value for name, value in payload.items() if name != hash_name}
        ) != row[1]:
            raise RuntimeError("Durable integration record hash mismatch")
        return payload

    def load(self, kind: str, record_id: str) -> dict[str, object]:
        with sqlite3.connect(self.path) as connection:
            return self._load_record(connection, kind, record_id)

    def list(self, kind: str) -> tuple[dict[str, object], ...]:
        with sqlite3.connect(self.path) as connection:
            ids = connection.execute(
                "SELECT record_id FROM integration_records WHERE kind = ? ORDER BY rowid",
                (kind,),
            ).fetchall()
        return tuple(self.load(kind, str(row[0])) for row in ids)

    def request_approval(
        self,
        approval_kind: str,
        subject_id: str,
        subject_hash: str,
        *,
        client_id: str,
        now: datetime,
        idempotency_key: str | None = None,
    ) -> ApprovalRequest:
        request_id = f"{approval_kind}-request:{subject_id}"
        if idempotency_key is not None:
            request_id = f"{request_id}:{idempotency_key}"
        try:
            prior = self.load("approval_request", request_id)
        except KeyError:
            pass
        else:
            if (
                prior["approval_kind"] != approval_kind
                or prior["subject_id"] != subject_id
                or prior["subject_hash"] != subject_hash
                or prior["client_id"] != client_id
            ):
                raise ValueError("Approval request idempotency key reused with changed content")
            return ApprovalRequest(
                request_id=str(prior["request_id"]),
                approval_kind=str(prior["approval_kind"]),
                subject_id=str(prior["subject_id"]),
                subject_hash=str(prior["subject_hash"]),
                client_id=str(prior["client_id"]),
                requested_at=datetime.fromisoformat(str(prior["requested_at"])),
                request_hash=str(prior["request_hash"]),
            )
        value = hashed(
            ApprovalRequest,
            request_id=request_id,
            approval_kind=approval_kind,
            subject_id=subject_id,
            subject_hash=subject_hash,
            client_id=client_id,
            requested_at=now,
        )
        self.save("approval_request", value, actor=client_id, created_at=now)
        return value

    def approve(
        self,
        request_id: str,
        *,
        reviewer: str,
        rationale: str,
        now: datetime,
        channel: str = "HUMAN_CLI",
    ) -> HumanApproval:
        return self._decide(
            request_id,
            reviewer=reviewer,
            rationale=rationale,
            now=now,
            channel=channel,
            approve=True,
        )

    def reject(
        self,
        request_id: str,
        *,
        reviewer: str,
        rationale: str,
        now: datetime,
        channel: str = "HUMAN_CLI",
    ) -> HumanRejection:
        return self._decide(
            request_id,
            reviewer=reviewer,
            rationale=rationale,
            now=now,
            channel=channel,
            approve=False,
        )

    def _decide(
        self,
        request_id: str,
        *,
        reviewer: str,
        rationale: str,
        now: datetime,
        channel: str,
        approve: bool,
    ) -> HumanApproval | HumanRejection:
        with sqlite3.connect(self.path, timeout=30, isolation_level=None) as connection:
            connection.execute("PRAGMA busy_timeout = 30000")
            connection.execute("BEGIN IMMEDIATE")
            try:
                request = self._load_record(connection, "approval_request", request_id)
                verb = "approve" if approve else "reject"
                if reviewer == request["client_id"]:
                    raise PermissionError(f"A client cannot {verb} its own request")
                requested_at = datetime.fromisoformat(str(request["requested_at"]))
                if now <= requested_at:
                    raise PermissionError(
                        f"{'Approval' if approve else 'Rejection'} must follow the durable approval request"
                    )
                kind = str(request["approval_kind"])
                subject_id = str(request["subject_id"])
                approval_id = f"{kind}-approval:{subject_id}"
                rejection_id = f"{kind}-rejection:{subject_id}"
                current_kind = "human_approval" if approve else "human_rejection"
                current_id = approval_id if approve else rejection_id
                opposite_kind = "human_rejection" if approve else "human_approval"
                opposite_id = rejection_id if approve else approval_id
                try:
                    self._load_record(connection, opposite_kind, opposite_id)
                except KeyError:
                    pass
                else:
                    outcome = "rejected" if approve else "approved"
                    target = "approved" if approve else "rejected"
                    raise PermissionError(
                        f"A {outcome} request cannot later be {target}"
                    )
                try:
                    prior = self._load_record(connection, current_kind, current_id)
                except KeyError:
                    prior = None
                expected = {
                    "request_id": request_id,
                    "request_hash": request["request_hash"],
                    "reviewer_attribution": reviewer,
                    "rationale": rationale,
                    "subject_hash": request["subject_hash"],
                    "client_id": request["client_id"],
                    "channel": channel,
                }
                if prior is not None:
                    if any(prior[name] != value for name, value in expected.items()):
                        raise ValueError(
                            f"{'Approval' if approve else 'Rejection'} identity reused with changed content"
                        )
                    value = self._approval(prior) if approve else self._rejection(prior)
                    connection.commit()
                    return value
                common = {
                    "approval_kind": kind,
                    "request_id": request_id,
                    "request_hash": str(request["request_hash"]),
                    "subject_id": subject_id,
                    "subject_hash": str(request["subject_hash"]),
                    "reviewer_attribution": reviewer,
                    "client_id": str(request["client_id"]),
                    "rationale": rationale,
                    "channel": channel,
                }
                value = (
                    hashed(
                        HumanApproval,
                        approval_id=approval_id,
                        **common,
                        approved_at=now,
                    )
                    if approve
                    else hashed(
                        HumanRejection,
                        rejection_id=rejection_id,
                        **common,
                        rejected_at=now,
                    )
                )
                record_id, record_hash = self._identity(value)
                connection.execute(
                    "INSERT INTO integration_records VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        current_kind,
                        record_id,
                        canonical_json(value),
                        record_hash,
                        reviewer,
                        now.isoformat(),
                    ),
                )
                connection.commit()
                return value
            except Exception:
                connection.rollback()
                raise

    @staticmethod
    def _approval(payload: dict[str, object]) -> HumanApproval:
        return HumanApproval(
            approval_id=str(payload["approval_id"]),
            approval_kind=str(payload["approval_kind"]),
            request_id=str(payload["request_id"]),
            request_hash=str(payload["request_hash"]),
            subject_id=str(payload["subject_id"]),
            subject_hash=str(payload["subject_hash"]),
            reviewer_attribution=str(payload["reviewer_attribution"]),
            client_id=str(payload["client_id"]),
            rationale=str(payload["rationale"]),
            approved_at=datetime.fromisoformat(str(payload["approved_at"])),
            channel=str(payload["channel"]),
            approval_hash=str(payload["approval_hash"]),
        )

    def approval(self, subject_id: str, approval_kind: str) -> HumanApproval:
        return self._approval(
            self.load("human_approval", f"{approval_kind}-approval:{subject_id}")
        )

    @staticmethod
    def _rejection(payload: dict[str, object]) -> HumanRejection:
        return HumanRejection(
            rejection_id=str(payload["rejection_id"]),
            approval_kind=str(payload["approval_kind"]),
            request_id=str(payload["request_id"]),
            request_hash=str(payload["request_hash"]),
            subject_id=str(payload["subject_id"]),
            subject_hash=str(payload["subject_hash"]),
            reviewer_attribution=str(payload["reviewer_attribution"]),
            client_id=str(payload["client_id"]),
            rationale=str(payload["rationale"]),
            rejected_at=datetime.fromisoformat(str(payload["rejected_at"])),
            channel=str(payload["channel"]),
            rejection_hash=str(payload["rejection_hash"]),
        )

    def rejection(self, subject_id: str, approval_kind: str) -> HumanRejection:
        return self._rejection(
            self.load("human_rejection", f"{approval_kind}-rejection:{subject_id}")
        )
