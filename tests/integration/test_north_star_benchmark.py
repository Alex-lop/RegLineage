from __future__ import annotations

import copy
import importlib.util
import inspect
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).parents[2]
SPEC = importlib.util.spec_from_file_location(
    "benchmark_north_star", ROOT / "scripts" / "benchmark_north_star.py"
)
assert SPEC and SPEC.loader
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


class NorthStarBenchmarkTest(unittest.TestCase):
    def test_reduced_smoke_preserves_full_contract_and_determinism(self) -> None:
        families: dict[str, set[str]] = {}
        for case in benchmark.FAULT_CASES:
            families.setdefault(case["family"], set()).add(case["role"])
        self.assertEqual(len(benchmark.FAULT_CASES), 24)
        self.assertEqual(len(families), 12)
        self.assertTrue(all(roles == {"affected", "unaffected"} for roles in families.values()))
        defaults = inspect.signature(benchmark.run_benchmark).parameters
        self.assertIsNone(defaults["fault_case_limit"].default)
        self.assertEqual(defaults["latency_run_count"].default, 30)
        self.assertEqual(defaults["repair_run_count"].default, 5)
        test_ids = {case["test"] for case in benchmark.FAULT_CASES}
        self.assertEqual(len(test_ids), 24)
        self.assertEqual(
            {case["evidence_mode"] for case in benchmark.FAULT_CASES},
            set(benchmark.MODE_TRUTH_LABELS),
        )
        self.assertIn(
            "tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_changed_window_plan_is_denied_before_execution",
            test_ids,
        )
        self.assertIn(
            "tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_hash_valid_but_unpersisted_result_approval_is_rejected",
            test_ids,
        )
        self.assertIn(
            "tests.replay.test_repair.BoroughRepairTest.test_exact_approval_and_database_grant_are_required",
            test_ids,
        )
        self.assertIn(
            "tests.monitoring.test_monitoring.ContextPatchTest.test_missing_and_stale_publication_approval_fail_before_write",
            test_ids,
        )

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            bad_cache = root / "bad-cache" / "raw"
            bad_cache.mkdir(parents=True)
            for path in benchmark.FIXTURES.glob("*.csv"):
                shutil.copy2(path, bad_cache / path.name)
            with (bad_cache / "yellow_tripdata_2024-01.fixture.csv").open("a") as handle:
                handle.write("tampered\n")
            with self.assertRaisesRegex(RuntimeError, "does not match the chosen manifest"):
                benchmark.run_benchmark(
                    output=root / "bad.json",
                    report=root / "bad.md",
                    cache_dir=bad_cache.parent,
                    fault_case_limit=1,
                    latency_run_count=1,
                    repair_run_count=1,
                )
            custom_manifest = root / "self-certified-manifest.json"
            manifest_value = json.loads(benchmark.DEFAULT_MANIFEST.read_text(encoding="utf-8"))
            manifest_value["self_certified"] = True
            custom_manifest.write_text(json.dumps(manifest_value), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "accepted committed fixture manifest"):
                benchmark.run_benchmark(
                    output=root / "self-certified.json",
                    report=root / "self-certified.md",
                    manifest_path=custom_manifest,
                    fault_case_limit=1,
                    latency_run_count=1,
                    repair_run_count=1,
                )
            first_output, first_report = root / "run1.json", root / "run1.md"
            second_output, second_report = root / "run2.json", root / "run2.md"
            first = benchmark.run_benchmark(
                output=first_output,
                report=first_report,
                fault_case_limit=2,
                latency_run_count=2,
                repair_run_count=2,
            )
            second = benchmark.run_benchmark(
                output=second_output,
                report=second_report,
                fault_case_limit=2,
                latency_run_count=2,
                repair_run_count=2,
                compare_output=first_output,
            )

            required = {
                "candidate_commit",
                "command",
                "environment",
                "dataset",
                "fault_cases",
                "timing_runs",
                "timing_scope",
                "timing_summary",
                "repair_repetitions",
                "repair_timing_summary",
                "portability",
                "release_targets",
                "claim_gate",
                "functional_hash",
                "determinism",
                "evidence_hash",
            }
            self.assertLessEqual(required, second.keys())
            self.assertEqual(second["dataset"]["evidence_mode"], "OFFLINE_REAL_FIXTURE")
            self.assertEqual((second["dataset"]["trip_rows"], second["dataset"]["lookup_rows"]), (35, 7))
            self.assertEqual(second["dataset"]["manifest_path"], "fixture_manifest.json")
            self.assertEqual(second["dataset"]["manifest_sha256"], benchmark.ACCEPTED_MANIFEST_SHA256)
            self.assertEqual(second["dataset"]["trip_sha256"], benchmark.ACCEPTED_TRIP_SHA256)
            self.assertEqual(second["dataset"]["lookup_sha256"], benchmark.ACCEPTED_LOOKUP_SHA256)
            self.assertNotIn("/private/tmp", second["command"])
            self.assertEqual(len(second["fault_cases"]), 2)
            self.assertEqual(len(second["timing_runs"]), 2)
            self.assertEqual(len(second["repair_repetitions"]), 2)
            self.assertEqual(
                set(second["timing_summary"]),
                {
                    "event_to_detection",
                    "detection_to_suspension",
                    "suspension_to_denial",
                    "event_to_enforcement",
                },
            )
            self.assertTrue(all(item["status"] == "PASS" for item in second["fault_cases"]))
            for item in second["fault_cases"]:
                self.assertEqual(item["observed"]["exit_code"], 0)
                self.assertEqual(item["observed"]["assertion_contract"], "PASSED")
                self.assertEqual(item["observed"]["test_id"], item["test_id"])
                self.assertNotEqual(item["observed"], item["expected"])
                self.assertIn(item["test_id"], item["command_or_test"])
                self.assertEqual(item["unittest_status"], "PASS")
                self.assertEqual(
                    item["truth_label"],
                    benchmark.MODE_TRUTH_LABELS[item["evidence_mode"]],
                )
                self.assertEqual(item["scenario_truth_label"], "INJECTED")
                self.assertEqual(item["observed"]["truth_label"], "OBSERVED")
                self.assertTrue(item["scope_control"]["separate_from_fault_test"])
                self.assertEqual(item["scope_control"]["truth_label"], "INJECTED")
                self.assertEqual(item["scope_control"]["status"], "PASS")
                self.assertTrue(item["scope_control"]["affected_source_open_denied"])
                self.assertTrue(item["scope_control"]["unaffected_source_open_allowed"])
                self.assertNotIn("affected_tools", item)
                self.assertNotIn("unaffected_tools", item)
                self.assertNotIn("unsafe_reads_prevented", item)
            self.assertTrue(all(item["status"] == "PASS" for item in second["timing_runs"]))
            self.assertTrue(second["timing_scope"]["includes_datahub_polling"])
            self.assertTrue(all(item["datahub_readback_verified"] for item in second["timing_runs"]))
            self.assertTrue(
                all(item["unsafe_source_open_attempts_prevented"] == 1 for item in second["timing_runs"])
            )
            self.assertTrue(all(item["status"] == "PASS" for item in second["repair_repetitions"]))
            for item in second["repair_repetitions"]:
                observed = item["evidence"]["steps"][8]
                self.assertEqual(observed["observation_truth_label"], "OBSERVED")
                self.assertEqual(observed["event_truth_label"], "INJECTED")
                self.assertEqual(observed["event_source"], "datahub-complete-snapshot-poll")
                self.assertTrue(item["assertions"]["explicit_pre_repair_observation"])
                self.assertTrue(
                    item["assertions"]["same_observed_event_across_three_repair_stages"]
                )
            self.assertEqual(second["portability"]["status"], "PASS")
            self.assertTrue(second["portability"]["identical_context_hashes"])
            self.assertTrue(second["portability"]["identical_decision_hashes"])
            self.assertEqual(second["determinism"]["status"], "PASS")
            self.assertEqual(second["determinism"]["compared_output"], first_output.name)
            self.assertEqual(first["functional_hash"], second["functional_hash"])
            self.assertEqual(
                [item["process"] for item in second["portability"]["processes"]],
                ["claude-facing-protocol", "codex-facing-protocol"],
            )
            self.assertTrue(
                all(
                    item["protocol"] == "OFFICIAL_MCP_SDK_STDIO_READ_ONLY"
                    for item in second["portability"]["processes"]
                )
            )
            self.assertNotIn(
                "complete_repair_ms", second["repair_repetitions"][0]["metrics"]
            )
            self.assertIn(
                "repair_request_to_reactivation_ms",
                second["repair_repetitions"][0]["metrics"],
            )

            publication = second["repair_repetitions"][0]["publication_verification"]
            expected_counts = {
                "entities": 13,
                "memberships": 5,
                "dataset_lineage": 11,
                "field_lineage": 20,
                "documents": 5,
            }
            self.assertEqual(publication["expected_counts"], expected_counts)
            self.assertEqual(publication["manifest_counts"], expected_counts)
            self.assertEqual(publication["observed_counts"], expected_counts)
            self.assertTrue(publication["verified_equality"])
            self.assertTrue(
                all(
                    all(run["assertions"].values())
                    for run in second["repair_repetitions"]
                )
            )
            for run in second["repair_repetitions"]:
                self.assertEqual(run["phase_snapshots"][0]["repair_candidates"]["count"], 0)
                self.assertEqual(run["phase_snapshots"][1]["repair_candidates"]["count"], 1)
                self.assertEqual(
                    run["phase_snapshots"][1]["repair_candidates"]["statuses"],
                    ["QUARANTINED"],
                )

            allowed_truth_labels = {
                "OBSERVED",
                "INFERRED",
                "HISTORICAL",
                "LIVE_REPLAYED",
                "INJECTED",
                "LEGACY_SYNTHETIC",
            }

            def check_labels(value: object) -> None:
                if isinstance(value, dict):
                    for key, item in value.items():
                        if key == "truth_label" or key.endswith("_truth_label"):
                            self.assertIn(item, allowed_truth_labels)
                        check_labels(item)
                elif isinstance(value, list):
                    for item in value:
                        check_labels(item)

            check_labels(second)
            persisted = json.loads(second_output.read_text(encoding="utf-8"))
            self.assertEqual(second_output.read_text(encoding="utf-8"), benchmark._canonical(persisted) + "\n")
            unhashed = dict(persisted)
            evidence_hash = unhashed.pop("evidence_hash")
            self.assertEqual(evidence_hash, benchmark._sha(unhashed))
            self.assertEqual(second_report.read_text(encoding="utf-8"), benchmark._render_report(persisted))
            self.assertIn("Publication completeness and lineage", second_report.read_text(encoding="utf-8"))
            self.assertIn("Separate affected scope", second_report.read_text(encoding="utf-8"))
            self.assertIn("Timing control:", second_report.read_text(encoding="utf-8"))
            self.assertIn("claude-facing-protocol: registered", second_report.read_text(encoding="utf-8"))
            self.assertIn("Primary / scenario truth", second_report.read_text(encoding="utf-8"))
            self.assertLess(
                second_report.read_text(encoding="utf-8").index("claude-facing-protocol: registered"),
                second_report.read_text(encoding="utf-8").index("## Release targets"),
            )

            evidence_tamper = copy.deepcopy(persisted)
            evidence_tamper["dataset"]["trip_rows"] = 34
            evidence_tamper_path = root / "evidence-tamper.json"
            evidence_tamper_path.write_text(benchmark._canonical(evidence_tamper), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "Prior evidence hash"):
                benchmark._validated_prior(evidence_tamper_path, second["candidate_commit"])

            functional_tamper = copy.deepcopy(persisted)
            functional_tamper["portability"]["processes"][0]["decision_hash"] = "0" * 64
            functional_tamper.pop("evidence_hash")
            functional_tamper["evidence_hash"] = benchmark._sha(functional_tamper)
            functional_tamper_path = root / "functional-tamper.json"
            functional_tamper_path.write_text(benchmark._canonical(functional_tamper), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "Prior functional hash"):
                benchmark._validated_prior(functional_tamper_path, second["candidate_commit"])

            candidate_tamper = copy.deepcopy(persisted)
            candidate_tamper["candidate_commit"] = "0" * 40
            candidate_tamper["functional_hash"] = benchmark.functional_hash(candidate_tamper)
            candidate_tamper.pop("evidence_hash")
            candidate_tamper["evidence_hash"] = benchmark._sha(candidate_tamper)
            candidate_tamper_path = root / "candidate-tamper.json"
            candidate_tamper_path.write_text(benchmark._canonical(candidate_tamper), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "different candidate commit"):
                benchmark._validated_prior(candidate_tamper_path, second["candidate_commit"])

            without_wall_time = copy.deepcopy(second)
            without_wall_time["generated_at"] = "2099-01-01T00:00:00+00:00"

            def change_times(value: object) -> None:
                if isinstance(value, dict):
                    for key, item in value.items():
                        if key.endswith("_ms") and isinstance(item, (int, float)):
                            value[key] = item + 999  # type: ignore[index]
                        else:
                            change_times(item)
                elif isinstance(value, list):
                    for item in value:
                        change_times(item)

            change_times(without_wall_time)
            self.assertEqual(benchmark.functional_hash(without_wall_time), second["functional_hash"])
            changed_decision = copy.deepcopy(second)
            changed_decision["portability"]["processes"][0]["decision_hash"] = "0" * 64
            self.assertNotEqual(benchmark.functional_hash(changed_decision), second["functional_hash"])


if __name__ == "__main__":
    unittest.main()
