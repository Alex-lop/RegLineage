from __future__ import annotations

import io
import json
import os
import pty
import select
import subprocess
import sys
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import reglineage.cli as cli_module
from reglineage.canonical import canonical_sha256
from reglineage.cli import _require_live_loopback_write, _watch_taxi, main
from reglineage.composition import TaxiSlice
from reglineage.config import Settings
from reglineage.monitoring import AspectSnapshot, MonitoringConflict, PULOCATION_TARGET
from reglineage.replay import ZONE_TOOL_ID, ZONE_VERSION
from reglineage.runtime import LeaseState
from tests.replay.support import fixture_cache


NOW = datetime(2026, 8, 9, tzinfo=timezone.utc)
MUTATION_ID = "taxi-pulocation-borough-only"


class TaxiCLITest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = TemporaryDirectory()
        self.root = Path(self.temporary.name)
        _, info = fixture_cache(self.root)
        self.stage = str(info["stage_path"])
        self.run = self.root / "run"
        self.service = TaxiSlice(
            self.run, stage_path=self.stage, clock_started_at=NOW
        )
        self.service.replay.start(batch_size=500_000)
        self.service.poller.poll()
        plan = self.service.create_plan(
            ZONE_TOOL_ID,
            ZONE_VERSION,
            client_id="cli-watch",
            client_kind="integration-test",
            now=NOW,
        )
        request = self.service.request_plan_approval(
            plan, now=NOW + timedelta(milliseconds=1)
        )
        approval = self.service.records.approve(
            request.request_id,
            reviewer="cli-plan-reviewer",
            rationale="Approve exact CLI watcher lease.",
            now=NOW + timedelta(milliseconds=2),
        )
        self.zone = self.service.issue_plan_lease(
            plan,
            approval,
            lease_id="lease:zone:cli-watch",
            now=NOW + timedelta(milliseconds=3),
        )

    def tearDown(self) -> None:
        if self.service is not None:
            self.service.close()
        self.temporary.cleanup()

    def _inject(self) -> None:
        self.service.mutator.inject_borough_only(
            MUTATION_ID,
            actor="submitted-operator-label",
            now=NOW + timedelta(seconds=1),
        )

    @staticmethod
    def _records(output: str) -> tuple[dict[str, object], ...]:
        return tuple(json.loads(line) for line in output.splitlines() if line.strip())

    def _environment(self) -> dict[str, str]:
        environment = dict(os.environ)
        environment.update(
            REGLINEAGE_TAXI_ROOT=str(self.run),
            REGLINEAGE_TAXI_STAGE_PATH=self.stage,
            REGLINEAGE_DATAHUB_MODE="synthetic",
        )
        return environment

    def test_watch_emits_readiness_then_new_observed_delivered_bound_event(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output), patch(
            "reglineage.cli.time.sleep", side_effect=lambda _: self._inject()
        ):
            status = _watch_taxi(self.service, interval=0.01, max_polls=2)
        records = self._records(output.getvalue())
        self.assertEqual(status, 0)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["record_type"], "BASELINE_READY")
        self.assertTrue(records[0]["readiness"])
        self.assertIsNone(records[0]["terminal_state"])
        self.assertEqual(records[1]["terminal_state"], "OBSERVED_DELIVERED_BOUND")
        self.assertEqual(records[1]["event_truth_label"], "INJECTED")
        self.assertEqual(records[1]["event_source"], "datahub-complete-snapshot-poll")
        self.assertTrue(records[1]["delivered"])
        event_id = str(records[1]["event_id"])
        self.assertEqual(self.service.monitoring.mutation_event(MUTATION_ID), event_id)
        self.assertEqual(
            self.service.runtime.lease_status(self.zone.lease_id).state,
            LeaseState.PENDING_REVALIDATION,
        )

    def test_watch_does_not_lose_event_between_flushed_readiness_and_next_poll(self) -> None:
        output = io.StringIO()
        emit = cli_module._print_record

        def inject_after_readiness(record) -> None:
            emit(record)
            if record["record_type"] == "BASELINE_READY":
                self._inject()
                self.service.poller.poll_and_assess(self.service.runtime)

        with redirect_stdout(output), patch(
            "reglineage.cli._print_record", side_effect=inject_after_readiness
        ), patch("reglineage.cli.time.sleep", return_value=None):
            status = _watch_taxi(self.service, interval=0.01, max_polls=2)

        records = self._records(output.getvalue())
        self.assertEqual(status, 0)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["record_type"], "BASELINE_READY")
        self.assertEqual(records[1]["terminal_state"], "OBSERVED_DELIVERED_BOUND")
        self.assertEqual(records[1]["disposition"], "CHANGED_RELEVANT")
        self.assertEqual(records[1]["event_source"], "datahub-complete-snapshot-poll")
        self.assertEqual(records[1]["event_effect"], "REPAIRABLE_RESTRICTION")
        self.assertEqual(records[1]["event_truth_label"], "INJECTED")
        self.assertTrue(records[1]["delivered"])
        event_id = str(records[1]["event_id"])
        self.assertEqual(self.service.monitoring.mutation_event(MUTATION_ID), event_id)
        observation = next(
            item
            for item in self.service.monitoring.observations(
                PULOCATION_TARGET.stream_id
            )
            if item.event_id == event_id
        )
        self.assertEqual(records[1]["observation_id"], observation.observation_id)
        self.assertEqual(records[1]["observation_hash"], observation.observation_hash)
        self.assertEqual(
            records[1]["current_snapshot_hash"], observation.current_snapshot_hash
        )
        self.assertEqual(
            self.service.monitoring.observations(PULOCATION_TARGET.stream_id)[-1].disposition.value,
            "UNCHANGED",
        )

    def test_watch_timeout_and_nonpositive_arguments_are_distinct(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output), patch("reglineage.cli.time.sleep", return_value=None):
            self.assertEqual(_watch_taxi(self.service, interval=0.01, max_polls=2), 3)
        records = self._records(output.getvalue())
        self.assertEqual(records[-1]["terminal_state"], "BOUNDED_TIMEOUT")
        with patch.dict(os.environ, self._environment(), clear=True):
            for interval in ("0", "nan", "inf"):
                with self.subTest(interval=interval), self.assertRaises(
                    SystemExit
                ) as caught:
                    main(
                        (
                            "taxi-watcher",
                            "watch",
                            "--interval",
                            interval,
                            "--max-polls",
                            "1",
                        )
                )
                self.assertEqual(caught.exception.code, 2)

    def test_watch_presentation_is_opt_in_plain_text_with_timeout_recovery(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output), patch("reglineage.cli.time.sleep", return_value=None):
            status = _watch_taxi(
                self.service,
                interval=0.01,
                max_polls=2,
                present=True,
                no_color=True,
            )
        rendered = output.getvalue()
        self.assertEqual(status, 3)
        self.assertIn("[READY]", rendered)
        self.assertIn("[TIMEOUT]", rendered)
        self.assertIn("exit 3", rendered)
        self.assertIn("taxi-watcher watch --interval 0.01 --max-polls 2 --present", rendered)
        self.assertNotIn("\x1b", rendered)
        with self.assertRaises(json.JSONDecodeError):
            json.loads(rendered.splitlines()[0])

    def test_watch_interruption_uses_conventional_status(self) -> None:
        with patch.object(
            self.service.poller, "poll_and_assess", side_effect=KeyboardInterrupt
        ):
            self.assertEqual(_watch_taxi(self.service, interval=0.01, max_polls=2), 130)

    def test_live_injection_guard_requires_loopback_and_explicit_enablement(self) -> None:
        with self.assertRaises(RuntimeError):
            _require_live_loopback_write(
                Settings(
                    datahub_mode="live",
                    datahub_gms_url="https://datahub.example",
                    live_demo_mutations_enabled=True,
                ),
                "Governance injection",
            )
        with self.assertRaises(RuntimeError):
            _require_live_loopback_write(
                Settings(
                    datahub_mode="live",
                    datahub_gms_url="http://localhost:8080",
                    live_demo_mutations_enabled=False,
                ),
                "Governance injection",
            )
        _require_live_loopback_write(
            Settings(
                datahub_mode="live",
                datahub_gms_url="http://127.0.0.1:8080",
                live_demo_mutations_enabled=True,
            ),
            "Governance injection",
        )

    def test_prechanged_root_is_not_ready_and_poll_one_never_succeeds(self) -> None:
        self._inject()
        output = io.StringIO()
        with redirect_stdout(output):
            status = _watch_taxi(self.service, interval=0.01, max_polls=3)
        records = self._records(output.getvalue())
        self.assertEqual(status, 3)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["record_type"], "BASELINE_NOT_READY")
        self.assertFalse(records[0]["readiness"])
        self.assertEqual(records[0]["disposition"], "CHANGED_RELEVANT")

    def test_irrelevant_poll_is_emitted_and_does_not_stop_watch(self) -> None:
        sleeps = 0

        def advance(_: float) -> None:
            nonlocal sleeps
            sleeps += 1
            if sleeps == 1:
                current = self.service.datahub.read_governance_snapshot(PULOCATION_TARGET)
                aspects = tuple(
                    AspectSnapshot(
                        name=item.name,
                        payload_json=(
                            '{"owners":["urn:li:corpuser:advanced"]}'
                            if item.name == "ownership"
                            else item.payload_json
                        ),
                        fingerprint=(
                            canonical_sha256(
                                {"owners": ["urn:li:corpuser:advanced"]}
                            )
                            if item.name == "ownership"
                            else item.fingerprint
                        ),
                    )
                    for item in current.aspects
                )
                self.service.datahub.replace_governance_aspects(
                    PULOCATION_TARGET,
                    aspects,
                    expected_snapshot_hash=current.snapshot_hash,
                    allowed_processing_modes=("ALLOW_RAW",),
                )
            else:
                self._inject()

        output = io.StringIO()
        with redirect_stdout(output), patch(
            "reglineage.cli.time.sleep", side_effect=advance
        ):
            status = _watch_taxi(self.service, interval=0.01, max_polls=3)
        records = self._records(output.getvalue())
        self.assertEqual(status, 0)
        self.assertEqual([item["disposition"] for item in records], ["UNCHANGED", "CHANGED_IRRELEVANT", "CHANGED_RELEVANT"])
        self.assertIsNone(records[1]["event_id"])

    def test_in_memory_delivery_claim_without_durable_marker_cannot_succeed(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output), patch(
            "reglineage.cli.time.sleep", side_effect=lambda _: self._inject()
        ), patch.object(self.service.monitoring, "mark_event_delivered", return_value=True):
            status = _watch_taxi(self.service, interval=0.01, max_polls=2)
        records = self._records(output.getvalue())
        self.assertEqual(status, 3)
        self.assertFalse(records[-1]["delivered"])
        self.assertEqual(records[-1]["terminal_state"], "BOUNDED_TIMEOUT")

    def test_observation_binding_failure_is_structured_and_distinct(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output), patch(
            "reglineage.cli.time.sleep", side_effect=lambda _: self._inject()
        ), patch.object(
            self.service.mutator,
            "bind_observation",
            side_effect=MonitoringConflict("substituted durable observation"),
        ):
            status = _watch_taxi(self.service, interval=0.01, max_polls=2)
        record = self._records(output.getvalue())[-1]
        self.assertEqual(status, 4)
        self.assertEqual(record["terminal_state"], "OBSERVATION_BIND_FAILED")
        self.assertEqual(record["binding_error"], "MonitoringConflict")
        self.assertNotIn("substituted durable observation", output.getvalue())

    def test_taxi_inject_requires_actor_and_interactive_tty(self) -> None:
        with self.assertRaises(SystemExit) as missing_actor:
            main(("taxi-inject",))
        self.assertEqual(missing_actor.exception.code, 2)
        with patch.dict(os.environ, self._environment(), clear=True), patch(
            "sys.stdin.isatty", return_value=False
        ):
            with self.assertRaisesRegex(PermissionError, "interactive TTY"):
                main(("taxi-inject", "--actor", "submitted-operator-label"))

    def test_separate_processes_ready_inject_and_persist_delivered_history(self) -> None:
        self.service.close()
        self.service = None
        environment = self._environment()
        watcher = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "reglineage",
                "taxi-watcher",
                "watch",
                "--interval",
                "0.05",
                "--max-polls",
                "40",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=environment,
        )
        assert watcher.stdout is not None
        ready_line = watcher.stdout.readline()
        if not ready_line:
            _, stderr = watcher.communicate(timeout=5)
            self.fail(f"watcher exited before readiness: {stderr}")
        ready = json.loads(ready_line)
        self.assertEqual(ready["record_type"], "BASELINE_READY")

        master, slave = pty.openpty()
        injector = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "reglineage",
                "taxi-inject",
                "--actor",
                "submitted-operator-label",
            ],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=environment,
            close_fds=True,
        )
        os.close(slave)
        os.write(master, f"INJECT GOVERNANCE {MUTATION_ID}\n".encode())
        injector_output = bytearray()
        deadline = time.monotonic() + 15
        while injector.poll() is None and time.monotonic() < deadline:
            readable, _, _ = select.select((master,), (), (), 0.1)
            if readable:
                try:
                    injector_output.extend(os.read(master, 4096))
                except OSError:
                    break
        injector.wait(timeout=5)
        try:
            while chunk := os.read(master, 4096):
                injector_output.extend(chunk)
        except OSError:
            pass
        finally:
            os.close(master)
        self.assertEqual(injector.returncode, 0, injector_output.decode(errors="replace"))
        injector_text = injector_output.decode(errors="replace")
        payload = json.loads(
            injector_text[injector_text.index("{") : injector_text.rindex("}") + 1]
        )
        self.assertEqual(
            set(payload),
            {
                "mutation_id",
                "mutation_hash",
                "target_identity",
                "injected_snapshot_hash",
                "actor_attribution",
                "truth_label",
                "injected_at",
                "identity_authenticated",
            },
        )
        self.assertEqual(payload["actor_attribution"], "submitted-operator-label")
        self.assertFalse(payload["identity_authenticated"])
        self.assertNotIn("previous_snapshot", injector_text)

        remaining_stdout, stderr = watcher.communicate(timeout=15)
        self.assertEqual(watcher.returncode, 0, stderr)
        records = (ready,) + self._records(remaining_stdout)
        terminal = records[-1]
        self.assertEqual(terminal["terminal_state"], "OBSERVED_DELIVERED_BOUND")

        reopened = TaxiSlice(self.run, stage_path=self.stage, clock_started_at=NOW)
        try:
            event_id = str(terminal["event_id"])
            self.assertTrue(reopened.monitoring.event_delivered(event_id))
            self.assertEqual(reopened.monitoring.mutation_event(MUTATION_ID), event_id)
            self.assertIn(
                (event_id, True),
                tuple((item.event_id, delivered) for item, delivered in reopened.monitoring.events()),
            )
        finally:
            reopened.close()


if __name__ == "__main__":
    unittest.main()
