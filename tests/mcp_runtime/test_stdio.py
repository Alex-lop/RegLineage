from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class StdioClient:
    def __init__(self, db: Path) -> None:
        env = dict(os.environ)
        env["REGLINEAGE_MCP_TEST_DB"] = str(db)
        support = str(Path(__file__).parent)
        env["PYTHONPATH"] = support + os.pathsep + env.get("PYTHONPATH", "")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "reglineage.mcp_runtime", "--factory", "support:create_backend"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=Path(__file__).parents[2],
            env=env,
        )

    def send(self, message: dict[str, object]) -> dict[str, object]:
        return self.send_raw(json.dumps(message, separators=(",", ":")) + "\n")

    def send_raw(self, wire: str) -> dict[str, object]:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(wire)
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            assert self.process.stderr is not None
            raise AssertionError(self.process.stderr.read())
        self.last_raw_line = line
        return json.loads(line)

    def initialize(self) -> dict[str, object]:
        return self.send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "stdio-test", "version": "1"}}})

    def call(self, request_id: int, name: str, arguments: dict[str, object]) -> dict[str, object]:
        return self.send({"jsonrpc": "2.0", "id": request_id, "method": "tools/call", "params": {"name": name, "arguments": arguments}})

    def close(self) -> None:
        if self.process.stdin is not None:
            self.process.stdin.close()
        self.process.wait(timeout=5)
        if self.process.returncode:
            assert self.process.stderr is not None
            raise AssertionError(self.process.stderr.read())
        if self.process.stdout is not None:
            self.process.stdout.close()
        if self.process.stderr is not None:
            self.process.stderr.close()


class RealStdioTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "shared.db"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_real_newline_framing_initialization_and_tool_listing(self) -> None:
        client = StdioClient(self.db)
        try:
            initialized = client.initialize()
            self.assertEqual(initialized["result"]["protocolVersion"], "2025-11-25")
            self.assertTrue(client.last_raw_line.endswith("\n"))
            self.assertEqual(client.last_raw_line.count("\n"), 1)
            listed = client.send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            self.assertEqual(len(listed["result"]["tools"]), 21)
            malformed = client.send_raw("{not-json}\n")
            self.assertEqual(malformed["error"]["code"], -32700)
        finally:
            client.close()

    def test_restart_and_two_durable_processes_share_decision_hashes(self) -> None:
        first = StdioClient(self.db)
        second = StdioClient(self.db)
        try:
            first.initialize()
            second.initialize()
            a = first.call(2, "reglineage.discover_governed_context", {"registered_analysis_id": "nyc-taxi-zone-revenue:v1"})["result"]["structuredContent"]
            b = second.call(2, "reglineage.discover_governed_context", {"registered_analysis_id": "nyc-taxi-zone-revenue:v1"})["result"]["structuredContent"]
            self.assertEqual(a["payload"], b["payload"])
            self.assertEqual(a["evidence_hashes"], b["evidence_hashes"])
            analysis = first.call(3, "reglineage.analysis_status", {"analysis_id": "analysis-zone"})["result"]["structuredContent"]
            created = first.call(4, "reglineage.request_plan_approval", {"analysis_id": "analysis-zone", "plan_hash": analysis["payload"]["plan_hash"], "idempotency_key": "durable-plan-request"})["result"]["structuredContent"]
            request_id = created["payload"]["approval_request_id"]
            observed = second.call(3, "reglineage.plan_approval_status", {"approval_request_id": request_id})["result"]["structuredContent"]
            self.assertEqual(observed["state"], "PENDING")
        finally:
            first.close()
            second.close()
        restarted = StdioClient(self.db)
        try:
            restarted.initialize()
            contexts = restarted.call(4, "reglineage.discover_governed_context", {"registered_analysis_id": "nyc-taxi-zone-revenue:v1"})["result"]["structuredContent"]
            self.assertEqual(contexts["evidence_hashes"], a["evidence_hashes"])
            persisted = restarted.call(5, "reglineage.plan_approval_status", {"approval_request_id": request_id})["result"]["structuredContent"]
            self.assertEqual(persisted["state"], "PENDING")
        finally:
            restarted.close()


if __name__ == "__main__":
    unittest.main()
