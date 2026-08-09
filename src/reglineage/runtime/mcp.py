"""Dependency-free newline-delimited JSON-RPC MCP adapter."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from typing import IO, Protocol

from reglineage.agent.egress import (
    FORBIDDEN_VALUE,
    RAW_IDENTIFIER,
    EgressBoundary,
    EgressViolation,
    screen,
)
from reglineage.analytics.models import AggregateOutput, Capability, InsightFinding
from reglineage.canonical import canonical_data, canonical_json
from reglineage.runtime.models import (
    ChangeSet,
    CorrectionHandoff,
    CorrectionInheritance,
    EvidenceChange,
    OperationScope,
    RepairProposal,
    ScopedCapability,
)


PROTOCOL_VERSION = "2026-07-28"
LEGACY_PROTOCOL_VERSIONS = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
SUPPORTED_VERSIONS = (PROTOCOL_VERSION, *LEGACY_PROTOCOL_VERSIONS)
DEFAULT_PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "RegLineage", "version": "0.1.0"}
SERVER_META = {"io.modelcontextprotocol/serverInfo": SERVER_INFO}
_PROTOCOL_META = "io.modelcontextprotocol/protocolVersion"
_CAPABILITIES_META = "io.modelcontextprotocol/clientCapabilities"
_CLIENT_INFO_META = "io.modelcontextprotocol/clientInfo"
_CACHE_TTL_MS = 3_600_000
_BOUNDARY = EgressBoundary.closed(Capability.MODEL_CONTEXT)
_RAW_ROW_KEYS = frozenset({"rows", "raw_rows", "records"})
_DIRECT_IDENTIFIER_KEYS = frozenset(
    {"customer_id", "user_id", "member_id", "email", "identity_token"}
)
_ACTIVE_KEYS = frozenset(
    {"status", "capability_hash", "governance_snapshot_hash", "source_telemetry_delta"}
)
_EXECUTION_KEYS = frozenset(
    {
        "session_id",
        "analysis_id",
        "state",
        "capability_hash",
        "attestation_hash",
        "output_hash",
        "aggregate_outputs",
        "finding",
        "suppression_count",
        "provenance",
    }
)
_LIST_KEYS = frozenset(
    {
        "template_id",
        "output_class",
        "operations",
        "arbitrary_sql",
        "approval_transfer",
        "identity_authenticated",
    }
)


class RuntimeToolAPI(Protocol):
    """The complete runtime surface reachable through MCP."""

    def list_registered_analyses(self) -> object: ...

    def get_capability(self, capability_hash: str) -> object: ...

    def issue_capability(
        self, session_id: str, submitted_agent_label: str
    ) -> object: ...

    def check_capability(self, capability_hash: str) -> object: ...

    def execute(self, capability_hash: str) -> object: ...

    def get_repair_proposal(self, change_set_hash: str) -> object: ...

    def get_correction_handoff(self, handoff_hash: str) -> object: ...

    def inherit_correction(
        self, handoff_hash: str, submitted_agent_label: str
    ) -> object: ...


def _schema(**properties: object) -> dict[str, object]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_HASH = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
_LABEL = {
    "type": "string",
    "minLength": 1,
    "maxLength": 128,
    "description": "Submitted client label; not an authenticated identity.",
}
_SESSION = {
    "type": "string",
    "minLength": 1,
    "maxLength": 128,
    "pattern": "^[A-Za-z0-9:_-]+$",
}
_SPECS: tuple[tuple[str, str, dict[str, object], bool, bool], ...] = (
    (
        "list_registered_analyses",
        "List the fixed analyses registered for governed execution.",
        _schema(),
        True,
        True,
    ),
    (
        "get_capability",
        "Read one immutable scoped capability by its canonical hash.",
        _schema(capability_hash=_HASH),
        True,
        True,
    ),
    (
        "issue_capability",
        "Issue a scoped capability only from an independently approved plan.",
        _schema(session_id=_SESSION, submitted_agent_label=_LABEL),
        False,
        False,
    ),
    (
        "check_capability",
        "Check current governed dependencies for one scoped capability.",
        _schema(capability_hash=_HASH),
        False,
        False,
    ),
    (
        "execute_registered",
        "Use one scoped capability with the fixed registered compiler.",
        _schema(capability_hash=_HASH),
        False,
        False,
    ),
    (
        "get_repair_proposal",
        "Read the deterministic safe proposal for one observed change set.",
        _schema(change_set_hash=_HASH),
        False,
        True,
    ),
    (
        "get_correction_handoff",
        "Freshly verify one published correction handoff by its canonical hash.",
        _schema(handoff_hash=_HASH),
        False,
        False,
    ),
    (
        "inherit_correction",
        "Verify a correction handoff without transferring approval authority.",
        _schema(handoff_hash=_HASH, submitted_agent_label=_LABEL),
        False,
        True,
    ),
)

MCP_TOOLS: tuple[dict[str, object], ...] = tuple(
    {
        "name": name,
        "description": description,
        "inputSchema": schema,
        "annotations": {
            "readOnlyHint": read_only,
            "destructiveHint": False,
            "idempotentHint": idempotent,
            "openWorldHint": False,
        },
    }
    for name, description, schema, read_only, idempotent in _SPECS
)
MCP_TOOL_DEFINITIONS = MCP_TOOLS
_TOOLS_BY_NAME = {str(tool["name"]): tool for tool in MCP_TOOLS}


@dataclass(frozen=True, slots=True)
class _RPCError(Exception):
    code: int
    message: str
    data: object | None = None


def _error(
    request_id: object, code: int, message: str, data: object | None = None
) -> dict[str, object]:
    detail: dict[str, object] = {"code": code, "message": message}
    if data is not None:
        detail["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": detail}


class RuntimeMCPServer:
    """Modern stateless and legacy stateful dispatcher with eight fixed tools."""

    def __init__(self, runtime_service: RuntimeToolAPI) -> None:
        self.runtime_service = runtime_service
        self._legacy_version: str | None = None
        self._legacy_ready = False

    def dispatch(self, request: object) -> dict[str, object] | None:
        request_id = request.get("id") if isinstance(request, Mapping) else None
        notification = (
            isinstance(request, Mapping)
            and "id" not in request
            and request.get("jsonrpc") == "2.0"
            and isinstance(request.get("method"), str)
        )
        try:
            result = self._dispatch(request)
        except _RPCError as exc:
            if notification:
                return None
            return _error(request_id, exc.code, exc.message, exc.data)
        except Exception:
            if notification:
                return None
            return _error(request_id, -32603, "Internal error")
        if notification:
            return None
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    handle = dispatch

    def _dispatch(self, request: object) -> dict[str, object]:
        if not isinstance(request, Mapping):
            raise _RPCError(-32600, "Invalid Request")
        if set(request).difference({"jsonrpc", "id", "method", "params"}):
            raise _RPCError(-32600, "Invalid Request")
        request_id = request.get("id")
        if "id" in request and not (
            request_id is None
            or isinstance(request_id, str)
            or isinstance(request_id, int)
            and not isinstance(request_id, bool)
        ):
            raise _RPCError(-32600, "Invalid Request")
        method = request.get("method")
        if request.get("jsonrpc") != "2.0" or not isinstance(method, str):
            raise _RPCError(-32600, "Invalid Request")
        if "id" not in request and method != "notifications/initialized":
            raise _RPCError(-32600, "Invalid Request")
        params = request.get("params", {})
        if not isinstance(params, Mapping):
            raise _RPCError(-32602, "Invalid params")

        if method == "initialize":
            return self._initialize(params)
        if method == "notifications/initialized":
            if "id" in request:
                raise _RPCError(-32600, "Invalid Request")
            self._only_keys(params, {"_meta"})
            if params.get("_meta") is not None and not isinstance(
                params["_meta"], Mapping
            ):
                raise _RPCError(-32602, "Invalid params")
            if self._legacy_version is None:
                raise _RPCError(-32600, "Legacy session is not initialized")
            self._legacy_ready = True
            return {}

        modern = self._is_modern_request(params.get("_meta"), method)

        if method == "server/discover":
            self._only_keys(params, {"_meta"})
            return {
                "supportedVersions": list(SUPPORTED_VERSIONS),
                "capabilities": {"tools": {"listChanged": False}},
                "_meta": SERVER_META,
                "ttlMs": _CACHE_TTL_MS,
                "cacheScope": "public",
                "resultType": "complete",
            }
        if method == "ping":
            self._only_keys(params, {"_meta"})
            return (
                {"_meta": SERVER_META, "resultType": "complete"}
                if modern
                else {}
            )
        if method == "tools/list":
            self._only_keys(params, {"_meta"})
            return {
                "tools": list(MCP_TOOLS),
                "_meta": SERVER_META,
                "ttlMs": _CACHE_TTL_MS,
                "cacheScope": "public",
                "resultType": "complete",
            }
        if method == "tools/call":
            return self._call_tool(params)
        raise _RPCError(-32601, "Method not found")

    def _is_modern_request(self, meta: object, method: str) -> bool:
        if isinstance(meta, Mapping) and _PROTOCOL_META in meta:
            self._validate_modern_meta(meta)
            return True
        if meta is not None and not isinstance(meta, Mapping):
            raise _RPCError(-32602, "Invalid params")
        if self._legacy_version is None or (
            not self._legacy_ready and method != "ping"
        ):
            raise _RPCError(-32602, "Protocol metadata is required")
        return False

    @staticmethod
    def _validate_modern_meta(meta: Mapping[str, object]) -> None:
        version = meta.get(_PROTOCOL_META)
        if not isinstance(version, str):
            raise _RPCError(-32602, "Invalid params")
        if version != PROTOCOL_VERSION:
            raise _RPCError(
                -32022,
                "Unsupported protocol version",
                {"supported": list(SUPPORTED_VERSIONS)},
            )
        if not isinstance(meta.get(_CAPABILITIES_META), Mapping):
            raise _RPCError(-32602, "Invalid params")
        client_info = meta.get(_CLIENT_INFO_META)
        if client_info is not None and (
            not isinstance(client_info, Mapping)
            or not isinstance(client_info.get("name"), str)
            or not client_info.get("name")
            or not isinstance(client_info.get("version"), str)
            or not client_info.get("version")
        ):
            raise _RPCError(-32602, "Invalid params")

    @staticmethod
    def _only_keys(params: Mapping[str, object], allowed: set[str]) -> None:
        if set(params).difference(allowed):
            raise _RPCError(-32602, "Invalid params")

    def _initialize(self, params: Mapping[str, object]) -> dict[str, object]:
        RuntimeMCPServer._only_keys(
            params, {"protocolVersion", "capabilities", "clientInfo", "_meta"}
        )
        if self._legacy_version is not None:
            raise _RPCError(-32600, "Legacy session is already initialized")
        version = params.get("protocolVersion")
        capabilities = params.get("capabilities")
        client_info = params.get("clientInfo")
        meta = params.get("_meta")
        if (
            not isinstance(version, str)
            or version not in LEGACY_PROTOCOL_VERSIONS
            or not isinstance(capabilities, Mapping)
            or not isinstance(client_info, Mapping)
            or not isinstance(client_info.get("name"), str)
            or not client_info.get("name")
            or not isinstance(client_info.get("version"), str)
            or not client_info.get("version")
            or (meta is not None and not isinstance(meta, Mapping))
        ):
            raise _RPCError(-32602, "Invalid params")
        self._legacy_version = version
        self._legacy_ready = False
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        }

    def _call_tool(self, params: Mapping[str, object]) -> dict[str, object]:
        self._only_keys(params, {"_meta", "name", "arguments"})
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or name not in _TOOLS_BY_NAME:
            raise _RPCError(-32602, "Unknown or missing tool name")
        if not isinstance(arguments, Mapping):
            raise _RPCError(-32602, "Invalid tool arguments")
        values = dict(arguments)
        self._validate_arguments(_TOOLS_BY_NAME[name]["inputSchema"], values)
        try:
            value = _safe_tool_output(
                name, canonical_data(self._invoke(name, values))
            )
            _guard_aggregate_only(value, where=f"mcp.{name}")
            value = screen(value, _BOUNDARY, where=f"mcp.{name}")
        except EgressViolation as exc:
            return self._tool_result(
                {
                    "error": "EgressViolation",
                    "message": "Tool output blocked by the MODEL_CONTEXT boundary",
                    "reason": exc.reason,
                },
                is_error=True,
            )
        except Exception:
            return self._tool_result(
                {
                    "error": "ToolFailure",
                    "message": "Tool failed without releasable details",
                },
                is_error=True,
            )
        return self._tool_result(value, is_error=False)

    @staticmethod
    def _validate_arguments(schema: object, values: dict[str, object]) -> None:
        if not isinstance(schema, Mapping):
            raise _RPCError(-32603, "Internal error")
        properties = schema.get("properties")
        required = schema.get("required")
        if not isinstance(properties, Mapping) or not isinstance(required, list):
            raise _RPCError(-32603, "Internal error")
        if set(values) != set(required):
            raise _RPCError(-32602, "Invalid tool arguments")
        for key, value in values.items():
            field = properties[key]
            if not isinstance(field, Mapping):
                raise _RPCError(-32603, "Internal error")
            if field.get("type") == "string" and (
                not isinstance(value, str) or not value.strip()
            ):
                raise _RPCError(-32602, "Invalid tool arguments")
            pattern = field.get("pattern")
            if isinstance(pattern, str) and (
                not isinstance(value, str) or not re.fullmatch(pattern, value)
            ):
                raise _RPCError(-32602, "Invalid tool arguments")
            maximum = field.get("maxLength")
            if isinstance(maximum, int) and isinstance(value, str) and len(value) > maximum:
                raise _RPCError(-32602, "Invalid tool arguments")
            choices = field.get("enum")
            if isinstance(choices, list) and value not in choices:
                raise _RPCError(-32602, "Invalid tool arguments")

    def _invoke(self, name: str, values: dict[str, object]) -> object:
        if name == "list_registered_analyses":
            return self.runtime_service.list_registered_analyses()
        if name == "get_capability":
            return self.runtime_service.get_capability(values["capability_hash"])
        if name == "issue_capability":
            return self.runtime_service.issue_capability(
                values["session_id"], values["submitted_agent_label"]
            )
        if name == "check_capability":
            return self.runtime_service.check_capability(values["capability_hash"])
        if name == "execute_registered":
            return self.runtime_service.execute(values["capability_hash"])
        if name == "get_repair_proposal":
            return self.runtime_service.get_repair_proposal(values["change_set_hash"])
        if name == "get_correction_handoff":
            return self.runtime_service.get_correction_handoff(values["handoff_hash"])
        return self.runtime_service.inherit_correction(
            values["handoff_hash"], values["submitted_agent_label"]
        )

    @staticmethod
    def _tool_result(value: object, *, is_error: bool) -> dict[str, object]:
        structured = value if isinstance(value, dict) else {"result": value}
        return {
            "content": [{"type": "text", "text": canonical_json(structured)}],
            "structuredContent": structured,
            "isError": is_error,
            "_meta": SERVER_META,
            "resultType": "complete",
        }


def _guard_aggregate_only(value: object, *, where: str) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            child = f"{where}.{key}"
            normalized = str(key).casefold()
            if normalized in _RAW_ROW_KEYS:
                raise EgressViolation(
                    FORBIDDEN_VALUE, child, "raw row containers are not releasable"
                )
            if normalized in _DIRECT_IDENTIFIER_KEYS:
                raise EgressViolation(
                    RAW_IDENTIFIER, child, "direct identifiers are not releasable"
                )
            _guard_aggregate_only(item, where=child)
        return
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, item in enumerate(value):
            _guard_aggregate_only(item, where=f"{where}[{index}]")


def _shape_violation(where: str) -> EgressViolation:
    return EgressViolation(
        FORBIDDEN_VALUE, where, "tool output does not match its closed contract"
    )


def _exact_mapping(
    value: object, expected: frozenset[str], *, where: str
) -> dict[str, object]:
    if not isinstance(value, Mapping) or set(value) != expected:
        raise _shape_violation(where)
    return dict(value)


def _record(
    value: object,
    record_type: type,
    *,
    where: str,
    omit: frozenset[str] = frozenset(),
) -> dict[str, object]:
    expected = frozenset(item.name for item in fields(record_type))
    result = _exact_mapping(value, expected, where=where)
    if record_type is ScopedCapability:
        scopes = result["scopes"]
        if not isinstance(scopes, Sequence) or isinstance(scopes, (str, bytes)):
            raise _shape_violation(f"{where}.scopes")
        for index, scope in enumerate(scopes):
            _record(scope, OperationScope, where=f"{where}.scopes[{index}]")
    elif record_type is ChangeSet:
        changes = result["changes"]
        if not isinstance(changes, Sequence) or isinstance(changes, (str, bytes)):
            raise _shape_violation(f"{where}.changes")
        for index, change in enumerate(changes):
            _record(change, EvidenceChange, where=f"{where}.changes[{index}]")
    return {key: item for key, item in result.items() if key not in omit}


def _safe_tool_output(name: str, value: object) -> object:
    where = f"mcp.{name}"
    if name == "list_registered_analyses":
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
            raise _shape_violation(where)
        return [
            _exact_mapping(item, _LIST_KEYS, where=f"{where}[{index}]")
            for index, item in enumerate(value)
        ]
    if name in {"get_capability", "issue_capability"}:
        return _record(
            value,
            ScopedCapability,
            where=where,
            omit=frozenset({"client_label"}),
        )
    if name == "check_capability":
        if isinstance(value, Mapping) and value.get("status") == "ACTIVE":
            return _exact_mapping(value, _ACTIVE_KEYS, where=where)
        return _record(value, ChangeSet, where=where)
    if name == "execute_registered":
        result = _exact_mapping(value, _EXECUTION_KEYS, where=where)
        aggregates = result["aggregate_outputs"]
        if not isinstance(aggregates, Sequence) or isinstance(
            aggregates, (str, bytes)
        ):
            raise _shape_violation(f"{where}.aggregate_outputs")
        for index, aggregate in enumerate(aggregates):
            _record(
                aggregate,
                AggregateOutput,
                where=f"{where}.aggregate_outputs[{index}]",
            )
        finding = _record(result["finding"], InsightFinding, where=f"{where}.finding")
        provenance = result["provenance"]
        if (
            not isinstance(provenance, Sequence)
            or isinstance(provenance, (str, bytes))
            or list(provenance) != list(finding["provenance_references"])
        ):
            raise _shape_violation(f"{where}.provenance")
        return result
    if name == "get_repair_proposal":
        return _record(value, RepairProposal, where=where)
    if name == "get_correction_handoff":
        result = _exact_mapping(
            value,
            frozenset(
                {
                    "handoff",
                    "approval_transfer",
                    "identity_authenticated",
                    "fresh_read_back_verified",
                }
            ),
            where=where,
        )
        result["handoff"] = _record(
            result["handoff"], CorrectionHandoff, where=f"{where}.handoff"
        )
        return result
    result = _exact_mapping(
        value,
        frozenset(
            {
                "inheritance",
                "capability",
                "approval_transfer",
                "identity_authenticated",
                "fresh_read_back_verified",
            }
        ),
        where=where,
    )
    result["inheritance"] = _record(
        result["inheritance"],
        CorrectionInheritance,
        where=f"{where}.inheritance",
        omit=frozenset({"client_label"}),
    )
    result["capability"] = _record(
        result["capability"],
        ScopedCapability,
        where=f"{where}.capability",
        omit=frozenset({"client_label"}),
    )
    return result


MCPServer = RuntimeMCPServer


def serve_stdio(
    runtime: RuntimeToolAPI | RuntimeMCPServer,
    input_stream: IO[str] | None = None,
    output_stream: IO[str] | None = None,
) -> None:
    """Serve exactly one JSON-RPC object per input line."""

    source = input_stream or sys.stdin
    sink = output_stream or sys.stdout
    server = runtime if isinstance(runtime, RuntimeMCPServer) else RuntimeMCPServer(runtime)
    for line in source:
        if not line.strip():
            continue
        try:
            response = server.dispatch(json.loads(line))
        except (json.JSONDecodeError, UnicodeError):
            response = _error(None, -32700, "Parse error")
        if response is not None:
            sink.write(
                json.dumps(
                    response,
                    ensure_ascii=False,
                    separators=(",", ":"),
                    sort_keys=True,
                    allow_nan=False,
                )
                + "\n"
            )
            sink.flush()


__all__ = [
    "DEFAULT_PROTOCOL_VERSION",
    "LEGACY_PROTOCOL_VERSIONS",
    "MCPServer",
    "MCP_TOOLS",
    "MCP_TOOL_DEFINITIONS",
    "PROTOCOL_VERSION",
    "RuntimeMCPServer",
    "RuntimeToolAPI",
    "SUPPORTED_VERSIONS",
    "serve_stdio",
]
