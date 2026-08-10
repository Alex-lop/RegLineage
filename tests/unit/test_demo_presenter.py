from __future__ import annotations

import unittest

from reglineage.demo_presenter import (
    render_rehearsal_footer,
    render_rehearsal_header,
    render_rehearsal_step,
    render_watcher_record,
    shorten_identifier,
)


HASH = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"


def step_records() -> dict[int, dict[str, object]]:
    common = {number: {"step": number, "status": "PROVEN"} for number in range(1, 23)}
    common[1].update(
        mode="LOCAL_LIVE_REPLAY",
        readiness="BASELINE_READY",
        watermark=HASH,
        baseline_observation_id="observation:baseline:0123456789abcdef",
    )
    common[2].update(
        tool_count=21, evidence_mode="CLIENT_NEUTRAL_IN_PROCESS_PROTOCOL_TEST"
    )
    common[3]["plan_hash"] = HASH
    common[4].update(
        approval_hash=HASH,
        channel="HUMAN_CLI",
        approval_process="SEPARATE_TAXI_APPROVE_CLI_PTY",
        approval_precedes_authorized_action=True,
    )
    common[5]["result_hash"] = HASH
    common[6].update(
        approval_hash=HASH,
        channel="HUMAN_CLI",
        approval_precedes_authorized_action=True,
    )
    common[7]["release_hash"] = HASH
    common[8].update(
        evidence_mode="INJECTED_GOVERNANCE_EVENT", mutation_hash=HASH
    )
    common[9].update(
        states=("ACTIVE", "PENDING_REVALIDATION"),
        event_id="evt:taxi:0123456789abcdef",
        observation_id="obs:taxi:0123456789abcdef",
        event_effect="REPAIRABLE_RESTRICTION",
        event_source="datahub-complete-snapshot-poll",
        event_truth_label="INJECTED",
        observation_truth_label="OBSERVED",
        event_delivered=True,
    )
    common[10].update(
        affected_state="SUSPENDED", overall_state="ACTIVE", fallback_release_hash=HASH
    )
    common[11].update(proposal_hash=HASH, ddl_hash=HASH[::-1])
    common[12].update(
        repair_approval_hash=HASH,
        channel="HUMAN_CLI",
        approval_precedes_authorized_action=True,
    )
    common[13].update(candidate_status="QUARANTINED", validation_hash=HASH)
    common[14]["candidate_manifest_hash"] = HASH
    common[15].update(
        publication_approval_hash=HASH,
        manifest_hash=HASH[::-1],
        channel="HUMAN_CLI",
        approval_precedes_authorized_action=True,
    )
    common[16].update(
        publication_evidence_hash=HASH,
        fresh_readback_hash=HASH[::-1],
        readback_status="VERIFIED",
    )
    common[17].update(
        replacement_state="ACTIVE",
        old_state="SUPERSEDED",
        replacement_lease_hash=HASH,
    )
    common[18].update(
        evidence_mode="CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST",
        discovered=(
            {
                "tool_id": "taxi_revenue_overall_v1",
                "version": "v1",
                "lifecycle": "ACTIVE",
                "manifest_hash": HASH,
            },
            {
                "tool_id": "taxi_revenue_by_pickup_borough_v2",
                "version": "v2",
                "lifecycle": "ACTIVE",
            },
        ),
    )
    common[19]["plan_hash"] = HASH
    common[20].update(
        plan_approval_hash=HASH,
        approval_process="SEPARATE_TAXI_APPROVE_CLI_PTY",
        approval_precedes_authorized_action=True,
    )
    common[21].update(
        result_hash=HASH,
        result_approval_hash=HASH[::-1],
        approval_precedes_authorized_action=True,
    )
    common[22].update(
        release_hash=HASH,
        aggregate=(("borough", "Bronx"), ("borough", "Queens")),
        evidence_mode="CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST",
    )
    return common


class DemoPresenterTest(unittest.TestCase):
    def render_step(self, value: dict[str, object], **options: object) -> str:
        return render_rehearsal_step(
            value,
            presentation=bool(options.get("presentation", True)),
            is_tty=bool(options.get("is_tty", False)),
            no_color=bool(options.get("no_color", False)),
            environ=options.get("environ", {}),  # type: ignore[arg-type]
        )

    def test_all_22_real_step_mappings_use_record_values(self) -> None:
        expected = {
            1: ("REPLAY BASELINE", "LOCAL_LIVE_REPLAY"),
            2: ("MCP SURFACE", "21 registered tools"),
            3: ("PLAN CREATED", "plan 0123456789…abcdef"),
            4: ("PLAN APPROVAL", "HUMAN_CLI"),
            5: ("RESULT SEALED", "result 0123456789…abcdef"),
            6: ("RESULT APPROVAL", "preceded action"),
            7: ("RESULT RELEASED", "release 0123456789…abcdef"),
            8: ("GOVERNANCE CHANGED", "INJECTED governance event"),
            9: ("REVALIDATION", "ACTIVE → PENDING_REVALIDATION"),
            10: ("TARGETED STOP", "affected SUSPENDED"),
            11: ("FIXED REPAIR", "DDL fedcba9876…543210"),
            12: ("REPAIR APPROVAL", "HUMAN_CLI"),
            13: ("PHYSICAL CANDIDATE", "QUARANTINED"),
            14: ("CANDIDATE MANIFEST", "manifest 0123456789…abcdef"),
            15: ("PUBLICATION APPROVAL", "preceded action"),
            16: ("DATAHUB READBACK", "VERIFIED"),
            17: ("REPLACEMENT", "old lease SUPERSEDED"),
            18: ("FRESH PROCESS", "client-neutral STDIO protocol"),
            19: ("FRESH PLAN", "plan 0123456789…abcdef"),
            20: ("FRESH PLAN APPROVAL", "separate CLI/PTY"),
            21: ("FRESH RESULT", "approval fedcba9876…543210"),
            22: ("FRESH RELEASE", "2 aggregate groups"),
        }
        for number, record in step_records().items():
            with self.subTest(step=number):
                rendered = self.render_step(record)
                self.assertIn(f"[{number:02d}/22]", rendered)
                self.assertIn(expected[number][0], rendered)
                self.assertIn(expected[number][1], rendered)
                self.assertIn("PROVEN", rendered)
                self.assertNotIn("\x1b", rendered)
                self.assertLessEqual(len(rendered), 129)

    def test_every_mapping_handles_missing_optional_values(self) -> None:
        for number in range(1, 23):
            with self.subTest(step=number):
                rendered = self.render_step({"step": number, "status": "PROVEN"})
                self.assertIn("NOT_AVAILABLE", rendered)
                self.assertNotIn("None", rendered)
        with self.assertRaisesRegex(ValueError, "1 through 22"):
            self.render_step({"step": 23})

    def test_success_footer_requires_all_22_proven_steps(self) -> None:
        steps = tuple(step_records().values())
        success = render_rehearsal_footer(
            {"status": "PASS", "steps": steps, "evidence_hash": HASH},
            presentation=True,
            is_tty=False,
            environ={},
        )
        self.assertIn("DEMO PROOF COMPLETE", success)
        self.assertIn("22/22 PROVEN", success)
        self.assertIn(
            "Fix the incident once. Every agent inherits the verified resolution.",
            success,
        )

        failed = render_rehearsal_footer(
            {
                "status": "PASS",
                "steps": steps[:-1],
                "error_type": "RuntimeError",
            },
            presentation=True,
            is_tty=False,
            environ={},
        )
        self.assertIn("DEMO PROOF FAILED", failed)
        self.assertIn("21/22 PROVEN", failed)
        self.assertNotIn("Every agent inherits", failed)

    def test_color_requires_every_gate_and_plain_mode_has_no_escapes(self) -> None:
        record = step_records()[13]
        disabled = (
            {"presentation": False, "is_tty": True, "environ": {}},
            {"presentation": True, "is_tty": False, "environ": {}},
            {
                "presentation": True,
                "is_tty": True,
                "no_color": True,
                "environ": {},
            },
            {
                "presentation": True,
                "is_tty": True,
                "environ": {"NO_COLOR": ""},
            },
        )
        for options in disabled:
            with self.subTest(options=options):
                self.assertNotIn("\x1b", self.render_step(record, **options))
        self.assertIn(
            "\x1b",
            self.render_step(record, presentation=True, is_tty=True, environ={}),
        )
        self.assertNotIn(
            "\x1b",
            render_rehearsal_header(
                presentation=False, is_tty=True, environ={}
            ),
        )

    def test_watcher_renders_baseline_unchanged_observed_bound_and_states(self) -> None:
        baseline = render_watcher_record(
            {
                "record_type": "BASELINE_READY",
                "readiness": True,
                "processing_modes": ("ALLOW_RAW",),
                "baseline_origin": "REUSED_CURRENT",
                "max_polls": 120,
            },
            presentation=True,
            is_tty=False,
            environ={},
        )
        self.assertIn("[READY]", baseline)
        self.assertIn("ALLOW_RAW", baseline)
        self.assertIn("bounded to 120 polls", baseline)

        unchanged = render_watcher_record(
            {
                "record_type": "POLL",
                "poll_number": 4,
                "disposition": "UNCHANGED",
            },
            presentation=True,
            is_tty=False,
            environ={},
        )
        self.assertIn("[POLL 04]", unchanged)
        self.assertIn("No relevant change", unchanged)

        observed = render_watcher_record(
            {
                "record_type": "POLL",
                "poll_number": 5,
                "event_id": "evt:0123456789abcdef012345",
                "event_effect": "REPAIRABLE_RESTRICTION",
                "event_source": "datahub-complete-snapshot-poll",
                "event_truth_label": "INJECTED",
                "observation_truth_label": "OBSERVED",
                "observation_id": "obs:0123456789abcdef012345",
                "delivered": True,
                "terminal_state": "OBSERVED_DELIVERED_BOUND",
                "affected_tools": ("taxi_revenue_by_pickup_zone_v1",),
                "capability_states": (
                    {
                        "lease_id": "lease:zone:0123456789abcdef",
                        "state": "PENDING_REVALIDATION",
                    },
                ),
                "unaffected_capability_states": (
                    {
                        "tool_id": "taxi_revenue_overall_v1",
                        "lease_id": "lease:overall:v1",
                        "state": "ACTIVE",
                    },
                ),
            },
            presentation=True,
            is_tty=False,
            environ={},
        )
        for expected in (
            "[OBSERVED]",
            "event truth INJECTED",
            "observation truth OBSERVED",
            "[BOUND]",
            "[PENDING]",
            "PENDING_REVALIDATION",
            "[ACTIVE]",
        ):
            self.assertIn(expected, observed)
        self.assertNotIn("SUSPENDED", observed)

    def test_watcher_timeout_and_interruption_never_claim_success(self) -> None:
        timeout = render_watcher_record(
            {
                "record_type": "POLL",
                "poll_number": 120,
                "disposition": "UNCHANGED",
                "terminal_state": "BOUNDED_TIMEOUT",
                "recovery_command": "uv run --locked python -m reglineage taxi-watcher watch --present",
            },
            presentation=True,
            is_tty=False,
            environ={},
        )
        self.assertIn("[TIMEOUT]", timeout)
        self.assertIn("within 120 polls", timeout)
        self.assertIn("exit 3: bounded timeout", timeout)
        self.assertIn("not success", timeout)
        self.assertIn("[RECOVER]", timeout)
        self.assertIn("taxi-watcher watch --present", timeout)
        self.assertNotIn("COMPLETE", timeout)

        interrupted = render_watcher_record(
            {"record_type": "INTERRUPTED", "exit_code": 130},
            presentation=True,
            is_tty=False,
            environ={},
        )
        self.assertIn("[INTERRUPTED]", interrupted)
        self.assertIn("exit 130", interrupted)
        self.assertIn("no success claimed", interrupted)

        bind_failed = render_watcher_record(
            {
                "record_type": "POLL",
                "terminal_state": "OBSERVATION_BIND_FAILED",
                "binding_error": "MonitoringConflict",
                "exit_code": 4,
                "recovery_command": "reglineage taxi-watcher watch --present",
            },
            presentation=True,
            is_tty=False,
            environ={},
        )
        self.assertIn("[BIND FAILED]", bind_failed)
        self.assertIn("exit 4", bind_failed)
        self.assertIn("MonitoringConflict", bind_failed)
        self.assertIn("[RECOVER]", bind_failed)
        self.assertIn("not success", bind_failed)

    def test_secret_raw_row_and_control_fields_are_never_rendered(self) -> None:
        sentinel_values = (
            "raw-trip-identifier-999",
            "token-secret-999",
            "reviewer-override-999",
            "/private/developer/path",
        )
        step = step_records()[22]
        step.update(
            raw_rows=(sentinel_values[0],),
            secret=sentinel_values[1],
            reviewer_override=sentinel_values[2],
            work_dir=sentinel_values[3],
            aggregate=(("borough", sentinel_values[0]),),
        )
        watcher = {
            "record_type": "POLL",
            "poll_number": 2,
            "disposition": "UNCHANGED",
            "raw_rows": sentinel_values[0],
            "token": sentinel_values[1],
            "reviewer_override": sentinel_values[2],
            "work_dir": sentinel_values[3],
        }
        outputs = (
            self.render_step(step),
            render_watcher_record(
                watcher, presentation=True, is_tty=False, environ={}
            ),
            render_rehearsal_footer(
                {
                    "status": "FAILED",
                    "steps": (),
                    "secret": sentinel_values[1],
                    "raw_rows": sentinel_values[0],
                },
                presentation=True,
                is_tty=False,
                environ={},
            ),
        )
        for output in outputs:
            for sentinel in sentinel_values:
                self.assertNotIn(sentinel, output)

    def test_identifier_shortening_is_safe_and_deterministic(self) -> None:
        self.assertEqual(shorten_identifier("abcdefghij012345uvwxyz"), "abcdefghij…uvwxyz")
        self.assertEqual(shorten_identifier("short-id"), "short-id")
        self.assertEqual(shorten_identifier("bad\x1b[31m\nvalue"), "bad?[31m?value")
        with self.assertRaises(ValueError):
            shorten_identifier(HASH, head=0)


if __name__ == "__main__":
    unittest.main()
