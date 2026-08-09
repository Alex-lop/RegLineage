from __future__ import annotations

import shutil
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import duckdb

from reglineage.replay import (
    CacheProvisionError,
    ReplayError,
    ReplayState,
    TaxiReplay,
    provision_cache,
)
from reglineage.replay.store import coordinated
from tests.replay.support import FIXTURES, fixture_cache


class ProvisionAndReplayTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_offline_provision_projects_inside_duckdb_without_network(self) -> None:
        cache = self.root / "cache"
        raw = cache / "raw"
        raw.mkdir(parents=True)
        for name in (
            "yellow_tripdata_2024-01.fixture.csv",
            "taxi_zone_lookup.fixture.csv",
        ):
            shutil.copy2(FIXTURES / name, raw / name)
        with patch("urllib.request.urlopen", side_effect=AssertionError("network called")):
            result = provision_cache(
                cache,
                offline=True,
                manifest_path=FIXTURES / "fixture_manifest.json",
            )
        self.assertEqual(result["truth_label"], "HISTORICAL")
        self.assertEqual(result["source_rows"], 35)
        self.assertEqual(len(result["stage_content_hash"]), 64)
        repeated = provision_cache(
            cache,
            offline=True,
            manifest_path=FIXTURES / "fixture_manifest.json",
        )
        self.assertEqual(result["stage_content_hash"], repeated["stage_content_hash"])
        connection = duckdb.connect(str(result["stage_path"]), read_only=True)
        try:
            columns = tuple(
                str(row[1])
                for row in connection.execute(
                    "PRAGMA table_info('taxi_trips_stage')"
                ).fetchall()
            )
        finally:
            connection.close()
        self.assertEqual(
            columns,
            (
                "replay_sequence",
                "source_record_id",
                "pickup_at",
                "PULocationID",
                "total_amount",
            ),
        )
        self.assertNotIn("VendorID", columns)
        self.assertNotIn("passenger_count", columns)

    def test_offline_checksum_mismatch_fails_without_fallback(self) -> None:
        cache = self.root / "cache"
        raw = cache / "raw"
        raw.mkdir(parents=True)
        for name in (
            "yellow_tripdata_2024-01.fixture.csv",
            "taxi_zone_lookup.fixture.csv",
        ):
            shutil.copy2(FIXTURES / name, raw / name)
        (raw / "yellow_tripdata_2024-01.fixture.csv").write_text(
            "corrupt", encoding="utf-8"
        )
        with patch("urllib.request.urlopen", side_effect=AssertionError("network called")):
            with self.assertRaises(CacheProvisionError):
                provision_cache(
                    cache,
                    offline=True,
                    manifest_path=FIXTURES / "fixture_manifest.json",
                )

    def test_offline_provision_atomically_rebuilds_a_tampered_stage(self) -> None:
        cache, info = fixture_cache(self.root)
        stage = Path(str(info["stage_path"]))
        connection = duckdb.connect(str(stage))
        try:
            original = connection.execute(
                "SELECT total_amount FROM taxi_trips_stage "
                "WHERE source_record_id = 2712"
            ).fetchone()[0]
            connection.execute(
                "UPDATE taxi_trips_stage SET total_amount = 999999 "
                "WHERE source_record_id = 2712"
            )
        finally:
            connection.close()

        rebuilt = provision_cache(
            cache,
            offline=True,
            manifest_path=FIXTURES / "fixture_manifest.json",
        )
        connection = duckdb.connect(str(rebuilt["stage_path"]), read_only=True)
        try:
            restored = connection.execute(
                "SELECT total_amount FROM taxi_trips_stage "
                "WHERE source_record_id = 2712"
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(restored, original)
        self.assertEqual(rebuilt["stage_content_hash"], info["stage_content_hash"])

    def test_replay_recomputes_and_rejects_tampered_stage_content(self) -> None:
        _, info = fixture_cache(self.root)
        stage = Path(str(info["stage_path"]))
        connection = duckdb.connect(str(stage))
        try:
            connection.execute(
                "UPDATE taxi_trips_stage SET total_amount = 999999 "
                "WHERE source_record_id = 2712"
            )
        finally:
            connection.close()
        with self.assertRaisesRegex(ReplayError, "content hash"):
            TaxiReplay(self.root / "tampered.duckdb", stage)

    def test_replay_restart_pause_resume_reset_and_batch_hashes_are_deterministic(self) -> None:
        _, info = fixture_cache(self.root)
        first_path = self.root / "first.duckdb"
        replay = TaxiReplay(first_path, info["stage_path"])
        first = replay.start(batch_size=7, max_batches=1)
        self.assertEqual(first.state, ReplayState.RUNNING)
        self.assertEqual(replay.pause().state, ReplayState.PAUSED)

        restarted = TaxiReplay(first_path, info["stage_path"])
        complete = restarted.resume(batch_size=7)
        self.assertEqual(complete.state, ReplayState.COMPLETE)
        self.assertEqual(complete.replayed_row_count, 35)
        first_hashes = tuple(batch.batch_hash for batch in restarted.batches())
        self.assertTrue(all(batch.truth_label.value == "LIVE_REPLAYED" for batch in restarted.batches()))

        second = TaxiReplay(self.root / "second.duckdb", info["stage_path"])
        second.start(batch_size=7)
        self.assertEqual(first_hashes, tuple(batch.batch_hash for batch in second.batches()))
        self.assertEqual(second.start(batch_size=7).replayed_row_count, 35)

        reset = restarted.reset()
        self.assertEqual(reset.state, ReplayState.READY)
        self.assertEqual(reset.replayed_row_count, 0)
        restarted.start(batch_size=7)
        self.assertEqual(
            first_hashes,
            tuple(batch.batch_hash for batch in restarted.batches()),
        )

    def test_replay_restart_refuses_a_different_lookup_or_stage_binding(self) -> None:
        _, info = fixture_cache(self.root)
        replay_path = self.root / "replay.duckdb"
        TaxiReplay(replay_path, info["stage_path"])

        changed_stage = self.root / "changed-stage.duckdb"
        shutil.copy2(Path(str(info["stage_path"])), changed_stage)
        connection = duckdb.connect(str(changed_stage))
        try:
            connection.execute(
                "UPDATE taxi_zones_stage SET Borough = 'Changed' WHERE LocationID = 161"
            )
            connection.execute(
                "UPDATE cache_metadata SET zones_sha256 = ?, stage_content_hash = ? "
                "WHERE singleton",
                ["1" * 64, "2" * 64],
            )
        finally:
            connection.close()

        with self.assertRaises(ReplayError):
            TaxiReplay(replay_path, changed_stage)

    def test_explicit_coordination_blocks_a_reader_while_writer_holds_database(self) -> None:
        _, info = fixture_cache(self.root)
        replay = TaxiReplay(self.root / "replay.duckdb", info["stage_path"])
        replay.start(batch_size=35)
        finished = threading.Event()

        def read_status() -> None:
            replay.status()
            finished.set()

        with coordinated(replay.db_path, write=True):
            thread = threading.Thread(target=read_status)
            thread.start()
            time.sleep(0.05)
            self.assertFalse(finished.is_set())
        thread.join(timeout=1)
        self.assertTrue(finished.is_set())

    def test_unbounded_start_can_be_paused_between_batches(self) -> None:
        _, info = fixture_cache(self.root)
        replay = TaxiReplay(self.root / "interruptible.duckdb", info["stage_path"])
        batch_committed = threading.Event()

        @contextmanager
        def delayed_coordination(path, *, write):
            with coordinated(path, write=write):
                yield
            if write and Path(path) == replay.db_path:
                batch_committed.set()
                time.sleep(0.02)

        with patch("reglineage.replay.replay.coordinated", delayed_coordination):
            thread = threading.Thread(target=replay.start, kwargs={"batch_size": 1})
            thread.start()
            self.assertTrue(batch_committed.wait(timeout=1))
            self.assertEqual(replay.pause().state, ReplayState.PAUSED)
            thread.join(timeout=1)
        self.assertFalse(thread.is_alive())
        self.assertLess(replay.status().replayed_row_count, 35)


if __name__ == "__main__":
    unittest.main()
