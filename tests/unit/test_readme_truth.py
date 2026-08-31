"""The README's own console block and links must stay true of this checkout."""

from __future__ import annotations

import contextlib
import io
import json
import re
import unittest
from pathlib import Path

from reglineage.mcp_runtime import server
from reglineage.runtime.models import LeaseState

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()
BENCHMARK = json.loads((ROOT / "evidence/north-star/agent-06-benchmark.json").read_text())


class ReadmeTruthTest(unittest.TestCase):
    def test_console_block_produces_the_pasted_output(self) -> None:
        source = re.search(r"<<'PY'\n(.*?)\nPY\n", README, re.DOTALL)
        self.assertIsNotNone(source, "README lost its runnable console block")
        pasted = re.search(r"```text\n(.*?)```", README, re.DOTALL)
        self.assertIsNotNone(pasted, "README lost the output it pastes")
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            exec(compile(source.group(1), "README.md", "exec"), {})
        self.assertEqual(captured.getvalue(), pasted.group(1))

    def test_every_relative_link_resolves(self) -> None:
        targets = re.findall(r"\]\(([^)]+)\)", README) + re.findall(r'src="([^"]+)"', README)
        for target in targets:
            if target.startswith(("http://", "https://", "#")):
                continue
            with self.subTest(target=target):
                self.assertTrue((ROOT / target.split("#")[0]).exists())


class ReadmeNumbersTest(unittest.TestCase):
    """Every counted claim in the README is read back from what produced it."""

    def test_counts_come_from_the_code(self) -> None:
        for phrase in (
            f"{len(server._FORBIDDEN_KEYS)} forbidden keys",
            f"{len(server.TOOLS)} registered tools",
            f"across {len(server.SUPPORTED_VERSIONS)} protocol versions",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, README)
        self.assertEqual(len(LeaseState), 6, "README says a lease has six states")
        self.assertIn("six states", README)

    def test_benchmark_figures_come_from_the_evidence_file(self) -> None:
        gate = BENCHMARK["claim_gate"]
        targets = BENCHMARK["release_targets"]
        passing = sum(target["status"] == "PASS" for target in targets.values())
        counts = BENCHMARK["repair_repetitions"][0]["publication_verification"]["observed_counts"]
        for phrase in (
            f"{gate['fault_case_count']} fault cases",
            f"{gate['timing_run_count']} event-to-enforcement runs",
            f"{gate['repair_run_count']}/{gate['repair_run_count']} complete repairs",
            f"{passing}/{len(targets)} release targets",
            f"{counts['entities']} entities",
            f"{counts['memberships']} memberships",
            f"{counts['dataset_lineage']} dataset-lineage edges",
            f"{counts['field_lineage']} field-lineage mappings",
            f"{counts['documents']} Context Documents",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, README)

    def test_no_unmeasured_latency_is_pasted(self) -> None:
        """A millisecond figure is publishable only if the committed benchmark measured it."""
        measured = {
            value
            for phase in BENCHMARK["timing_summary"].values()
            for value in phase.values()
        }
        for figure in re.findall(r"([0-9]+(?:\.[0-9]+)?) ?ms\b", README):
            with self.subTest(figure=figure):
                self.assertIn(float(figure), measured)

    def test_no_functional_hash_is_pasted(self) -> None:
        """The digest folds in the commit under test, so a pasted one rots at the next commit."""
        self.assertNotIn(BENCHMARK["functional_hash"][:8], README)
        self.assertIsNone(re.search(r"functional hash `?[0-9a-f]{8}", README))


if __name__ == "__main__":
    unittest.main()
