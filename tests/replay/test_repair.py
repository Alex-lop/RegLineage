from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import duckdb

from reglineage.canonical import canonical_sha256
from reglineage.replay import (
    PublicationReadbackEvidence,
    RepairApprovalEvidence,
    RepairError,
    TaxiReplay,
    ToolLifecycle,
    ToolRegistry,
    activate_borough_candidate,
    borough_candidate_manifest,
    create_borough_candidate,
    propose_borough_repair,
    zone_tool_manifest,
)
from reglineage.replay.models import hashed as replay_hashed
from reglineage.replay.registry import GOVERNED_BOROUGH_VIEW, PERSISTED_BOROUGH_RELATION
from reglineage.runtime import (
    Boundary,
    BoundaryGrant,
    CapabilityRuntime,
    LeaseState,
    RevalidationOutcome,
)
from tests.replay.support import NOW, fixture_cache, lease_for, pickup_zone_event


class BoroughRepairTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _, info = fixture_cache(self.root)
        self.replay = TaxiReplay(self.root / "replay.duckdb", info["stage_path"])
        self.status = self.replay.start(batch_size=100)
        self.event = pickup_zone_event()
        self.proposal = propose_borough_repair(
            self.event,
            source_snapshot_hashes=(
                self.status.source_sha256,
                self.status.source_watermark,
            ),
            proposed_at=NOW,
        )
        self.approval = replay_hashed(
            RepairApprovalEvidence,
            approval_id="repair-approval-1",
            proposal_hash=self.proposal.proposal_hash,
            reviewer_id="urn:li:corpuser:repair-reviewer",
            rationale="Approve the exact fixed borough repair",
            approved_at=NOW,
        )
        self.commit_grant = BoundaryGrant(
            lease_id="repair-capability",
            lease_hash=canonical_sha256("repair-lease"),
            approval_hash=self.approval.approval_hash,
            boundary=Boundary.DATABASE_COMMIT,
            policy_epoch=2,
            fencing_epoch=0,
            checked_at=NOW,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_proposal_is_pure_fixed_and_hash_bound(self) -> None:
        with patch("duckdb.connect", side_effect=AssertionError("database opened")):
            repeated = propose_borough_repair(
                self.event,
                source_snapshot_hashes=(
                    self.status.source_sha256,
                    self.status.source_watermark,
                ),
                proposed_at=NOW,
            )
        self.assertEqual(repeated, self.proposal)
        self.assertEqual(self.proposal.ddl_hash, canonical_sha256(self.proposal.ddl))
        self.assertEqual(
            self.proposal.replacement_scope.scope_hash,
            borough_candidate_manifest().lease_scope.scope_hash,
        )

    def test_exact_approval_and_database_grant_are_required(self) -> None:
        wrong = replay_hashed(
            RepairApprovalEvidence,
            approval_id="wrong",
            proposal_hash=canonical_sha256("another proposal"),
            reviewer_id="reviewer",
            rationale="wrong",
            approved_at=NOW,
        )
        with self.assertRaises(RepairError):
            create_borough_candidate(
                self.replay.db_path,
                self.proposal,
                approval=wrong,
                database_commit_grant=self.commit_grant,
                validated_at=NOW,
            )
        with self.assertRaises(RepairError):
            create_borough_candidate(
                self.replay.db_path,
                self.proposal,
                approval=self.approval,
                database_commit_grant=BoundaryGrant(
                    lease_id=self.commit_grant.lease_id,
                    lease_hash=self.commit_grant.lease_hash,
                    approval_hash=self.commit_grant.approval_hash,
                    boundary=Boundary.SOURCE_OPEN,
                    policy_epoch=2,
                    fencing_epoch=0,
                    checked_at=NOW,
                ),
                validated_at=NOW,
            )

    def test_physical_candidate_is_validated_and_remains_quarantined(self) -> None:
        validation = create_borough_candidate(
            self.replay.db_path,
            self.proposal,
            approval=self.approval,
            database_commit_grant=self.commit_grant,
            validated_at=NOW,
        )
        self.assertEqual(validation.status, "QUARANTINED")
        self.assertEqual(validation.input_row_count, validation.candidate_row_count)
        self.assertEqual(validation.source_metric_total, validation.candidate_metric_total)
        connection = duckdb.connect(str(self.replay.db_path), read_only=True)
        try:
            relation_type = connection.execute(
                "SELECT table_type FROM information_schema.tables WHERE table_name = ?",
                [PERSISTED_BOROUGH_RELATION],
            ).fetchone()[0]
            view_type = connection.execute(
                "SELECT table_type FROM information_schema.tables WHERE table_name = ?",
                [GOVERNED_BOROUGH_VIEW],
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(relation_type, "BASE TABLE")
        self.assertEqual(view_type, "VIEW")
        with self.assertRaisesRegex(Exception, "quarantined"):
            ToolRegistry(self.replay.db_path).resolve(*self.proposal.candidate_manifest.key)

    def test_missing_zone_and_duplicate_source_records_fail_before_creation(self) -> None:
        connection = duckdb.connect(str(self.replay.db_path))
        connection.execute(
            "UPDATE taxi_trips_replayed SET PULocationID = 999 "
            "WHERE source_record_id = (SELECT MIN(source_record_id) FROM taxi_trips_replayed)"
        )
        connection.close()
        with self.assertRaisesRegex(RepairError, "missing"):
            create_borough_candidate(
                self.replay.db_path,
                self.proposal,
                approval=self.approval,
                database_commit_grant=self.commit_grant,
                validated_at=NOW,
            )

        self.replay.reset()
        self.status = self.replay.start(batch_size=100)
        connection = duckdb.connect(str(self.replay.db_path))
        connection.execute("CREATE TABLE duplicated AS SELECT * FROM taxi_trips_replayed")
        connection.execute(
            "INSERT INTO duplicated SELECT * FROM taxi_trips_replayed LIMIT 1"
        )
        connection.execute("DROP TABLE taxi_trips_replayed")
        connection.execute("ALTER TABLE duplicated RENAME TO taxi_trips_replayed")
        connection.close()
        with self.assertRaisesRegex(RepairError, "Duplicate"):
            create_borough_candidate(
                self.replay.db_path,
                self.proposal,
                approval=self.approval,
                database_commit_grant=self.commit_grant,
                validated_at=NOW,
            )

    def test_null_source_fields_fail_before_candidate_creation(self) -> None:
        connection = duckdb.connect(str(self.replay.db_path))
        connection.execute("CREATE TABLE nullable AS SELECT * FROM taxi_trips_replayed")
        connection.execute(
            "UPDATE nullable SET total_amount = NULL "
            "WHERE source_record_id = (SELECT MIN(source_record_id) FROM nullable)"
        )
        connection.execute("DROP TABLE taxi_trips_replayed")
        connection.execute("ALTER TABLE nullable RENAME TO taxi_trips_replayed")
        connection.close()
        with self.assertRaisesRegex(RepairError, "Null"):
            create_borough_candidate(
                self.replay.db_path,
                self.proposal,
                approval=self.approval,
                database_commit_grant=self.commit_grant,
                validated_at=NOW,
            )

    def test_database_success_cannot_activate_without_readback_and_replacement(self) -> None:
        validation = create_borough_candidate(
            self.replay.db_path,
            self.proposal,
            approval=self.approval,
            database_commit_grant=self.commit_grant,
            validated_at=NOW,
        )
        registry = ToolRegistry(self.replay.db_path)
        with self.assertRaises(Exception):
            registry.resolve(*self.proposal.candidate_manifest.key)

        runtime = CapabilityRuntime(self.root / "runtime.sqlite")
        try:
            zone, _ = lease_for(
                zone_tool_manifest(),
                self.status.source_watermark,
                lease_id="zone-old",
            )
            runtime.issue_lease(zone, actor="test", idempotency_key="issue-old")
            runtime.assess_event(self.event)
            pending = runtime.lease_status(zone.lease_id)
            runtime.complete_revalidation(
                zone.lease_id,
                self.event.event_id,
                RevalidationOutcome.RESTRICTION_CONFIRMED,
                actor="deterministic-revalidator",
                idempotency_key="suspend-old",
                expected_fencing_epoch=pending.fencing_epoch,
                datahub_readback_verified=True,
                now=NOW,
            )
            self.assertEqual(runtime.lease_status(zone.lease_id).state, LeaseState.SUSPENDED)
            replacement, _ = lease_for(
                borough_candidate_manifest(),
                self.status.source_watermark,
                lease_id="borough-new",
                policy_epoch=2,
                replacement_for=zone.lease_id,
            )
            replacement_status = runtime.issue_lease(
                replacement,
                actor="integration",
                idempotency_key="issue-new",
                publication_verified=True,
            )
            publication = replay_hashed(
                PublicationReadbackEvidence,
                candidate_manifest_hash=self.proposal.candidate_manifest.manifest_hash,
                proposal_hash=self.proposal.proposal_hash,
                publication_receipt_hash=canonical_sha256("publication receipt"),
                fresh_readback_hash=canonical_sha256("fresh DataHub readback"),
                verified_at=NOW,
            )
            activate_borough_candidate(
                self.replay.db_path,
                self.proposal,
                validation,
                replacement_status=replacement_status,
                publication=publication,
            )
        finally:
            runtime.close()
        self.assertEqual(
            registry.resolve(*self.proposal.candidate_manifest.key).manifest_hash,
            self.proposal.candidate_manifest.manifest_hash,
        )
        registration = next(
            item
            for item in registry.discover()
            if item.key == self.proposal.candidate_manifest.key
        )
        self.assertEqual(registration.lifecycle, ToolLifecycle.ACTIVE)
        self.assertIsNotNone(registration.activation_evidence_hash)


if __name__ == "__main__":
    unittest.main()
