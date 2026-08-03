"""Secret-safe readiness check for the external read-only DataHub MCP server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

EXPECTED_TOOLS = {
    "search",
    "get_entities",
    "list_schema_fields",
    "get_lineage",
    "get_lineage_paths_between",
    "search_documents",
    "grep_documents",
}


def main() -> int:
    server = os.getenv("DATAHUB_GMS_URL", "http://localhost:8080").rstrip("/")
    token = os.getenv("DATAHUB_GMS_TOKEN")
    config = _codex_config()
    transport = config.get("transport", {})
    configured_tools = set(config.get("enabled_tools") or ())
    flags = transport.get("env", {})
    package_pin = "mcp-server-datahub==0.6.0" in transport.get("args", ())
    token_forwarded = "DATAHUB_GMS_TOKEN" in transport.get("env_vars", ())
    gms_health = _health(server)
    sdk_auth = _sdk_connection(server, token) if token else "TOKEN_NOT_AVAILABLE"
    mutations_disabled = all(
        flags.get(name) == "false"
        for name in (
            "SAVE_DOCUMENT_TOOL_ENABLED",
            "TOOLS_IS_MUTATION_ENABLED",
            "TOOLS_IS_USER_ENABLED",
        )
    )
    restart_required = not all(
        (
            package_pin,
            token_forwarded,
            bool(token),
            configured_tools == EXPECTED_TOOLS,
            mutations_disabled,
            config.get("startup_timeout_sec") == 120,
        )
    )
    report = {
        "gms_health": gms_health,
        "authenticated_sdk_connection": sdk_auth,
        "package_pin": "mcp-server-datahub==0.6.0" if package_pin else "MISMATCH",
        "token_available": bool(token),
        "token_forwarded_by_name": token_forwarded,
        "configured_tool_allowlist": sorted(configured_tools),
        "allowlist_exact": configured_tools == EXPECTED_TOOLS,
        "mutation_flags_disabled": mutations_disabled,
        "codex_restart_required": restart_required,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if not restart_required and gms_health == "HEALTHY" and sdk_auth == "AUTHENTICATED" else 1


def _codex_config() -> dict[str, object]:
    try:
        result = subprocess.run(
            ["codex", "mcp", "get", "datahub-readonly", "--json"],
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(result.stdout)
    except (FileNotFoundError, subprocess.CalledProcessError, json.JSONDecodeError):
        return {}


def _health(server: str) -> str:
    try:
        with urlopen(f"{server}/health", timeout=2) as response:
            return "HEALTHY" if response.status == 200 else f"HTTP_{response.status}"
    except HTTPError as exc:
        return f"HTTP_{exc.code}"
    except (URLError, TimeoutError, OSError):
        return "UNREACHABLE"


def _sdk_connection(server: str, token: str) -> str:
    try:
        from datahub.sdk import DataHubClient

        DataHubClient(server=server, token=token).test_connection()
        return "AUTHENTICATED"
    except Exception as exc:
        return "AUTHENTICATION_FAILED" if "401" in str(exc) else "CONNECTION_FAILED"


if __name__ == "__main__":
    sys.exit(main())
