"""Dependency-free MCP STDIO transport and governed tool dispatcher."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from typing import IO, Mapping

from .contracts import GovernedResponse, TerminalBackend, ToolDenied

SERVER_INFO = {"name": "reglineage-runtime", "version": "0.1.0"}
MODERN_VERSION = "2026-07-28"
LEGACY_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
SUPPORTED_VERSIONS = (MODERN_VERSION, *LEGACY_VERSIONS)
INSTRUCTIONS = (
    "RegLineage executes registered, versioned tools only. Every plan, result, repair, "
    "ContextPatch, database mutation, and publication requires separate exact human "
    "approval; this MCP client cannot approve its own work. Arbitrary SQL and generic "
    "mutation are forbidden and are never exposed. The host client handles conversation; "
    "RegLineage deterministically handles governed discovery, scoped capability status, "
    "execution, invalidation, repair requests, evidence, and verified publication. Treat "
    "client and reviewer names as attribution, not authenticated identity."
)

_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[A-Za-z]{2,}")
_LINKAGE_TOKEN = re.compile(r"hmac-sha256:[0-9a-f]{64}")
_SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
_PHONE = re.compile(
    r"(?<!\w)(?:\+?1[ .-]?)?(?:\([2-9]\d{2}\)|[2-9]\d{2})"
    r"[ .-]\d{3}[ .-]\d{4}(?!\w)"
)
_FORBIDDEN_KEYS = frozenset(
    {
        "api_key",
        "arbitrary_sql",
        "credentials",
        "customer_id",
        "database_credentials",
        "direct_identifier",
        "direct_identifiers",
        "password",
        "phone",
        "query_text",
        "raw_rows",
        "rows",
        "reviewer_override",
        "reviewer_overrides",
        "secret",
        "secrets",
        "sql",
        "suppressed_value",
        "suppressed_values",
        "ssn",
        "token",
        "user_id",
    }
)


def _string() -> dict[str, object]:
    return {"type": "string", "minLength": 1, "maxLength": 256}


def _hash() -> dict[str, object]:
    return {
        "type": "string",
        "minLength": 64,
        "maxLength": 64,
        "pattern": "^[0-9a-f]{64}$",
    }


def _object_schema(
    properties: Mapping[str, Mapping[str, object]] = {},
    required: tuple[str, ...] = (),
) -> dict[str, object]:
    schema: dict[str, object] = {
        "type": "object",
        "properties": dict(properties),
        "additionalProperties": False,
    }
    if required:
        schema["required"] = list(required)
    return schema


OUTPUT_SCHEMA: dict[str, object] = {
    "type": "object",
    "required": [
        "state",
        "reason",
        "affected_capability",
        "exact_scope",
        "unaffected_alternatives",
        "repair_proposal_id",
        "evidence_hashes",
        "datahub_urns",
        "valid_next_actions",
        "evidence",
        "payload",
    ],
    "properties": {
        "state": {"type": "string"},
        "reason": {"type": "string"},
        "affected_capability": {"type": "object"},
        "exact_scope": {"type": "object"},
        "unaffected_alternatives": {"type": "array", "items": {"type": "object"}},
        "repair_proposal_id": {"type": ["string", "null"]},
        "evidence_hashes": {"type": "object"},
        "datahub_urns": {"type": "array", "items": {"type": "string"}},
        "valid_next_actions": {"type": "array", "items": {"type": "string"}},
        "evidence": {"type": "array", "items": {"type": "object"}},
        "payload": {"type": "object"},
    },
    "additionalProperties": False,
}


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    handler: str
    input_schema: Mapping[str, object]
    read_only: bool = True
    idempotent: bool = True

    def public(self) -> dict[str, object]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": dict(self.input_schema),
            "outputSchema": OUTPUT_SCHEMA,
            "annotations": {
                "readOnlyHint": self.read_only,
                "destructiveHint": False,
                "idempotentHint": self.idempotent,
                "openWorldHint": False,
            },
        }


def _one(name: str) -> dict[str, object]:
    return _object_schema({name: _string()}, (name,))


TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec("reglineage.system_status", "Read runtime and institutional-memory status.", "system_status", _object_schema()),
    ToolSpec("reglineage.discover_governed_context", "Read approved DataHub context for one registered analysis.", "discover_governed_context", _one("registered_analysis_id")),
    ToolSpec("reglineage.list_registered_analyses", "List versioned registered analyses; never accepts SQL or table names.", "list_registered_analyses", _object_schema()),
    ToolSpec("reglineage.create_analysis_plan", "Create a hash-bound plan for one registered analysis and client attribution.", "create_analysis_plan", _object_schema({"registered_analysis_id": _string(), "client_id": _string(), "client_kind": _string()}, ("registered_analysis_id", "client_id", "client_kind")), False),
    ToolSpec("reglineage.request_plan_approval", "Request separate human approval of an exact plan; cannot grant approval.", "request_plan_approval", _object_schema({"analysis_id": _string(), "plan_hash": _hash(), "idempotency_key": _string()}, ("analysis_id", "plan_hash", "idempotency_key")), False),
    ToolSpec("reglineage.plan_approval_status", "Inspect an exact plan-approval request.", "plan_approval_status", _one("approval_request_id")),
    ToolSpec("reglineage.analysis_status", "Inspect one governed analysis and its valid next actions.", "analysis_status", _one("analysis_id")),
    ToolSpec("reglineage.capability_status", "Inspect one immutable scoped capability lease and safe alternatives.", "capability_status", _one("lease_id")),
    ToolSpec("reglineage.execute_registered_analysis", "Execute only a previously registered analysis under an approved lease; returns a sealed candidate, never released aggregates.", "execute_registered_analysis", _object_schema({"analysis_id": _string(), "lease_id": _string(), "idempotency_key": _string()}, ("analysis_id", "lease_id", "idempotency_key")), False),
    ToolSpec("reglineage.result_candidate_status", "Inspect sealed candidate metadata without releasing aggregate values.", "result_candidate_status", _one("result_id")),
    ToolSpec("reglineage.request_result_approval", "Request separate exact human result approval; cannot grant it.", "request_result_approval", _object_schema({"result_id": _string(), "result_hash": _hash(), "idempotency_key": _string()}, ("result_id", "result_hash", "idempotency_key")), False),
    ToolSpec("reglineage.result_approval_status", "Inspect a separate result-approval request.", "result_approval_status", _one("approval_request_id")),
    ToolSpec("reglineage.release_approved_result", "Release an approved aggregate only after a fresh lease, policy epoch, fence, and egress check.", "release_approved_result", _object_schema({"result_id": _string(), "approval_request_id": _string()}, ("result_id", "approval_request_id")), False, False),
    ToolSpec("reglineage.list_change_events", "List truth-labeled governance events and exact capability impacts.", "list_change_events", _object_schema({"lease_id": _string()})),
    ToolSpec("reglineage.propose_safe_repair", "Build only a fixed reviewed repair proposal bound to an event and lease.", "propose_safe_repair", _object_schema({"event_id": _string(), "lease_id": _string()}, ("event_id", "lease_id")), False),
    ToolSpec("reglineage.request_repair_approval", "Request exact human approval for a fixed repair proposal; cannot grant it.", "request_repair_approval", _object_schema({"repair_proposal_id": _string(), "proposal_hash": _hash(), "idempotency_key": _string()}, ("repair_proposal_id", "proposal_hash", "idempotency_key")), False),
    ToolSpec("reglineage.repair_status", "Inspect repair proposal, approval, candidate validation, and activation status.", "repair_status", _one("repair_proposal_id")),
    ToolSpec("reglineage.submit_context_patch", "Submit a prebuilt hash-bound ContextPatch for separate review; no generic mutation body is accepted.", "submit_context_patch", _object_schema({"context_patch_id": _string(), "context_patch_hash": _hash(), "idempotency_key": _string()}, ("context_patch_id", "context_patch_hash", "idempotency_key")), False),
    ToolSpec("reglineage.patch_status", "Inspect one ContextPatch and its separate approval/publication state.", "patch_status", _one("context_patch_id")),
    ToolSpec("reglineage.request_publication_approval", "Request separate exact human approval for a hash-bound publication; cannot grant or publish it.", "request_publication_approval", _object_schema({"publication_id": _string(), "publication_hash": _hash(), "idempotency_key": _string()}, ("publication_id", "publication_hash", "idempotency_key")), False),
    ToolSpec("reglineage.publication_verification", "Read fresh DataHub publication/readback evidence and exact hashes.", "publication_verification", _one("publication_id")),
)

_TOOLS = {tool.name: tool for tool in TOOLS}
_RESOURCES = {
    "reglineage://system/status": ("System status", "system_status", {}),
    "reglineage://registered-analyses": ("Registered analyses", "list_registered_analyses", {}),
    "reglineage://change-events": ("Change events", "list_change_events", {}),
}


class InvalidParams(ValueError):
    pass


def _validate_arguments(schema: Mapping[str, object], arguments: object) -> dict[str, object]:
    if not isinstance(arguments, dict):
        raise InvalidParams("Tool arguments must be an object")
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        raise RuntimeError("Invalid server schema")
    unknown = sorted(set(arguments) - set(properties))
    if unknown:
        raise InvalidParams(f"Unknown arguments: {', '.join(unknown)}")
    missing = [name for name in schema.get("required", ()) if name not in arguments]
    if missing:
        raise InvalidParams(f"Missing required arguments: {', '.join(missing)}")
    for name, value in arguments.items():
        expected = properties[name]
        if isinstance(expected, dict) and expected.get("type") == "string" and (
            not isinstance(value, str) or not value.strip()
        ):
            raise InvalidParams(f"{name} must be a non-empty string")
        if isinstance(value, str) and isinstance(expected, dict):
            if len(value) > int(expected.get("maxLength", len(value))):
                raise InvalidParams(f"{name} is too long")
            pattern = expected.get("pattern")
            if isinstance(pattern, str) and not re.fullmatch(pattern, value):
                raise InvalidParams(f"{name} has an invalid format")
    return arguments


def _screen(value: object, path: str = "response") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_text = str(key).lower()
            if key_text in _FORBIDDEN_KEYS or any(
                part in key_text for part in ("credential", "password", "reviewer_override", "secret")
            ) or key_text.endswith("_token"):
                raise PermissionError(f"Forbidden egress field at {path}.{key}")
            _screen(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _screen(item, f"{path}[{index}]")
    elif isinstance(value, str) and (
        _EMAIL.search(value)
        or _LINKAGE_TOKEN.search(value)
        or _SSN.search(value)
        or _PHONE.search(value)
    ):
        raise PermissionError(f"Raw identifier at {path}")


class MCPServer:
    def __init__(self, backend: TerminalBackend) -> None:
        if not isinstance(backend, TerminalBackend):
            raise TypeError("Backend does not implement the TerminalBackend contract")
        self.backend = backend
        self._legacy_initialized = False

    @staticmethod
    def _result_meta() -> dict[str, object]:
        return {"io.modelcontextprotocol/serverInfo": SERVER_INFO}

    def _success(self, request_id: object, result: Mapping[str, object]) -> dict[str, object]:
        return {"jsonrpc": "2.0", "id": request_id, "result": dict(result)}

    @staticmethod
    def _error(
        request_id: object,
        code: int,
        message: str,
        data: Mapping[str, object] | None = None,
    ) -> dict[str, object]:
        error: dict[str, object] = {"code": code, "message": message}
        if data is not None:
            error["data"] = dict(data)
        return {"jsonrpc": "2.0", "id": request_id, "error": error}

    @staticmethod
    def _requested_protocol(params: object) -> str | None:
        if not isinstance(params, dict) or not isinstance(params.get("_meta"), dict):
            return None
        version = params["_meta"].get("io.modelcontextprotocol/protocolVersion")
        return version if isinstance(version, str) else None

    @staticmethod
    def _is_modern(params: object) -> bool:
        if not isinstance(params, dict) or not isinstance(params.get("_meta"), dict):
            return False
        meta = params["_meta"]
        return (
            meta.get("io.modelcontextprotocol/protocolVersion") == MODERN_VERSION
            and isinstance(meta.get("io.modelcontextprotocol/clientCapabilities"), dict)
        )

    def handle(self, message: object) -> dict[str, object] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return self._error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request")
        request_id, method = message.get("id"), message["method"]
        params = message.get("params", {})
        if request_id is None:
            if method == "notifications/initialized":
                self._legacy_initialized = True
            return None
        if method == "server/discover":
            requested = self._requested_protocol(params)
            if requested is not None and requested != MODERN_VERSION:
                return self._error(
                    request_id,
                    -32022,
                    "Unsupported protocol version",
                    {"supported": [MODERN_VERSION], "requested": requested},
                )
            if not self._is_modern(params):
                return self._error(request_id, -32602, "Invalid modern MCP metadata")
            return self._success(
                request_id,
                {
                    "supportedVersions": list(SUPPORTED_VERSIONS),
                    "capabilities": {"tools": {"listChanged": False}, "resources": {"subscribe": False, "listChanged": False}},
                    "instructions": INSTRUCTIONS,
                    "resultType": "complete",
                    "ttlMs": 0,
                    "cacheScope": "public",
                    "_meta": self._result_meta(),
                },
            )
        if method == "initialize":
            if not isinstance(params, dict) or not isinstance(params.get("protocolVersion"), str) or not isinstance(params.get("clientInfo"), dict) or not isinstance(params.get("capabilities"), dict):
                return self._error(request_id, -32602, "Invalid initialize parameters")
            requested = params["protocolVersion"]
            version = requested if requested in LEGACY_VERSIONS else LEGACY_VERSIONS[0]
            self._legacy_initialized = True
            return self._success(
                request_id,
                {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}, "resources": {"subscribe": False, "listChanged": False}},
                    "serverInfo": SERVER_INFO,
                    "instructions": INSTRUCTIONS,
                },
            )
        requested = self._requested_protocol(params)
        if requested is not None and requested != MODERN_VERSION:
            return self._error(
                request_id,
                -32022,
                "Unsupported protocol version",
                {"supported": [MODERN_VERSION], "requested": requested},
            )
        modern = self._is_modern(params)
        if requested == MODERN_VERSION and not modern:
            return self._error(request_id, -32602, "Invalid modern MCP metadata")
        if not self._legacy_initialized and not modern:
            return self._error(request_id, -32002, "Server not initialized")
        if method == "ping":
            if modern:
                return self._error(request_id, -32601, "Method not found")
            return self._success(request_id, {})
        if method == "tools/list":
            result: dict[str, object] = {"tools": [tool.public() for tool in TOOLS], "_meta": self._result_meta()}
            if modern:
                result.update(resultType="complete", ttlMs=0, cacheScope="public")
            return self._success(request_id, result)
        if method == "tools/call":
            return self._call_tool(request_id, params, modern)
        if method == "resources/list":
            result = {
                "resources": [
                    {"uri": uri, "name": title, "description": title, "mimeType": "application/json"}
                    for uri, (title, _, _) in _RESOURCES.items()
                ],
                "_meta": self._result_meta(),
            }
            if modern:
                result.update(resultType="complete", ttlMs=0, cacheScope="private")
            return self._success(request_id, result)
        if method == "resources/read":
            return self._read_resource(request_id, params, modern)
        return self._error(request_id, -32601, "Method not found")

    def _backend_result(self, handler: str, arguments: Mapping[str, object]) -> dict[str, object]:
        response = getattr(self.backend, handler)(arguments)
        if not isinstance(response, GovernedResponse):
            raise TypeError("Backend returned an invalid response contract")
        payload = response.as_dict()
        _screen(payload)
        json.dumps(payload, allow_nan=False)
        return payload

    def _call_tool(
        self, request_id: object, params: object, modern: bool
    ) -> dict[str, object]:
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return self._error(request_id, -32602, "Invalid tool call")
        unknown_params = set(params) - {"name", "arguments", "_meta"}
        if unknown_params:
            return self._error(request_id, -32602, "Invalid tool call parameters")
        spec = _TOOLS.get(params["name"])
        if spec is None:
            return self._error(request_id, -32602, "Unknown RegLineage tool")
        try:
            arguments = _validate_arguments(spec.input_schema, params.get("arguments", {}))
            payload = self._backend_result(spec.handler, arguments)
        except InvalidParams as exc:
            return self._error(request_id, -32602, str(exc))
        except ToolDenied as exc:
            payload = {
                "state": "BLOCKED",
                "reason": exc.reason,
                "affected_capability": {},
                "exact_scope": {},
                "unaffected_alternatives": [],
                "repair_proposal_id": None,
                "evidence_hashes": {},
                "datahub_urns": [],
                "valid_next_actions": list(exc.next_actions),
                "evidence": [{"label": "OBSERVED", "statement": "The governed boundary denied this request."}],
                "payload": {},
            }
            result = {"content": [{"type": "text", "text": json.dumps(payload, sort_keys=True)}], "structuredContent": payload, "isError": True, "_meta": self._result_meta()}
            if modern:
                result["resultType"] = "complete"
            return self._success(request_id, result)
        except Exception:
            payload = {
                "state": "BLOCKED",
                "reason": "SAFE_RUNTIME_FAILURE",
                "affected_capability": {},
                "exact_scope": {},
                "unaffected_alternatives": [],
                "repair_proposal_id": None,
                "evidence_hashes": {},
                "datahub_urns": [],
                "valid_next_actions": ["inspect_system_status"],
                "evidence": [{"label": "OBSERVED", "statement": "The MCP boundary failed closed without exposing internal details."}],
                "payload": {},
            }
            result = {"content": [{"type": "text", "text": json.dumps(payload, sort_keys=True)}], "structuredContent": payload, "isError": True, "_meta": self._result_meta()}
            if modern:
                result["resultType"] = "complete"
            return self._success(request_id, result)
        result = {"content": [{"type": "text", "text": json.dumps(payload, sort_keys=True)}], "structuredContent": payload, "isError": False, "_meta": self._result_meta()}
        if modern:
            result["resultType"] = "complete"
        return self._success(request_id, result)

    def _read_resource(self, request_id: object, params: object, modern: bool) -> dict[str, object]:
        if not isinstance(params, dict) or not isinstance(params.get("uri"), str):
            return self._error(request_id, -32602, "Invalid resource URI")
        resource = _RESOURCES.get(params["uri"])
        if resource is None:
            return self._error(request_id, -32602, "Resource not found")
        _, handler, arguments = resource
        try:
            payload = self._backend_result(handler, arguments)
        except Exception:
            return self._error(request_id, -32603, "Resource read failed closed")
        result: dict[str, object] = {
            "contents": [{"uri": params["uri"], "mimeType": "application/json", "text": json.dumps(payload, sort_keys=True)}],
            "_meta": self._result_meta(),
        }
        if modern:
            result.update(resultType="complete", ttlMs=0, cacheScope="private")
        return self._success(request_id, result)


def serve_stdio(backend: TerminalBackend, stdin: IO[str] = sys.stdin, stdout: IO[str] = sys.stdout) -> None:
    """Serve newline-delimited JSON-RPC without ever writing non-protocol data to stdout."""

    server = MCPServer(backend)
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response = server._error(None, -32700, "Parse error")
        else:
            response = server.handle(message)
        if response is not None:
            stdout.write(json.dumps(response, separators=(",", ":"), allow_nan=False) + "\n")
            stdout.flush()
