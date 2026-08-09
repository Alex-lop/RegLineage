"""Trusted local entry point for an Agent-5-provided backend factory."""

from __future__ import annotations

import argparse
import importlib

from .contracts import TerminalBackend
from .server import serve_stdio


def main() -> None:
    parser = argparse.ArgumentParser(description="RegLineage governed MCP STDIO server")
    parser.add_argument("--factory", required=True, help="Trusted module:function backend factory")
    args = parser.parse_args()
    module_name, separator, function_name = args.factory.partition(":")
    if not separator or not module_name or not function_name:
        parser.error("--factory must be module:function")
    backend = getattr(importlib.import_module(module_name), function_name)()
    if not isinstance(backend, TerminalBackend):
        parser.error("factory did not return a TerminalBackend")
    try:
        serve_stdio(backend)
    finally:
        close = getattr(backend, "close", None)
        if callable(close):
            close()


if __name__ == "__main__":
    main()
