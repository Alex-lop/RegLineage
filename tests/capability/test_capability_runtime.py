from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event

from reglineage.canonical import canonical_sha256
from reglineage.runtime import (
    Boundary,
    BoundaryDenied,
    CapabilityLease,
    CapabilityRuntime,
    ChangeEffect,
    ChangeEvent,
    ChangeKind,
    ConcurrencyConflict,
    IdempotencyConflict,
    LeaseScope,
    LeaseState,
    ResultCandidate,
    RevalidationOutcome,
    RuntimeContractError,
    hashed,
)

NOW = datetime(2026, 8, 9, 12, 0, tzinfo=timezone.utc)
DATASET = "urn:li:dataset:(urn:li:dataPlatform:duckdb,nyc_taxi_trips,PROD)"
ZONE_FIELD = f"{DATASET}#PULocationID"
AMOUNT_FIELD = f"{DATASET}#total_amount"
ZONE_LINEAGE = "urn:li:dataJob:(reglineage,zone_revenue,v1)"
OVERALL_LINEAGE = "urn:li:dataJob:(reglineage,overall_revenue,v1)"


def digest(value: object) -> str:
    return canonical_sha256(value)


def scope(*, zone: bool) -> LeaseScope:
    return hashed(
        LeaseScope,
        datasets=(DATASET,),
        fields=(ZONE_FIELD if zone else AMOUNT_FIELD,),
        operations=("GROUP_BY", "SUM") if zone else ("SUM",),
        transformations=("borough_lookup", "aggregate") if zone else ("aggregate",),
        row_constraints=("pickup_at >= replay_watermark",),
        cohort_constraints=("minimum_cohort=20",),
        output_class="AGGREGATE_ONLY",
        lineage_urns=(ZONE_LINEAGE if zone else OVERALL_LINEAGE,),
    )


def lease(
    lease_id: str,
    *,
    zone: bool,
    epoch: int = 1,
    replacement_for: str | None = None,
    issued_at: datetime = NOW,
    expires_at: datetime | None = None,
) -> CapabilityLease:
    lease_scope = scope(zone=zone)
    evidence = {
        "tool_id": "nyc-taxi-zone-revenue" if zone else "nyc-taxi-overall-revenue",
        "tool_version": "2" if replacement_for else "1",
        "purpose_hash": digest("approved aggregate revenue analysis"),
        "jurisdiction": "US-NY",
        "scope_hash": lease_scope.scope_hash,
        "policy_hash": digest(f"policy:{epoch}"),
        "permission_hash": digest(f"permission:{epoch}"),
        "metadata_hashes": (digest(f"metadata:{epoch}"),),
        "lineage_hashes": (digest(f"lineage:{epoch}"),),
        "source_watermark": f"replay-offset:{epoch}",
        "policy_epoch": epoch,
    }
    return hashed(
        CapabilityLease,
        lease_id=lease_id,
        tool_id=evidence["tool_id"],
        tool_version=evidence["tool_version"],
        purpose_id="taxi-revenue-analysis",
        purpose_hash=evidence["purpose_hash"],
        jurisdiction=evidence["jurisdiction"],
        scope=lease_scope,
        policy_hash=evidence["policy_hash"],
        permission_hash=evidence["permission_hash"],
        metadata_hashes=evidence["metadata_hashes"],
        lineage_hashes=evidence["lineage_hashes"],
        source_watermark=evidence["source_watermark"],
        approval_hashes=(digest(f"plan-approval:{lease_id}:{epoch}"),),
        approval_context_hash=digest(evidence),
        policy_epoch=epoch,
        issued_at=issued_at,
        expires_at=(
            expires_at
            if expires_at is not None
            else datetime.max.replace(tzinfo=timezone.utc)
        ),
        client_id="terminal-session-7",
        client_kind="CLAUDE_CODE",
        replacement_for=replacement_for,
    )


def event(
    event_id: str,
    *,
    epoch: int,
    effect: ChangeEffect = ChangeEffect.AMBIGUOUS,
    field: str = ZONE_FIELD,
    tool: str = "nyc-taxi-zone-revenue",
    lineage: str = ZONE_LINEAGE,
    boundaries: tuple[Boundary, ...] = (
        Boundary.SOURCE_OPEN,
        Boundary.POST_EXECUTION,
        Boundary.EGRESS,
        Boundary.RESULT_RELEASE,
        Boundary.DATABASE_COMMIT,
        Boundary.DATAHUB_PUBLICATION,
    ),
    truth_label: str = "INJECTED",
) -> ChangeEvent:
    return hashed(
        ChangeEvent,
        event_id=event_id,
        stream_id="datahub:governance",
        source="datahub-poll",
        kind=ChangeKind.POLICY,
        effect=effect,
        policy_epoch=epoch,
        affected_datasets=(DATASET,),
        affected_fields=(field,),
        affected_operations=(),
        affected_tools=(tool,),
        affected_lineage_urns=(lineage,),
        affected_boundaries=boundaries,
        observed_at=NOW + timedelta(minutes=epoch),
        truth_label=truth_label,
    )


class CapabilityRuntimeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "runtime.db"
        self.runtime = CapabilityRuntime(self.db)

    def tearDown(self) -> None:
        self.runtime.close()
        self.temp.cleanup()

    def issue(self, value: CapabilityLease, *, verified: bool = False) -> None:
        self.runtime.issue_lease(
            value,
            actor="privacy-reviewer",
            idempotency_key=f"issue:{value.lease_id}",
            publication_verified=verified,
        )

    def test_selective_pending_then_suspension_keeps_unrelated_capability_active(self) -> None:
        zone, overall = lease("lease-zone", zone=True), lease("lease-overall", zone=False)
        self.issue(zone)
        self.issue(overall)

        impacts = self.runtime.assess_event(event("event-zone", epoch=2))
        by_lease = {item.lease_id: item for item in impacts}

        self.assertTrue(by_lease[zone.lease_id].relevant)
        self.assertEqual(by_lease[zone.lease_id].intersecting_fields, (ZONE_FIELD,))
        self.assertEqual(by_lease[zone.lease_id].intersecting_tools, (zone.tool_id,))
        self.assertEqual(
            by_lease[zone.lease_id].intersecting_lineage_urns, (ZONE_LINEAGE,)
        )
        self.assertFalse(by_lease[overall.lease_id].relevant)
        self.assertEqual(
            by_lease[overall.lease_id].reason,
            "IRRELEVANT_NO_EXACT_SCOPE_INTERSECTION",
        )
        pending = self.runtime.lease_status(zone.lease_id)
        self.assertEqual(pending.state, LeaseState.PENDING_REVALIDATION)
        self.assertEqual(self.runtime.lease_status(overall.lease_id).state, LeaseState.ACTIVE)
        self.runtime.complete_revalidation(
            zone.lease_id,
            "event-zone",
            RevalidationOutcome.RESTRICTION_CONFIRMED,
            actor="deterministic-revalidator",
            idempotency_key="revalidate:event-zone",
            expected_fencing_epoch=pending.fencing_epoch,
            datahub_readback_verified=True,
            now=NOW + timedelta(minutes=3),
        )
        self.assertEqual(self.runtime.lease_status(zone.lease_id).state, LeaseState.SUSPENDED)
        overall_status = self.runtime.lease_status(overall.lease_id)
        self.runtime.enforce_boundary(
            overall.lease_id,
            Boundary.RESULT_RELEASE,
            expected_lease_hash=overall.lease_hash,
            approval_hash=overall.approval_hashes[0],
            expected_fencing_epoch=overall_status.fencing_epoch,
            expected_policy_epoch=overall_status.policy_epoch,
            now=NOW + timedelta(minutes=4),
        )

    def test_pending_blocks_only_event_intersecting_boundaries(self) -> None:
        value = lease("lease-boundaries", zone=True)
        self.issue(value)
        self.runtime.assess_event(
            event(
                "event-boundaries",
                epoch=2,
                boundaries=(Boundary.SOURCE_OPEN, Boundary.RESULT_RELEASE),
            )
        )
        pending = self.runtime.lease_status(value.lease_id)
        with self.assertRaisesRegex(BoundaryDenied, "PENDING_REVALIDATION"):
            self.runtime.enforce_boundary(
                value.lease_id,
                Boundary.SOURCE_OPEN,
                expected_lease_hash=value.lease_hash,
                approval_hash=value.approval_hashes[0],
                expected_fencing_epoch=pending.fencing_epoch,
                expected_policy_epoch=pending.policy_epoch,
            )
        allowed = self.runtime.enforce_boundary(
            value.lease_id,
            Boundary.DATABASE_COMMIT,
            expected_lease_hash=value.lease_hash,
            approval_hash=value.approval_hashes[0],
            expected_fencing_epoch=pending.fencing_epoch,
            expected_policy_epoch=pending.policy_epoch,
        )
        self.assertEqual(allowed.boundary, Boundary.DATABASE_COMMIT)

    def test_hard_denial_effects_revoke_exact_lease(self) -> None:
        for index, effect in enumerate(
            (
                ChangeEffect.EXPLICIT_PROHIBITION,
                ChangeEffect.CONSENT_WITHDRAWAL,
                ChangeEffect.PERMISSION_EXPIRY,
                ChangeEffect.CRITICAL_BREACH,
            ),
            start=2,
        ):
            value = lease(f"lease-hard-{index}", zone=True, epoch=index)
            self.issue(value)
            change = event(f"event-hard-{index}", epoch=index, effect=effect)
            self.runtime.assess_event(change)
            pending = self.runtime.lease_status(value.lease_id)
            self.runtime.complete_revalidation(
                value.lease_id,
                change.event_id,
                RevalidationOutcome.RESTRICTION_CONFIRMED,
                actor="deterministic-revalidator",
                idempotency_key=f"hard:{index}",
                expected_fencing_epoch=pending.fencing_epoch,
                datahub_readback_verified=True,
            )
            self.assertEqual(self.runtime.lease_status(value.lease_id).state, LeaseState.REVOKED)

    def test_expiry_tampered_hashes_and_stale_approvals_fail_closed(self) -> None:
        expired = lease(
            "lease-expired",
            zone=True,
            issued_at=NOW - timedelta(hours=2),
            expires_at=NOW - timedelta(hours=1),
        )
        self.issue(expired)
        expired_status = self.runtime.lease_status(expired.lease_id)
        with self.assertRaisesRegex(BoundaryDenied, "EXPIRED"):
            self.runtime.enforce_boundary(
                expired.lease_id,
                Boundary.SOURCE_OPEN,
                expected_lease_hash=expired.lease_hash,
                approval_hash=expired.approval_hashes[0],
                expected_fencing_epoch=expired_status.fencing_epoch,
                expected_policy_epoch=expired_status.policy_epoch,
                now=NOW,
            )
        self.assertEqual(self.runtime.lease_status(expired.lease_id).state, LeaseState.EXPIRED)

        current = lease("lease-current", zone=True)
        self.issue(current)
        current_status = self.runtime.lease_status(current.lease_id)
        with self.assertRaisesRegex(BoundaryDenied, "Lease hash mismatch"):
            self.runtime.enforce_boundary(
                current.lease_id,
                Boundary.SOURCE_OPEN,
                expected_lease_hash="f" * 64,
                approval_hash=current.approval_hashes[0],
                expected_fencing_epoch=current_status.fencing_epoch,
                expected_policy_epoch=current_status.policy_epoch,
            )
        with self.assertRaisesRegex(BoundaryDenied, "Approval is stale"):
            self.runtime.enforce_boundary(
                current.lease_id,
                Boundary.SOURCE_OPEN,
                expected_lease_hash=current.lease_hash,
                approval_hash=digest("old approval"),
                expected_fencing_epoch=current_status.fencing_epoch,
                expected_policy_epoch=current_status.policy_epoch,
            )
        with self.assertRaisesRegex(ValueError, "lease_hash"):
            replace(current, client_id="tampered")
        with self.assertRaisesRegex(ValueError, "approval_context_hash"):
            replace(current, approval_context_hash=digest("stale approval context"), lease_hash="0" * 64)

    def test_persisted_payload_tampering_is_detected_after_restart(self) -> None:
        value = lease("lease-tamper-db", zone=True)
        self.issue(value)
        self.runtime.close()
        connection = sqlite3.connect(self.db)
        payload = json.loads(
            connection.execute(
                "SELECT payload_json FROM capability_leases WHERE lease_id = ?",
                (value.lease_id,),
            ).fetchone()[0]
        )
        payload["client_id"] = "forged-client"
        connection.execute(
            "UPDATE capability_leases SET payload_json = ? WHERE lease_id = ?",
            (json.dumps(payload), value.lease_id),
        )
        connection.commit()
        connection.close()
        self.runtime = CapabilityRuntime(self.db)
        with self.assertRaisesRegex(ValueError, "lease_hash"):
            self.runtime.lease_status(value.lease_id)

    def test_restart_rejects_missing_transition_predecessor(self) -> None:
        value = lease("lease-missing-transition", zone=True)
        self.issue(value)
        self.runtime.assess_event(event("event-missing-transition", epoch=2))
        self.runtime.close()
        connection = sqlite3.connect(self.db)
        connection.execute(
            "DELETE FROM capability_transitions WHERE lease_id = ? AND fencing_epoch = 0",
            (value.lease_id,),
        )
        connection.commit()
        connection.close()
        self.runtime = CapabilityRuntime(self.db)
        with self.assertRaisesRegex(RuntimeContractError, "incomplete"):
            self.runtime.lease_status(value.lease_id)

    def test_restart_rejects_deleted_terminal_transition(self) -> None:
        value = lease("lease-deleted-terminal", zone=True)
        self.issue(value)
        issued = self.runtime.lease_status(value.lease_id)
        self.runtime.suspend_scope(
            value.lease_id,
            reason="confirmed restriction",
            actor="operator",
            idempotency_key="suspend:deleted-terminal",
            expected_fencing_epoch=issued.fencing_epoch,
        )
        self.runtime.close()
        connection = sqlite3.connect(self.db)
        connection.execute(
            "DELETE FROM capability_transitions WHERE lease_id = ? AND fencing_epoch = 1",
            (value.lease_id,),
        )
        connection.commit()
        connection.close()
        self.runtime = CapabilityRuntime(self.db)
        with self.assertRaisesRegex(RuntimeContractError, "Terminal transition audit"):
            self.runtime.lease_status(value.lease_id)

    def test_restart_rejects_deleted_terminal_audit(self) -> None:
        value = lease("lease-deleted-terminal-audit", zone=True)
        self.issue(value)
        issued = self.runtime.lease_status(value.lease_id)
        self.runtime.suspend_scope(
            value.lease_id,
            reason="confirmed restriction",
            actor="operator",
            idempotency_key="suspend:deleted-terminal-audit",
            expected_fencing_epoch=issued.fencing_epoch,
        )
        terminal_audit = self.runtime.audit_trail(value.lease_id)[-1]
        self.assertEqual(terminal_audit.action, "LEASE_SUSPENDED")
        self.runtime.close()
        connection = sqlite3.connect(self.db)
        connection.execute(
            "DELETE FROM runtime_audit WHERE audit_id = ?",
            (terminal_audit.audit_id,),
        )
        connection.commit()
        connection.close()
        self.runtime = CapabilityRuntime(self.db)
        with self.assertRaisesRegex(RuntimeContractError, "missing audit evidence"):
            self.runtime.lease_status(value.lease_id)

    def test_truth_labels_use_only_the_north_star_vocabulary(self) -> None:
        self.assertEqual(event("truth-valid", epoch=2).truth_label, "INJECTED")
        with self.assertRaisesRegex(ValueError, "North-Star vocabulary"):
            event("truth-invalid", epoch=2, truth_label="CURRENT_TRAFFIC")

    def test_duplicate_and_out_of_order_events_are_deterministic(self) -> None:
        value = lease("lease-events", zone=True)
        self.issue(value)
        accepted = event("event-new", epoch=3)
        first = self.runtime.assess_event(accepted)
        duplicate = self.runtime.assess_event(accepted)
        self.assertEqual(first, duplicate)
        semantic_duplicate = self.runtime.assess_event(
            event("event-new-redelivery-id", epoch=3)
        )
        self.assertEqual(first, semantic_duplicate)
        with self.assertRaisesRegex(IdempotencyConflict, "Event identity reused"):
            self.runtime.assess_event(
                event(
                    "event-new",
                    epoch=3,
                    effect=ChangeEffect.EXPLICIT_PROHIBITION,
                )
            )
        transition_count = len(self.runtime.transitions(value.lease_id))
        old = self.runtime.assess_event(event("event-old", epoch=2))[0]
        self.assertTrue(old.out_of_order)
        self.assertFalse(old.relevant)
        self.assertEqual(len(self.runtime.transitions(value.lease_id)), transition_count)

    def test_accepted_event_reader_rejects_durable_column_payload_mismatch(self) -> None:
        change = event("event-row-integrity", epoch=2)
        self.runtime.assess_event(change)
        self.assertEqual(self.runtime.accepted_event(change.event_id), change)
        columns = (
            ("event_id", "event-row-integrity-tampered"),
            ("event_hash", "0" * 64),
            ("stream_id", "datahub:other-stream"),
            ("policy_epoch", 99),
            ("observed_at", (change.observed_at + timedelta(days=1)).isoformat()),
        )
        with sqlite3.connect(self.db) as connection:
            connection.row_factory = sqlite3.Row
            original = connection.execute(
                "SELECT event_id, event_hash, stream_id, policy_epoch, observed_at "
                "FROM change_events WHERE event_id = ?",
                (change.event_id,),
            ).fetchone()
        for column, changed_value in columns:
            with self.subTest(column=column):
                with sqlite3.connect(self.db) as connection:
                    connection.execute(
                        f"UPDATE change_events SET {column} = ? WHERE event_id = ?",
                        (changed_value, change.event_id),
                    )
                lookup_id = (
                    str(changed_value)
                    if column == "event_id"
                    else change.event_id
                )
                with self.assertRaisesRegex(
                    RuntimeContractError, "row differs from its payload"
                ):
                    self.runtime.accepted_event(lookup_id)
                with sqlite3.connect(self.db) as connection:
                    connection.execute(
                        f"UPDATE change_events SET {column} = ? WHERE event_id = ?",
                        (original[column], lookup_id),
                    )

    def test_concurrent_transition_attempts_are_fenced(self) -> None:
        value = lease("lease-concurrent", zone=True)
        self.issue(value)
        change = event("event-concurrent", epoch=2)
        self.runtime.assess_event(change)
        fence = self.runtime.lease_status(value.lease_id).fencing_epoch

        def complete(key: str) -> str:
            runtime = CapabilityRuntime(self.db)
            try:
                runtime.complete_revalidation(
                    value.lease_id,
                    change.event_id,
                    RevalidationOutcome.RESTRICTION_CONFIRMED,
                    actor="worker",
                    idempotency_key=key,
                    expected_fencing_epoch=fence,
                    datahub_readback_verified=True,
                )
                return "won"
            except ConcurrencyConflict:
                return "fenced"
            finally:
                runtime.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(complete, ("worker:a", "worker:b")))
        self.assertCountEqual(outcomes, ("won", "fenced"))
        self.assertEqual(self.runtime.lease_status(value.lease_id).state, LeaseState.SUSPENDED)

    def test_same_instance_read_waits_for_issue_commit(self) -> None:
        value = lease("lease-atomic-read", zone=True)
        append_entered, release_append, reader_started = Event(), Event(), Event()
        original_append = self.runtime._append_transition

        def paused_append(*args: object, **kwargs: object):
            append_entered.set()
            if not release_append.wait(2):
                raise AssertionError("test did not release paused transition")
            return original_append(*args, **kwargs)

        def read_status():
            reader_started.set()
            return self.runtime.lease_status(value.lease_id)

        self.runtime._append_transition = paused_append  # type: ignore[method-assign]
        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(
                self.runtime.issue_lease,
                value,
                actor="reviewer",
                idempotency_key="issue:atomic-read",
            )
            self.assertTrue(append_entered.wait(1))
            reader = pool.submit(read_status)
            self.assertTrue(reader_started.wait(1))
            try:
                with self.assertRaises(TimeoutError):
                    reader.result(timeout=0.05)
            finally:
                release_append.set()
            self.assertEqual(writer.result().state, LeaseState.ACTIVE)
            self.assertEqual(reader.result().state, LeaseState.ACTIVE)
        self.runtime._append_transition = original_append  # type: ignore[method-assign]

    def test_lease_issuance_checks_newer_accepted_relevant_events(self) -> None:
        self.runtime.assess_event(event("event-before-issuance", epoch=2))
        with self.assertRaisesRegex(BoundaryDenied, "accepted relevant event"):
            self.issue(lease("lease-stale-at-issuance", zone=True, epoch=1))

        unrelated = lease("lease-unrelated-at-issuance", zone=False, epoch=1)
        self.issue(unrelated)
        self.assertEqual(
            self.runtime.lease_status(unrelated.lease_id).state, LeaseState.ACTIVE
        )

        old = lease("lease-replacement-old", zone=True, epoch=2)
        self.issue(old)
        restriction = event("event-replacement-restriction", epoch=3)
        self.runtime.assess_event(restriction)
        pending = self.runtime.lease_status(old.lease_id)
        self.runtime.complete_revalidation(
            old.lease_id,
            restriction.event_id,
            RevalidationOutcome.RESTRICTION_CONFIRMED,
            actor="revalidator",
            idempotency_key="revalidate:replacement-old",
            expected_fencing_epoch=pending.fencing_epoch,
            datahub_readback_verified=True,
        )
        self.runtime.assess_event(event("event-after-suspension", epoch=4))
        stale_replacement = lease(
            "lease-stale-replacement",
            zone=True,
            epoch=3,
            replacement_for=old.lease_id,
        )
        with self.assertRaisesRegex(BoundaryDenied, "accepted relevant event"):
            self.issue(stale_replacement, verified=True)

        current_replacement = lease(
            "lease-current-replacement",
            zone=True,
            epoch=4,
            replacement_for=old.lease_id,
        )
        self.issue(current_replacement, verified=True)
        self.assertEqual(
            self.runtime.lease_status(current_replacement.lease_id).state,
            LeaseState.ACTIVE,
        )

    def test_transition_idempotency_requires_exact_retry_and_single_audit(self) -> None:
        suspended = lease("lease-idempotent-suspend", zone=True)
        self.issue(suspended)
        issued = self.runtime.lease_status(suspended.lease_id)
        first = self.runtime.suspend_scope(
            suspended.lease_id,
            reason="confirmed restriction",
            actor="operator",
            idempotency_key="suspend:exact",
            expected_fencing_epoch=issued.fencing_epoch,
        )
        audit_count = len(self.runtime.audit_trail(suspended.lease_id))
        exact = self.runtime.suspend_scope(
            suspended.lease_id,
            reason="confirmed restriction",
            actor="retrying-operator",
            idempotency_key="suspend:exact",
            expected_fencing_epoch=issued.fencing_epoch,
        )
        self.assertEqual(exact, first)
        self.assertEqual(len(self.runtime.audit_trail(suspended.lease_id)), audit_count)
        with self.assertRaisesRegex(IdempotencyConflict, "changed content"):
            self.runtime.suspend_scope(
                suspended.lease_id,
                reason="changed restriction",
                actor="operator",
                idempotency_key="suspend:exact",
                expected_fencing_epoch=issued.fencing_epoch,
            )
        self.assertEqual(len(self.runtime.audit_trail(suspended.lease_id)), audit_count)

        revalidated = lease("lease-idempotent-revalidation", zone=True)
        self.issue(revalidated)
        change = event("event-idempotent-revalidation", epoch=2)
        self.runtime.assess_event(change)
        pending = self.runtime.lease_status(revalidated.lease_id)
        completed = self.runtime.complete_revalidation(
            revalidated.lease_id,
            change.event_id,
            RevalidationOutcome.RESTRICTION_CONFIRMED,
            actor="revalidator",
            idempotency_key="revalidation:exact",
            expected_fencing_epoch=pending.fencing_epoch,
            datahub_readback_verified=True,
        )
        audit_count = len(self.runtime.audit_trail(revalidated.lease_id))
        exact = self.runtime.complete_revalidation(
            revalidated.lease_id,
            change.event_id,
            RevalidationOutcome.RESTRICTION_CONFIRMED,
            actor="retrying-revalidator",
            idempotency_key="revalidation:exact",
            expected_fencing_epoch=pending.fencing_epoch,
            datahub_readback_verified=True,
        )
        self.assertEqual(exact, completed)
        self.assertEqual(len(self.runtime.audit_trail(revalidated.lease_id)), audit_count)
        with self.assertRaisesRegex(IdempotencyConflict, "changed content"):
            self.runtime.complete_revalidation(
                revalidated.lease_id,
                change.event_id,
                RevalidationOutcome.HARD_DENIAL_CONFIRMED,
                actor="revalidator",
                idempotency_key="revalidation:exact",
                expected_fencing_epoch=pending.fencing_epoch,
                datahub_readback_verified=True,
            )
        with self.assertRaisesRegex(IdempotencyConflict, "changed content"):
            self.runtime.complete_revalidation(
                revalidated.lease_id,
                change.event_id,
                RevalidationOutcome.SAFE_REPLACEMENT_VERIFIED,
                actor="revalidator",
                idempotency_key="revalidation:exact",
                expected_fencing_epoch=pending.fencing_epoch,
                datahub_readback_verified=True,
            )
        changed_event = event("event-idempotent-revalidation-changed", epoch=3)
        self.runtime.assess_event(changed_event)
        with self.assertRaisesRegex(IdempotencyConflict, "changed content"):
            self.runtime.complete_revalidation(
                revalidated.lease_id,
                changed_event.event_id,
                RevalidationOutcome.RESTRICTION_CONFIRMED,
                actor="revalidator",
                idempotency_key="revalidation:exact",
                expected_fencing_epoch=pending.fencing_epoch,
                datahub_readback_verified=True,
            )
        self.assertEqual(len(self.runtime.audit_trail(revalidated.lease_id)), audit_count)

    def test_restart_reconstructs_state_transition_and_audit_chains(self) -> None:
        value = lease("lease-restart", zone=True)
        self.issue(value)
        self.runtime.assess_event(event("event-restart", epoch=2))
        before = self.runtime.lease_status(value.lease_id)
        transitions = self.runtime.transitions(value.lease_id)
        audit = self.runtime.audit_trail(value.lease_id)
        self.runtime.close()
        self.runtime = CapabilityRuntime(self.db)
        self.assertEqual(self.runtime.lease_status(value.lease_id), before)
        self.assertEqual(self.runtime.transitions(value.lease_id), transitions)
        self.assertEqual(self.runtime.audit_trail(value.lease_id), audit)

    def test_datahub_outage_cannot_complete_revalidation_or_activate_replacement(self) -> None:
        old = lease("lease-outage", zone=True)
        self.issue(old)
        change = event("event-outage", epoch=2)
        self.runtime.assess_event(change)
        pending = self.runtime.lease_status(old.lease_id)
        with self.assertRaisesRegex(BoundaryDenied, "DataHub is unavailable"):
            self.runtime.complete_revalidation(
                old.lease_id,
                change.event_id,
                RevalidationOutcome.RESTRICTION_CONFIRMED,
                actor="revalidator",
                idempotency_key="outage:complete",
                expected_fencing_epoch=pending.fencing_epoch,
                datahub_readback_verified=False,
            )
        replacement = lease(
            "lease-outage-v2", zone=True, epoch=2, replacement_for=old.lease_id
        )
        with self.assertRaisesRegex(BoundaryDenied, "verified DataHub publication"):
            self.issue(replacement, verified=False)
        self.assertEqual(
            self.runtime.lease_status(old.lease_id).state,
            LeaseState.PENDING_REVALIDATION,
        )
        with self.assertRaises(KeyError):
            self.runtime.lease_status(replacement.lease_id)

    def test_event_during_execution_prevents_result_sealing_and_egress(self) -> None:
        value = lease("lease-race-execution", zone=True)
        self.issue(value)
        issued = self.runtime.lease_status(value.lease_id)
        source_grant = self.runtime.enforce_boundary(
            value.lease_id,
            Boundary.SOURCE_OPEN,
            expected_lease_hash=value.lease_hash,
            approval_hash=value.approval_hashes[0],
            expected_fencing_epoch=issued.fencing_epoch,
            expected_policy_epoch=issued.policy_epoch,
            now=NOW + timedelta(seconds=1),
        )
        with self.assertRaises(TypeError):
            self.runtime.enforce_boundary(
                value.lease_id,
                Boundary.POST_EXECUTION,
                expected_lease_hash=value.lease_hash,
                approval_hash=value.approval_hashes[0],
            )
        self.runtime.assess_event(event("event-during-execution", epoch=2))
        with self.assertRaisesRegex(BoundaryDenied, "PENDING_REVALIDATION"):
            self.runtime.enforce_boundary(
                value.lease_id,
                Boundary.POST_EXECUTION,
                expected_lease_hash=value.lease_hash,
                approval_hash=value.approval_hashes[0],
                expected_fencing_epoch=source_grant.fencing_epoch,
                expected_policy_epoch=source_grant.policy_epoch,
            )
        current = self.runtime.lease_status(value.lease_id)
        with self.assertRaisesRegex(BoundaryDenied, "PENDING_REVALIDATION"):
            self.runtime.enforce_boundary(
                value.lease_id,
                Boundary.POST_EXECUTION,
                expected_lease_hash=value.lease_hash,
                approval_hash=value.approval_hashes[0],
                expected_fencing_epoch=current.fencing_epoch,
                expected_policy_epoch=current.policy_epoch,
            )

    def test_result_candidate_binds_checked_plan_approval(self) -> None:
        value = lease("lease-result-approval", zone=True)
        self.issue(value)
        issued = self.runtime.lease_status(value.lease_id)
        post = self.runtime.enforce_boundary(
            value.lease_id,
            Boundary.POST_EXECUTION,
            expected_lease_hash=value.lease_hash,
            approval_hash=value.approval_hashes[0],
            expected_fencing_epoch=issued.fencing_epoch,
            expected_policy_epoch=issued.policy_epoch,
        )
        wrong = hashed(
            ResultCandidate,
            result_id="result-wrong-plan-approval",
            lease_id=value.lease_id,
            output_hash=digest("sealed output"),
            plan_approval_hash=digest("not-an-approved-plan"),
            created_at=NOW + timedelta(seconds=1),
        )
        with self.assertRaisesRegex(BoundaryDenied, "plan approval was not checked"):
            self.runtime.register_result(wrong, post)

    def test_event_between_computation_and_publication_stales_and_blocks_result(self) -> None:
        value = lease("lease-race-publication", zone=True)
        self.issue(value)
        issued = self.runtime.lease_status(value.lease_id)
        post = self.runtime.enforce_boundary(
            value.lease_id,
            Boundary.POST_EXECUTION,
            expected_lease_hash=value.lease_hash,
            approval_hash=value.approval_hashes[0],
            expected_fencing_epoch=issued.fencing_epoch,
            expected_policy_epoch=issued.policy_epoch,
            now=NOW + timedelta(seconds=1),
        )
        result = hashed(
            ResultCandidate,
            result_id="result-race-publication",
            lease_id=value.lease_id,
            output_hash=digest("sealed aggregates"),
            plan_approval_hash=value.approval_hashes[0],
            created_at=NOW + timedelta(seconds=2),
        )
        self.runtime.register_result(result, post)
        self.runtime.assess_event(event("event-before-publication", epoch=2))
        with self.assertRaisesRegex(BoundaryDenied, "PENDING_REVALIDATION"):
            self.runtime.enforce_boundary(
                value.lease_id,
                Boundary.DATAHUB_PUBLICATION,
                expected_lease_hash=value.lease_hash,
                approval_hash=value.approval_hashes[0],
                expected_fencing_epoch=post.fencing_epoch,
                expected_policy_epoch=post.policy_epoch,
            )
        impact = self.runtime.result_impact(result.result_id)
        self.assertIsNotNone(impact)
        self.assertTrue(impact.stale)
        self.assertFalse(impact.publishable)

    def test_result_staleness_idempotency_rejects_changed_content(self) -> None:
        value = lease("lease-result-impact-idempotency", zone=True)
        self.issue(value)
        issued = self.runtime.lease_status(value.lease_id)
        post = self.runtime.enforce_boundary(
            value.lease_id,
            Boundary.POST_EXECUTION,
            expected_lease_hash=value.lease_hash,
            approval_hash=value.approval_hashes[0],
            expected_fencing_epoch=issued.fencing_epoch,
            expected_policy_epoch=issued.policy_epoch,
        )
        result = hashed(
            ResultCandidate,
            result_id="result-impact-idempotency",
            lease_id=value.lease_id,
            output_hash=digest("sealed aggregates"),
            plan_approval_hash=value.approval_hashes[0],
            created_at=NOW + timedelta(seconds=1),
        )
        self.runtime.register_result(result, post)
        change = event("event-result-impact-idempotency", epoch=2)
        self.runtime.assess_event(change)
        prior = self.runtime.result_impact(result.result_id)
        self.assertIsNotNone(prior)

        exact = self.runtime.mark_result_stale(
            result.result_id,
            change.event_id,
            reason=prior.reason,
            idempotency_key="result-impact:semantic-retry",
        )
        self.assertEqual(exact, prior)
        with self.assertRaisesRegex(IdempotencyConflict, "changed content"):
            self.runtime.mark_result_stale(
                result.result_id,
                change.event_id,
                reason="contradictory reason",
                idempotency_key="result-impact:changed-reason",
            )
        with self.assertRaisesRegex(IdempotencyConflict, "changed content"):
            self.runtime.mark_result_stale(
                "different-result",
                change.event_id,
                reason=prior.reason,
                idempotency_key=prior.idempotency_key,
            )
        with sqlite3.connect(self.db) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM result_impacts WHERE result_id = ?",
                (result.result_id,),
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_verified_replacement_supersedes_without_reviving_old_lease(self) -> None:
        old = lease("lease-old", zone=True)
        self.issue(old)
        change = event("event-repair", epoch=2, effect=ChangeEffect.REPAIRABLE_RESTRICTION)
        self.runtime.assess_event(change)
        replacement = lease("lease-new", zone=True, epoch=2, replacement_for=old.lease_id)
        self.issue(replacement, verified=True)
        pending = self.runtime.lease_status(old.lease_id)
        self.runtime.complete_revalidation(
            old.lease_id,
            change.event_id,
            RevalidationOutcome.SAFE_REPLACEMENT_VERIFIED,
            actor="repair-runtime",
            idempotency_key="repair:supersede",
            expected_fencing_epoch=pending.fencing_epoch,
            datahub_readback_verified=True,
            replacement_lease_id=replacement.lease_id,
        )
        self.assertEqual(self.runtime.lease_status(old.lease_id).state, LeaseState.SUPERSEDED)
        self.assertEqual(self.runtime.lease_status(replacement.lease_id).state, LeaseState.ACTIVE)
        self.issue(old)
        old_status = self.runtime.lease_status(old.lease_id)
        self.assertEqual(old_status.state, LeaseState.SUPERSEDED)
        with self.assertRaisesRegex(BoundaryDenied, "SUPERSEDED"):
            self.runtime.enforce_boundary(
                old.lease_id,
                Boundary.SOURCE_OPEN,
                expected_lease_hash=old.lease_hash,
                approval_hash=old.approval_hashes[0],
                expected_fencing_epoch=old_status.fencing_epoch,
                expected_policy_epoch=old_status.policy_epoch,
            )


if __name__ == "__main__":
    unittest.main()
