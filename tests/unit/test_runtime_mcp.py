from __future__ import annotations

import io
import json
import unittest
from unittest.mock import patch

from reglineage.runtime.mcp import (
    LEGACY_PROTOCOL_VERSIONS,
    MCP_TOOLS,
    PROTOCOL_VERSION,
    RuntimeMCPServer,
    SUPPORTED_VERSIONS,
    _safe_tool_output,
    serve_stdio,
)


TOOL_NAMES = {
    "list_registered_analyses",
    "get_capability",
    "issue_capability",
    "check_capability",
    "execute_registered",
    "get_repair_proposal",
    "get_correction_handoff",
    "inherit_correction",
}
META = {
    "io.modelcontextprotocol/protocolVersion": PROTOCOL_VERSION,
    "io.modelcontextprotocol/clientCapabilities": {},
}


class _Runtime:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.failure: str | None = None
        self.unsafe: str | None = None

    def _call(self, name: str, **arguments: object) -> dict[str, object]:
        self.calls.append((name, arguments))
        if self.failure == name:
            raise PermissionError("person@example.test is suspended")
        if self.unsafe == name:
            return {"contact": "person@example.test"}
        return {"tool": name, "arguments": arguments}

    def list_registered_analyses(self):
        return self._call("list_registered_analyses")

    def get_capability(self, capability_hash: str):
        return self._call("get_capability", capability_hash=capability_hash)

    def issue_capability(self, session_id: str, submitted_agent_label: str):
        return self._call(
            "issue_capability",
            session_id=session_id,
            submitted_agent_label=submitted_agent_label,
        )

    def check_capability(self, capability_hash: str):
        return self._call("check_capability", capability_hash=capability_hash)

    def execute(self, capability_hash: str):
        return self._call("execute_registered", capability_hash=capability_hash)

    def get_repair_proposal(self, change_set_hash: str):
        return self._call("get_repair_proposal", change_set_hash=change_set_hash)

    def get_correction_handoff(self, handoff_hash: str):
        return self._call("get_correction_handoff", handoff_hash=handoff_hash)

    def inherit_correction(self, handoff_hash: str, submitted_agent_label: str):
        return self._call(
            "inherit_correction",
            handoff_hash=handoff_hash,
            submitted_agent_label=submitted_agent_label,
        )


def _request(method: str, params: object | None = None, request_id: object = 1):
    payload: dict[str, object] = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
    }
    if params is not None:
        payload["params"] = params
    return payload


class RuntimeMCPTest(unittest.TestCase):
    def setUp(self) -> None:
        self.runtime = _Runtime()
        self.server = RuntimeMCPServer(self.runtime)

    def test_tools_list_is_the_exact_closed_allowlist(self) -> None:
        response = self.server.dispatch(_request("tools/list", {"_meta": META}))
        tools = response["result"]["tools"]
        self.assertEqual({tool["name"] for tool in tools}, TOOL_NAMES)
        self.assertEqual(len(tools), len(TOOL_NAMES))
        for tool in tools:
            schema = tool["inputSchema"]
            self.assertEqual(schema["type"], "object")
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["properties"]), set(schema["required"]))
            self.assertFalse(tool["annotations"]["destructiveHint"])
            self.assertFalse(tool["annotations"]["openWorldHint"])

    @patch(
        "reglineage.runtime.mcp._safe_tool_output",
        side_effect=lambda _name, value: value,
    )
    def test_each_tool_binds_only_to_its_fixed_service_method(
        self, _safe_output: object
    ) -> None:
        digest = "a" * 64
        cases = (
            ("list_registered_analyses", {}, {}),
            ("get_capability", {"capability_hash": digest}, {"capability_hash": digest}),
            (
                "issue_capability",
                {
                    "session_id": "agent-session:123",
                    "submitted_agent_label": "codex-local",
                },
                {
                    "session_id": "agent-session:123",
                    "submitted_agent_label": "codex-local",
                },
            ),
            (
                "check_capability",
                {"capability_hash": digest},
                {"capability_hash": digest},
            ),
            (
                "execute_registered",
                {"capability_hash": digest},
                {"capability_hash": digest},
            ),
            (
                "get_repair_proposal",
                {"change_set_hash": digest},
                {"change_set_hash": digest},
            ),
            (
                "get_correction_handoff",
                {"handoff_hash": digest},
                {"handoff_hash": digest},
            ),
            (
                "inherit_correction",
                {
                    "handoff_hash": digest,
                    "submitted_agent_label": "codex-local",
                },
                {
                    "handoff_hash": digest,
                    "submitted_agent_label": "codex-local",
                },
            ),
        )
        for request_id, (name, arguments, expected) in enumerate(cases, 1):
            with patch(
                "reglineage.runtime.mcp._safe_tool_output",
                new=lambda _name, value: value,
            ):
                response = self.server.dispatch(
                    _request(
                        "tools/call",
                        {"_meta": META, "name": name, "arguments": arguments},
                        request_id,
                    )
                )
            result = response["result"]
            self.assertFalse(result["isError"])
            self.assertEqual(
                result["structuredContent"],
                {"tool": name, "arguments": expected},
            )
        self.assertEqual(
            self.runtime.calls,
            [(name, expected) for name, _arguments, expected in cases],
        )

    def test_invalid_arguments_and_unknown_tools_fail_before_service_call(self) -> None:
        invalid = (
            {"name": "check_capability", "arguments": {}},
            {"name": "check_capability", "arguments": {"capability_hash": 7}},
            {
                "name": "check_capability",
                "arguments": {"capability_hash": "too-short"},
            },
            {
                "name": "check_capability",
                "arguments": {"capability_hash": "a" * 64, "sql": "SELECT 1"},
            },
            {"name": "approve_repair", "arguments": {}},
        )
        for params in invalid:
            response = self.server.dispatch(
                _request("tools/call", {"_meta": META, **params})
            )
            self.assertEqual(response["error"]["code"], -32602)
        self.assertEqual(self.runtime.calls, [])

    def test_forbidden_authority_is_not_exposed(self) -> None:
        serialized = json.dumps(MCP_TOOLS).lower()
        for forbidden in (
            "approve",
            "apply",
            "mutate",
            "sql",
            "publication",
            "reviewer",
            "rationale",
        ):
            self.assertNotIn(f'"{forbidden}"', serialized)

    def test_service_and_egress_errors_are_sanitized_tool_results(self) -> None:
        self.runtime.failure = "check_capability"
        failed = self.server.dispatch(
            _request(
                "tools/call",
                {
                    "_meta": META,
                    "name": "check_capability",
                    "arguments": {"capability_hash": "a" * 64},
                },
            )
        )
        self.assertNotIn("error", failed)
        self.assertTrue(failed["result"]["isError"])
        self.assertEqual(
            failed["result"]["structuredContent"]["error"], "ToolFailure"
        )
        self.assertNotIn("person@example.test", json.dumps(failed))

        self.runtime.failure = None
        self.runtime.unsafe = "list_registered_analyses"
        blocked = self.server.dispatch(
            _request(
                "tools/call",
                {
                    "_meta": META,
                    "name": "list_registered_analyses",
                    "arguments": {},
                },
            )
        )
        self.assertTrue(blocked["result"]["isError"])
        self.assertEqual(
            blocked["result"]["structuredContent"]["error"], "EgressViolation"
        )
        self.assertNotIn("person@example.test", json.dumps(blocked))

    def test_explicit_aggregate_only_guard_blocks_rows_and_identifiers(self) -> None:
        unsafe_payloads = (
            {"rows": [{"age": 42}]},
            {"raw_rows": []},
            {"records": [{"state": "CA"}]},
            {"customer_id": "customer-123"},
            {"user_id": "user-123"},
            {"member_id": "member-123"},
            {"email": "not-even-email-shaped"},
            {"identity_token": "opaque-token"},
            {"value": "person@example.test"},
            {"data": [{"age": 42, "state": "CA"}]},
            {"contact": "SSN 123-45-6789"},
            {"contact": "+1-202-555-0147"},
        )
        for payload in unsafe_payloads:
            with self.subTest(payload=payload):
                runtime = _Runtime()
                runtime.list_registered_analyses = lambda payload=payload: payload
                response = RuntimeMCPServer(runtime).dispatch(
                    _request(
                        "tools/call",
                        {
                            "_meta": META,
                            "name": "list_registered_analyses",
                            "arguments": {},
                        },
                    )
                )
                self.assertTrue(response["result"]["isError"])
                self.assertEqual(
                    response["result"]["structuredContent"]["error"],
                    "EgressViolation",
                )
                for value in payload.values():
                    if isinstance(value, str):
                        self.assertNotIn(value, json.dumps(response))

    def test_real_registered_list_text_and_structured_content_agree(self) -> None:
        from reglineage.runtime.service import GovernedRuntime

        server = RuntimeMCPServer(object.__new__(GovernedRuntime))
        response = server.dispatch(
            _request(
                "tools/call",
                {
                    "_meta": META,
                    "name": "list_registered_analyses",
                    "arguments": {},
                },
            )
        )
        result = response["result"]
        self.assertEqual(
            json.loads(result["content"][0]["text"]),
            result["structuredContent"],
        )
        self.assertIsInstance(result["structuredContent"]["result"], list)

    def test_execute_uses_a_closed_aggregate_dto_and_labels_are_omitted(self) -> None:
        finding = {
            "finding_id": "finding:1",
            "cohort": "aggregate cohort",
            "metric_name": "abandonment_rate",
            "metric_value": "10.0%",
            "recommendation": "Review the approved aggregate hypothesis.",
            "limitations": ["Aggregate evidence is not causal."],
            "prohibited_interpretations": ["No individual inference."],
            "evidence_quality": "DEMO",
            "provenance_references": ["urn:li:dataset:aggregate"],
        }
        execution = {
            "session_id": "agent-session:1",
            "analysis_id": "analysis:1",
            "state": "RESULT_AWAITING_REVIEW",
            "capability_hash": "a" * 64,
            "attestation_hash": "b" * 64,
            "output_hash": "c" * 64,
            "aggregate_outputs": [
                {
                    "output_id": "aggregate:1",
                    "cohort": "aggregate cohort",
                    "cohort_size": 25,
                    "metrics": [["abandonment_rate", "10.0%"]],
                    "suppressed": False,
                }
            ],
            "finding": finding,
            "suppression_count": 1,
            "provenance": finding["provenance_references"],
        }
        runtime = _Runtime()
        runtime.execute = lambda _capability_hash: execution
        response = RuntimeMCPServer(runtime).dispatch(
            _request(
                "tools/call",
                {
                    "_meta": META,
                    "name": "execute_registered",
                    "arguments": {"capability_hash": "a" * 64},
                },
            )
        )
        self.assertFalse(response["result"]["isError"])
        self.assertEqual(response["result"]["structuredContent"], execution)

        unsafe_cohort = {
            **execution,
            "aggregate_outputs": [
                {**execution["aggregate_outputs"][0], "cohort": "SSN 123-45-6789"}
            ],
        }
        runtime.execute = lambda _capability_hash: unsafe_cohort
        blocked = RuntimeMCPServer(runtime).dispatch(
            _request(
                "tools/call",
                {
                    "_meta": META,
                    "name": "execute_registered",
                    "arguments": {"capability_hash": "a" * 64},
                },
            )
        )
        self.assertTrue(blocked["result"]["isError"])
        self.assertNotIn("123-45-6789", json.dumps(blocked))

        runtime.execute = lambda _capability_hash: {
            **execution,
            "messages": ["SSN 123-45-6789", "+1-202-555-0147"],
        }
        blocked = RuntimeMCPServer(runtime).dispatch(
            _request(
                "tools/call",
                {
                    "_meta": META,
                    "name": "execute_registered",
                    "arguments": {"capability_hash": "a" * 64},
                },
            )
        )
        self.assertTrue(blocked["result"]["isError"])
        self.assertNotIn("123-45-6789", json.dumps(blocked))
        self.assertNotIn("202-555-0147", json.dumps(blocked))

        capability = {
            "capability_id": "capability:1",
            "session_id": "session:1",
            "analysis_id": "analysis:1",
            "template_id": "fitness_week_2_abandonment",
            "plan_hash": "a" * 64,
            "plan_approval_hash": "b" * 64,
            "manifest_hash": None,
            "attestation_hash": None,
            "result_approval_hash": None,
            "governance_snapshot_hash": "c" * 64,
            "scopes": [
                {
                    "operation": operation,
                    "allowed_fields": [],
                    "denied_fields": [],
                    "field_grants": [],
                }
                for operation in (
                    "ACCESS",
                    "COMPUTE",
                    "MODEL_CONTEXT",
                    "DESCRIBE",
                    "PUBLISH",
                )
            ],
            "client_label": "submitted-personal-label",
            "identity_authenticated": False,
            "predecessor_capability_hash": None,
            "issued_at": "2026-08-09T12:00:00Z",
            "expires_at": "2026-08-09T13:00:00Z",
            "capability_hash": "d" * 64,
        }
        projected = _safe_tool_output("get_capability", capability)
        self.assertNotIn("client_label", projected)
        self.assertNotIn("submitted-personal-label", json.dumps(projected))

    def test_modern_stateless_discovery_ping_and_protocol_errors(self) -> None:
        discovered = self.server.dispatch(_request("server/discover", {"_meta": META}))
        self.assertEqual(
            discovered["result"]["supportedVersions"], list(SUPPORTED_VERSIONS)
        )
        ping = self.server.dispatch(_request("ping", {"_meta": META}))
        self.assertEqual(ping["result"]["resultType"], "complete")
        self.assertEqual(
            ping["result"]["_meta"]["io.modelcontextprotocol/serverInfo"]["name"],
            "RegLineage",
        )
        self.assertEqual(
            self.server.dispatch(_request("tools/list", {}))["error"]["code"],
            -32602,
        )
        self.assertEqual(
            self.server.dispatch(
                _request(
                    "tools/list",
                    {
                        "_meta": {
                            "io.modelcontextprotocol/protocolVersion": PROTOCOL_VERSION
                        }
                    },
                )
            )["error"]["code"],
            -32602,
        )
        unsupported = self.server.dispatch(
            _request(
                "tools/list",
                {
                    "_meta": {
                        "io.modelcontextprotocol/protocolVersion": "1900-01-01",
                        "io.modelcontextprotocol/clientCapabilities": {},
                    }
                },
            )
        )
        self.assertEqual(unsupported["error"]["code"], -32022)
        self.assertEqual(
            unsupported["error"]["data"]["supported"], list(SUPPORTED_VERSIONS)
        )
        self.assertNotIn("requested", unsupported["error"]["data"])
        modern_initialize = self.server.dispatch(
            _request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "Codex", "version": "1"},
                },
            )
        )
        self.assertEqual(modern_initialize["error"]["code"], -32602)
        self.assertEqual(
            self.server.dispatch(_request("unknown", {"_meta": META}))["error"][
                "code"
            ],
            -32601,
        )
        self.assertEqual(self.server.dispatch([])["error"]["code"], -32600)

    @patch(
        "reglineage.runtime.mcp._safe_tool_output",
        side_effect=lambda _name, value: value,
    )
    def test_legacy_initialize_requires_fields_and_initialized_gate(
        self, _safe_output: object
    ) -> None:
        for version in LEGACY_PROTOCOL_VERSIONS:
            with self.subTest(version=version):
                server = RuntimeMCPServer(_Runtime())
                self.assertEqual(
                    server.dispatch(_request("initialize", {}))["error"]["code"],
                    -32602,
                )
                response = server.dispatch(
                    _request(
                        "initialize",
                        {
                            "protocolVersion": version,
                            "capabilities": {},
                            "clientInfo": {"name": "Codex", "version": "1"},
                        },
                    )
                )
                self.assertEqual(response["result"]["protocolVersion"], version)
                self.assertEqual(
                    response["result"]["serverInfo"]["name"], "RegLineage"
                )
                self.assertEqual(
                    server.dispatch(_request("tools/list"))["error"]["code"],
                    -32602,
                )
                self.assertEqual(server.dispatch(_request("ping"))["result"], {})
                self.assertEqual(
                    server.dispatch(_request("notifications/initialized"))["error"][
                        "code"
                    ],
                    -32600,
                )
                self.assertEqual(
                    server.dispatch(_request("tools/list"))["error"]["code"],
                    -32602,
                )
                self.assertIsNone(
                    server.dispatch(
                        {"jsonrpc": "2.0", "method": "notifications/initialized"}
                    )
                )
                listed = server.dispatch(_request("tools/list"))
                self.assertEqual(
                    {tool["name"] for tool in listed["result"]["tools"]}, TOOL_NAMES
                )
                with patch(
                    "reglineage.runtime.mcp._safe_tool_output",
                    new=lambda _name, value: value,
                ):
                    called = server.dispatch(
                        _request(
                            "tools/call",
                            {"name": "list_registered_analyses", "arguments": {}},
                        )
                    )
                self.assertFalse(called["result"]["isError"])


class _Output(io.StringIO):
    def __init__(self) -> None:
        super().__init__()
        self.flushes = 0

    def flush(self) -> None:
        self.flushes += 1
        super().flush()


class RuntimeMCPStdioTest(unittest.TestCase):
    def test_stdio_emits_one_flushed_json_object_per_response(self) -> None:
        source = io.StringIO(
            json.dumps(_request("ping", {"_meta": META}))
            + "\n"
            + json.dumps(
                {"jsonrpc": "2.0", "method": "notifications/initialized"}
            )
            + "\n"
            + "not-json\n"
        )
        output = _Output()
        serve_stdio(RuntimeMCPServer(_Runtime()), source, output)
        responses = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(responses), 2)
        self.assertEqual(responses[0]["id"], 1)
        self.assertEqual(responses[1]["error"]["code"], -32700)
        self.assertEqual(output.flushes, 2)


if __name__ == "__main__":
    unittest.main()
