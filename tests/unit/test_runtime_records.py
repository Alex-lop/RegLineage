from __future__ import annotations

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from reglineage.runtime.models import (
    ChangeSet,
    CorrectionPublicationRequest,
    EvidenceChange,
    GovernanceSnapshot,
    with_runtime_hash,
)
from reglineage.runtime.store import RuntimeStore

DIGEST = "a" * 64
NOW = datetime(2026, 8, 9, tzinfo=timezone.utc)


def snapshot(*, snapshot_id: str = "snapshot:1", control: str = "ALLOW_TOKENIZED"):
    return with_runtime_hash(
        GovernanceSnapshot,
        snapshot_id=snapshot_id,
        analysis_id="analysis:1",
        policy_evidence_hash=DIGEST,
        policy_resolution_set_fingerprint="b" * 64,
        metadata_snapshot_hashes=(("asset#field", "c" * 64),),
        source_snapshot_hashes=(("asset", "d" * 64),),
        target="asset#field",
        policy_properties_hash="e" * 64,
        field_property_mode="structured",
        control_value=(control,),
        observed_at=NOW,
    )


def publication_request(marker: str, *, key: str = "correction-key"):
    return with_runtime_hash(
        CorrectionPublicationRequest,
        request_id=f"request:{marker}",
        analysis_id="analysis:1",
        idempotency_key=key,
        application_hash=marker * 64,
        capability_hash="b" * 64,
        governance_snapshot_hash="c" * 64,
        payload_hash="d" * 64,
        requested_at=NOW,
    )


class RuntimeRecordsTest(unittest.TestCase):
    def test_records_are_hash_bound_insert_only_and_restart_safe(self) -> None:
        value = snapshot()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "runtime.db"
            store = RuntimeStore(path)
            self.assertEqual(store.append(value), value.snapshot_hash)
            self.assertEqual(store.append(value), value.snapshot_hash)
            self.assertEqual(len(store.list(GovernanceSnapshot)), 1)
            store.append_audit(
                analysis_id=value.analysis_id,
                event_type="SNAPSHOT_OBSERVED",
                record_hash=value.snapshot_hash,
                occurred_at=value.observed_at,
            )
            self.assertFalse(hasattr(store, "update"))
            self.assertFalse(hasattr(store, "delete"))
            store.close()

            reopened = RuntimeStore(path)
            self.assertEqual(
                reopened.get(GovernanceSnapshot, value.snapshot_hash), value
            )
            self.assertEqual(len(reopened.list_audit(value.analysis_id)), 1)
            reopened.close()

        with self.assertRaisesRegex(ValueError, "canonical content"):
            replace(value, control_value=("DENY",))

    def test_store_rejects_unknown_fields_duplicate_ids_and_column_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = RuntimeStore(Path(directory) / "runtime.db")
            value = snapshot()
            store.append(value)
            with self.assertRaisesRegex(ValueError, "identity conflicts"):
                store.append(snapshot(control="DENY"))

            payload = json.loads(store._conn.execute(  # noqa: SLF001
                "SELECT payload_json FROM runtime_records"
            ).fetchone()[0])
            payload["unknown"] = True
            store._conn.execute(  # noqa: SLF001
                "UPDATE runtime_records SET payload_json = ?", (json.dumps(payload),)
            )
            store._conn.commit()  # noqa: SLF001
            with self.assertRaisesRegex(ValueError, "fields do not match"):
                store.get(GovernanceSnapshot, value.snapshot_hash)

            store._conn.execute(  # noqa: SLF001
                "UPDATE runtime_records SET payload_json = ?",
                (json.dumps({key: val for key, val in payload.items() if key != "unknown"}),),
            )
            store._conn.commit()  # noqa: SLF001
            store._conn.execute(  # noqa: SLF001
                "UPDATE runtime_records SET analysis_id = ?",
                ("analysis:other",),
            )
            store._conn.commit()  # noqa: SLF001
            with self.assertRaisesRegex(ValueError, "analysis column changed"):
                store.get(GovernanceSnapshot, value.snapshot_hash)
            with self.assertRaisesRegex(ValueError, "analysis column changed"):
                store.list(GovernanceSnapshot, value.analysis_id)
            store._conn.execute(  # noqa: SLF001
                "UPDATE runtime_records SET analysis_id = ?",
                (value.analysis_id,),
            )
            store._conn.commit()  # noqa: SLF001
            event = store.append_audit(
                analysis_id=value.analysis_id,
                event_type="SNAPSHOT_OBSERVED",
                record_hash=value.snapshot_hash,
                occurred_at=NOW,
            )
            store._conn.execute(  # noqa: SLF001
                "UPDATE runtime_audit SET event_type = ? WHERE event_id = ?",
                ("TAMPERED", event.event_id),
            )
            store._conn.commit()  # noqa: SLF001
            with self.assertRaisesRegex(ValueError, "columns do not match"):
                store.list_audit(value.analysis_id)

            request = with_runtime_hash(
                CorrectionPublicationRequest,
                request_id="request:1",
                analysis_id=value.analysis_id,
                idempotency_key="correction-1",
                application_hash=DIGEST,
                capability_hash="b" * 64,
                governance_snapshot_hash="c" * 64,
                payload_hash="d" * 64,
                requested_at=NOW,
            )
            store.claim_correction_request(
                request, event_type="REQUESTED", occurred_at=NOW
            )
            store._conn.execute(  # noqa: SLF001
                "UPDATE correction_idempotency_claims SET idempotency_key = ?",
                ("correction-other",),
            )
            store._conn.commit()  # noqa: SLF001
            with self.assertRaisesRegex(ValueError, "claim changed"):
                store.request_for_idempotency_key("correction-other")
            store.close()

    def test_empty_operation_boundary_and_atomic_record_audit_fail_closed(self) -> None:
        with self.assertRaisesRegex(ValueError, "cannot be empty"):
            with_runtime_hash(
                ChangeSet,
                change_set_id="change:1",
                analysis_id="analysis:1",
                capability_hash=DIGEST,
                before_snapshot_hash="b" * 64,
                after_snapshot_hash="c" * 64,
                changes=(EvidenceChange("SOURCE", "asset", DIGEST, "d" * 64),),
                affected_operations=(),
                source_telemetry_delta=(),
                detected_at=NOW,
            )
        with tempfile.TemporaryDirectory() as directory:
            store = RuntimeStore(Path(directory) / "runtime.db")
            value = snapshot()
            with self.assertRaises(ValueError):
                store.append_with_audit(value, event_type="", occurred_at=NOW)
            with self.assertRaises(KeyError):
                store.get(GovernanceSnapshot, value.snapshot_hash)
            with self.assertRaisesRegex(ValueError, "does not exist"):
                store.append_audit(
                    analysis_id=value.analysis_id,
                    event_type="MISSING",
                    record_hash=DIGEST,
                    occurred_at=NOW,
                )
            with self.assertRaisesRegex(ValueError, "analysis does not match"):
                store.append_audit(
                    analysis_id="analysis:other",
                    event_type="WRONG_ANALYSIS",
                    record_hash=store.append(value),
                    occurred_at=NOW,
                )
            store.close()

    def test_concurrent_audit_appends_keep_one_chain(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "runtime.db"
            seed = RuntimeStore(path)
            value = snapshot()
            seed.append(value)
            seed.close()

            def append_many(worker: int) -> None:
                store = RuntimeStore(path)
                try:
                    for index in range(20):
                        store.append_audit(
                            analysis_id=value.analysis_id,
                            event_type=f"WORKER_{worker}_{index}",
                            record_hash=value.snapshot_hash,
                            occurred_at=NOW,
                        )
                finally:
                    store.close()

            with ThreadPoolExecutor(max_workers=2) as executor:
                tuple(executor.map(append_many, range(2)))

            reopened = RuntimeStore(path)
            self.assertEqual(len(reopened.list_audit(value.analysis_id)), 40)
            reopened.close()

    def test_correction_idempotency_claim_is_unique_across_connections(self) -> None:
        with self.assertRaisesRegex(ValueError, "opaque safe token"):
            publication_request("b", key="person@example.test /private")

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "runtime.db"
            RuntimeStore(path).close()

            def claim(marker: str) -> str:
                store = RuntimeStore(path)
                request = publication_request(marker)
                claimed = store.claim_correction_request(
                    request,
                    event_type="RUNTIME_CORRECTION_PUBLICATION_REQUESTED",
                    occurred_at=NOW,
                )
                store.close()
                return claimed.request_hash

            with ThreadPoolExecutor(max_workers=2) as executor:
                hashes = tuple(executor.map(claim, ("b", "c")))

            self.assertEqual(len(set(hashes)), 1)
            reopened = RuntimeStore(path)
            request = reopened.request_for_idempotency_key("correction-key")
            self.assertIsNotNone(request)
            self.assertEqual(request.request_hash, hashes[0])
            self.assertEqual(len(reopened.list(CorrectionPublicationRequest)), 1)
            self.assertEqual(len(reopened.list_audit("analysis:1")), 1)
            reopened.close()


if __name__ == "__main__":
    unittest.main()
