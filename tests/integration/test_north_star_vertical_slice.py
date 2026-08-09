from __future__ import annotations

import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from reglineage.agent.egress import EgressBoundary, EgressViolation, screen
from reglineage.integration import IntegrationStore
from reglineage.rehearsal import run_rehearsal
from reglineage.taxi_datahub import StrictTaxiDataHub
from tests.replay.support import FIXTURES, fixture_cache


class NorthStarVerticalSliceTest(unittest.TestCase):
    def test_complete_22_step_fixture_rehearsal_and_fresh_process(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache, _ = fixture_cache(root)
            evidence = run_rehearsal(
                cache_dir=cache,
                work_dir=root / "run",
                evidence_path=root / "evidence.json",
                manifest_path=FIXTURES / "fixture_manifest.json",
                window={
                    "start_at": "2024-01-01T00:00:00",
                    "end_at": "2024-01-01T00:05:00",
                },
            )
            self.assertEqual(evidence["status"], "PASS")
            self.assertEqual(tuple(item["step"] for item in evidence["steps"]), tuple(range(1, 23)))
            self.assertFalse(evidence["network_used"])
            self.assertIsNotNone(evidence["restoration"])
            self.assertEqual(evidence["steps"][16]["old_state"], "SUPERSEDED")
            self.assertEqual(evidence["steps"][17]["evidence_mode"], "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST")

    def test_outer_finally_restores_after_failure(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            cache, _ = fixture_cache(root)
            with self.assertRaisesRegex(RuntimeError, "Injected rehearsal failure"):
                run_rehearsal(
                    cache_dir=cache,
                    work_dir=root / "run",
                    evidence_path=root / "evidence.json",
                    manifest_path=FIXTURES / "fixture_manifest.json",
                    window={
                        "start_at": "2024-01-01T00:00:00",
                        "end_at": "2024-01-01T00:05:00",
                    },
                    fail_after_step=17,
                )
            snapshot = StrictTaxiDataHub(root / "run" / "datahub.sqlite").read_governance_snapshot(
                __import__("reglineage.monitoring", fromlist=["PULOCATION_TARGET"]).PULOCATION_TARGET
            )
            self.assertEqual(snapshot.allowed_processing_modes, ("ALLOW_RAW",))

    def test_self_approval_and_direct_identifier_egress_fail_closed(self) -> None:
        with TemporaryDirectory() as temporary:
            store = IntegrationStore(Path(temporary) / "integration.sqlite")
            request = store.request_approval(
                "plan",
                "plan:self",
                "a" * 64,
                client_id="same-actor",
                now=datetime(2026, 8, 9, tzinfo=timezone.utc),
            )
            with self.assertRaisesRegex(PermissionError, "cannot approve"):
                store.approve(
                    request.request_id,
                    reviewer="same-actor",
                    rationale="self approval",
                    now=datetime(2026, 8, 9, tzinfo=timezone.utc),
                )
        capability = __import__("reglineage.analytics.models", fromlist=["Capability"]).Capability.PUBLISH
        boundary = EgressBoundary.closed(capability)
        for value in ("123-45-6789", "(415) 555-1212"):
            with self.assertRaises(EgressViolation):
                screen({"value": value}, boundary)

    def test_official_sdk_stdio_initializes_and_lists_exact_tools(self) -> None:
        async def exercise(root: Path, stage: str) -> None:
            environment = dict(os.environ)
            environment.update(
                REGLINEAGE_TAXI_ROOT=str(root),
                REGLINEAGE_TAXI_STAGE_PATH=stage,
            )
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "reglineage", "mcp"],
                env=environment,
                cwd=Path.cwd(),
            )
            async with stdio_client(parameters) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    initialized = await session.initialize()
                    self.assertIn("registered, versioned tools only", initialized.instructions)
                    tools = await session.list_tools()
                    self.assertEqual(len(tools.tools), 21)
                    release = next(item for item in tools.tools if item.name == "reglineage.release_approved_result")
                    self.assertFalse(release.annotations.read_only_hint)
                    self.assertFalse(release.annotations.idempotent_hint)
                    resources = await session.list_resources()
                    self.assertEqual(len(resources.resources), 3)

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            _, info = fixture_cache(root)
            anyio.run(exercise, root / "mcp-run", str(info["stage_path"]))


if __name__ == "__main__":
    unittest.main()
