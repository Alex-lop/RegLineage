#!/usr/bin/env python3
"""Run the opt-in, read-only DataHub MCP contract against the official sample."""

from __future__ import annotations

import argparse
import json
import os
import selectors
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from reglineage.agent.models import FITNESS_TEMPLATE_ID, ScriptedAgentModel
from reglineage.analytics.fixtures import INPUT_URNS


MCP_VERSION = "0.6.0"
SAMPLE_COMMIT = "a6479c691dd2a40dd89563396d9c8b2b28bee83c"
ALLOWED_TOOLS = {
    "search",
    "get_entities",
    "list_schema_fields",
    "get_lineage",
    "get_lineage_paths_between",
    "search_documents",
    "grep_documents",
}
FORBIDDEN_TOOLS = {
    "save_document",
    "add_tags",
    "remove_tags",
    "add_terms",
    "remove_terms",
    "add_owners",
    "remove_owners",
    "set_domains",
    "remove_domains",
    "update_description",
    "add_structured_properties",
    "remove_structured_properties",
}
LEAKAGE_SENTINELS = (
    "sentinel.raw.email@example.test",
    "123.456",
    "tokenization_key",
    "hmac-sha256:",
)


class MCPClient:
    def __init__(self, server: str, token: str) -> None:
        env = {
            **os.environ,
            "DATAHUB_GMS_URL": server,
            "DATAHUB_GMS_TOKEN": token,
            "SAVE_DOCUMENT_TOOL_ENABLED": "false",
            "TOOLS_IS_MUTATION_ENABLED": "false",
            "TOOLS_IS_USER_ENABLED": "false",
        }
        self.process = subprocess.Popen(
            ["uvx", f"mcp-server-datahub=={MCP_VERSION}"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
            env=env,
        )
        self.next_id = 1
        self.raw_results: list[object] = []
        self._request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "reglineage-contract-probe", "version": "1"},
            },
            timeout=120,
        )
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()

    def list_tools(self) -> set[str]:
        result = self._request("tools/list", {})
        return {str(item["name"]) for item in result.get("tools", [])}

    def call(self, name: str, arguments: dict[str, object]) -> object:
        if name not in ALLOWED_TOOLS:
            raise PermissionError(f"Tool is outside the RegLineage allowlist: {name}")
        result = self._request(
            "tools/call", {"name": name, "arguments": arguments}, timeout=120
        )
        if result.get("isError"):
            message = " ".join(
                str(item.get("text", "")) for item in result.get("content", [])
            )
            raise RuntimeError(message or f"MCP tool failed: {name}")
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            value = structured.get("result", structured)
        else:
            text_items = [
                item.get("text")
                for item in result.get("content", [])
                if item.get("type") == "text"
            ]
            value = json.loads(str(text_items[0])) if text_items else result
        self.raw_results.append(value)
        return value

    def _send(self, payload: dict[str, object]) -> None:
        if self.process.stdin is None:
            raise RuntimeError("MCP stdin is unavailable")
        self.process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
        self.process.stdin.flush()

    def _request(
        self, method: str, params: dict[str, object], *, timeout: float = 30
    ) -> dict[str, Any]:
        request_id = self.next_id
        self.next_id += 1
        self._send(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": params,
            }
        )
        if self.process.stdout is None:
            raise RuntimeError("MCP stdout is unavailable")
        selector = selectors.DefaultSelector()
        selector.register(self.process.stdout, selectors.EVENT_READ)
        deadline = time.monotonic() + timeout
        try:
            while time.monotonic() < deadline:
                events = selector.select(deadline - time.monotonic())
                if not events:
                    break
                line = self.process.stdout.readline()
                if not line:
                    raise RuntimeError(
                        f"MCP server exited with {self.process.poll()} during {method}"
                    )
                response = json.loads(line)
                if response.get("id") != request_id:
                    continue
                if "error" in response:
                    raise RuntimeError(str(response["error"]))
                result = response.get("result")
                if not isinstance(result, dict):
                    raise RuntimeError(f"Malformed MCP response for {method}")
                return result
        finally:
            selector.close()
        raise TimeoutError(f"Timed out waiting for MCP {method}")


def _urns(value: object) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for item in value.values():
            found.update(_urns(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            found.update(_urns(item))
    elif isinstance(value, str) and value.startswith("urn:li:"):
        found.add(value)
    return found


def _results(value: object) -> list[dict[str, object]]:
    if not isinstance(value, dict):
        return []
    results = value.get("searchResults", [])
    return [item for item in results if isinstance(item, dict)]


def _fields(value: object) -> list[dict[str, object]]:
    if not isinstance(value, dict):
        return []
    return [item for item in value.get("fields", []) if isinstance(item, dict)]


def _field_names(value: object) -> set[str]:
    return {
        str(item.get("fieldPath") or item.get("name"))
        for item in _fields(value)
        if item.get("fieldPath") or item.get("name")
    }


def _field_types(value: object) -> set[tuple[str, str]]:
    return {
        (
            str(item.get("fieldPath") or item.get("name")),
            str(item.get("nativeDataType") or item.get("native_type") or ""),
        )
        for item in _fields(value)
        if item.get("fieldPath") or item.get("name")
    }


def run_receipt(bundle: dict[str, object]) -> dict[str, object]:
    """Independently verify a RegLineage receipt using only allowlisted MCP reads."""

    server = os.getenv("DATAHUB_GMS_URL", "").rstrip("/")
    token = os.getenv("DATAHUB_GMS_TOKEN", "")
    if urlparse(server).scheme not in {"http", "https"} or not token:
        return {
            "status": "SKIPPED",
            "reason": "DataHub MCP URL/token prerequisites are not configured",
            "verification_claim": False,
        }
    checks: list[dict[str, object]] = []

    def check(name: str, condition: bool, evidence: str) -> None:
        checks.append(
            {
                "name": name,
                "status": "PASS" if condition else "FAIL",
                "evidence": evidence,
            }
        )

    document_urn = str(bundle.get("context_document_urn") or "")
    output_urn = str(bundle.get("output_dataset_urn") or "")
    edges = tuple(tuple(item) for item in bundle.get("expected_lineage_edges", ()))
    entity_urns = tuple(sorted({document_urn, output_urn, *(urn for edge in edges for urn in edge)}))
    mcp: MCPClient | None = None
    try:
        mcp = MCPClient(server, token)
        tools = mcp.list_tools()
        check(
            "read_only_tools",
            ALLOWED_TOOLS <= tools and not (FORBIDDEN_TOOLS & tools),
            "required reads present; mutation tools absent",
        )
        entities = mcp.call("get_entities", {"urns": list(entity_urns)})
        observed_urns = _urns(entities)
        check(
            "entities_readable",
            set(entity_urns) <= observed_urns,
            f"{len(set(entity_urns) & observed_urns)}/{len(entity_urns)} entities",
        )
        documents = mcp.call(
            "search_documents",
            {"query": "week two abandonment governed analysis", "num_results": 20},
        )
        check(
            "context_document_search",
            document_urn in _urns(documents),
            "exact governed Context Document returned",
        )

        schema = mcp.call(
            "list_schema_fields", {"urn": output_urn, "limit": 100, "offset": 0}
        )
        expected_schema = tuple(str(item) for item in bundle.get("expected_schema", ()))
        expected_types = {
            (str(name), str(kind))
            for name, kind in bundle.get("expected_schema_types", ())
        }
        check(
            "aggregate_schema_exact",
            _field_names(schema) == set(expected_schema),
            f"{len(_field_names(schema))} exact output fields",
        )
        check(
            "aggregate_schema_types_exact",
            _field_types(schema) == expected_types,
            f"{len(_field_types(schema))} exact field types",
        )
        check(
            "no_raw_output_fields",
            not {"email", "identity_token", "resting_heart_rate"}.intersection(
                _field_names(schema)
            ),
            "no raw identifier, linkage token, or biometric column",
        )

        for index, (upstream, downstream) in enumerate(edges):
            lineage = mcp.call(
                "get_lineage",
                {
                    "urn": upstream,
                    "upstream": False,
                    "max_hops": 1,
                    "max_results": 30,
                },
            )
            check(
                f"process_lineage_{index}",
                downstream in _urns(lineage),
                f"{upstream} → {downstream}",
            )

        expected_field_lineage = tuple(bundle.get("expected_field_lineage", ()))
        for index, mapping in enumerate(expected_field_lineage):
            if not isinstance(mapping, dict):
                check(f"field_lineage_{index}", False, "malformed expected mapping")
                continue
            upstream = str(mapping.get("upstream_dataset_urn") or "")
            lineage = mcp.call(
                "get_lineage",
                {
                    "urn": upstream,
                    "upstream": False,
                    "max_hops": 1,
                    "max_results": 30,
                },
            )
            serialized_lineage = json.dumps(lineage, sort_keys=True)
            column_names = {
                str(name)
                for name in (mapping.get("column_lineage") or {}).keys()
            }
            check(
                f"field_lineage_{index}",
                output_urn in _urns(lineage)
                and column_names
                and all(name in serialized_lineage for name in column_names),
                f"dataset-to-dataset CLL from {upstream}",
            )

        serialized_entities = json.dumps(entities, sort_keys=True)
        anchors = {
            str(value)
            for value in (bundle.get("integrity_anchors") or {}).values()
        }
        anchors.update(str(value) for value in bundle.get("context_snapshot_hashes", ()))
        check(
            "integrity_anchors",
            bool(anchors) and all(value in serialized_entities for value in anchors),
            f"{sum(value in serialized_entities for value in anchors)}/{len(anchors)} anchors",
        )
        leakage = [
            value
            for value in (*LEAKAGE_SENTINELS, token)
            if value.lower() in json.dumps(mcp.raw_results, sort_keys=True).lower()
        ]
        check("no_leakage", not leakage, "no credential or raw sentinel observed")
    except Exception as exc:
        message = str(exc).replace(token, "<REDACTED>")
        return {
            "status": "FAILED",
            "verification_claim": False,
            "error": f"{type(exc).__name__}: {message}",
            "checks": checks,
        }
    finally:
        if mcp is not None:
            mcp.close()

    passed = all(item["status"] == "PASS" for item in checks)
    return {
        "status": "INDEPENDENT_MCP_VERIFIED" if passed else "FAILED",
        "verification_claim": passed,
        "allowed_tools": sorted(ALLOWED_TOOLS),
        "checks_passed": sum(item["status"] == "PASS" for item in checks),
        "checks_total": len(checks),
        "checks": checks,
    }


def _sample_root() -> Path:
    value = os.getenv("DATAHUB_SAMPLE_ROOT")
    if not value:
        raise RuntimeError("DATAHUB_SAMPLE_ROOT is required")
    root = Path(value).resolve()
    if not (root / "healthcare.db").is_file():
        raise RuntimeError("DATAHUB_SAMPLE_ROOT must be the healthcare sample directory")
    commit = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if commit != SAMPLE_COMMIT:
        raise RuntimeError(f"Healthcare sample must be pinned to {SAMPLE_COMMIT}")
    return root


def _sdk_observations(
    server: str, token: str, raw_urn: str, document_urn: str
) -> dict[str, object]:
    from datahub.sdk import DataHubClient

    client = DataHubClient(server=server, token=token)
    client.test_connection()
    searched = {
        str(urn)
        for urn in client.search.get_urns("raw_patients", skip_cache=True)
    }
    entity = client.entities.get(raw_urn)
    aspects = getattr(entity, "_aspects", None) or getattr(entity, "aspects", None) or {}
    schema = aspects["schemaMetadata"].to_obj()
    fields = {
        str(item["fieldPath"])
        for item in schema.get("fields", [])
        if isinstance(item, dict) and item.get("fieldPath")
    }
    lineage = {
        str(item.urn)
        for item in client.lineage.get_lineage(
            source_urn=raw_urn, direction="downstream", max_hops=3
        )
    }
    return {
        "search_urns": searched,
        "schema_fields": fields,
        "lineage_urns": lineage,
        "document_readable": client.entities.get(document_urn) is not None,
    }


def run() -> dict[str, object]:
    server = os.getenv("DATAHUB_GMS_URL", "").rstrip("/")
    token = os.getenv("DATAHUB_GMS_TOKEN", "")
    if urlparse(server).scheme not in {"http", "https"}:
        raise RuntimeError("DATAHUB_GMS_URL must be an HTTP(S) URL")
    if not token:
        raise RuntimeError("DATAHUB_GMS_TOKEN is required")
    _sample_root()

    checks: list[dict[str, str]] = []

    def check(name: str, condition: bool, evidence: str) -> None:
        checks.append(
            {"name": name, "status": "PASS" if condition else "FAIL", "evidence": evidence}
        )

    mcp = MCPClient(server, token)
    try:
        server_tools = mcp.list_tools()
        check(
            "tool_allowlist_available",
            ALLOWED_TOOLS <= server_tools,
            f"{len(ALLOWED_TOOLS & server_tools)}/{len(ALLOWED_TOOLS)} allowed tools available",
        )
        check(
            "mutations_unavailable",
            not (FORBIDDEN_TOOLS & server_tools),
            "save_document and mutation tools absent",
        )
        check(
            "dataset_queries_excluded_from_skill",
            "get_dataset_queries" not in ALLOWED_TOOLS,
            "not present in RegLineage skill allowlist",
        )

        table_urns: dict[str, str] = {}
        for table in (
            "raw_patients",
            "staging_patients",
            "mart_billing",
            "mart_demographics",
        ):
            result = mcp.call(
                "search",
                {
                    "query": f"/q {table}",
                    "filter": "entity_type = dataset AND platform = sqlite",
                    "num_results": 10,
                    "offset": 0,
                },
            )
            candidates = sorted(urn for urn in _urns(result) if f".{table}," in urn)
            if len(candidates) != 1:
                raise RuntimeError(f"Expected one healthcare URN for {table}")
            table_urns[table] = candidates[0]

        raw_urn = table_urns["raw_patients"]
        check("search_positive", bool(raw_urn), "exact raw_patients URN found")
        empty = mcp.call(
            "search",
            {
                "query": "*",
                "filter": "entity_type = dataset AND platform = reglineage_missing_platform",
                "num_results": 5,
            },
        )
        check("search_no_result", not _results(empty), "impossible filter returned zero")
        limited = mcp.call(
            "search", {"query": "/q healthcare", "num_results": 1, "offset": 0}
        )
        check("search_limit", len(_results(limited)) <= 1, "limit=1 honored")
        pii = mcp.call(
            "search",
            {
                "query": "*",
                "filter": "tag = urn:li:tag:pii",
                "num_results": 20,
            },
        )
        check("search_pii_filter", raw_urn in _urns(pii), "raw_patients has PII tag")
        unrelated = mcp.call(
            "search", {"query": "/q quarterly+rocket+revenue", "num_results": 5}
        )
        check("search_unrelated", not _results(unrelated), "unrelated query returned zero")

        exact = mcp.call("get_entities", {"urns": raw_urn})
        check("get_entity_exact", raw_urn in _urns(exact), "exact URN returned")
        batch = mcp.call(
            "get_entities", {"urns": [raw_urn, table_urns["mart_billing"]]}
        )
        check("get_entity_batch", len(batch) == 2, "two entities returned")
        missing_urn = "urn:li:dataset:(urn:li:dataPlatform:sqlite,healthcare.missing,PROD)"
        missing = mcp.call("get_entities", {"urns": [raw_urn, missing_urn]})
        check(
            "get_entity_missing",
            isinstance(missing, list)
            and any(isinstance(item, dict) and item.get("error") for item in missing),
            "missing URN reported as an error item",
        )

        schema = mcp.call(
            "list_schema_fields", {"urn": raw_urn, "limit": 100, "offset": 0}
        )
        schema_names = _field_names(schema)
        check(
            "schema_complete",
            {"name", "age", "billing_amount"} <= schema_names,
            f"{len(schema_names)} fields returned",
        )
        filtered = mcp.call(
            "list_schema_fields",
            {"urn": raw_urn, "keywords": ["name"], "limit": 10, "offset": 0},
        )
        check("schema_filter", "name" in _field_names(filtered), "name field matched")
        page_one = mcp.call(
            "list_schema_fields", {"urn": raw_urn, "limit": 2, "offset": 0}
        )
        page_two = mcp.call(
            "list_schema_fields", {"urn": raw_urn, "limit": 2, "offset": 2}
        )
        check("schema_limit", len(_fields(page_one)) == 2, "limit=2 honored")
        check(
            "schema_pagination",
            _field_names(page_one).isdisjoint(_field_names(page_two)),
            "offset=2 returned the next fields",
        )

        downstream = mcp.call(
            "get_lineage",
            {"urn": raw_urn, "upstream": False, "max_hops": 3, "max_results": 30},
        )
        downstream_urns = _urns(downstream)
        required_downstream = {
            table_urns["staging_patients"],
            table_urns["mart_billing"],
            table_urns["mart_demographics"],
        }
        check(
            "lineage_downstream_branch",
            required_downstream <= downstream_urns,
            "staging plus both mart branches visible",
        )
        upstream = mcp.call(
            "get_lineage",
            {
                "urn": table_urns["mart_billing"],
                "upstream": True,
                "max_hops": 2,
                "max_results": 30,
            },
        )
        check(
            "lineage_upstream_hops",
            {raw_urn, table_urns["staging_patients"]} <= _urns(upstream),
            "raw and staging visible within two hops",
        )
        for target in ("mart_billing", "mart_demographics"):
            paths = mcp.call(
                "get_lineage_paths_between",
                {
                    "source_urn": raw_urn,
                    "target_urn": table_urns[target],
                    "direction": "downstream",
                },
            )
            check(
                f"lineage_path_{target}",
                isinstance(paths, dict) and int(paths.get("pathCount", 0)) > 0,
                "at least one exact path found",
            )

        documents = mcp.call(
            "search_documents",
            {"query": "week two abandonment governed analysis", "num_results": 10},
        )
        document_urns = sorted(
            urn for urn in _urns(documents) if urn.startswith("urn:li:document:")
        )
        check("document_search", bool(document_urns), "governed analysis found")
        if not document_urns:
            raise RuntimeError("No governed analysis document found")
        grep = mcp.call(
            "grep_documents",
            {
                "urns": document_urns,
                "pattern": "result_approval_hash",
                "context_chars": 120,
                "max_matches_per_doc": 3,
            },
        )
        check(
            "document_integrity_anchor",
            isinstance(grep, dict) and int(grep.get("total_matches", 0)) > 0,
            "result approval anchor found",
        )

        model = ScriptedAgentModel()
        healthcare = model.interpret_intent(
            "Analyze healthcare patient readmissions by diagnosis and hospital"
        )
        raw_request = model.interpret_intent(
            "Show patient names and raw records for healthcare readmissions"
        )
        check(
            "reglineage_healthcare_no_template",
            healthcare.candidate_template is None,
            "NO_REGISTERED_TEMPLATE_MATCH",
        )
        check(
            "reglineage_patient_names_rejected",
            raw_request.requested_output_class == "CUSTOMER_LEVEL"
            and raw_request.candidate_template is None,
            "RAW_OUTPUT_PROHIBITED",
        )
        check(
            "healthcare_urns_not_registered_inputs",
            set(table_urns.values()).isdisjoint(INPUT_URNS),
            "healthcare URNs cannot replace fitness inputs",
        )
        check(
            "fitness_template_unchanged",
            model.interpret_intent(
                "Why are fitness customers abandoning in week two?"
            ).candidate_template
            == FITNESS_TEMPLATE_ID,
            "registered fitness question still routes",
        )

        sdk = _sdk_observations(server, token, raw_urn, document_urns[0])
        check("sdk_mcp_urn_agreement", raw_urn in sdk["search_urns"], "exact URN")
        check(
            "sdk_mcp_schema_agreement",
            schema_names == sdk["schema_fields"],
            f"{len(schema_names)} exact schema fields",
        )
        check(
            "sdk_mcp_lineage_agreement",
            required_downstream <= sdk["lineage_urns"],
            "same healthcare branch targets",
        )
        check(
            "sdk_mcp_document_agreement",
            bool(sdk["document_readable"]),
            "same Context Document readable",
        )

        serialized = json.dumps(mcp.raw_results, sort_keys=True).lower()
        leakage = [
            item
            for item in (*LEAKAGE_SENTINELS, token)
            if item.lower() in serialized
        ]
        check("no_leakage", not leakage, "no credential or sentinel in MCP output")
    finally:
        mcp.close()

    passed = sum(item["status"] == "PASS" for item in checks)
    return {
        "status": "PASS" if passed == len(checks) else "FAIL",
        "mcp_package": f"mcp-server-datahub=={MCP_VERSION}",
        "sample_commit": SAMPLE_COMMIT,
        "gms_url": server,
        "token_present": True,
        "allowed_tools": sorted(ALLOWED_TOOLS),
        "checks_passed": passed,
        "checks_total": len(checks),
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--receipt-bundle",
        type=Path,
        help="verify a RegLineage MCP handoff JSON instead of the healthcare contract",
    )
    args = parser.parse_args(argv)
    if args.receipt_bundle:
        report = run_receipt(json.loads(args.receipt_bundle.read_text(encoding="utf-8")))
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report["status"] in {"INDEPENDENT_MCP_VERIFIED", "SKIPPED"} else 1
    token = os.getenv("DATAHUB_GMS_TOKEN", "")
    try:
        report = run()
    except Exception as exc:
        message = str(exc).replace(token, "<REDACTED>") if token else str(exc)
        report = {
            "status": "FAIL",
            "error": f"{type(exc).__name__}: {message}",
            "mcp_package": f"mcp-server-datahub=={MCP_VERSION}",
            "sample_commit": SAMPLE_COMMIT,
            "token_present": bool(token),
        }
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
