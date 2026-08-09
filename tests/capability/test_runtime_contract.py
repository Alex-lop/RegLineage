from __future__ import annotations

import json
import unittest
from pathlib import Path

from reglineage.runtime.mcp import MCP_TOOLS

ROOT = Path(__file__).resolve().parents[2]
TOOL_INPUTS = {
    "list_registered_analyses": (),
    "get_capability": ("capability_hash",),
    "issue_capability": ("session_id", "submitted_agent_label"),
    "check_capability": ("capability_hash",),
    "execute_registered": ("capability_hash",),
    "get_repair_proposal": ("change_set_hash",),
    "get_correction_handoff": ("handoff_hash",),
    "inherit_correction": ("handoff_hash", "submitted_agent_label"),
}


class RuntimeContractTest(unittest.TestCase):
    def test_mcp_exposes_only_the_eight_non_privileged_runtime_tools(self) -> None:
        self.assertEqual(
            tuple(tool["name"] for tool in MCP_TOOLS),
            (
                "list_registered_analyses",
                "get_capability",
                "issue_capability",
                "check_capability",
                "execute_registered",
                "get_repair_proposal",
                "get_correction_handoff",
                "inherit_correction",
            ),
        )
        encoded = json.dumps(MCP_TOOLS).lower()
        for forbidden in (
            '"sql"',
            '"reviewer"',
            '"rationale"',
            '"approval_hash"',
            '"replacement_value"',
            '"policy"',
            '"publish_correction"',
            '"apply_repair"',
        ):
            self.assertNotIn(forbidden, encoded)
        for tool in MCP_TOOLS:
            schema = tool["inputSchema"]
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["properties"]), set(schema["required"]))
            self.assertEqual(
                tuple(schema["properties"]), TOOL_INPUTS[str(tool["name"])]
            )

    def test_docs_and_flat_cli_keep_runtime_boundaries_explicit(self) -> None:
        readme = (ROOT / "README.md").read_text()
        contract = (ROOT / "docs/runtime/terminal-first.md").read_text()
        devpost = (ROOT / "docs/submission/devpost.md").read_text()
        cli = (ROOT / "src/reglineage/cli.py").read_text()

        for name in TOOL_INPUTS:
            self.assertIn(f"`{name}`", readme)
            self.assertIn(f"`{name}`", contract)
            self.assertIn(f"`{name}`", devpost)
        self.assertIn('sub.add_parser("mcp"', cli)
        self.assertNotIn('sub.add_parser("runtime"', cli)
        self.assertIn('runtime_execute.add_argument("capability")', cli)
        for bound_option in (
            "--expected-plan-hash",
            "--expected-manifest-hash",
            "--expected-result-approval-hash",
        ):
            self.assertIn(bound_option, cli)
        self.assertIn("action-triggered", readme + contract + devpost)
        self.assertIn("labels are not authenticated", contract)
        self.assertIn("DENY", contract)
        self.assertIn("ALLOW_TOKENIZED", contract)
        self.assertIn("compare-before-write", contract)
        self.assertIn("synthetic correction publication", contract.lower())

    def test_runtime_has_no_instruction_file_write_surface(self) -> None:
        source = "\n".join(
            path.read_text()
            for path in (ROOT / "src/reglineage/runtime").glob("*.py")
        )
        source += (ROOT / "src/reglineage/cli.py").read_text()
        for instruction_file in ("SKILL.md", "CLAUDE.md", "AGENTS.md"):
            self.assertNotIn(instruction_file, source)


if __name__ == "__main__":
    unittest.main()
