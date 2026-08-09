"""One fixed borough repair recipe with quarantine-before-activation semantics."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import duckdb

from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.replay.models import (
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
    ZONE_TOOL_ID,
    borough_candidate_manifest,
)
from reglineage.replay.store import coordinated
from reglineage.runtime import (
    Boundary,
    BoundaryGrant,
    ChangeEffect,
    ChangeEvent,
    LeaseState,
    LeaseStatus,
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


def propose_borough_repair(
    event: ChangeEvent,
    *,
    source_snapshot_hashes: tuple[str, ...],
    proposed_at: datetime,
) -> RepairProposal:
    """Pure proposal generation: no database connection and no mutation."""

    if (
        event.effect != ChangeEffect.REPAIRABLE_RESTRICTION
        or ZONE_TOOL_ID not in event.affected_tools
        or not any(field.endswith("#PULocationID") for field in event.affected_fields)
    ):
        raise RepairError("Event does not match the allowlisted borough repair")
    if not source_snapshot_hashes or any(
        not _SHA256.fullmatch(value) for value in source_snapshot_hashes
    ):
        raise RepairError("Repair proposal requires exact source snapshot hashes")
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
        status=value["status"],
        validated_at=datetime.fromisoformat(value["validated_at"].replace("Z", "+00:00")),
        validation_hash=value["validation_hash"],
    )


def create_borough_candidate(
    db_path: Path | str,
    proposal: RepairProposal,
    *,
    approval: RepairApprovalEvidence,
    database_commit_grant: BoundaryGrant,
    validated_at: datetime,
) -> CandidateValidation:
    """Create a physical table after repair approval; leave it quarantined."""

    if proposal.ddl != REVIEWED_DDL or proposal.ddl_hash != canonical_sha256(REVIEWED_DDL):
        raise RepairError("Repair proposal is not the reviewed fixed DDL")
    if approval.proposal_hash != proposal.proposal_hash:
        raise RepairError("Human repair approval is for another proposal")
    if (
        database_commit_grant.boundary != Boundary.DATABASE_COMMIT
        or database_commit_grant.approval_hash != approval.approval_hash
        or database_commit_grant.checked_at < approval.approved_at
    ):
        raise RepairError(
            "Candidate creation requires the exact approved repair and a fresh "
            "database-commit grant"
        )
    if proposal.candidate_manifest != borough_candidate_manifest():
        raise RepairError("Candidate manifest differs from the registered repair")
    target = Path(db_path)
    with coordinated(target, write=True):
        connection = duckdb.connect(str(target))
        try:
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
                raise RepairError("Official borough lookup is missing a replayed pickup zone")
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
                    raise RepairError("Persisted candidate schema differs from the review")
                candidate = connection.execute(
                    f"SELECT COUNT(*), COUNT(DISTINCT source_record_id), "
                    f"COUNT(*) FILTER (WHERE source_record_id IS NULL OR pickup_at IS NULL "
                    f"OR borough IS NULL OR total_amount IS NULL), "
                    f"SUM(total_amount)::DECIMAL(38,2) FROM {PERSISTED_BOROUGH_RELATION}"
                ).fetchone()
                if int(candidate[0]) != int(counts[1]) or int(candidate[0]) != int(candidate[1]):
                    raise RepairError("Candidate row count or deduplication invariant failed")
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
                    status="QUARANTINED",
                    validated_at=validated_at,
                )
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
    ):
        raise RepairError("Activation evidence is not bound to this quarantined candidate")
    if (
        replacement_status.state != LeaseState.ACTIVE
        or lease.replacement_for is None
        or lease.tool_id != BOROUGH_TOOL_ID
        or lease.tool_version != BOROUGH_VERSION
        or lease.scope.scope_hash != candidate.lease_scope.scope_hash
        or lease.source_watermark == ""
    ):
        raise RepairError("An exact active replacement lease is required")
    target = Path(db_path)
    with coordinated(target, write=True):
        connection = duckdb.connect(str(target))
        try:
            stored = connection.execute(
                "SELECT validation_hash, status FROM repair_candidates "
                "WHERE proposal_hash = ?",
                [proposal.proposal_hash],
            ).fetchone()
            if stored != (validation.validation_hash, "QUARANTINED"):
                raise RepairError("Persisted candidate validation evidence differs")
            existing = connection.execute(
                "SELECT proposal_hash, validation_hash, replacement_lease_id, "
                "publication_evidence_hash FROM registered_tool_activations "
                "WHERE candidate_manifest_hash = ?",
                [candidate.manifest_hash],
            ).fetchone()
            expected = (
                proposal.proposal_hash,
                validation.validation_hash,
                lease.lease_id,
                publication.evidence_hash,
            )
            if existing:
                if existing != expected:
                    raise RepairError("Candidate activation identity was reused")
                return
            connection.execute(
                "INSERT INTO registered_tool_activations VALUES (?, ?, ?, ?, ?, ?)",
                [
                    candidate.manifest_hash,
                    proposal.proposal_hash,
                    validation.validation_hash,
                    lease.lease_id,
                    publication.evidence_hash,
                    publication.verified_at.isoformat(),
                ],
            )
        finally:
            connection.close()
