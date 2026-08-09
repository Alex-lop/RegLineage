"""Deterministic 22-step terminal rehearsal with durable raw evidence."""

from __future__ import annotations

import json
import multiprocessing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping

from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.composition import TaxiSlice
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


def _second_client(
    root: str,
    stage_path: str,
    window: dict[str, str],
    output_path: str,
) -> None:
    service = TaxiSlice(root, stage_path=stage_path, clock_started_at=START)
    try:
        discovered = tuple(
            (item.manifest.tool_id, item.manifest.version, item.lifecycle.value)
            for item in service.registry.discover()
        )
        if (BOROUGH_TOOL_ID, BOROUGH_VERSION, "ACTIVE") not in discovered:
            raise RuntimeError("Fresh process did not discover active borough-v2")
        plan = service.create_plan(
            BOROUGH_TOOL_ID,
            BOROUGH_VERSION,
            client_id="codex-fresh-process",
            client_kind="codex",
            now=START + timedelta(minutes=2),
            parameters=window,
        )
        request = service.request_plan_approval(plan, now=START + timedelta(minutes=2, seconds=1))
        plan_approval = service.approve_request(
            request.request_id,
            reviewer="second-client-plan-reviewer",
            rationale="Approve exact fresh borough-v2 plan.",
            now=START + timedelta(minutes=2, seconds=2),
        )
        lease = service.issue_plan_lease(
            plan,
            plan_approval,
            lease_id="lease:borough-analysis:fresh-client",
            now=START + timedelta(minutes=2, seconds=3),
        )
        result = service.execute_and_seal(
            plan,
            plan_approval,
            lease,
            execution_id="execution:borough:fresh-client",
            result_id="result:borough:fresh-client",
            now=START + timedelta(minutes=2, seconds=4),
        )
        result_request = service.request_result_approval(
            result,
            client_id=plan.client_id,
            now=START + timedelta(minutes=2, seconds=5),
        )
        result_approval = service.approve_request(
            result_request.request_id,
            reviewer="second-client-result-reviewer",
            rationale="Approve exact fresh borough-v2 aggregate candidate.",
            now=START + timedelta(minutes=2, seconds=6),
        )
        released = service.release_result(
            result,
            result_approval,
            plan_approval,
            lease,
            now=START + timedelta(minutes=2, seconds=7),
        )
        Path(output_path).write_text(
            canonical_json(
                {
                    "truth_label": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST",
                    "discovered": discovered,
                    "plan_id": plan.plan_id,
                    "plan_hash": plan.plan_hash,
                    "plan_approval_hash": plan_approval.approval_hash,
                    "result_hash": result.result_hash,
                    "result_approval_hash": result_approval.approval_hash,
                    "release_hash": released.release_hash,
                    "aggregate": released.output,
                }
            )
            + "\n",
            encoding="utf-8",
        )
    finally:
        service.close()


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
        steps.append({"step": 1, "status": "PROVEN", "watermark": replay.source_watermark, "truth_label": "LOCAL_LIVE_REPLAY"})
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
        steps.append({"step": 2, "status": "PROVEN", "truth_label": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST", "tool_count": 21})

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
        steps.append({"step": 8, "status": "PROVEN", "mutation_hash": mutation.mutation_hash, "truth_label": "INJECTED_GOVERNANCE_EVENT"})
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
        steps.append({"step": 18, "status": "PROVEN", "truth_label": second["truth_label"], "discovered": second["discovered"]})
        steps.append({"step": 19, "status": "PROVEN", "plan_hash": second["plan_hash"]})
        steps.append({"step": 20, "status": "PROVEN", "plan_approval_hash": second["plan_approval_hash"]})
        steps.append({"step": 21, "status": "PROVEN", "result_hash": second["result_hash"], "result_approval_hash": second["result_approval_hash"]})
        steps.append({"step": 22, "status": "PROVEN", "release_hash": second["release_hash"], "aggregate": second["aggregate"], "truth_label": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST"})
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
