"""Deterministic 22-step terminal rehearsal with durable raw evidence."""

from __future__ import annotations

import json
import multiprocessing
import os
import pty
import select
import subprocess
import sys
import time
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Mapping

import anyio
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.composition import RepairAwaitingApproval, TaxiSlice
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

StepObserver = Callable[[Mapping[str, object]], None]
BeforeRestore = Callable[[TaxiSlice, tuple[Mapping[str, object], ...]], bool | None]


def _now_after(*values: datetime) -> datetime:
    current = datetime.now(timezone.utc)
    latest = max(values, default=current)
    return current if current > latest else latest + timedelta(microseconds=1)


def _approve_via_cli(
    root: str, request_id: str, reviewer: str, rationale: str
) -> None:
    environment = dict(os.environ)
    environment.update(
        REGLINEAGE_TAXI_ROOT=root,
        REGLINEAGE_DATAHUB_MODE="synthetic",
    )
    master, slave = pty.openpty()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "reglineage",
            "taxi-approve",
            request_id,
            "--reviewer",
            reviewer,
            "--rationale",
            rationale,
        ],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=environment,
        cwd=Path.cwd(),
        close_fds=True,
    )
    os.close(slave)
    output = bytearray()
    deadline = time.monotonic() + 15
    try:
        os.write(master, f"APPROVE {request_id}\n".encode())
        while process.poll() is None:
            if time.monotonic() >= deadline:
                process.kill()
                process.wait()
                raise RuntimeError("taxi-approve CLI timed out")
            readable, _, _ = select.select((master,), (), (), 0.1)
            if readable:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output.extend(chunk)
        process.wait(timeout=max(0.1, deadline - time.monotonic()))
        while True:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            output.extend(chunk)
    except subprocess.TimeoutExpired as exc:
        process.kill()
        process.wait()
        raise RuntimeError("taxi-approve CLI timed out") from exc
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        os.close(master)
    if process.returncode != 0:
        raise RuntimeError(
            "taxi-approve CLI failed: " + output.decode(errors="replace")[-1000:]
        )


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
                _approve_via_cli(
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
                _approve_via_cli(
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
                    "lease_id": "lease:borough-analysis:fresh-client",
                    "plan_approval_hash": plan_status["evidence_hashes"]["approval_hash"],
                    "plan_approval_process": "SEPARATE_TAXI_APPROVE_CLI_PTY",
                    "result_hash": candidate_status["evidence_hashes"]["result_hash"],
                    "result_id": result_id,
                    "result_approval_hash": result_status["evidence_hashes"]["approval_hash"],
                    "result_approval_process": "SEPARATE_TAXI_APPROVE_CLI_PTY",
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
    step_observer: StepObserver | None = None,
    before_restore: BeforeRestore | None = None,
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
    capture_interrupted = False

    def record(
        step: dict[str, object],
        *,
        presentation: Mapping[str, object] | None = None,
    ) -> None:
        steps.append(step)
        if step_observer is not None:
            display = deepcopy(step)
            if presentation is not None:
                display.update(deepcopy(dict(presentation)))
            step_observer(display)

    try:
        replay = service.replay.start(batch_size=500_000)
        baseline = service.poller.poll()
        record({"step": 1, "status": "PROVEN", "watermark": replay.source_watermark, "mode": "LOCAL_LIVE_REPLAY", "readiness": "BASELINE_READY", "baseline_observation_id": baseline.observation.observation_id, "baseline_snapshot_hash": baseline.observation.current_snapshot_hash})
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
        record({"step": 2, "status": "PROVEN", "evidence_mode": "CLIENT_NEUTRAL_IN_PROCESS_PROTOCOL_TEST", "tool_count": 21})

        zone_plan = service.create_plan(ZONE_TOOL_ID, ZONE_VERSION, client_id="claude-facing-rehearsal", client_kind="claude-code", now=START + timedelta(seconds=1), parameters=selected_window)
        record({"step": 3, "status": "PROVEN", "plan_hash": zone_plan.plan_hash})
        zone_request = service.request_plan_approval(zone_plan, now=START + timedelta(seconds=2))
        _approve_via_cli(str(work), zone_request.request_id, "zone-plan-reviewer", "Approve exact zone-v1 plan.")
        zone_approval = service.records.approval(zone_plan.plan_id, "plan")
        zone_lease = service.issue_plan_lease(zone_plan, zone_approval, lease_id="lease:zone:v1", now=_now_after(zone_approval.approved_at))
        if not zone_approval.approved_at < zone_lease.issued_at:
            raise RuntimeError("Plan approval did not precede lease issuance")
        record({"step": 4, "status": "PROVEN", "approval_hash": zone_approval.approval_hash, "channel": zone_approval.channel, "approval_process": "SEPARATE_TAXI_APPROVE_CLI_PTY", "approval_precedes_authorized_action": True})
        zone_result = service.execute_and_seal(zone_plan, zone_approval, zone_lease, execution_id="execution:zone:v1", result_id="result:zone:v1", now=_now_after(zone_lease.issued_at))
        record({"step": 5, "status": "PROVEN", "result_hash": zone_result.result_hash})
        zone_result_request = service.request_result_approval(zone_result, client_id=zone_plan.client_id, now=_now_after(zone_result.created_at))
        _approve_via_cli(str(work), zone_result_request.request_id, "zone-result-reviewer", "Approve exact sealed zone aggregate.")
        zone_result_approval = service.records.approval(zone_result.result_id, "result")
        record({"step": 6, "status": "PROVEN", "approval_hash": zone_result_approval.approval_hash, "channel": zone_result_approval.channel, "approval_process": "SEPARATE_TAXI_APPROVE_CLI_PTY", "approval_precedes_authorized_action": True})
        zone_release_time = _now_after(zone_result_approval.approved_at)
        if not zone_result_approval.approved_at < zone_release_time:
            raise RuntimeError("Result approval did not precede release")
        zone_release = service.release_result(zone_result, zone_result_approval, zone_approval, zone_lease, now=zone_release_time)
        record({"step": 7, "status": "PROVEN", "release_hash": zone_release.release_hash})

        overall_plan = service.create_plan(OVERALL_TOOL_ID, OVERALL_VERSION, client_id="claude-facing-rehearsal", client_kind="claude-code", now=START + timedelta(seconds=9), parameters=selected_window)
        overall_request = service.request_plan_approval(overall_plan, now=START + timedelta(seconds=10))
        _approve_via_cli(str(work), overall_request.request_id, "overall-plan-reviewer", "Approve unaffected fallback.")
        overall_approval = service.records.approval(overall_plan.plan_id, "plan")
        overall_lease = service.issue_plan_lease(overall_plan, overall_approval, lease_id="lease:overall:v1", now=_now_after(overall_approval.approved_at))
        if not overall_approval.approved_at < overall_lease.issued_at:
            raise RuntimeError("Fallback plan approval did not precede lease issuance")

        fallback: dict[str, object] = {
            "plan_approval_hash": overall_approval.approval_hash,
            "plan_approval_process": "SEPARATE_TAXI_APPROVE_CLI_PTY",
            "plan_approval_precedes_authorized_action": True,
        }
        def run_fallback() -> None:
            result = service.execute_and_seal(overall_plan, overall_approval, overall_lease, execution_id="execution:overall:v1", result_id="result:overall:v1", now=_now_after(overall_lease.issued_at))
            request = service.request_result_approval(result, client_id=overall_plan.client_id, now=_now_after(result.created_at))
            _approve_via_cli(str(work), request.request_id, "overall-result-reviewer", "Approve unaffected fallback result.")
            approval = service.records.approval(result.result_id, "result")
            release_time = _now_after(approval.approved_at)
            if not approval.approved_at < release_time:
                raise RuntimeError("Fallback result approval did not precede release")
            released = service.release_result(result, approval, overall_approval, overall_lease, now=release_time)
            fallback.update(
                release_hash=released.release_hash,
                aggregate=released.output,
                result_approval_hash=approval.approval_hash,
                result_approval_process="SEPARATE_TAXI_APPROVE_CLI_PTY",
                result_approval_precedes_authorized_action=True,
            )

        mutation = service.mutator.inject_borough_only(
            "taxi-pulocation-borough-only",
            actor="external-datahub-admin",
            now=_now_after(overall_lease.issued_at),
        )
        record({"step": 8, "status": "PROVEN", "mutation_hash": mutation.mutation_hash, "evidence_mode": "INJECTED_GOVERNANCE_EVENT"})
        polled, delivered = service.poller.poll_and_assess(service.runtime)
        if polled.event is None or not service.monitoring.event_delivered(polled.event.event_id):
            raise RuntimeError("Separate watcher poll did not durably deliver the injected event")
        event_id = service.mutator.bind_observation(
            mutation.mutation_id, polled.event.event_id
        )
        observed_event = service.monitoring.event(event_id)
        if observed_event.event_id != event_id or not delivered:
            raise RuntimeError("Durable event lookup differs from watcher delivery")
        transitions = service.runtime.transitions(zone_lease.lease_id)
        record({"step": 9, "status": "PROVEN", "event_id": event_id, "observation_id": polled.observation.observation_id, "observation_truth_label": polled.observation.truth_label.value, "event_truth_label": observed_event.truth_label.value, "event_source": observed_event.source, "event_effect": observed_event.effect.value, "event_delivered": service.monitoring.event_delivered(event_id), "states": tuple(item.to_state.value for item in transitions)})

        try:
            service.repair(
                zone_lease,
                event_id=event_id,
                now=_now_after(
                    overall_lease.issued_at,
                    observed_event.observed_at,
                    polled.observation.observed_at,
                ),
                on_suspended=run_fallback,
            )
        except RepairAwaitingApproval as pending:
            if pending.approval_kind != "repair":
                raise RuntimeError("Repair did not pause for its exact approval") from pending
            repair_wait = pending
        else:
            raise RuntimeError("Repair mutated the candidate before human approval")
        proposal_record = service.records.load("repair_proposal", repair_wait.subject_id)
        record(
            {"step": 10, "status": "PROVEN", "fallback_release_hash": fallback["release_hash"], "overall_state": service.runtime.lease_status(overall_lease.lease_id).state.value, "fallback_plan_approval_hash": fallback["plan_approval_hash"], "fallback_plan_approval_process": fallback["plan_approval_process"], "fallback_plan_approval_precedes_authorized_action": fallback["plan_approval_precedes_authorized_action"], "fallback_result_approval_hash": fallback["result_approval_hash"], "fallback_result_approval_process": fallback["result_approval_process"], "fallback_result_approval_precedes_authorized_action": fallback["result_approval_precedes_authorized_action"]},
            presentation={
                "zone_state": service.runtime.lease_status(zone_lease.lease_id).state.value,
            },
        )
        record({"step": 11, "status": "PROVEN", "proposal_hash": proposal_record["proposal_hash"], "ddl_hash": proposal_record["ddl_hash"]})
        _approve_via_cli(str(work), repair_wait.request_id, "repair-reviewer", "Approve exact fixed borough repair proposal.")
        repair_approval = service.records.approval(repair_wait.subject_id, "repair")
        record({"step": 12, "status": "PROVEN", "repair_approval_hash": repair_approval.approval_hash, "channel": repair_approval.channel, "approval_process": "SEPARATE_TAXI_APPROVE_CLI_PTY", "approval_precedes_authorized_action": True})
        try:
            service.repair(zone_lease, event_id=event_id, now=_now_after(repair_approval.approved_at))
        except RepairAwaitingApproval as publication_pending:
            if publication_pending.approval_kind != "publication":
                raise RuntimeError("Repair did not pause for publication approval") from publication_pending
            publication_wait = publication_pending
        else:
            raise RuntimeError("Repair published before human publication approval")
        candidate = service.records.load("publication_manifest", publication_wait.subject_id)
        candidate_rows = service.records.list("repair_proposal")
        if len(candidate_rows) != 1:
            raise RuntimeError("Repair retry did not converge on one durable proposal")
        _approve_via_cli(str(work), publication_wait.request_id, "publication-reviewer", "Approve exact ContextPatch and publication manifest.")
        publication_human = service.records.approval(publication_wait.subject_id, "publication")
        proposal, validation, publication, replacement = service.repair(zone_lease, event_id=event_id, now=_now_after(publication_human.approved_at))
        if not repair_approval.approved_at < validation.validated_at:
            raise RuntimeError("Repair approval did not precede candidate mutation")
        if not publication_human.approved_at < publication.verified_at:
            raise RuntimeError("Publication approval did not precede publication readback")
        if not publication_human.approved_at < replacement.issued_at:
            raise RuntimeError("Publication approval did not precede replacement issuance")
        record({"step": 13, "status": "PROVEN", "validation_hash": validation.validation_hash, "candidate_status": validation.status})
        record({"step": 14, "status": "PROVEN", "candidate_manifest_hash": proposal.candidate_manifest.manifest_hash})
        record({"step": 15, "status": "PROVEN", "publication_approval_hash": publication_human.approval_hash, "channel": publication_human.channel, "approval_process": "SEPARATE_TAXI_APPROVE_CLI_PTY", "approval_precedes_authorized_action": True, "manifest_hash": candidate["manifest_hash"]})
        record(
            {"step": 16, "status": "PROVEN", "publication_evidence_hash": publication.evidence_hash, "fresh_readback_hash": publication.fresh_readback_hash},
            presentation={"readback_status": "VERIFIED"},
        )
        record(
            {"step": 17, "status": "PROVEN", "replacement_lease_hash": replacement.lease_hash, "old_state": service.runtime.lease_status(zone_lease.lease_id).state.value},
            presentation={
                "replacement_state": service.runtime.lease_status(
                    replacement.lease_id
                ).state.value
            },
        )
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
        try:
            process.join(60)
        finally:
            if process.is_alive():
                process.terminate()
                process.join(5)
                if process.is_alive():
                    process.kill()
                    process.join()
        if process.exitcode != 0 or not second_output.is_file():
            raise RuntimeError("Fresh second client process failed")
        second = json.loads(second_output.read_text(encoding="utf-8"))
        second_plan_approval = service.records.approval(str(second["plan_id"]), "plan")
        second_lease = service.runtime.lease_status(str(second["lease_id"])).lease
        second_result_approval = service.records.approval(str(second["result_id"]), "result")
        second_release = service.records.load("released_result", str(second["result_id"]))
        if not second_plan_approval.approved_at < second_lease.issued_at:
            raise RuntimeError("Fresh-client plan approval did not precede lease issuance")
        if not second_result_approval.approved_at < datetime.fromisoformat(
            str(second_release["released_at"])
        ):
            raise RuntimeError("Fresh-client result approval did not precede release")
        record({"step": 18, "status": "PROVEN", "evidence_mode": second["evidence_mode"], "discovered": second["discovered"]})
        record({"step": 19, "status": "PROVEN", "plan_hash": second["plan_hash"]})
        record({"step": 20, "status": "PROVEN", "plan_approval_hash": second["plan_approval_hash"], "approval_process": second["plan_approval_process"], "approval_precedes_authorized_action": True})
        record({"step": 21, "status": "PROVEN", "result_hash": second["result_hash"], "result_approval_hash": second["result_approval_hash"], "approval_process": second["result_approval_process"], "approval_precedes_authorized_action": True})
        record({"step": 22, "status": "PROVEN", "release_hash": second["release_hash"], "aggregate": second["aggregate"], "evidence_mode": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST"})
        if before_restore is not None:
            try:
                capture_interrupted = bool(
                    before_restore(service, tuple(deepcopy(steps)))
                )
            except KeyboardInterrupt:
                capture_interrupted = True
    finally:
        try:
            service.monitoring.mutation_intent("taxi-pulocation-borough-only")
        except KeyError:
            pass
        else:
            receipt = service.mutator.emergency_restore("taxi-pulocation-borough-only", actor="rehearsal-finally", now=datetime.now(timezone.utc))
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
    if capture_interrupted:
        evidence["capture_interrupted"] = True
    evidence["evidence_hash"] = canonical_sha256(evidence)
    Path(evidence_path).parent.mkdir(parents=True, exist_ok=True)
    Path(evidence_path).write_text(canonical_json(evidence) + "\n", encoding="utf-8")
    return evidence
