"""Client-neutral MCP adapter for the governed RegLineage runtime."""

from .contracts import EvidenceStatement, GovernedResponse, TerminalBackend, ToolDenied
from .server import INSTRUCTIONS, MCPServer, serve_stdio

__all__ = [
    "EvidenceStatement",
    "GovernedResponse",
    "INSTRUCTIONS",
    "MCPServer",
    "TerminalBackend",
    "ToolDenied",
    "serve_stdio",
]
