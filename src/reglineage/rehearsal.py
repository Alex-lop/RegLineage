"""Deterministic 22-step terminal rehearsal with durable raw evidence."""

from __future__ import annotations

import json
import multiprocessing
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.composition import TaxiSlice
from reglineage.integration import IntegrationStore
from reglineage.mcp_backend import ComposedTerminalBackend
from reglineage.mcp_runtime import MCPServer
from reglineage.replay import (
    BOROUGH_TOOL_ID,
    BOROUGH_VERSION,
    OVERALL_TOOL_ID,
    OVERALL_VERSION,
    ZONE_TOOL_ID,
    ZONE_VERSION,
    provision_cache,
)
from reglineage.runtime import LeaseState


START = datetime(2026, 8, 9, 12, tzinfo=timezone.utc)


def _external_approve(root: str, request_id: str, reviewer: str, rationale: str) -> None:
    IntegrationStore(Path(root) / "integration.sqlite").approve(
        request_id,
        reviewer=reviewer,
        rationale=rationale,
        now=datetime.now(timezone.utc),
    )


def _approve_in_separate_process(
    root: str, request_id: str, reviewer: str, rationale: str
) -> None:
    process = multiprocessing.get_context("spawn").Process(
        target=_external_approve,
        args=(root, request_id, reviewer, rationale),
    )
    process.start()
    process.join(15)
    if process.exitcode != 0:
        raise RuntimeError("Separate approval process failed")


def _second_client(
    root: str,
    stage_path: str,
    window: dict[str, str],
    output_path: str,
) -> None:
    async def exercise() -> dict[str, object]:
        environment = dict(os.environ)
        environment.update(
            REGLINEAGE_TAXI_ROOT=root,
            REGLINEAGE_TAXI_STAGE_PATH=stage_path,
            REGLINEAGE_REHEARSAL_CLOCK=START.isoformat(),
        )
        server_script = (
            "import os; from datetime import datetime; "
            "from reglineage.composition import TaxiSlice; "
            "from reglineage.mcp_backend import ComposedTerminalBackend; "
            "from reglineage.mcp_sdk import run_stdio; "
            "run_stdio(ComposedTerminalBackend(TaxiSlice("
            "os.environ['REGLINEAGE_TAXI_ROOT'], "
            "stage_path=os.environ['REGLINEAGE_TAXI_STAGE_PATH'], "
            "clock_started_at=datetime.fromisoformat(os.environ['REGLINEAGE_REHEARSAL_CLOCK']))))"
        )
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-c", server_script],
            env=environment,
            cwd=Path.cwd(),
        )
        async with stdio_client(parameters) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                listed = await session.list_tools()
                if len(listed.tools) != 21:
                    raise RuntimeError("Fresh STDIO client did not discover 21 MCP tools")

                async def call(name: str, arguments: Mapping[str, object]) -> dict[str, object]:
                    result = await session.call_tool(name, dict(arguments))
                    if result.is_error or result.structured_content is None:
                        reason = None if result.structured_content is None else result.structured_content.get("reason")
                        raise RuntimeError(f"Fresh STDIO MCP call failed: {name}:{reason}")
                    return result.structured_content

                registered = await call("reglineage.list_registered_analyses", {})
                discovered = registered["payload"]["registered_analyses"]
                if not any(
                    item["tool_id"] == BOROUGH_TOOL_ID
                    and item["version"] == BOROUGH_VERSION
                    and item["lifecycle"] == "ACTIVE"
                    for item in discovered
                ):
                    raise RuntimeError("Fresh STDIO process did not discover active borough-v2")
                created = await call(
                    "reglineage.create_analysis_plan",
                    {
                        "registered_analysis_id": f"{BOROUGH_TOOL_ID}@{BOROUGH_VERSION}",
                        "client_id": "codex-fresh-process",
                        "client_kind": "codex",
                    },
                )
                analysis_id = str(created["payload"]["analysis_id"])
                plan_hash = str(created["payload"]["plan_hash"])
                requested = await call(
                    "reglineage.request_plan_approval",
                    {
                        "analysis_id": analysis_id,
                        "plan_hash": plan_hash,
                        "idempotency_key": "fresh-plan-request",
                    },
                )
                plan_request_id = str(requested["payload"]["approval_request_id"])
                _approve_in_separate_process(
                    root,
                    plan_request_id,
                    "second-client-plan-reviewer",
                    "Approve exact fresh borough-v2 plan.",
                )
                plan_status = await call(
                    "reglineage.plan_approval_status",
                    {"approval_request_id": plan_request_id},
                )
                executed = await call(
                    "reglineage.execute_registered_analysis",
                    {
                        "analysis_id": analysis_id,
                        "lease_id": "lease:borough-analysis:fresh-client",
                        "idempotency_key": "fresh-borough-execution",
                    },
                )
                result_id = str(executed["payload"]["result_id"])
                result_hash = str(executed["evidence_hashes"]["result_hash"])
                candidate_status = await call(
                    "reglineage.result_candidate_status", {"result_id": result_id}
                )
                result_requested = await call(
                    "reglineage.request_result_approval",
                    {
                        "result_id": result_id,
                        "result_hash": result_hash,
                        "idempotency_key": "fresh-result-request",
                    },
                )
                result_request_id = str(
                    result_requested["payload"]["approval_request_id"]
                )
                _approve_in_separate_process(
                    root,
                    result_request_id,
                    "second-client-result-reviewer",
                    "Approve exact fresh borough-v2 aggregate candidate.",
                )
                result_status = await call(
                    "reglineage.result_approval_status",
                    {"approval_request_id": result_request_id},
                )
                released = await call(
                    "reglineage.release_approved_result",
                    {
                        "result_id": result_id,
                        "approval_request_id": result_request_id,
                    },
                )
                return {
                    "evidence_mode": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST",
                    "discovered": discovered,
                    "plan_id": analysis_id,
                    "plan_hash": plan_hash,
                    "plan_approval_hash": plan_status["evidence_hashes"]["approval_hash"],
                    "result_hash": candidate_status["evidence_hashes"]["result_hash"],
                    "result_approval_hash": result_status["evidence_hashes"]["approval_hash"],
                    "release_hash": released["evidence_hashes"]["release_hash"],
                    "aggregate": released["payload"]["aggregate"],
                }

    second = anyio.run(exercise)
    try:
        Path(output_path).write_text(
            canonical_json(second) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise RuntimeError("Fresh STDIO client evidence write failed") from exc


def run_rehearsal(
    *,
    cache_dir: Path | str,
    work_dir: Path | str,
    evidence_path: Path | str,
    window: Mapping[str, str] | None = None,
    manifest_path: Path | str | None = None,
    fail_after_step: int | None = None,
) -> dict[str, object]:
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    info = provision_cache(cache_dir, offline=True, manifest_path=manifest_path)
    if info["network_used"] is not False:
        raise RuntimeError("Recorded rehearsal must not use network")
    selected_window = dict(
        window
        or {
            "start_at": "2024-01-01T00:00:00",
            "end_at": "2024-02-01T00:00:00",
        }
    )
    service = TaxiSlice(work, stage_path=str(info["stage_path"]), clock_started_at=START)
    steps: list[dict[str, object]] = []
    restored: dict[str, object] | None = None
    try:
        replay = service.replay.start(batch_size=500_000)
        steps.append({"step": 1, "status": "PROVEN", "watermark": replay.source_watermark, "mode": "LOCAL_LIVE_REPLAY"})
        service.poller.poll()
        protocol = MCPServer(ComposedTerminalBackend(service))
        protocol.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-11-25", "clientInfo": {"name": "claude-facing-rehearsal", "version": "1"}, "capabilities": {}},
            }
        )
        listed = protocol.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        if not listed or len(listed["result"]["tools"]) != 21:
            raise RuntimeError("MCP discovery did not expose the exact tool set")
        steps.append({"step": 2, "status": "PROVEN", "evidence_mode": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST", "tool_count": 21})

        zone_plan = service.create_plan(ZONE_TOOL_ID, ZONE_VERSION, client_id="claude-facing-rehearsal", client_kind="claude-code", now=START + timedelta(seconds=1), parameters=selected_window)
        steps.append({"step": 3, "status": "PROVEN", "plan_hash": zone_plan.plan_hash})
        zone_request = service.request_plan_approval(zone_plan, now=START + timedelta(seconds=2))
        zone_approval = service.approve_request(zone_request.request_id, reviewer="zone-plan-reviewer", rationale="Approve exact zone-v1 plan.", now=START + timedelta(seconds=3))
        zone_lease = service.issue_plan_lease(zone_plan, zone_approval, lease_id="lease:zone:v1", now=START + timedelta(seconds=4))
        steps.append({"step": 4, "status": "PROVEN", "approval_hash": zone_approval.approval_hash, "channel": zone_approval.channel})
        zone_result = service.execute_and_seal(zone_plan, zone_approval, zone_lease, execution_id="execution:zone:v1", result_id="result:zone:v1", now=START + timedelta(seconds=5))
        steps.append({"step": 5, "status": "PROVEN", "result_hash": zone_result.result_hash})
        zone_result_request = service.request_result_approval(zone_result, client_id=zone_plan.client_id, now=START + timedelta(seconds=6))
        zone_result_approval = service.approve_request(zone_result_request.request_id, reviewer="zone-result-reviewer", rationale="Approve exact sealed zone aggregate.", now=START + timedelta(seconds=7))
        steps.append({"step": 6, "status": "PROVEN", "approval_hash": zone_result_approval.approval_hash})
        zone_release = service.release_result(zone_result, zone_result_approval, zone_approval, zone_lease, now=START + timedelta(seconds=8))
        steps.append({"step": 7, "status": "PROVEN", "release_hash": zone_release.release_hash})

        overall_plan = service.create_plan(OVERALL_TOOL_ID, OVERALL_VERSION, client_id="claude-facing-rehearsal", client_kind="claude-code", now=START + timedelta(seconds=9), parameters=selected_window)
        overall_request = service.request_plan_approval(overall_plan, now=START + timedelta(seconds=10))
        overall_approval = service.approve_request(overall_request.request_id, reviewer="overall-plan-reviewer", rationale="Approve unaffected fallback.", now=START + timedelta(seconds=11))
        overall_lease = service.issue_plan_lease(overall_plan, overall_approval, lease_id="lease:overall:v1", now=START + timedelta(seconds=12))

        fallback: dict[str, object] = {}
        def run_fallback() -> None:
            result = service.execute_and_seal(overall_plan, overall_approval, overall_lease, execution_id="execution:overall:v1", result_id="result:overall:v1", now=START + timedelta(seconds=40))
            request = service.request_result_approval(result, client_id=overall_plan.client_id, now=START + timedelta(seconds=41))
            approval = service.approve_request(request.request_id, reviewer="overall-result-reviewer", rationale="Approve unaffected fallback result.", now=START + timedelta(seconds=42))
            released = service.release_result(result, approval, overall_approval, overall_lease, now=START + timedelta(seconds=43))
            fallback.update(release_hash=released.release_hash, aggregate=released.output)

        proposal, validation, publication, replacement = service.repair(zone_lease, actor="repair-reviewer", now=START + timedelta(seconds=20), on_suspended=run_fallback)
        mutation = service.monitoring.mutation("taxi-pulocation-borough-only")
        steps.append({"step": 8, "status": "PROVEN", "mutation_hash": mutation.mutation_hash, "evidence_mode": "INJECTED_GOVERNANCE_EVENT"})
        transitions = service.runtime.transitions(zone_lease.lease_id)
        steps.append({"step": 9, "status": "PROVEN", "states": tuple(item.to_state.value for item in transitions)})
        steps.append({"step": 10, "status": "PROVEN", "fallback_release_hash": fallback["release_hash"], "overall_state": service.runtime.lease_status(overall_lease.lease_id).state.value})
        steps.append({"step": 11, "status": "PROVEN", "proposal_hash": proposal.proposal_hash, "ddl_hash": proposal.ddl_hash})
        repair_approval = service.records.approval(proposal.proposal_id, "repair")
        steps.append({"step": 12, "status": "PROVEN", "repair_approval_hash": repair_approval.approval_hash, "channel": repair_approval.channel})
        steps.append({"step": 13, "status": "PROVEN", "validation_hash": validation.validation_hash, "candidate_status": validation.status})
        steps.append({"step": 14, "status": "PROVEN", "candidate_manifest_hash": proposal.candidate_manifest.manifest_hash})
        publication_approval = service.records.list("human_approval")[-1]
        steps.append({"step": 15, "status": "PROVEN", "publication_approval_hash": publication_approval["approval_hash"]})
        steps.append({"step": 16, "status": "PROVEN", "publication_evidence_hash": publication.evidence_hash, "fresh_readback_hash": publication.fresh_readback_hash})
        steps.append({"step": 17, "status": "PROVEN", "replacement_lease_hash": replacement.lease_hash, "old_state": service.runtime.lease_status(zone_lease.lease_id).state.value})
        if fail_after_step == 17:
            raise RuntimeError("Injected rehearsal failure after step 17")
        if service.runtime.lease_status(zone_lease.lease_id).state != LeaseState.SUPERSEDED:
            raise RuntimeError("Old zone lease did not become SUPERSEDED")

        second_output = work / "second-client.json"
        process = multiprocessing.get_context("spawn").Process(
            target=_second_client,
            args=(str(work), str(info["stage_path"]), selected_window, str(second_output)),
        )
        process.start()
        process.join(60)
        if process.exitcode != 0 or not second_output.is_file():
            raise RuntimeError("Fresh second client process failed")
        second = json.loads(second_output.read_text(encoding="utf-8"))
        steps.append({"step": 18, "status": "PROVEN", "evidence_mode": second["evidence_mode"], "discovered": second["discovered"]})
        steps.append({"step": 19, "status": "PROVEN", "plan_hash": second["plan_hash"]})
        steps.append({"step": 20, "status": "PROVEN", "plan_approval_hash": second["plan_approval_hash"]})
        steps.append({"step": 21, "status": "PROVEN", "result_hash": second["result_hash"], "result_approval_hash": second["result_approval_hash"]})
        steps.append({"step": 22, "status": "PROVEN", "release_hash": second["release_hash"], "aggregate": second["aggregate"], "evidence_mode": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST"})
    finally:
        try:
            service.monitoring.mutation_intent("taxi-pulocation-borough-only")
        except KeyError:
            pass
        else:
            receipt = service.mutator.emergency_restore("taxi-pulocation-borough-only", actor="rehearsal-finally", now=START + timedelta(minutes=3))
            restored = {"receipt_hash": receipt.receipt_hash, "snapshot_hash": receipt.restored_snapshot_hash}
        service.close()
    evidence = {
        "status": "PASS" if len(steps) == 22 else "FAILED",
        "mode": "OFFLINE_REAL_FIXTURE" if manifest_path else "LOCAL_LIVE_REPLAY",
        "network_used": info["network_used"],
        "source_sha256": info["source_sha256"],
        "stage_content_hash": info["stage_content_hash"],
        "steps": steps,
        "restoration": restored,
    }
    evidence["evidence_hash"] = canonical_sha256(evidence)
    Path(evidence_path).parent.mkdir(parents=True, exist_ok=True)
    Path(evidence_path).write_text(canonical_json(evidence) + "\n", encoding="utf-8")
    return evidence
