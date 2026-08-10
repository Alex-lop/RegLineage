from __future__ import annotations

import tempfile
import unittest
from dataclasses import fields
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import duckdb

from reglineage.canonical import canonical_sha256
from reglineage.replay import (
    PublicationReadbackEvidence,
    REPAIR_RECIPE_ID,
    REPAIR_RECIPE_VERSION,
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
from reglineage.replay.registry import (
    BOROUGH_TOOL_ID,
    GOVERNED_BOROUGH_VIEW,
    PERSISTED_BOROUGH_RELATION,
    ZONE_OUTPUT_URN,
    ZONE_SCOPE,
)
from reglineage.runtime import (
    Boundary,
    BoundaryGrant,
    CapabilityRuntime,
    ChangeEvent,
    LeaseState,
    LeaseStatus,
    RevalidationOutcome,
    hashed as runtime_hashed,
)
from tests.replay.support import NOW, fixture_cache, lease_for, pickup_zone_event


class BoroughRepairTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _, info = fixture_cache(self.root)
        self.replay = TaxiReplay(self.root / "replay.duckdb", info["stage_path"])
        self.status = self.replay.start(batch_size=100)
        self.runtime = CapabilityRuntime(self.root / "runtime.sqlite")
        self.verified_publications: set[PublicationReadbackEvidence] = set()
        self.event = pickup_zone_event()
        self.snapshots = self._snapshot()
        self.proposal = propose_borough_repair(
            self.event,
            source_snapshot_hashes=self.snapshots,
            proposed_at=NOW,
        )
        self.repair_binding_hash = canonical_sha256("repair-binding")
        self.approval = replay_hashed(
            RepairApprovalEvidence,
            approval_id="repair-approval-1",
            proposal_hash=self.proposal.proposal_hash,
            repair_binding_hash=self.repair_binding_hash,
            reviewer_id="urn:li:corpuser:repair-reviewer",
            rationale="Approve the exact fixed borough repair",
            approved_at=NOW + timedelta(seconds=1),
        )
        self.repair_lease, _ = lease_for(
            borough_candidate_manifest(),
            self.status.source_watermark,
            lease_id="repair-capability",
            policy_epoch=2,
            tool_id=REPAIR_RECIPE_ID,
            tool_version=REPAIR_RECIPE_VERSION,
            approval_hash=self.approval.approval_hash,
        )
        repair_status = self.runtime.issue_lease(
            self.repair_lease,
            actor="test",
            idempotency_key="issue-repair-capability",
        )
        self.commit_grant = self.runtime.enforce_boundary(
            self.repair_lease.lease_id,
            Boundary.DATABASE_COMMIT,
            expected_lease_hash=self.repair_lease.lease_hash,
            approval_hash=self.approval.approval_hash,
            expected_fencing_epoch=repair_status.fencing_epoch,
            expected_policy_epoch=repair_status.policy_epoch,
            now=NOW + timedelta(seconds=2),
        )

    def tearDown(self) -> None:
        self.runtime.close()
        self.tmp.cleanup()

    def _snapshot(self) -> tuple[str, str, str]:
        connection = duckdb.connect(str(self.replay.db_path), read_only=True)
        try:
            row = connection.execute(
                "SELECT source_sha256, stage_content_hash, source_watermark "
                "FROM replay_configuration WHERE singleton"
            ).fetchone()
        finally:
            connection.close()
        return tuple(str(value) for value in row)

    def _create(self):
        return create_borough_candidate(
            self.replay.db_path,
            self.proposal,
            approval=self.approval,
            repair_binding_hash=self.repair_binding_hash,
            database_commit_grant=self.commit_grant,
            runtime=self.runtime,
            repair_lease=self.repair_lease,
            validated_at=NOW + timedelta(seconds=3),
        )

    def _verify_publication(self, evidence: PublicationReadbackEvidence) -> bool:
        return evidence in self.verified_publications

    def _activation_context(
        self,
        validation,
        *,
        grant_at: int = 4,
        persist_publication: bool = True,
    ):
        zone, _ = lease_for(
            zone_tool_manifest(),
            self.status.source_watermark,
            lease_id="activation-zone-old",
        )
        self.runtime.issue_lease(zone, actor="test", idempotency_key="activation-old")
        self.runtime.assess_event(self.event)
        pending = self.runtime.lease_status(zone.lease_id)
        self.runtime.complete_revalidation(
            zone.lease_id,
            self.event.event_id,
            RevalidationOutcome.RESTRICTION_CONFIRMED,
            actor="deterministic-revalidator",
            idempotency_key="activation-suspend-old",
            expected_fencing_epoch=pending.fencing_epoch,
            datahub_readback_verified=True,
            now=NOW,
        )
        replacement, _ = lease_for(
            borough_candidate_manifest(),
            self.status.source_watermark,
            lease_id="activation-borough-new",
            policy_epoch=2,
            replacement_for=zone.lease_id,
        )
        replacement_status = self.runtime.issue_lease(
            replacement,
            actor="integration",
            idempotency_key="activation-new",
            publication_verified=True,
        )
        publication_grant = self.runtime.enforce_boundary(
            self.repair_lease.lease_id,
            Boundary.DATAHUB_PUBLICATION,
            expected_lease_hash=self.repair_lease.lease_hash,
            approval_hash=self.approval.approval_hash,
            expected_fencing_epoch=self.commit_grant.fencing_epoch,
            expected_policy_epoch=self.commit_grant.policy_epoch,
            now=NOW + timedelta(seconds=grant_at),
        )
        publication = replay_hashed(
            PublicationReadbackEvidence,
            candidate_manifest_hash=self.proposal.candidate_manifest.manifest_hash,
            proposal_hash=self.proposal.proposal_hash,
            validation_hash=validation.validation_hash,
            publication_grant_hash=canonical_sha256(publication_grant),
            publication_receipt_hash=canonical_sha256("publication receipt"),
            fresh_readback_hash=canonical_sha256("fresh DataHub readback"),
            verified_at=NOW + timedelta(seconds=5),
        )
        if persist_publication:
            self.verified_publications.add(publication)
        return replacement_status, publication_grant, publication

    def test_proposal_is_pure_fixed_and_hash_bound(self) -> None:
        with patch("duckdb.connect", side_effect=AssertionError("database opened")):
            repeated = propose_borough_repair(
                self.event,
                source_snapshot_hashes=self.snapshots,
                proposed_at=NOW,
            )
        self.assertEqual(repeated, self.proposal)
        self.assertEqual(self.proposal.ddl_hash, canonical_sha256(self.proposal.ddl))
        self.assertEqual(
            self.proposal.replacement_scope.scope_hash,
            borough_candidate_manifest().lease_scope.scope_hash,
        )

    def test_proposal_accepts_only_the_active_zone_event_operation_scope(self) -> None:
        values = {
            field.name: getattr(self.event, field.name)
            for field in fields(self.event)
            if field.name != "event_hash"
        }

        def event(**changes):
            return runtime_hashed(ChangeEvent, **(values | changes))

        agent3_event = event(
            event_id="agent3-zone-restriction",
            stream_id="datahub-poll:nyc-taxi-replay:PULocationID",
            source="datahub-complete-snapshot-poll",
            affected_operations=("COUNT", "FILTER", "GROUP", "READ", "SUM"),
            affected_lineage_urns=tuple(
                sorted(
                    (
                        *ZONE_SCOPE.lineage_urns,
                        f"urn:li:dataJob:(urn:li:dataFlow:(duckdb,reglineage.nyc_taxi.replay_and_aggregate,PROD),{self.event.affected_tools[0]})",
                        ZONE_OUTPUT_URN,
                    )
                )
            ),
        )
        proposal = propose_borough_repair(
            agent3_event,
            source_snapshot_hashes=self.snapshots,
            proposed_at=NOW,
        )
        self.assertEqual(proposal.event_id, agent3_event.event_id)

        rejected = (
            event(affected_datasets=("urn:unrelated",)),
            event(affected_datasets=(*self.event.affected_datasets, "urn:unrelated")),
            event(affected_operations=(*agent3_event.affected_operations, "DELETE")),
            event(affected_operations=("COUNT", "FILTER", "READ", "SUM")),
            event(affected_tools=(*self.event.affected_tools, BOROUGH_TOOL_ID)),
            event(affected_lineage_urns=("urn:unrelated",)),
        )
        for invalid in rejected:
            with self.subTest(event=invalid.event_hash):
                with self.assertRaisesRegex(RepairError, "allowlisted"):
                    propose_borough_repair(
                        invalid,
                        source_snapshot_hashes=self.snapshots,
                        proposed_at=NOW,
                    )

    def test_exact_approval_and_database_grant_are_required(self) -> None:
        wrong = replay_hashed(
            RepairApprovalEvidence,
            approval_id="wrong",
            proposal_hash=canonical_sha256("another proposal"),
            repair_binding_hash=self.repair_binding_hash,
            reviewer_id="reviewer",
            rationale="wrong",
            approved_at=NOW,
        )
        with self.assertRaises(RepairError):
            create_borough_candidate(
                self.replay.db_path,
                self.proposal,
                approval=wrong,
                repair_binding_hash=self.repair_binding_hash,
                database_commit_grant=self.commit_grant,
                runtime=self.runtime,
                repair_lease=self.repair_lease,
                validated_at=NOW + timedelta(seconds=3),
            )
        wrong_binding = replay_hashed(
            RepairApprovalEvidence,
            approval_id="wrong-binding",
            proposal_hash=self.proposal.proposal_hash,
            repair_binding_hash=canonical_sha256("substituted-binding"),
            reviewer_id="reviewer",
            rationale="wrong combined event binding",
            approved_at=NOW,
        )
        with self.assertRaises(RepairError):
            create_borough_candidate(
                self.replay.db_path,
                self.proposal,
                approval=wrong_binding,
                repair_binding_hash=self.repair_binding_hash,
                database_commit_grant=self.commit_grant,
                runtime=self.runtime,
                repair_lease=self.repair_lease,
                validated_at=NOW + timedelta(seconds=3),
            )
        early = replay_hashed(
            RepairApprovalEvidence,
            approval_id="approval-before-proposal",
            proposal_hash=self.proposal.proposal_hash,
            repair_binding_hash=self.repair_binding_hash,
            reviewer_id="reviewer",
            rationale="too early",
            approved_at=NOW - timedelta(seconds=1),
        )
        with self.assertRaises(RepairError):
            create_borough_candidate(
                self.replay.db_path,
                self.proposal,
                approval=early,
                repair_binding_hash=self.repair_binding_hash,
                database_commit_grant=self.commit_grant,
                runtime=self.runtime,
                repair_lease=self.repair_lease,
                validated_at=NOW + timedelta(seconds=3),
            )
        unrelated_grant = BoundaryGrant(
            lease_id="unrelated",
            lease_hash=canonical_sha256("unrelated"),
            approval_hash=self.approval.approval_hash,
            boundary=Boundary.DATABASE_COMMIT,
            policy_epoch=2,
            fencing_epoch=0,
            checked_at=NOW + timedelta(seconds=2),
        )
        with self.assertRaisesRegex(RepairError, "authentic"):
            create_borough_candidate(
                self.replay.db_path,
                self.proposal,
                approval=self.approval,
                repair_binding_hash=self.repair_binding_hash,
                database_commit_grant=unrelated_grant,
                runtime=self.runtime,
                repair_lease=self.repair_lease,
                validated_at=NOW + timedelta(seconds=3),
            )

    def test_proposal_rejects_unrelated_event_and_creation_rejects_snapshot_drift(
        self,
    ) -> None:
        unrelated = runtime_hashed(
            ChangeEvent,
            event_id="unrelated",
            stream_id=self.event.stream_id,
            source=self.event.source,
            kind=self.event.kind,
            effect=self.event.effect,
            policy_epoch=self.event.policy_epoch,
            affected_datasets=("urn:unrelated",),
            affected_fields=("urn:unrelated#PULocationID",),
            affected_operations=self.event.affected_operations,
            affected_tools=self.event.affected_tools,
            affected_lineage_urns=self.event.affected_lineage_urns,
            affected_boundaries=self.event.affected_boundaries,
            observed_at=self.event.observed_at,
            truth_label=self.event.truth_label,
        )
        with self.assertRaisesRegex(RepairError, "allowlisted"):
            propose_borough_repair(
                unrelated,
                source_snapshot_hashes=self.snapshots,
                proposed_at=NOW,
            )
        self.replay.reset()
        self.replay.start(batch_size=7, max_batches=1)
        with self.assertRaisesRegex(RepairError, "snapshot drifted"):
            self._create()
        with self.assertRaises(RepairError):
            create_borough_candidate(
                self.replay.db_path,
                self.proposal,
                approval=self.approval,
                repair_binding_hash=self.repair_binding_hash,
                database_commit_grant=BoundaryGrant(
                    lease_id=self.commit_grant.lease_id,
                    lease_hash=self.commit_grant.lease_hash,
                    approval_hash=self.commit_grant.approval_hash,
                    boundary=Boundary.SOURCE_OPEN,
                    policy_epoch=2,
                    fencing_epoch=0,
                    checked_at=NOW,
                ),
                runtime=self.runtime,
                repair_lease=self.repair_lease,
                validated_at=NOW + timedelta(seconds=3),
            )

    def test_physical_candidate_is_validated_and_remains_quarantined(self) -> None:
        validation = self._create()
        self.assertEqual(validation.status, "QUARANTINED")
        self.assertEqual(validation.input_row_count, validation.candidate_row_count)
        self.assertEqual(
            validation.source_metric_total, validation.candidate_metric_total
        )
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
            ToolRegistry(self.replay.db_path).resolve(
                *self.proposal.candidate_manifest.key
            )

    def test_missing_zone_and_duplicate_source_records_fail_before_creation(
        self,
    ) -> None:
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
                repair_binding_hash=self.repair_binding_hash,
                database_commit_grant=self.commit_grant,
                runtime=self.runtime,
                repair_lease=self.repair_lease,
                validated_at=NOW + timedelta(seconds=3),
            )

        self.replay.reset()
        self.status = self.replay.start(batch_size=100)
        connection = duckdb.connect(str(self.replay.db_path))
        connection.execute(
            "CREATE TABLE duplicated AS SELECT * FROM taxi_trips_replayed"
        )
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
                repair_binding_hash=self.repair_binding_hash,
                database_commit_grant=self.commit_grant,
                runtime=self.runtime,
                repair_lease=self.repair_lease,
                validated_at=NOW + timedelta(seconds=3),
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
                repair_binding_hash=self.repair_binding_hash,
                database_commit_grant=self.commit_grant,
                runtime=self.runtime,
                repair_lease=self.repair_lease,
                validated_at=NOW + timedelta(seconds=3),
            )

    def test_database_success_cannot_activate_without_readback_and_replacement(
        self,
    ) -> None:
        validation = self._create()
        registry = ToolRegistry(
            self.replay.db_path,
            runtime=self.runtime,
            publication_verifier=self._verify_publication,
        )
        with self.assertRaises(Exception):
            registry.resolve(*self.proposal.candidate_manifest.key)

        try:
            zone, _ = lease_for(
                zone_tool_manifest(),
                self.status.source_watermark,
                lease_id="zone-old",
            )
            self.runtime.issue_lease(zone, actor="test", idempotency_key="issue-old")
            self.runtime.assess_event(self.event)
            pending = self.runtime.lease_status(zone.lease_id)
            self.runtime.complete_revalidation(
                zone.lease_id,
                self.event.event_id,
                RevalidationOutcome.RESTRICTION_CONFIRMED,
                actor="deterministic-revalidator",
                idempotency_key="suspend-old",
                expected_fencing_epoch=pending.fencing_epoch,
                datahub_readback_verified=True,
                now=NOW,
            )
            self.assertEqual(
                self.runtime.lease_status(zone.lease_id).state, LeaseState.SUSPENDED
            )
            replacement, _ = lease_for(
                borough_candidate_manifest(),
                self.status.source_watermark,
                lease_id="borough-new",
                policy_epoch=2,
                replacement_for=zone.lease_id,
            )
            replacement_status = self.runtime.issue_lease(
                replacement,
                actor="integration",
                idempotency_key="issue-new",
                publication_verified=True,
            )
            publication_grant = self.runtime.enforce_boundary(
                self.repair_lease.lease_id,
                Boundary.DATAHUB_PUBLICATION,
                expected_lease_hash=self.repair_lease.lease_hash,
                approval_hash=self.approval.approval_hash,
                expected_fencing_epoch=self.commit_grant.fencing_epoch,
                expected_policy_epoch=self.commit_grant.policy_epoch,
                now=NOW + timedelta(seconds=4),
            )
            publication = replay_hashed(
                PublicationReadbackEvidence,
                candidate_manifest_hash=self.proposal.candidate_manifest.manifest_hash,
                proposal_hash=self.proposal.proposal_hash,
                validation_hash=validation.validation_hash,
                publication_grant_hash=canonical_sha256(publication_grant),
                publication_receipt_hash=canonical_sha256("publication receipt"),
                fresh_readback_hash=canonical_sha256("fresh DataHub readback"),
                verified_at=NOW + timedelta(seconds=5),
            )
            self.verified_publications.add(publication)
            too_early = replay_hashed(
                PublicationReadbackEvidence,
                candidate_manifest_hash=self.proposal.candidate_manifest.manifest_hash,
                proposal_hash=self.proposal.proposal_hash,
                validation_hash=validation.validation_hash,
                publication_grant_hash=canonical_sha256(publication_grant),
                publication_receipt_hash=canonical_sha256("early receipt"),
                fresh_readback_hash=canonical_sha256("early readback"),
                verified_at=NOW + timedelta(seconds=2),
            )
            with self.assertRaises(RepairError):
                activate_borough_candidate(
                    self.replay.db_path,
                    self.proposal,
                    validation,
                    replacement_status=replacement_status,
                    publication=too_early,
                    publication_lease=self.repair_lease,
                    publication_grant=publication_grant,
                    runtime=self.runtime,
                    publication_verifier=self._verify_publication,
                )
            never_issued, _ = lease_for(
                borough_candidate_manifest(),
                self.status.source_watermark,
                lease_id="never-issued",
                policy_epoch=2,
                replacement_for=zone.lease_id,
            )
            fabricated_status = LeaseStatus(
                lease=never_issued,
                state=LeaseState.ACTIVE,
                policy_epoch=2,
                fencing_epoch=0,
                blocked_boundaries=(),
                last_transition_hash=canonical_sha256("fabricated"),
            )
            with self.assertRaisesRegex(RepairError, "authentic"):
                activate_borough_candidate(
                    self.replay.db_path,
                    self.proposal,
                    validation,
                    replacement_status=fabricated_status,
                    publication=publication,
                    publication_lease=self.repair_lease,
                    publication_grant=publication_grant,
                    runtime=self.runtime,
                    publication_verifier=self._verify_publication,
                )
            with self.assertRaises(ValueError):
                PublicationReadbackEvidence(
                    candidate_manifest_hash=publication.candidate_manifest_hash,
                    proposal_hash=publication.proposal_hash,
                    validation_hash=publication.validation_hash,
                    publication_grant_hash=publication.publication_grant_hash,
                    publication_receipt_hash=publication.publication_receipt_hash,
                    fresh_readback_hash=canonical_sha256("tampered"),
                    verified_at=publication.verified_at,
                    evidence_hash=publication.evidence_hash,
                )
            connection = duckdb.connect(str(self.replay.db_path))
            try:
                source_id, borough = connection.execute(
                    f"SELECT source_record_id, borough FROM {PERSISTED_BOROUGH_RELATION} "
                    "ORDER BY source_record_id LIMIT 1"
                ).fetchone()
                connection.execute(
                    f"UPDATE {PERSISTED_BOROUGH_RELATION} SET borough = 'Tampered' "
                    "WHERE source_record_id = ?",
                    [source_id],
                )
            finally:
                connection.close()
            with self.assertRaisesRegex(RepairError, "validation evidence"):
                activate_borough_candidate(
                    self.replay.db_path,
                    self.proposal,
                    validation,
                    replacement_status=replacement_status,
                    publication=publication,
                    publication_lease=self.repair_lease,
                    publication_grant=publication_grant,
                    runtime=self.runtime,
                    publication_verifier=self._verify_publication,
                )
            connection = duckdb.connect(str(self.replay.db_path))
            try:
                connection.execute(
                    f"UPDATE {PERSISTED_BOROUGH_RELATION} SET borough = ? "
                    "WHERE source_record_id = ?",
                    [borough, source_id],
                )
            finally:
                connection.close()
            activate_borough_candidate(
                self.replay.db_path,
                self.proposal,
                validation,
                replacement_status=replacement_status,
                publication=publication,
                publication_lease=self.repair_lease,
                publication_grant=publication_grant,
                runtime=self.runtime,
                publication_verifier=self._verify_publication,
            )
        finally:
            pass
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

    def test_registry_rejects_forged_and_tampered_activation_row(self) -> None:
        validation = self._create()
        candidate = self.proposal.candidate_manifest
        registry = ToolRegistry(
            self.replay.db_path,
            runtime=self.runtime,
            publication_verifier=self._verify_publication,
        )
        connection = duckdb.connect(str(self.replay.db_path))
        connection.execute(
            "INSERT INTO registered_tool_activations VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                candidate.manifest_hash,
                canonical_sha256("forged proposal"),
                canonical_sha256("forged validation"),
                "never-issued",
                canonical_sha256("forged publication"),
                NOW.isoformat(),
                canonical_sha256("forged activation"),
                "{}",
            ],
        )
        connection.close()
        with self.assertRaisesRegex(Exception, "quarantined"):
            registry.resolve(*candidate.key)

        connection = duckdb.connect(str(self.replay.db_path))
        connection.execute("DELETE FROM registered_tool_activations")
        connection.close()
        replacement, grant, publication = self._activation_context(validation)
        activate_borough_candidate(
            self.replay.db_path,
            self.proposal,
            validation,
            replacement_status=replacement,
            publication=publication,
            publication_lease=self.repair_lease,
            publication_grant=grant,
            runtime=self.runtime,
            publication_verifier=self._verify_publication,
        )
        self.assertEqual(registry.resolve(*candidate.key), candidate)
        connection = duckdb.connect(str(self.replay.db_path))
        connection.execute(
            "UPDATE registered_tool_activations SET activation_hash = ?",
            [canonical_sha256("tampered activation")],
        )
        connection.close()
        with self.assertRaisesRegex(Exception, "quarantined"):
            registry.resolve(*candidate.key)

    def test_activation_requires_publication_grant_after_validation(self) -> None:
        validation = self._create()
        replacement, grant, publication = self._activation_context(
            validation, grant_at=2
        )
        with self.assertRaises(RepairError):
            activate_borough_candidate(
                self.replay.db_path,
                self.proposal,
                validation,
                replacement_status=replacement,
                publication=publication,
                publication_lease=self.repair_lease,
                publication_grant=grant,
                runtime=self.runtime,
                publication_verifier=self._verify_publication,
            )

    def test_activation_rechecks_exact_current_replay_snapshot(self) -> None:
        validation = self._create()
        replacement, grant, publication = self._activation_context(validation)
        connection = duckdb.connect(str(self.replay.db_path))
        connection.execute(
            "UPDATE replay_configuration SET source_watermark = ? WHERE singleton",
            [canonical_sha256("changed watermark")],
        )
        connection.close()
        with self.assertRaisesRegex(RepairError, "validation evidence"):
            activate_borough_candidate(
                self.replay.db_path,
                self.proposal,
                validation,
                replacement_status=replacement,
                publication=publication,
                publication_lease=self.repair_lease,
                publication_grant=grant,
                runtime=self.runtime,
                publication_verifier=self._verify_publication,
            )

    def test_activation_requires_authenticated_publication_readback_evidence(
        self,
    ) -> None:
        validation = self._create()
        replacement, grant, publication = self._activation_context(
            validation, persist_publication=False
        )
        with self.assertRaisesRegex(RepairError, "verification failed"):
            activate_borough_candidate(
                self.replay.db_path,
                self.proposal,
                validation,
                replacement_status=replacement,
                publication=publication,
                publication_lease=self.repair_lease,
                publication_grant=grant,
                runtime=self.runtime,
                publication_verifier=self._verify_publication,
            )


if __name__ == "__main__":
    unittest.main()
