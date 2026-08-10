from __future__ import annotations

import io
import json
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from reglineage.demo_runner import _console_server, _display_path, run_demo
from reglineage.replay import CacheProvisionError


_CACHE_INFO = {
    "network_used": False,
    "source_rows": 2_964_606,
}


def _evidence(*, interrupted: bool = False) -> dict[str, object]:
    value: dict[str, object] = {
        "status": "PASS",
        "steps": [{"step": number} for number in range(1, 23)],
        "restoration": {"receipt_hash": "a" * 64, "snapshot_hash": "b" * 64},
    }
    if interrupted:
        value["capture_interrupted"] = True
    return value


class DemoRunnerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.cache = self.root / "cache"
        self.work = self.root / "run"
        self.evidence = self.work / "rehearsal.json"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_repository_paths_are_presented_without_the_private_prefix(self) -> None:
        self.assertEqual(
            _display_path(Path.cwd() / "var" / "demo-cache"),
            "var/demo-cache",
        )

    def test_refuses_unknown_nonempty_work_directory_without_deleting_it(self) -> None:
        self.work.mkdir()
        marker = self.work / "operator-file.txt"
        marker.write_text("preserve", encoding="utf-8")
        with patch(
            "reglineage.demo_runner.provision_cache",
            side_effect=AssertionError("provision should not run"),
        ), self.assertRaisesRegex(RuntimeError, "Refusing nonempty"):
            run_demo(
                cache_dir=self.cache,
                work_dir=self.work,
                evidence_path=self.evidence,
            )
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve")

    def test_offline_missing_cache_fails_before_rehearsal(self) -> None:
        with patch(
            "reglineage.demo_runner.provision_cache",
            side_effect=CacheProvisionError("Cache artifact is missing: pinned.parquet"),
        ), patch("reglineage.demo_runner.run_rehearsal") as rehearsal:
            with self.assertRaisesRegex(RuntimeError, "Offline demo cache is unavailable"):
                run_demo(
                    cache_dir=self.cache,
                    work_dir=self.work,
                    evidence_path=self.evidence,
                    offline=True,
                )
        rehearsal.assert_not_called()
        self.assertFalse(self.work.exists())

    def test_prepare_only_never_creates_work_or_starts_rehearsal(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output), patch(
            "reglineage.demo_runner.provision_cache",
            return_value={**_CACHE_INFO, "network_used": True},
        ), patch("reglineage.demo_runner.run_rehearsal") as rehearsal, patch(
            "reglineage.demo_runner._console_server"
        ) as server:
            status = run_demo(
                cache_dir=self.cache,
                work_dir=self.work,
                evidence_path=self.evidence,
                prepare_only=True,
            )
        self.assertEqual(status, 0)
        self.assertIn("NETWORK_FETCHED_AND_VERIFIED", output.getvalue())
        self.assertFalse(self.work.exists())
        rehearsal.assert_not_called()
        server.assert_not_called()

    def test_exact_live_service_is_used_only_inside_completed_callback(self) -> None:
        events: list[str] = []
        service = object()
        observer = Mock()

        @contextmanager
        def server(received, host, port):
            self.assertIs(received, service)
            self.assertEqual((host, port), ("127.0.0.1", 8000))
            events.append("server-start")
            try:
                yield
            finally:
                events.append("server-stop")

        def rehearse(**kwargs):
            events.append("rehearsal")
            self.assertIs(kwargs["step_observer"], observer)
            self.assertNotIn("server-start", events)
            kwargs["before_restore"](
                service, tuple({"step": number} for number in range(1, 23))
            )
            events.append("restoration")
            value = _evidence()
            Path(kwargs["evidence_path"]).write_text(
                json.dumps(value), encoding="utf-8"
            )
            return value

        output = io.StringIO()
        with redirect_stdout(output), patch(
            "reglineage.demo_runner.provision_cache", return_value=_CACHE_INFO
        ), patch("reglineage.demo_runner.run_rehearsal", side_effect=rehearse), patch(
            "reglineage.demo_runner._console_server", side_effect=server
        ), patch("builtins.input", return_value=""):
            status = run_demo(
                cache_dir=self.cache,
                work_dir=self.work,
                evidence_path=self.evidence,
                step_observer=observer,
            )
        self.assertEqual(status, 0)
        self.assertEqual(
            events,
            ["rehearsal", "server-start", "server-stop", "restoration"],
        )
        self.assertIn("http://127.0.0.1:8000/?demo=1", output.getvalue())
        self.assertIn(str(self.work), output.getvalue())
        self.assertIn(str(self.evidence), output.getvalue())

    def test_callback_failure_stops_server_before_restoration_handoff(self) -> None:
        events: list[str] = []

        @contextmanager
        def server(_service, _host, _port):
            events.append("server-start")
            try:
                yield
            finally:
                events.append("server-stop")

        def rehearse(**kwargs):
            try:
                kwargs["before_restore"](
                    object(),
                    tuple({"step": number} for number in range(1, 23)),
                )
            finally:
                events.append("restoration")

        with patch(
            "reglineage.demo_runner.provision_cache", return_value=_CACHE_INFO
        ), patch("reglineage.demo_runner.run_rehearsal", side_effect=rehearse), patch(
            "reglineage.demo_runner._console_server", side_effect=server
        ), patch("builtins.input", side_effect=RuntimeError("capture failed")):
            with self.assertRaisesRegex(RuntimeError, "capture failed"):
                run_demo(
                    cache_dir=self.cache,
                    work_dir=self.work,
                    evidence_path=self.evidence,
                )
        self.assertEqual(events, ["server-start", "server-stop", "restoration"])

    def test_ctrl_c_stops_server_then_restores_and_returns_130(self) -> None:
        events: list[str] = []

        @contextmanager
        def server(_service, _host, _port):
            events.append("server-start")
            try:
                yield
            finally:
                events.append("server-stop")

        def rehearse(**kwargs):
            try:
                kwargs["before_restore"](
                    object(),
                    tuple({"step": number} for number in range(1, 23)),
                )
            except KeyboardInterrupt:
                events.append("restoration")
                value = _evidence(interrupted=True)
                Path(kwargs["evidence_path"]).write_text(
                    json.dumps(value), encoding="utf-8"
                )
                events.append("evidence")
                raise

        output = io.StringIO()
        with redirect_stdout(output), patch(
            "reglineage.demo_runner.provision_cache", return_value=_CACHE_INFO
        ), patch("reglineage.demo_runner.run_rehearsal", side_effect=rehearse), patch(
            "reglineage.demo_runner._console_server", side_effect=server
        ), patch("builtins.input", side_effect=KeyboardInterrupt):
            status = run_demo(
                cache_dir=self.cache,
                work_dir=self.work,
                evidence_path=self.evidence,
            )
        self.assertEqual(status, 130)
        self.assertEqual(
            events,
            ["server-start", "server-stop", "restoration", "evidence"],
        )
        persisted = json.loads(self.evidence.read_text(encoding="utf-8"))
        self.assertTrue(persisted["capture_interrupted"])
        self.assertIn("restores governance, saves evidence", output.getvalue())
        self.assertIn("Governance restored · evidence saved", output.getvalue())

    def test_console_server_binds_exact_service_and_reaps_thread(self) -> None:
        service = object()
        stopped = threading.Event()

        class Server:
            def __init__(self, _config) -> None:
                self.started = False
                self.should_exit = False
                self.force_exit = False

            def run(self) -> None:
                self.started = True
                while not self.should_exit:
                    time.sleep(0.001)
                stopped.set()

        console = Mock()
        app = object()
        with patch("reglineage.demo_runner.NorthStarConsole", return_value=console) as build, patch(
            "reglineage.demo_runner.create_app", return_value=app
        ) as create, patch("reglineage.demo_runner.uvicorn.Config", return_value=object()), patch(
            "reglineage.demo_runner.uvicorn.Server", Server
        ):
            with _console_server(service, "127.0.0.1", 8000):
                self.assertFalse(stopped.is_set())
        self.assertTrue(stopped.is_set())
        build.assert_called_once_with(service, owns_service=False)
        create.assert_called_once_with(console=console)


if __name__ == "__main__":
    unittest.main()
