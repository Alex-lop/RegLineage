"""One fixed borough repair recipe with quarantine-before-activation semantics."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Callable

import duckdb

from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.replay.models import (
    ActivationEvidence,
    CandidateValidation,
    PublicationReadbackEvidence,
    RepairApprovalEvidence,
    RepairProposal,
    RepairValidationSpec,
    hashed,
)
from reglineage.replay.registry import (
    BOROUGH_TOOL_ID,
    BOROUGH_VERSION,
    GOVERNED_BOROUGH_VIEW,
    MINIMUM_COHORT_SIZE,
    PERSISTED_BOROUGH_RELATION,
    TRIPS_REPLAY_URN,
    ZONE_SCOPE,
    ZONE_TOOL_ID,
    borough_candidate_manifest,
)
from reglineage.replay.store import coordinated, require_authentic_grant
from reglineage.runtime import (
    Boundary,
    BoundaryGrant,
    CapabilityLease,
    CapabilityRuntime,
    ChangeEffect,
    ChangeEvent,
    LeaseState,
    LeaseStatus,
    RuntimeContractError,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
REPAIR_RECIPE_ID = "pickup-zone-to-borough-minimum-cohort"
REPAIR_RECIPE_VERSION = "v1"

REVIEWED_DDL = (
    f"""CREATE TABLE {PERSISTED_BOROUGH_RELATION} AS
WITH deduplicated AS (
    SELECT source_record_id, pickup_at, PULocationID, total_amount
    FROM (
        SELECT *, ROW_NUMBER() OVER (
            PARTITION BY source_record_id
            ORDER BY replay_sequence, batch_id
        ) AS duplicate_rank
        FROM taxi_trips_replayed
    )
    WHERE duplicate_rank = 1
)
SELECT d.source_record_id,
       d.pickup_at,
       z.Borough::VARCHAR AS borough,
       d.total_amount::DECIMAL(18,2) AS total_amount
FROM deduplicated d
INNER JOIN taxi_zones z ON z.LocationID = d.PULocationID""",
    f"""CREATE VIEW {GOVERNED_BOROUGH_VIEW} AS
SELECT pickup_at, borough, total_amount
FROM {PERSISTED_BOROUGH_RELATION}""",
)

VALIDATION_SPEC = hashed(
    RepairValidationSpec,
    required_schema=(
        ("source_record_id", "BIGINT"),
        ("pickup_at", "TIMESTAMP"),
        ("borough", "VARCHAR"),
        ("total_amount", "DECIMAL(18,2)"),
    ),
    minimum_cohort_size=MINIMUM_COHORT_SIZE,
    checks=(
        "one taxi-zone row per LocationID",
        "no replayed pickup zone is missing from the official lookup",
        "no null source_record_id, pickup_at, borough, or total_amount",
        "one candidate row per distinct source_record_id",
        "source and candidate total_revenue match exactly",
        f"borough output uses HAVING COUNT(*) >= {MINIMUM_COHORT_SIZE}",
    ),
)


class RepairError(RuntimeError):
    pass


def _publication_verified(
    verifier: Callable[[PublicationReadbackEvidence], bool] | None,
    publication: PublicationReadbackEvidence,
) -> bool:
    try:
        return verifier is not None and verifier(publication) is True
    except Exception:
        return False


def _chunked_relation_hash(connection: duckdb.DuckDBPyConnection, sql: str) -> str:
    chunks = tuple(str(row[1]) for row in connection.execute(sql).fetchall())
    return canonical_sha256(chunks)


def _candidate_content_hash(connection: duckdb.DuckDBPyConnection) -> str:
    return _chunked_relation_hash(
        connection,
        f"""WITH ordered AS (
                SELECT ROW_NUMBER() OVER (
                           ORDER BY source_record_id, pickup_at, borough, total_amount
                       ) AS content_sequence,
                       source_record_id, pickup_at, borough, total_amount
                FROM {PERSISTED_BOROUGH_RELATION}
            )
            SELECT (content_sequence - 1) // 10000 AS chunk_id,
                   sha256(string_agg(to_json(struct_pack(
                       source_record_id := source_record_id,
                       pickup_at := pickup_at,
                       borough := borough,
                       total_amount := total_amount
                   )), chr(10) ORDER BY content_sequence)) AS chunk_hash
            FROM ordered GROUP BY chunk_id ORDER BY chunk_id""",
    )


def _governed_content_hash(connection: duckdb.DuckDBPyConnection, relation: str) -> str:
    if relation not in {GOVERNED_BOROUGH_VIEW, PERSISTED_BOROUGH_RELATION}:
        raise RepairError("Unexpected governed relation")
    return _chunked_relation_hash(
        connection,
        f"""WITH ordered AS (
                SELECT ROW_NUMBER() OVER (
                           ORDER BY pickup_at, borough, total_amount
                       ) AS content_sequence,
                       pickup_at, borough, total_amount
                FROM {relation}
            )
            SELECT (content_sequence - 1) // 10000 AS chunk_id,
                   sha256(string_agg(to_json(struct_pack(
                       pickup_at := pickup_at,
                       borough := borough,
                       total_amount := total_amount
                   )), chr(10) ORDER BY content_sequence)) AS chunk_hash
            FROM ordered GROUP BY chunk_id ORDER BY chunk_id""",
    )


def propose_borough_repair(
    event: ChangeEvent,
    *,
    source_snapshot_hashes: tuple[str, ...],
    proposed_at: datetime,
) -> RepairProposal:
    """Pure proposal generation: no database connection and no mutation."""

    if (
        event.effect != ChangeEffect.REPAIRABLE_RESTRICTION
        or event.affected_datasets != (TRIPS_REPLAY_URN,)
        or event.affected_fields != (f"{TRIPS_REPLAY_URN}#PULocationID",)
        or "GROUP" not in event.affected_operations
        or not set(event.affected_operations) <= set(ZONE_SCOPE.operations)
        or event.affected_tools != (ZONE_TOOL_ID,)
        or (
            event.affected_lineage_urns
            and not set(ZONE_SCOPE.lineage_urns) <= set(event.affected_lineage_urns)
        )
    ):
        raise RepairError("Event does not match the allowlisted borough repair")
    if len(source_snapshot_hashes) != 3 or any(
        not _SHA256.fullmatch(value) for value in source_snapshot_hashes
    ):
        raise RepairError(
            "Repair proposal requires source, stage-content, and watermark hashes"
        )
    candidate = borough_candidate_manifest()
    ddl_hash = canonical_sha256(REVIEWED_DDL)
    return hashed(
        RepairProposal,
        proposal_id=f"borough-repair:{event.event_id}:{REPAIR_RECIPE_VERSION}",
        recipe_id=REPAIR_RECIPE_ID,
        recipe_version=REPAIR_RECIPE_VERSION,
        event_id=event.event_id,
        event_hash=event.event_hash,
        source_snapshot_hashes=source_snapshot_hashes,
        ddl=REVIEWED_DDL,
        ddl_hash=ddl_hash,
        validation_spec=VALIDATION_SPEC,
        candidate_manifest=candidate,
        replacement_scope=candidate.lease_scope,
        proposed_at=proposed_at,
    )


def _validation_from_json(payload: str) -> CandidateValidation:
    value = json.loads(payload)
    return CandidateValidation(
        proposal_hash=value["proposal_hash"],
        candidate_manifest_hash=value["candidate_manifest_hash"],
        persisted_relation=value["persisted_relation"],
        governed_view=value["governed_view"],
        input_row_count=int(value["input_row_count"]),
        distinct_input_row_count=int(value["distinct_input_row_count"]),
        candidate_row_count=int(value["candidate_row_count"]),
        emitted_cohort_count=int(value["emitted_cohort_count"]),
        suppressed_cohort_count=int(value["suppressed_cohort_count"]),
        source_metric_total=value["source_metric_total"],
        candidate_metric_total=value["candidate_metric_total"],
        candidate_content_hash=value["candidate_content_hash"],
        status=value["status"],
        validated_at=datetime.fromisoformat(
            value["validated_at"].replace("Z", "+00:00")
        ),
        validation_hash=value["validation_hash"],
    )


def create_borough_candidate(
    db_path: Path | str,
    proposal: RepairProposal,
    *,
    approval: RepairApprovalEvidence,
    repair_binding_hash: str,
    database_commit_grant: BoundaryGrant,
    runtime: CapabilityRuntime,
    repair_lease: CapabilityLease,
    validated_at: datetime,
) -> CandidateValidation:
    """Create a physical table after repair approval; leave it quarantined."""

    if proposal.ddl != REVIEWED_DDL or proposal.ddl_hash != canonical_sha256(
        REVIEWED_DDL
    ):
        raise RepairError("Repair proposal is not the reviewed fixed DDL")
    if (
        approval.proposal_hash != proposal.proposal_hash
        or approval.repair_binding_hash != repair_binding_hash
        or approval.approved_at < proposal.proposed_at
    ):
        raise RepairError("Human repair approval is for another proposal")
    if (
        database_commit_grant.boundary != Boundary.DATABASE_COMMIT
        or database_commit_grant.approval_hash != approval.approval_hash
        or database_commit_grant.checked_at < approval.approved_at
        or validated_at < database_commit_grant.checked_at
    ):
        raise RepairError(
            "Candidate creation requires the exact approved repair and a fresh "
            "database-commit grant"
        )
    if proposal.candidate_manifest != borough_candidate_manifest():
        raise RepairError("Candidate manifest differs from the registered repair")
    if (
        repair_lease.tool_id != REPAIR_RECIPE_ID
        or repair_lease.tool_version != REPAIR_RECIPE_VERSION
        or repair_lease.scope.scope_hash != proposal.replacement_scope.scope_hash
        or repair_lease.source_watermark != proposal.source_snapshot_hashes[2]
    ):
        raise RepairError("Database grant lease is not bound to the exact repair")
    try:
        require_authentic_grant(
            runtime,
            database_commit_grant,
            repair_lease,
            boundary=Boundary.DATABASE_COMMIT,
            approval_hash=approval.approval_hash,
        )
    except ValueError as exc:
        raise RepairError("Database-commit grant is not authentic and current") from exc
    target = Path(db_path)
    with coordinated(target, write=True):
        connection = duckdb.connect(str(target))
        try:
            snapshot = connection.execute(
                "SELECT source_sha256, stage_content_hash, source_watermark "
                "FROM replay_configuration WHERE singleton"
            ).fetchone()
            if (
                snapshot is None
                or tuple(str(value) for value in snapshot)
                != proposal.source_snapshot_hashes
            ):
                raise RepairError("Replay source snapshot drifted after proposal")
            existing = connection.execute(
                "SELECT payload_json FROM repair_candidates WHERE proposal_hash = ?",
                [proposal.proposal_hash],
            ).fetchone()
            if existing:
                return _validation_from_json(existing[0])
            relation_exists = connection.execute(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?",
                [PERSISTED_BOROUGH_RELATION],
            ).fetchone()[0]
            if relation_exists:
                raise RepairError("Untracked borough candidate relation already exists")
            counts = connection.execute(
                "SELECT COUNT(*), COUNT(DISTINCT source_record_id), "
                "COUNT(*) FILTER (WHERE source_record_id IS NULL OR pickup_at IS NULL "
                "OR PULocationID IS NULL OR total_amount IS NULL), "
                "SUM(total_amount)::DECIMAL(38,2) FROM taxi_trips_replayed"
            ).fetchone()
            if int(counts[0]) < 1:
                raise RepairError("No replayed rows are available for repair")
            if int(counts[0]) != int(counts[1]):
                raise RepairError("Duplicate source records would multiply metrics")
            if int(counts[2]):
                raise RepairError("Null replay fields cannot enter the candidate")
            duplicate_zones = int(
                connection.execute(
                    "SELECT COUNT(*) FROM (SELECT LocationID FROM taxi_zones "
                    "GROUP BY LocationID HAVING COUNT(*) <> 1)"
                ).fetchone()[0]
            )
            if duplicate_zones:
                raise RepairError("Taxi-zone lookup is not many-to-one")
            missing_zones = int(
                connection.execute(
                    "SELECT COUNT(*) FROM taxi_trips_replayed t LEFT JOIN taxi_zones z "
                    "ON z.LocationID = t.PULocationID WHERE z.LocationID IS NULL"
                ).fetchone()[0]
            )
            if missing_zones:
                raise RepairError(
                    "Official borough lookup is missing a replayed pickup zone"
                )
            connection.execute("BEGIN TRANSACTION")
            try:
                for statement in REVIEWED_DDL:
                    connection.execute(statement)
                schema = tuple(
                    (str(row[1]), str(row[2]).upper())
                    for row in connection.execute(
                        f"PRAGMA table_info('{PERSISTED_BOROUGH_RELATION}')"
                    ).fetchall()
                )
                if schema != VALIDATION_SPEC.required_schema:
                    raise RepairError(
                        "Persisted candidate schema differs from the review"
                    )
                candidate = connection.execute(
                    f"SELECT COUNT(*), COUNT(DISTINCT source_record_id), "
                    f"COUNT(*) FILTER (WHERE source_record_id IS NULL OR pickup_at IS NULL "
                    f"OR borough IS NULL OR total_amount IS NULL), "
                    f"SUM(total_amount)::DECIMAL(38,2) FROM {PERSISTED_BOROUGH_RELATION}"
                ).fetchone()
                if int(candidate[0]) != int(counts[1]) or int(candidate[0]) != int(
                    candidate[1]
                ):
                    raise RepairError(
                        "Candidate row count or deduplication invariant failed"
                    )
                if int(candidate[2]) or candidate[3] != counts[3]:
                    raise RepairError("Candidate null or metric invariant failed")
                cohorts = connection.execute(
                    f"""SELECT
                        COUNT(*) FILTER (WHERE cohort_size >= {MINIMUM_COHORT_SIZE}),
                        COUNT(*) FILTER (WHERE cohort_size < {MINIMUM_COHORT_SIZE})
                    FROM (
                        SELECT borough, COUNT(*) AS cohort_size
                        FROM {PERSISTED_BOROUGH_RELATION}
                        GROUP BY borough
                    )"""
                ).fetchone()
                validation = hashed(
                    CandidateValidation,
                    proposal_hash=proposal.proposal_hash,
                    candidate_manifest_hash=proposal.candidate_manifest.manifest_hash,
                    persisted_relation=PERSISTED_BOROUGH_RELATION,
                    governed_view=GOVERNED_BOROUGH_VIEW,
                    input_row_count=int(counts[0]),
                    distinct_input_row_count=int(counts[1]),
                    candidate_row_count=int(candidate[0]),
                    emitted_cohort_count=int(cohorts[0]),
                    suppressed_cohort_count=int(cohorts[1]),
                    source_metric_total=f"{counts[3]:.2f}",
                    candidate_metric_total=f"{candidate[3]:.2f}",
                    candidate_content_hash=_candidate_content_hash(connection),
                    status="QUARANTINED",
                    validated_at=validated_at,
                )
                try:
                    require_authentic_grant(
                        runtime,
                        database_commit_grant,
                        repair_lease,
                        boundary=Boundary.DATABASE_COMMIT,
                        approval_hash=approval.approval_hash,
                    )
                except ValueError as exc:
                    raise RepairError(
                        "Database-commit grant became stale during validation"
                    ) from exc
                connection.execute(
                    "INSERT INTO repair_candidates VALUES (?, ?, ?, 'QUARANTINED', ?)",
                    [
                        proposal.proposal_hash,
                        proposal.candidate_manifest.manifest_hash,
                        validation.validation_hash,
                        canonical_json(validation),
                    ],
                )
                connection.execute("COMMIT")
                return validation
            except Exception:
                connection.execute("ROLLBACK")
                raise
        finally:
            connection.close()


def activate_borough_candidate(
    db_path: Path | str,
    proposal: RepairProposal,
    validation: CandidateValidation,
    *,
    replacement_status: LeaseStatus,
    publication: PublicationReadbackEvidence,
    publication_lease: CapabilityLease,
    publication_grant: BoundaryGrant,
    runtime: CapabilityRuntime,
    publication_verifier: Callable[[PublicationReadbackEvidence], bool] | None = None,
) -> None:
    """Persist availability only after verified publication and an active replacement lease."""

    candidate = proposal.candidate_manifest
    lease = replacement_status.lease
    if (
        validation.status != "QUARANTINED"
        or validation.proposal_hash != proposal.proposal_hash
        or validation.candidate_manifest_hash != candidate.manifest_hash
        or publication.candidate_manifest_hash != candidate.manifest_hash
        or publication.proposal_hash != proposal.proposal_hash
        or publication.validation_hash != validation.validation_hash
        or publication.publication_grant_hash != canonical_sha256(publication_grant)
        or publication_grant.checked_at < validation.validated_at
        or publication.verified_at < validation.validated_at
        or publication.verified_at < publication_grant.checked_at
    ):
        raise RepairError(
            "Activation evidence is not bound to this quarantined candidate"
        )
    if (
        replacement_status.state != LeaseState.ACTIVE
        or lease.replacement_for is None
        or lease.tool_id != BOROUGH_TOOL_ID
        or lease.tool_version != BOROUGH_VERSION
        or lease.scope.scope_hash != candidate.lease_scope.scope_hash
        or lease.source_watermark == ""
        or lease.source_watermark != proposal.source_snapshot_hashes[2]
    ):
        raise RepairError("An exact active replacement lease is required")
    try:
        if runtime.lease_status(lease.lease_id) != replacement_status:
            raise RepairError("Replacement lease status is not current runtime state")
        require_authentic_grant(
            runtime,
            publication_grant,
            publication_lease,
            boundary=Boundary.DATAHUB_PUBLICATION,
            approval_hash=publication_grant.approval_hash,
        )
    except (KeyError, RuntimeContractError, ValueError) as exc:
        raise RepairError(
            "Publication or replacement evidence is not authentic"
        ) from exc
    if (
        publication_lease.tool_id != REPAIR_RECIPE_ID
        or publication_lease.tool_version != REPAIR_RECIPE_VERSION
        or publication_lease.scope.scope_hash != proposal.replacement_scope.scope_hash
        or publication_lease.source_watermark != proposal.source_snapshot_hashes[2]
    ):
        raise RepairError("Publication grant lease is not bound to the exact repair")
    if not _publication_verified(publication_verifier, publication):
        raise RepairError("Strict publication readback verification failed")
    activation = hashed(
        ActivationEvidence,
        candidate_manifest_hash=candidate.manifest_hash,
        proposal_hash=proposal.proposal_hash,
        validation_hash=validation.validation_hash,
        candidate_content_hash=validation.candidate_content_hash,
        source_snapshot_hashes=proposal.source_snapshot_hashes,
        replacement_lease_id=lease.lease_id,
        replacement_lease_hash=lease.lease_hash,
        publication_lease_id=publication_lease.lease_id,
        publication_lease_hash=publication_lease.lease_hash,
        publication=publication,
        publication_grant=publication_grant,
        activated_at=publication.verified_at,
    )
    target = Path(db_path)
    with coordinated(target, write=True):
        connection = duckdb.connect(str(target))
        try:
            snapshot = connection.execute(
                "SELECT source_sha256, stage_content_hash, source_watermark "
                "FROM replay_configuration WHERE singleton"
            ).fetchone()
            stored = connection.execute(
                "SELECT validation_hash, status, payload_json FROM repair_candidates "
                "WHERE proposal_hash = ?",
                [proposal.proposal_hash],
            ).fetchone()
            if (
                stored is None
                or snapshot is None
                or tuple(str(value) for value in snapshot)
                != proposal.source_snapshot_hashes
                or stored[:2] != (validation.validation_hash, "QUARANTINED")
                or _validation_from_json(stored[2]) != validation
                or _candidate_content_hash(connection)
                != validation.candidate_content_hash
                or _governed_content_hash(connection, GOVERNED_BOROUGH_VIEW)
                != _governed_content_hash(connection, PERSISTED_BOROUGH_RELATION)
            ):
                raise RepairError("Persisted candidate validation evidence differs")
            try:
                if runtime.lease_status(lease.lease_id) != replacement_status:
                    raise RepairError("Replacement lease changed before activation")
                require_authentic_grant(
                    runtime,
                    publication_grant,
                    publication_lease,
                    boundary=Boundary.DATAHUB_PUBLICATION,
                    approval_hash=publication_grant.approval_hash,
                )
                if not _publication_verified(publication_verifier, publication):
                    raise RepairError("Publication verification became stale")
            except (KeyError, RuntimeContractError, ValueError) as exc:
                raise RepairError(
                    "Publication or replacement evidence became stale"
                ) from exc
            existing = connection.execute(
                "SELECT proposal_hash, validation_hash, replacement_lease_id, "
                "publication_evidence_hash, activation_hash, payload_json "
                "FROM registered_tool_activations "
                "WHERE candidate_manifest_hash = ?",
                [candidate.manifest_hash],
            ).fetchone()
            expected = (
                proposal.proposal_hash,
                validation.validation_hash,
                lease.lease_id,
                publication.evidence_hash,
                activation.activation_hash,
                canonical_json(activation),
            )
            if existing:
                if existing != expected:
                    raise RepairError("Candidate activation identity was reused")
                return
            connection.execute(
                "INSERT INTO registered_tool_activations VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    candidate.manifest_hash,
                    proposal.proposal_hash,
                    validation.validation_hash,
                    lease.lease_id,
                    publication.evidence_hash,
                    publication.verified_at.isoformat(),
                    activation.activation_hash,
                    canonical_json(activation),
                ],
            )
        finally:
            connection.close()
