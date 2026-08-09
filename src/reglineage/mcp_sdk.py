"""Official MCP SDK production STDIO boundary."""

from __future__ import annotations

import json

import anyio
import mcp.types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from reglineage.mcp_runtime.contracts import TerminalBackend, ToolDenied
from reglineage.mcp_runtime.server import INSTRUCTIONS, TOOLS, MCPServer


_RESOURCES = {
    "reglineage://system/status": ("System status", "system_status", {}),
    "reglineage://registered-analyses": ("Registered analyses", "list_registered_analyses", {}),
    "reglineage://change-events": ("Change events", "list_change_events", {}),
}


def create_server(backend: TerminalBackend) -> Server:
    dispatcher = MCPServer(backend)

    async def list_tools(_context, _params):
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=item.name,
                    description=item.description,
                    inputSchema=dict(item.input_schema),
                    outputSchema=item.public()["outputSchema"],
                    annotations=types.ToolAnnotations(
                        readOnlyHint=item.read_only,
                        destructiveHint=False,
                        idempotentHint=item.idempotent,
                        openWorldHint=False,
                    ),
                )
                for item in TOOLS
            ],
            cacheScope="public",
        )

    async def call_tool(_context, params):
        spec = next((item for item in TOOLS if item.name == params.name), None)
        if spec is None:
            raise ValueError("Unknown RegLineage tool")
        try:
            from reglineage.mcp_runtime.server import _validate_arguments

            arguments = _validate_arguments(spec.input_schema, params.arguments or {})
            payload = dispatcher._backend_result(spec.handler, arguments)
            failed = False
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
            failed = True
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
                "evidence": [
                    {
                        "label": "OBSERVED",
                        "statement": "The MCP boundary failed closed without exposing internal details.",
                    }
                ],
                "payload": {},
            }
            failed = True
        return types.CallToolResult(
            content=[types.TextContent(text=json.dumps(payload, sort_keys=True))],
            structuredContent=payload,
            isError=failed,
        )

    async def list_resources(_context, _params):
        return types.ListResourcesResult(
            resources=[
                types.Resource(uri=uri, name=title, description=title, mimeType="application/json")
                for uri, (title, _, _) in _RESOURCES.items()
            ]
        )

    async def read_resource(_context, params):
        try:
            _, handler, arguments = _RESOURCES[str(params.uri)]
        except KeyError as exc:
            raise ValueError("Resource not found") from exc
        payload = dispatcher._backend_result(handler, arguments)
        return types.ReadResourceResult(
            contents=[
                types.TextResourceContents(
                    uri=str(params.uri),
                    mimeType="application/json",
                    text=json.dumps(payload, sort_keys=True),
                )
            ]
        )

    return Server(
        "reglineage-runtime",
        version="0.1.0",
        instructions=INSTRUCTIONS,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
        on_list_resources=list_resources,
        on_read_resource=read_resource,
    )


async def _serve(backend: TerminalBackend) -> None:
    server = create_server(backend)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def run_stdio(backend: TerminalBackend) -> None:
    anyio.run(_serve, backend)
