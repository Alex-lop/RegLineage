from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from reglineage.mcp_runtime import INSTRUCTIONS, MCPServer
from reglineage.mcp_runtime.server import _screen

from support import FixtureBackend, NestedRowsFixtureBackend, UnsafeFixtureBackend, digest, grant_human_approval, inject_zone_event


def request(server: MCPServer, method: str, params: dict[str, object] | None = None, request_id: int = 1) -> dict[str, object]:
    response = server.handle({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})
    assert response is not None
    return response


def initialize(server: MCPServer) -> dict[str, object]:
    return request(server, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "protocol-test", "version": "1"}})


def call(server: MCPServer, name: str, arguments: dict[str, object], request_id: int = 2) -> dict[str, object]:
    return request(server, "tools/call", {"name": name, "arguments": arguments}, request_id)


class MCPProtocolTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "terminal.db"
        self.backend = FixtureBackend(self.db)
        self.server = MCPServer(self.backend)
        initialize(self.server)

    def tearDown(self) -> None:
        self.backend.close()
        self.temp.cleanup()

    def test_instructions_first_512_characters_state_hard_boundaries(self) -> None:
        prefix = INSTRUCTIONS[:512]
        self.assertIn("registered, versioned tools only", prefix)
        self.assertIn("separate exact human approval", prefix)
        self.assertIn("Arbitrary SQL and generic mutation are forbidden", prefix)

    def test_initialize_modern_discovery_and_stable_schemas(self) -> None:
        initialized = initialize(MCPServer(self.backend))["result"]
        self.assertEqual(initialized["protocolVersion"], "2025-11-25")
        self.assertEqual(initialized["serverInfo"]["name"], "reglineage-runtime")
        modern_server = MCPServer(self.backend)
        modern_meta = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientInfo": {"name": "modern-test", "version": "1"}, "io.modelcontextprotocol/clientCapabilities": {}}}
        modern = request(modern_server, "server/discover", modern_meta)["result"]
        self.assertEqual(modern["supportedVersions"][0], "2026-07-28")
        self.assertEqual(modern["resultType"], "complete")
        modern_tools = request(modern_server, "tools/list", modern_meta)["result"]
        self.assertEqual(modern_tools["ttlMs"], 0)
        self.assertEqual(modern_tools["resultType"], "complete")
        modern_call = request(
            modern_server,
            "tools/call",
            {**modern_meta, "name": "reglineage.system_status", "arguments": {}},
        )["result"]
        self.assertEqual(modern_call["resultType"], "complete")
        modern_resources = request(modern_server, "resources/list", modern_meta)["result"]
        self.assertEqual(modern_resources["resultType"], "complete")
        modern_resource = request(
            modern_server,
            "resources/read",
            {**modern_meta, "uri": "reglineage://system/status"},
        )["result"]
        self.assertEqual(modern_resource["resultType"], "complete")
        listed = request(self.server, "tools/list")["result"]["tools"]
        names = tuple(tool["name"] for tool in listed)
        self.assertEqual(
            names,
            tuple(
                "reglineage." + name
                for name in (
                    "system_status",
                    "discover_governed_context",
                    "list_registered_analyses",
                    "create_analysis_plan",
                    "request_plan_approval",
                    "plan_approval_status",
                    "analysis_status",
                    "capability_status",
                    "execute_registered_analysis",
                    "result_candidate_status",
                    "request_result_approval",
                    "result_approval_status",
                    "release_approved_result",
                    "list_change_events",
                    "propose_safe_repair",
                    "request_repair_approval",
                    "repair_status",
                    "submit_context_patch",
                    "patch_status",
                    "request_publication_approval",
                    "publication_verification",
                )
            ),
        )
        self.assertNotIn("reglineage.approve_result", names)
        self.assertNotIn("reglineage.execute_sql", names)
        self.assertNotIn("reglineage.taxi_inject", names)
        for tool in listed:
            self.assertFalse(tool["inputSchema"]["additionalProperties"])
            self.assertIn("outputSchema", tool)
        resources = request(self.server, "resources/list")["result"]["resources"]
        self.assertEqual(len(resources), 3)
        status = request(self.server, "resources/read", {"uri": "reglineage://system/status"})["result"]
        self.assertEqual(status["contents"][0]["mimeType"], "application/json")
        self.assertNotIn("resultType", status)

    def test_unsupported_per_request_protocol_version_has_specific_error(self) -> None:
        unsupported = {
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-08-01",
                "io.modelcontextprotocol/clientCapabilities": {},
            }
        }
        calls = (
            ("server/discover", unsupported),
            ("tools/list", unsupported),
            (
                "tools/call",
                {**unsupported, "name": "reglineage.system_status", "arguments": {}},
            ),
            ("resources/list", unsupported),
            (
                "resources/read",
                {**unsupported, "uri": "reglineage://system/status"},
            ),
        )
        for method, params in calls:
            response = request(MCPServer(self.backend), method, params)
            self.assertEqual(response["error"]["code"], -32022)
            self.assertEqual(
                response["error"]["data"],
                {"supported": ["2026-07-28"], "requested": "2026-08-01"},
            )

    def test_release_tool_is_not_advertised_read_only_or_idempotent(self) -> None:
        listed = request(self.server, "tools/list")["result"]["tools"]
        release = next(
            tool
            for tool in listed
            if tool["name"] == "reglineage.release_approved_result"
        )
        self.assertFalse(release["annotations"]["readOnlyHint"])
        self.assertFalse(release["annotations"]["idempotentHint"])

    def test_malformed_arbitrary_sql_and_self_approval_calls_fail_before_backend(self) -> None:
        malformed = call(self.server, "reglineage.system_status", {"sql": "SELECT * FROM trips"})
        self.assertEqual(malformed["error"]["code"], -32602)
        unknown = call(self.server, "reglineage.approve_result", {"reviewer_override": True})
        self.assertEqual(unknown["error"]["code"], -32602)
        override = call(self.server, "reglineage.request_result_approval", {"result_id": "x", "result_hash": "f" * 64, "idempotency_key": "k", "reviewer_override": "yes"})
        self.assertEqual(override["error"]["code"], -32602)

    def test_result_is_sealed_until_separate_exact_human_approval(self) -> None:
        executed = call(self.server, "reglineage.execute_registered_analysis", {"analysis_id": "analysis-zone", "lease_id": "lease-zone", "idempotency_key": "execute:zone"})["result"]["structuredContent"]
        self.assertFalse(executed["payload"]["aggregate_released"])
        result_id, result_hash = executed["payload"]["result_id"], executed["payload"]["result_hash"]
        approval = call(self.server, "reglineage.request_result_approval", {"result_id": result_id, "result_hash": result_hash, "idempotency_key": "approval:zone"})["result"]["structuredContent"]
        request_id = approval["payload"]["approval_request_id"]
        candidate_status = call(self.server, "reglineage.result_candidate_status", {"result_id": result_id})["result"]["structuredContent"]
        self.assertFalse(candidate_status["payload"]["aggregate_released"])
        self.assertNotIn("aggregate", candidate_status["payload"])
        approval_status = call(self.server, "reglineage.result_approval_status", {"approval_request_id": request_id})["result"]["structuredContent"]
        self.assertEqual(approval_status["state"], "PENDING")
        self.assertIsNone(approval_status["payload"]["approval_hash"])
        denied = call(self.server, "reglineage.release_approved_result", {"result_id": result_id, "approval_request_id": request_id})["result"]
        self.assertTrue(denied["isError"])
        self.assertEqual(denied["structuredContent"]["reason"], "EXACT_HUMAN_RESULT_APPROVAL_REQUIRED")
        grant_human_approval(self.db, request_id)
        released = call(self.server, "reglineage.release_approved_result", {"result_id": result_id, "approval_request_id": request_id})["result"]["structuredContent"]
        self.assertEqual(released["state"], "RELEASED")
        self.assertEqual(released["payload"]["aggregate"]["revenue"], "123.45")

    def test_event_between_result_approval_and_release_fails_fresh_egress(self) -> None:
        executed = call(self.server, "reglineage.execute_registered_analysis", {"analysis_id": "analysis-zone", "lease_id": "lease-zone", "idempotency_key": "execute:event"})["result"]["structuredContent"]
        approval = call(self.server, "reglineage.request_result_approval", {"result_id": executed["payload"]["result_id"], "result_hash": executed["payload"]["result_hash"], "idempotency_key": "approval:event"})["result"]["structuredContent"]
        request_id = approval["payload"]["approval_request_id"]
        grant_human_approval(self.db, request_id)
        inject_zone_event(self.db)
        denied = call(self.server, "reglineage.release_approved_result", {"result_id": executed["payload"]["result_id"], "approval_request_id": request_id})["result"]["structuredContent"]
        self.assertEqual(denied["reason"], "RESULT_STALE_AFTER_GOVERNANCE_CHANGE")
        self.assertEqual(self.backend.runtime.lease_status("lease-overall").state.value, "ACTIVE")

    def test_suspended_capability_exposes_unaffected_alternative_and_next_actions(self) -> None:
        inject_zone_event(self.db, suspend=True)
        status = call(self.server, "reglineage.capability_status", {"lease_id": "lease-zone"})["result"]["structuredContent"]
        self.assertEqual(status["state"], "SUSPENDED")
        self.assertEqual(status["unaffected_alternatives"][0]["lease_id"], "lease-overall")
        self.assertIn("propose_safe_repair", status["valid_next_actions"])
        denied = call(self.server, "reglineage.execute_registered_analysis", {"analysis_id": "analysis-zone", "lease_id": "lease-zone", "idempotency_key": "execute:suspended"})["result"]
        self.assertTrue(denied["isError"])

    def test_safe_egress_blocks_backend_rows_identifiers_and_internal_details(self) -> None:
        unsafe = UnsafeFixtureBackend(Path(self.temp.name) / "unsafe.db")
        try:
            server = MCPServer(unsafe)
            initialize(server)
            response = call(server, "reglineage.system_status", {})["result"]
            self.assertTrue(response["isError"])
            text = response["content"][0]["text"]
            self.assertNotIn("person@example.com", text)
            self.assertNotIn("raw_rows", text)
            self.assertEqual(response["structuredContent"]["reason"], "SAFE_RUNTIME_FAILURE")
        finally:
            unsafe.close()

    def test_safe_egress_blocks_nested_mixed_case_rows(self) -> None:
        unsafe = NestedRowsFixtureBackend(Path(self.temp.name) / "nested-rows.db")
        try:
            server = MCPServer(unsafe)
            initialize(server)
            response = call(server, "reglineage.system_status", {})["result"]
            self.assertTrue(response["isError"])
            text = response["content"][0]["text"]
            for detail in ("RoWs", "source_record_id", "PULocationID", "total_amount", "trip-1"):
                self.assertNotIn(detail, text)
            self.assertEqual(response["structuredContent"]["reason"], "SAFE_RUNTIME_FAILURE")
        finally:
            unsafe.close()

    def test_safe_egress_blocks_nested_ssn_and_phone_but_allows_aggregate_text(self) -> None:
        for identifier in ("123-45-6789", "+1 (415) 555-0123"):
            with self.assertRaises(PermissionError):
                _screen({"payload": {"nested": [identifier]}})
        _screen({"payload": {"summary": "Aggregate revenue was 123.45 across 10,000 trips"}})

    def test_repair_and_context_patch_requests_never_grant_approval(self) -> None:
        inject_zone_event(self.db, suspend=True)
        proposed = call(self.server, "reglineage.propose_safe_repair", {"event_id": "event-zone-policy-2", "lease_id": "lease-zone"})["result"]["structuredContent"]
        requested = call(self.server, "reglineage.request_repair_approval", {"repair_proposal_id": proposed["repair_proposal_id"], "proposal_hash": proposed["payload"]["proposal_hash"], "idempotency_key": "repair:request"})["result"]["structuredContent"]
        self.assertFalse(requested["payload"]["approval_granted"])
        patch_hash = digest("patch")
        patch = call(self.server, "reglineage.submit_context_patch", {"context_patch_id": "patch:1", "context_patch_hash": patch_hash, "idempotency_key": "patch:request"})["result"]["structuredContent"]
        self.assertEqual(patch["state"], "PENDING_HUMAN_APPROVAL")
        self.assertFalse(patch["payload"]["approval_granted"])
        publication = call(self.server, "reglineage.request_publication_approval", {"publication_id": "publication:1", "publication_hash": digest("publication"), "idempotency_key": "publication:request"})["result"]["structuredContent"]
        self.assertEqual(publication["state"], "PENDING_HUMAN_APPROVAL")
        self.assertFalse(publication["payload"]["published"])


if __name__ == "__main__":
    unittest.main()
