"""Execute only registered aggregate SQL and quarantine results until release gates pass."""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable, Mapping

import duckdb

from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.replay.models import (
    PendingExecution,
    PublicationReadbackEvidence,
    ReleasedAggregate,
    ResultApprovalEvidence,
    hashed,
)
from reglineage.replay.registry import ToolRegistry, compile_registered
from reglineage.replay.store import coordinated, require_authentic_grant
from reglineage.runtime import (
    Boundary,
    BoundaryGrant,
    CapabilityLease,
    CapabilityRuntime,
    ResultCandidate,
    hashed as runtime_hashed,
)


class RegisteredExecutionError(RuntimeError):
    pass


def _safe_value(value: object) -> object:
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise RegisteredExecutionError("Registered aggregate returned an unsafe value type")


class RegisteredToolExecutor:
    """The public API returns evidence only; aggregate rows stay quarantined."""

    def __init__(
        self,
        db_path: Path | str,
        runtime: CapabilityRuntime,
        publication_verifier: Callable[[PublicationReadbackEvidence], bool]
        | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.runtime = runtime
        self.registry = ToolRegistry(
            self.db_path, runtime=runtime, publication_verifier=publication_verifier
        )

    def _check_grant(
        self,
        grant: BoundaryGrant,
        lease: CapabilityLease,
        plan_approval_hash: str,
        boundary: Boundary,
    ) -> None:
        try:
            require_authentic_grant(
                self.runtime,
                grant,
                lease,
                boundary=boundary,
                approval_hash=plan_approval_hash,
            )
        except ValueError as exc:
            raise RegisteredExecutionError(
                f"Invalid {boundary.value} boundary grant"
            ) from exc

    def execute(
        self,
        *,
        execution_id: str,
        tool_id: str,
        version: str,
        parameters: Mapping[str, str],
        lease: CapabilityLease,
        plan_approval_hash: str,
        source_grant: BoundaryGrant,
        created_at: datetime,
    ) -> PendingExecution:
        tool = self.registry.resolve(tool_id, version)
        if lease.tool_id != tool.tool_id or lease.tool_version != tool.version:
            raise RegisteredExecutionError("Lease is for a different registered tool")
        if lease.scope.scope_hash != tool.lease_scope.scope_hash:
            raise RegisteredExecutionError("Lease scope differs from the tool manifest")
        self._check_grant(source_grant, lease, plan_approval_hash, Boundary.SOURCE_OPEN)
        if source_grant.checked_at > created_at:
            raise RegisteredExecutionError("Source-open grant follows execution")
        compiled = compile_registered(tool, parameters)
        values = [datetime.fromisoformat(value) for _, value in compiled.parameters]
        with coordinated(self.db_path, write=True):
            connection = duckdb.connect(str(self.db_path))
            try:
                cursor = connection.execute(compiled.sql, values)
                names = tuple(str(item[0]) for item in cursor.description)
                output = tuple(
                    {
                        name: _safe_value(value)
                        for name, value in zip(names, row, strict=True)
                    }
                    for row in cursor.fetchall()
                )
                suppressed = int(
                    connection.execute(compiled.suppression_sql, values).fetchone()[0]
                )
                status = connection.execute(
                    "SELECT source_watermark FROM replay_configuration WHERE singleton"
                ).fetchone()
                if status is None or status[0] is None:
                    raise RegisteredExecutionError(
                        "No replayed source watermark is available"
                    )
                if lease.source_watermark != status[0]:
                    raise RegisteredExecutionError(
                        "Lease source watermark differs from the replay boundary"
                    )
                pending = hashed(
                    PendingExecution,
                    execution_id=execution_id,
                    lease_id=lease.lease_id,
                    tool_manifest_hash=tool.manifest_hash,
                    plan_approval_hash=plan_approval_hash,
                    query_hash=compiled.query_hash,
                    parameters=compiled.parameters,
                    source_watermark=str(status[0]),
                    output_hash=canonical_sha256(output),
                    emitted_group_count=len(output),
                    suppressed_group_count=suppressed,
                    created_at=created_at,
                )
                existing = connection.execute(
                    "SELECT pending_hash, state FROM quarantined_results WHERE execution_id = ?",
                    [execution_id],
                ).fetchone()
                if existing:
                    if existing[0] != pending.pending_hash:
                        raise RegisteredExecutionError(
                            "Execution identity was reused with changed content"
                        )
                    return pending
                connection.execute(
                    "INSERT INTO quarantined_results VALUES (?, ?, ?, ?, ?, "
                    "'PENDING_POST_CHECK', NULL, NULL, ?)",
                    [
                        execution_id,
                        lease.lease_id,
                        pending.pending_hash,
                        pending.output_hash,
                        canonical_json(output),
                        canonical_json(pending),
                    ],
                )
                return pending
            finally:
                connection.close()

    def seal(
        self,
        pending: PendingExecution,
        *,
        result_id: str,
        lease: CapabilityLease,
        post_execution_grant: BoundaryGrant,
        created_at: datetime,
    ) -> ResultCandidate:
        self._check_grant(
            post_execution_grant,
            lease,
            pending.plan_approval_hash,
            Boundary.POST_EXECUTION,
        )
        if (
            post_execution_grant.checked_at < pending.created_at
            or created_at < post_execution_grant.checked_at
        ):
            raise RegisteredExecutionError("Post-execution grant predates execution")
        if pending.lease_id != lease.lease_id:
            raise RegisteredExecutionError("Pending execution belongs to another lease")
        result = runtime_hashed(
            ResultCandidate,
            result_id=result_id,
            lease_id=lease.lease_id,
            output_hash=pending.output_hash,
            plan_approval_hash=pending.plan_approval_hash,
            created_at=created_at,
        )
        with coordinated(self.db_path, write=True):
            connection = duckdb.connect(str(self.db_path))
            try:
                row = connection.execute(
                    "SELECT pending_hash, state, result_id, result_hash "
                    "FROM quarantined_results WHERE execution_id = ?",
                    [pending.execution_id],
                ).fetchone()
                if row is None or row[0] != pending.pending_hash:
                    raise RegisteredExecutionError(
                        "Pending execution evidence is missing"
                    )
                if row[1] == "SEALED":
                    if row[2:] != (result.result_id, result.result_hash):
                        raise RegisteredExecutionError(
                            "Pending execution was sealed as another result"
                        )
                    return result
                connection.execute(
                    "UPDATE quarantined_results SET state = 'SEALED', result_id = ?, "
                    "result_hash = ? WHERE execution_id = ?",
                    [result.result_id, result.result_hash, pending.execution_id],
                )
                return result
            finally:
                connection.close()

    def release(
        self,
        result: ResultCandidate,
        *,
        lease: CapabilityLease,
        result_approval: ResultApprovalEvidence,
        result_release_grant: BoundaryGrant,
    ) -> ReleasedAggregate:
        """Release only a separately approved aggregate after the final runtime check."""

        self._check_grant(
            result_release_grant,
            lease,
            result.plan_approval_hash,
            Boundary.RESULT_RELEASE,
        )
        if (
            result.lease_id != lease.lease_id
            or result_approval.result_id != result.result_id
            or result_approval.result_hash != result.result_hash
            or result_approval.approval_hash == result.plan_approval_hash
            or result_approval.approved_at < result.created_at
            or result_approval.approved_at > result_release_grant.checked_at
            or result_release_grant.checked_at < result.created_at
        ):
            raise RegisteredExecutionError(
                "Result approval or release binding is invalid"
            )
        with coordinated(self.db_path, write=False):
            connection = duckdb.connect(str(self.db_path), read_only=True)
            try:
                row = connection.execute(
                    "SELECT output_hash, output_json, state, result_hash "
                    "FROM quarantined_results WHERE result_id = ?",
                    [result.result_id],
                ).fetchone()
            finally:
                connection.close()
        if (
            row is None
            or row[0] != result.output_hash
            or row[2] != "SEALED"
            or row[3] != result.result_hash
        ):
            raise RegisteredExecutionError(
                "Sealed result evidence is missing or changed"
            )
        decoded = json.loads(row[1])
        if canonical_sha256(decoded) != result.output_hash:
            raise RegisteredExecutionError("Quarantined aggregate content hash differs")
        self._check_grant(
            result_release_grant,
            lease,
            result.plan_approval_hash,
            Boundary.RESULT_RELEASE,
        )
        output = tuple(
            tuple((str(name), value) for name, value in sorted(item.items()))
            for item in decoded
        )
        return hashed(
            ReleasedAggregate,
            result_id=result.result_id,
            result_hash=result.result_hash,
            result_approval_hash=result_approval.approval_hash,
            output=output,
            released_at=result_release_grant.checked_at,
        )
