"""CLI commands for regulatory review and governed analytics publication."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from reglineage.canonical import canonical_data
from reglineage.config import Settings
from reglineage.datahub.publisher import InMemoryDataHubPublisher
from reglineage.workflow.service import WorkflowService, default_db_path
from reglineage.workflow.store import WorkflowStore

if TYPE_CHECKING:
    from reglineage.composition import TaxiSlice


def _print(value: object) -> None:
    print(json.dumps(canonical_data(value), indent=2, ensure_ascii=False))


def _print_record(value: object) -> None:
    print(
        json.dumps(canonical_data(value), ensure_ascii=False, separators=(",", ":")),
        flush=True,
    )


def _confirm(action: str, bound_id: str) -> None:
    """Require a person at a terminal for privileged runtime transitions."""
    if (
        not bound_id
        or len(bound_id) > 512
        or any(
            not (character.isascii() and (character.isalnum() or character in "._:-"))
            for character in bound_id
        )
    ):
        raise PermissionError("Confirmation binding contains unsafe text")
    phrase = f"{action} {bound_id}"
    if not sys.stdin.isatty():
        raise PermissionError(f"{action} requires an interactive TTY confirmation")
    if input(f'Submitted identity labels are not authenticated. Type "{phrase}" to continue: ') != phrase:
        raise PermissionError("Confirmation phrase did not match the bound record")


def _require_taxi_stage(settings: Settings) -> Path:
    if settings.taxi_stage_path is None or not settings.taxi_stage_path.is_file():
        raise RuntimeError("REGLINEAGE_TAXI_STAGE_PATH must name a provisioned cache stage")
    return settings.taxi_stage_path


def _require_live_loopback_write(settings: Settings, action: str) -> None:
    if not (
        settings.live_datahub
        and settings.loopback_gms
        and settings.live_demo_mutations_enabled
    ):
        raise RuntimeError(
            f"{action} requires live loopback DataHub and explicit demo-mutation enablement"
        )


def _watch_taxi(
    service: "TaxiSlice",
    *,
    interval: float,
    max_polls: int,
    present: bool = False,
    no_color: bool = False,
) -> int:
    from reglineage.monitoring import MonitoringConflict, PULOCATION_TARGET, PollDisposition
    from reglineage.monitoring.service import is_fixed_borough_event

    def emit(record: dict[str, object], result: object | None = None) -> None:
        if not present:
            _print_record(record)
            return
        from reglineage.demo_presenter import render_watcher_record

        display = dict(record)
        display["max_polls"] = max_polls
        display["recovery_command"] = (
            "reglineage taxi-watcher watch "
            f"--interval {interval:g} --max-polls {max_polls} --present"
        )
        if result is not None:
            display["observation_truth_label"] = (
                result.observation.truth_label.value  # type: ignore[attr-defined]
            )
        try:
            overall = service.runtime.lease_status("lease:overall:v1")  # type: ignore[attr-defined]
        except KeyError:
            pass
        else:
            display["unaffected_capability_states"] = (
                {"lease_id": overall.lease.lease_id, "state": overall.state.value},
            )
        if display.get("terminal_state") == "BOUNDED_TIMEOUT":
            display["exit_code"] = 3
        elif display.get("terminal_state") == "OBSERVATION_BIND_FAILED":
            display["exit_code"] = 4
        elif display.get("terminal_state") == "OBSERVED_DELIVERED_BOUND":
            display["exit_code"] = 0
        print(
            render_watcher_record(
                display,
                presentation=True,
                is_tty=sys.stdout.isatty(),
                no_color=no_color,
            ),
            flush=True,
        )

    cursor = {
        event.event_id for event, _ in service.monitoring.events()  # type: ignore[attr-defined]
    }
    observation_cursor = {
        item.observation_id
        for item in service.monitoring.observations(PULOCATION_TARGET.stream_id)  # type: ignore[attr-defined]
    }

    def poll_record(poll_number: int) -> tuple[dict[str, object], object, bool]:
        result, deliveries = service.poller.poll_and_assess(service.runtime)  # type: ignore[attr-defined]
        snapshot = service.monitoring.snapshot(PULOCATION_TARGET.stream_id)  # type: ignore[attr-defined]
        event = result.event
        delivered = (
            False
            if event is None
            else service.monitoring.event_delivered(event.event_id)  # type: ignore[attr-defined]
        )
        assessments = tuple(
            assessment
            for delivered_event, values in deliveries
            if event is not None and delivered_event.event_id == event.event_id
            for assessment in values
        )
        states = tuple(
            {
                "lease_id": item.lease_id,
                "state": service.runtime.lease_status(item.lease_id).state.value,  # type: ignore[attr-defined]
            }
            for item in assessments
        )
        return (
            {
                "record_type": "POLL",
                "poll_number": poll_number,
                "baseline_origin": None,
                "readiness": None,
                "observation_id": result.observation.observation_id,
                "observation_hash": result.observation.observation_hash,
                "disposition": result.observation.disposition.value,
                "current_snapshot_hash": result.observation.current_snapshot_hash,
                "processing_modes": ()
                if snapshot is None
                else snapshot.allowed_processing_modes,
                "changed_aspects": result.observation.changed_aspects,
                "event_id": None if event is None else event.event_id,
                "event_source": None if event is None else event.source,
                "event_effect": None if event is None else event.effect.value,
                "event_truth_label": None
                if event is None
                else event.truth_label.value,
                "affected_tools": () if event is None else event.affected_tools,
                "delivered": delivered,
                "capability_assessments": tuple(
                    {
                        "lease_id": item.lease_id,
                        "relevant": item.relevant,
                        "out_of_order": item.out_of_order,
                        "reason": item.reason,
                    }
                    for item in assessments
                ),
                "capability_states": states,
                "terminal_state": None,
            },
            result,
            snapshot is not None
            and snapshot.allowed_processing_modes == ("ALLOW_RAW",)
            and result.observation.disposition
            in {
                PollDisposition.BASELINE,
                PollDisposition.UNCHANGED,
                PollDisposition.CHANGED_IRRELEVANT,
            },
        )

    try:
        try:
            record, result, ready = poll_record(1)
        except ValueError as exc:
            emit(
                {
                    "record_type": "BASELINE_NOT_READY",
                    "poll_number": 1,
                    "baseline_origin": None,
                    "readiness": False,
                    "observation_id": None,
                    "observation_hash": None,
                    "disposition": "INCOMPLETE_OR_INCONSISTENT",
                    "current_snapshot_hash": None,
                    "processing_modes": (),
                    "changed_aspects": (),
                    "event_id": None,
                    "event_source": None,
                    "event_effect": None,
                    "event_truth_label": None,
                    "affected_tools": (),
                    "delivered": False,
                    "capability_assessments": (),
                    "capability_states": (),
                    "terminal_state": "BASELINE_NOT_READY",
                    "reason": type(exc).__name__,
                }
            )
            return 3
        origin = {
            PollDisposition.BASELINE: "BASELINE",
            PollDisposition.UNCHANGED: "REUSED_CURRENT",
            PollDisposition.CHANGED_IRRELEVANT: "REUSED_ADVANCED_IRRELEVANT",
        }.get(result.observation.disposition)
        record.update(
            record_type="BASELINE_READY" if ready else "BASELINE_NOT_READY",
            baseline_origin=origin if ready else None,
            readiness=ready,
            terminal_state=(
                "BOUNDED_TIMEOUT"
                if ready and max_polls == 1
                else None
                if ready
                else "BASELINE_NOT_READY"
            ),
        )
        if result.event is not None:
            cursor.add(result.event.event_id)
        observation_cursor.add(result.observation.observation_id)
        emit(record, result)
        if not ready or max_polls == 1:
            return 3
        for poll_number in range(2, max_polls + 1):
            time.sleep(interval)
            record, result, _ = poll_record(poll_number)
            event = None
            observation = None
            durable_observations = service.monitoring.observations(  # type: ignore[attr-defined]
                PULOCATION_TARGET.stream_id
            )
            for historical_event, delivered in service.monitoring.events():  # type: ignore[attr-defined]
                if (
                    historical_event.event_id in cursor
                    or not delivered
                    or not is_fixed_borough_event(historical_event)
                ):
                    continue
                matches = tuple(
                    item
                    for item in durable_observations
                    if item.event_id == historical_event.event_id
                    and item.observation_id not in observation_cursor
                )
                if len(matches) == 1:
                    event = historical_event
                    observation = matches[0]
                    break
            success = False
            if (
                event is not None
                and observation is not None
                and service.monitoring.event_delivered(event.event_id)  # type: ignore[attr-defined]
            ):
                try:
                    service.mutator.bind_observation(  # type: ignore[attr-defined]
                        "taxi-pulocation-borough-only", event.event_id
                    )
                except (KeyError, MonitoringConflict, ValueError) as exc:
                    record.update(
                        terminal_state="OBSERVATION_BIND_FAILED",
                        binding_error=type(exc).__name__,
                    )
                    emit(record, result)
                    return 4
                success = service.monitoring.event_delivered(event.event_id)  # type: ignore[attr-defined]
                record.update(
                    observation_id=observation.observation_id,
                    observation_hash=observation.observation_hash,
                    disposition=observation.disposition.value,
                    current_snapshot_hash=observation.current_snapshot_hash,
                    changed_aspects=observation.changed_aspects,
                    event_id=event.event_id,
                    event_source=event.source,
                    event_effect=event.effect.value,
                    event_truth_label=event.truth_label.value,
                    affected_tools=event.affected_tools,
                )
            if event is not None:
                record["delivered"] = service.monitoring.event_delivered(  # type: ignore[attr-defined]
                    event.event_id
                )
            record["terminal_state"] = (
                "OBSERVED_DELIVERED_BOUND"
                if success
                else "BOUNDED_TIMEOUT"
                if poll_number == max_polls
                else None
            )
            emit(record, result)
            if success:
                return 0
        return 3
    except KeyboardInterrupt:
        if present:
            emit(
                {
                    "record_type": "INTERRUPTED",
                    "terminal_state": "INTERRUPTED",
                    "exit_code": 130,
                }
            )
        return 130


def _build_service(args: argparse.Namespace) -> WorkflowService:
    settings = Settings.from_env()
    db_path = Path(args.db) if args.db else default_db_path(settings)
    store = WorkflowStore(db_path)
    if args.in_memory_publisher:
        from reglineage.workflow.testing import build_demo_gateway

        gateway = build_demo_gateway()
        publisher: object = InMemoryDataHubPublisher()
    else:
        from reglineage.datahub.sdk_gateway import SDKDataHubGateway

        gateway = SDKDataHubGateway(
            settings.datahub_gms_url,
            settings.datahub_gms_token,
        )
        publisher = gateway
    return WorkflowService(store, gateway, publisher, settings)  # type: ignore[arg-type]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reglineage",
        description=(
            "RegLineage deterministic governance CLI. Technical review and "
            "synthetic analytics only. Not legal advice."
        ),
    )
    parser.add_argument(
        "--db",
        help="SQLite workflow database path (default: var/reglineage_workflow.db)",
    )
    parser.add_argument(
        "--in-memory-publisher",
        action="store_true",
        help="Use in-memory DataHub fake (unit/demo without live GMS writes)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the Phase 3A governed insight web app")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))

    analytics_demo = sub.add_parser(
        "analytics-demo",
        help="Run the governed Phase 2B DuckDB slice through result review",
    )
    analytics_demo.add_argument(
        "--tokenization-key-env",
        default="REGLINEAGE_TOKENIZATION_KEY",
        help="Environment variable containing a 32+ byte HMAC tokenization key",
    )

    bootstrap_demo = sub.add_parser(
        "bootstrap-demo",
        help="Create the configured DuckDB demo source and seed live DataHub",
    )
    bootstrap_demo.add_argument(
        "--replace",
        action="store_true",
        help="Explicitly replace the configured DuckDB file",
    )

    sub.add_parser(
        "analytics-seed-datahub",
        help="Idempotently seed and verify live Phase 2C field governance",
    )
    analytics_live = sub.add_parser(
        "analytics-run-live",
        help="Run from live DataHub governance through RESULT_AWAITING_REVIEW",
    )
    analytics_live.add_argument(
        "--tokenization-key-env", default="REGLINEAGE_TOKENIZATION_KEY"
    )
    analytics_live.add_argument(
        "--plan-reviewer",
        default="urn:li:corpuser:reglineage_probe_privacy_owner",
    )
    analytics_live.add_argument(
        "--plan-rationale",
        default="Explicit Phase 2C demo plan approval for controlled execution.",
    )
    approve_analytics = sub.add_parser(
        "analytics-approve-result",
        help="Approve a final manifest-bound analytics result",
    )
    approve_analytics.add_argument("analysis_id")
    approve_analytics.add_argument("--reviewer", required=True)
    approve_analytics.add_argument("--rationale", required=True)
    publish_analytics = sub.add_parser(
        "analytics-publish",
        help="Publish and verify an approved analytics graph and Context Document",
    )
    publish_analytics.add_argument("analysis_id")
    publish_analytics.add_argument("--requested-by", required=True)
    publish_analytics.add_argument("--idempotency-key", required=True)
    show_analytics_publication = sub.add_parser(
        "analytics-show-publication",
        help="Show the persisted analytics publication request and receipt",
    )
    show_analytics_publication.add_argument("analysis_id")

    analyze = sub.add_parser("analyze", help="Create flawed draft, validate, retry, freeze")
    analyze.add_argument("--analysis-id", default=None)

    show_review = sub.add_parser("show-review", help="Inspect frozen review package")
    show_review.add_argument("analysis_id")

    approve = sub.add_parser("approve", help="Record human approval bound to analysis hash")
    approve.add_argument("analysis_id")
    approve.add_argument("--reviewer", default="reglineage_probe_reviewer")
    approve.add_argument("--rationale", required=True)

    reject = sub.add_parser("reject", help="Reject the analysis")
    reject.add_argument("analysis_id")
    reject.add_argument("--reviewer", default="reglineage_probe_reviewer")
    reject.add_argument("--rationale", required=True)

    changes = sub.add_parser("request-changes", help="Escalate for changes")
    changes.add_argument("analysis_id")
    changes.add_argument("--reviewer", default="reglineage_probe_reviewer")
    changes.add_argument("--rationale", required=True)

    publish = sub.add_parser("publish", help="Publish approved Context Document")
    publish.add_argument("analysis_id")
    publish.add_argument("--requested-by", default="reglineage_probe_reviewer")
    publish.add_argument("--idempotency-key", default=None)

    show_analysis = sub.add_parser("show-analysis", help="Show analysis state and hash")
    show_analysis.add_argument("analysis_id")

    show_audit = sub.add_parser("show-audit", help="Show append-only audit trail")
    show_audit.add_argument("analysis_id")

    sub.add_parser("mcp", help="Run the governed RegLineage STDIO MCP server")
    replay = sub.add_parser("taxi-replay", help="Control checksum-verified NYC Taxi replay")
    replay.add_argument("action", choices=("start", "status", "pause", "resume", "reset"))
    replay.add_argument("--batch-size", type=int, default=500_000)
    watcher = sub.add_parser("taxi-watcher", help="Poll or inspect durable governance events")
    watcher.add_argument("action", choices=("poll", "events", "watch"))
    watcher.add_argument("--interval", type=float)
    watcher.add_argument("--max-polls", type=int)
    watcher.add_argument(
        "--delivery", choices=("all", "pending", "delivered"), default="all"
    )
    watcher.add_argument(
        "--present",
        action="store_true",
        help="Render watcher records for a human while preserving default JSONL",
    )
    watcher.add_argument("--no-color", action="store_true")
    inject_taxi = sub.add_parser(
        "taxi-inject", help="Inject the fixed borough-only taxi governance change"
    )
    inject_taxi.add_argument("--actor", required=True)
    approve_taxi = sub.add_parser("taxi-approve", help="Separate human approval boundary")
    approve_taxi.add_argument("request_id")
    approve_taxi.add_argument("--reviewer", required=True)
    approve_taxi.add_argument("--rationale", required=True)
    repair_taxi = sub.add_parser(
        "taxi-repair", help="Start or resume the fixed staged taxi repair"
    )
    repair_taxi.add_argument("lease_id")
    repair_taxi.add_argument("--event-id", required=True)
    restore = sub.add_parser("taxi-restore", help="Restore exact injected governance aspects")
    restore.add_argument("mutation_id")
    restore.add_argument("--actor", required=True)
    rehearsal = sub.add_parser(
        "taxi-rehearse", help="Run the deterministic 22-step terminal rehearsal"
    )
    rehearsal.add_argument("--cache-dir", required=True)
    rehearsal.add_argument("--work-dir", required=True)
    rehearsal.add_argument("--evidence", required=True)
    rehearsal.add_argument(
        "--present",
        action="store_true",
        help="Render each completed real step for a human",
    )
    rehearsal.add_argument("--no-color", action="store_true")
    demo = sub.add_parser(
        "demo", help="Prepare and run the terminal-first Evidence Console demo"
    )
    demo.add_argument("--cache-dir", required=True)
    demo.add_argument("--work-dir", required=True)
    demo.add_argument("--evidence", required=True)
    demo.add_argument("--host", default="127.0.0.1")
    demo.add_argument("--port", type=int, default=8000)
    demo.add_argument(
        "--offline",
        action="store_true",
        help="Require the pinned cache to exist; never fetch",
    )
    demo.add_argument(
        "--prepare-only",
        action="store_true",
        help="Verify/provision the pinned cache and exit",
    )
    demo.add_argument("--no-color", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "mcp":
        from reglineage.composition import run_mcp_stdio

        run_mcp_stdio()
        return 0
    if args.command == "demo":
        from reglineage.demo_presenter import (
            render_rehearsal_footer,
            render_rehearsal_header,
            render_rehearsal_step,
        )
        from reglineage.demo_runner import run_demo

        if not args.prepare_only:
            print(
                render_rehearsal_header(
                    presentation=True,
                    is_tty=sys.stdout.isatty(),
                    no_color=args.no_color,
                ),
                flush=True,
            )
        observed_steps: list[dict[str, object]] = []

        def present_step(step: dict[str, object]) -> None:
            observed_steps.append(dict(step))
            print(
                render_rehearsal_step(
                    step,
                    presentation=True,
                    is_tty=sys.stdout.isatty(),
                    no_color=args.no_color,
                ),
                flush=True,
            )

        try:
            status = run_demo(
                cache_dir=args.cache_dir,
                work_dir=args.work_dir,
                evidence_path=args.evidence,
                host=args.host,
                port=args.port,
                offline=args.offline,
                prepare_only=args.prepare_only,
                step_observer=None if args.prepare_only else present_step,
            )
        except Exception as exc:
            if not args.prepare_only:
                print(
                    render_rehearsal_footer(
                        {
                            "status": "FAILED",
                            "steps": observed_steps,
                            "error_type": type(exc).__name__,
                        },
                        presentation=True,
                        is_tty=sys.stdout.isatty(),
                        no_color=args.no_color,
                    ),
                    flush=True,
                )
            raise
        if not args.prepare_only and Path(args.evidence).is_file():
            evidence = json.loads(Path(args.evidence).read_text(encoding="utf-8"))
            print(
                render_rehearsal_footer(
                    evidence,
                    presentation=True,
                    is_tty=sys.stdout.isatty(),
                    no_color=args.no_color,
                ),
                flush=True,
            )
        return status
    if args.command == "taxi-rehearse":
        from reglineage.rehearsal import run_rehearsal

        if not args.present:
            _print(
                run_rehearsal(
                    cache_dir=args.cache_dir,
                    work_dir=args.work_dir,
                    evidence_path=args.evidence,
                )
            )
            return 0
        from reglineage.demo_presenter import (
            render_rehearsal_footer,
            render_rehearsal_header,
            render_rehearsal_step,
        )

        print(
            render_rehearsal_header(
                presentation=True,
                is_tty=sys.stdout.isatty(),
                no_color=args.no_color,
            ),
            flush=True,
        )
        observed_steps: list[dict[str, object]] = []

        def present_step(step: dict[str, object]) -> None:
            observed_steps.append(dict(step))
            print(
                render_rehearsal_step(
                    step,
                    presentation=True,
                    is_tty=sys.stdout.isatty(),
                    no_color=args.no_color,
                ),
                flush=True,
            )

        try:
            evidence = run_rehearsal(
                cache_dir=args.cache_dir,
                work_dir=args.work_dir,
                evidence_path=args.evidence,
                step_observer=present_step,
            )
        except Exception as exc:
            print(
                render_rehearsal_footer(
                    {
                        "status": "FAILED",
                        "steps": observed_steps,
                        "error_type": type(exc).__name__,
                    },
                    presentation=True,
                    is_tty=sys.stdout.isatty(),
                    no_color=args.no_color,
                ),
                flush=True,
            )
            raise
        print(
            render_rehearsal_footer(
                evidence,
                presentation=True,
                is_tty=sys.stdout.isatty(),
                no_color=args.no_color,
            ),
            flush=True,
        )
        return 0
    if args.command == "taxi-approve":
        from reglineage.integration import IntegrationStore

        settings = Settings.from_env()
        _confirm("APPROVE", args.request_id)
        _print(
            IntegrationStore(settings.taxi_root / "integration.sqlite").approve(
                args.request_id,
                reviewer=args.reviewer,
                rationale=args.rationale,
                now=datetime.now(timezone.utc),
            )
        )
        return 0
    if args.command in {
        "taxi-replay",
        "taxi-watcher",
        "taxi-inject",
        "taxi-repair",
        "taxi-restore",
    }:
        from reglineage.composition import RepairAwaitingApproval, TaxiSlice

        settings = Settings.from_env()
        service = TaxiSlice(
            settings.taxi_root,
            stage_path=_require_taxi_stage(settings),
            datahub_server=settings.datahub_gms_url if settings.live_datahub else None,
            datahub_token=settings.datahub_gms_token,
        )
        try:
            if args.command == "taxi-replay":
                method = getattr(service.replay, args.action)
                value = (
                    method(batch_size=args.batch_size)
                    if args.action in {"start", "resume"}
                    else method()
                )
                _print(value)
            elif args.command == "taxi-watcher":
                if args.action != "watch" and (args.present or args.no_color):
                    parser.error("--present/--no-color apply only to taxi-watcher watch")
                if args.action == "poll":
                    _print(service.poller.poll_and_assess(service.runtime))
                elif args.action == "events":
                    delivered = {
                        "all": None,
                        "pending": False,
                        "delivered": True,
                    }[args.delivery]
                    _print(
                        tuple(
                            {**canonical_data(event), "delivered": state}
                            for event, state in service.monitoring.events(
                                delivered=delivered
                            )
                        )
                    )
                else:
                    if (
                        args.interval is None
                        or args.max_polls is None
                        or not math.isfinite(args.interval)
                        or args.interval <= 0
                        or args.max_polls <= 0
                    ):
                        parser.error(
                            "taxi-watcher watch requires positive --interval and --max-polls"
                        )
                    return _watch_taxi(
                        service,
                        interval=args.interval,
                        max_polls=args.max_polls,
                        present=args.present,
                        no_color=args.no_color,
                    )
            elif args.command == "taxi-inject":
                mutation_id = "taxi-pulocation-borough-only"
                if settings.live_datahub:
                    _require_live_loopback_write(settings, "Governance injection")
                _confirm("INJECT GOVERNANCE", mutation_id)
                mutation = service.mutator.inject_borough_only(
                    mutation_id,
                    actor=args.actor,
                    now=datetime.now(timezone.utc),
                )
                _print(
                    {
                        "mutation_id": mutation.mutation_id,
                        "mutation_hash": mutation.mutation_hash,
                        "target_identity": mutation.target_identity,
                        "injected_snapshot_hash": mutation.injected_snapshot_hash,
                        "actor_attribution": mutation.actor_attribution,
                        "truth_label": mutation.truth_label.value,
                        "injected_at": mutation.injected_at,
                        "identity_authenticated": False,
                    }
                )
            elif args.command == "taxi-repair":
                if settings.live_datahub:
                    _require_live_loopback_write(settings, "Governed taxi repair")
                lease = service.runtime.lease_status(args.lease_id).lease
                try:
                    proposal, validation, publication, replacement = service.repair(
                        lease,
                        event_id=args.event_id,
                        now=datetime.now(timezone.utc),
                    )
                except RepairAwaitingApproval as pending:
                    _print(
                        {
                            "state": pending.state,
                            "approval_kind": pending.approval_kind,
                            "approval_request_id": pending.request_id,
                            "subject_id": pending.subject_id,
                            "subject_hash": pending.subject_hash,
                            "next_action": (
                                "reglineage taxi-approve " + pending.request_id
                            ),
                        }
                    )
                else:
                    _print(
                        {
                            "state": "COMPLETED",
                            "proposal_hash": proposal.proposal_hash,
                            "validation_hash": validation.validation_hash,
                            "publication_evidence_hash": publication.evidence_hash,
                            "replacement_lease_hash": replacement.lease_hash,
                        }
                    )
            else:
                _confirm("RESTORE GOVERNANCE", args.mutation_id)
                if settings.live_datahub:
                    _require_live_loopback_write(settings, "Governance restoration")
                _print(
                    service.mutator.emergency_restore(
                        args.mutation_id,
                        actor=args.actor,
                    )
                )
        finally:
            service.close()
        return 0
    if args.command == "serve":
        import uvicorn

        from reglineage.agent.web import create_app

        uvicorn.run(create_app(), host=args.host, port=args.port)
        return 0

    if args.command == "analytics-seed-datahub":
        settings = Settings.from_env()
        try:
            from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder

            _print(
                SDKAnalyticsDataHubSeeder(
                    settings.datahub_gms_url, settings.datahub_gms_token
                ).seed()
            )
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return 0

    if args.command == "bootstrap-demo":
        settings = Settings.from_env()
        try:
            if not settings.live_datahub:
                raise RuntimeError("bootstrap-demo requires REGLINEAGE_DATAHUB_MODE=live")
            if settings.duckdb_path is None:
                raise RuntimeError("bootstrap-demo requires REGLINEAGE_DUCKDB_PATH")
            from reglineage.analytics.source_gateway import bootstrap_duckdb
            from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder

            rows = bootstrap_duckdb(settings.duckdb_path, replace=args.replace)
            seeded = SDKAnalyticsDataHubSeeder(
                settings.datahub_gms_url, settings.datahub_gms_token
            ).seed()
            _print({"duckdb_rows": rows, "datahub": seeded})
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return 0

    if args.command == "analytics-demo":
        from reglineage.analytics.demo import run_analytics_demo

        key = os.getenv(args.tokenization_key_env)
        if key is None:
            print(
                f"Missing tokenization key environment variable: "
                f"{args.tokenization_key_env}",
                file=sys.stderr,
            )
            return 2
        db_path = (
            Path(args.db)
            if args.db
            else Path("var/reglineage_analytics_workflow.db")
        )
        try:
            _print(
                run_analytics_demo(
                    db_path=db_path,
                    tokenization_key=key.encode("utf-8"),
                )
            )
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return 0

    if args.command == "analytics-run-live":
        key = os.getenv(args.tokenization_key_env)
        if key is None:
            print(
                f"Missing tokenization key environment variable: {args.tokenization_key_env}",
                file=sys.stderr,
            )
            return 2
        settings = Settings.from_env()
        db_path = (
            Path(args.db)
            if args.db
            else Path("var/reglineage_analytics_workflow.db")
        )
        try:
            _print(
                _run_analytics_live(
                    db_path=db_path,
                    tokenization_key=key.encode("utf-8"),
                    server=settings.datahub_gms_url,
                    token=settings.datahub_gms_token,
                    duckdb_path=settings.duckdb_path,
                    plan_reviewer=args.plan_reviewer,
                    plan_rationale=args.plan_rationale,
                )
            )
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return 0

    if args.command in {
        "analytics-approve-result",
        "analytics-publish",
        "analytics-show-publication",
    }:
        db_path = (
            Path(args.db)
            if args.db
            else Path("var/reglineage_analytics_workflow.db")
        )
        try:
            if args.command == "analytics-approve-result":
                _print(
                    _approve_analytics_result(
                        db_path,
                        args.analysis_id,
                        reviewer=args.reviewer,
                        rationale=args.rationale,
                    )
                )
            elif args.command == "analytics-publish":
                _print(
                    _publish_analytics_result(
                        db_path,
                        args.analysis_id,
                        requested_by=args.requested_by,
                        idempotency_key=args.idempotency_key,
                        in_memory=args.in_memory_publisher,
                    )
                )
            else:
                _print(_show_analytics_publication(db_path, args.analysis_id))
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 2
        return 0

    service = _build_service(args)

    if args.command == "analyze":
        analysis = service.analyze(analysis_id=args.analysis_id)
        _print(
            {
                "analysis_id": analysis.analysis_id,
                "state": analysis.state.value,
                "analysis_hash": analysis.analysis_hash,
                "notes": analysis.notes,
            }
        )
        return 0
    if args.command == "show-review":
        _print(service.show_review(args.analysis_id))
        return 0
    if args.command == "approve":
        analysis = service.approve(
            args.analysis_id,
            reviewer_id=args.reviewer,
            rationale=args.rationale,
        )
        _print(
            {
                "analysis_id": analysis.analysis_id,
                "state": analysis.state.value,
                "analysis_hash": analysis.analysis_hash,
            }
        )
        return 0
    if args.command == "reject":
        analysis = service.reject(
            args.analysis_id,
            reviewer_id=args.reviewer,
            rationale=args.rationale,
        )
        _print({"analysis_id": analysis.analysis_id, "state": analysis.state.value})
        return 0
    if args.command == "request-changes":
        analysis = service.request_changes(
            args.analysis_id,
            reviewer_id=args.reviewer,
            rationale=args.rationale,
        )
        _print({"analysis_id": analysis.analysis_id, "state": analysis.state.value})
        return 0
    if args.command == "publish":
        try:
            receipt = service.publish(
                args.analysis_id,
                requested_by=args.requested_by,
                idempotency_key=args.idempotency_key,
            )
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 2
        _print(receipt)
        return 0
    if args.command == "show-analysis":
        analysis = service.show_analysis(args.analysis_id)
        _print(
            {
                "analysis_id": analysis.analysis_id,
                "analysis_version": analysis.analysis_version,
                "state": analysis.state.value,
                "analysis_hash": analysis.analysis_hash,
                "claims": [
                    {
                        "claim_id": claim.claim_id,
                        "asset_urn": claim.asset_urn,
                        "claim_kind": claim.claim_kind.value,
                        "statement": claim.statement,
                        "page": None if claim.evidence is None else claim.evidence.page_number,
                        "path": None
                        if claim.lineage_path is None
                        else claim.lineage_path.ordered_urns,
                    }
                    for claim in analysis.claims
                ],
            }
        )
        return 0
    if args.command == "show-audit":
        _print(service.show_audit(args.analysis_id))
        return 0
    parser.error(f"Unknown command: {args.command}")
    return 2


def _analytics_artifacts(store: object, analysis_id: str) -> dict[str, object]:
    from reglineage.analytics.execution_models import (
        CompiledQuery,
        ResultReviewPackage,
        RuntimeAttestation,
    )
    from reglineage.analytics.models import (
        AnalysisManifest,
        AnalysisPlan,
        AnalyticsApproval,
        AnalyticsRun,
        PurposeContract,
        UserPermissionState,
    )
    from reglineage.analytics.serialization import from_canonical

    purpose_id = analysis_id.removeprefix("analytics:")
    run_data = store.latest_for_analysis("analytics_runs", analysis_id)
    run = from_canonical(AnalyticsRun, run_data)
    purpose = from_canonical(
        PurposeContract,
        store.load_payload("analytics_purposes", "purpose_id", purpose_id),
    )
    plan = from_canonical(
        AnalysisPlan,
        store.load_payload(
            "analytics_plans", "plan_id", f"plan:{purpose_id}:v{run.version}"
        ),
    )
    manifest = from_canonical(
        AnalysisManifest,
        store.load_payload(
            "analytics_manifests", "manifest_id", f"manifest:{analysis_id}"
        ),
    )
    permission = from_canonical(
        UserPermissionState,
        store.latest_for_analysis("analytics_permission_states", analysis_id),
    )
    compiled = from_canonical(
        CompiledQuery,
        store.latest_for_analysis("analytics_compiled_queries", analysis_id),
    )
    attestation = from_canonical(
        RuntimeAttestation,
        store.latest_for_analysis("analytics_runtime_attestations", analysis_id),
    )
    package = from_canonical(
        ResultReviewPackage,
        store.latest_for_analysis("analytics_result_review_packages", analysis_id),
    )
    values: dict[str, object] = {
        "run": run,
        "purpose": purpose,
        "plan": plan,
        "manifest": manifest,
        "permission": permission,
        "compiled": compiled,
        "attestation": attestation,
        "package": package,
    }
    try:
        values["result_approval"] = from_canonical(
            AnalyticsApproval,
            store.latest_for_analysis(
                "analytics_approvals", analysis_id, boundary="RESULT"
            ),
        )
    except KeyError:
        pass
    return values


def _metadata_hashes(gateway: object) -> tuple[str, ...]:
    from reglineage.analytics.fixtures import (
        build_requested_fields,
        build_requested_joins,
    )

    identities = {
        (item.asset_urn, item.field_path) for item in build_requested_fields()
    }
    for join in build_requested_joins():
        identities.add((join.left_asset_urn, join.left_key))
        identities.add((join.right_asset_urn, join.right_key))
    passports = [gateway.get_field_passport(*identity) for identity in identities]
    if any(item is None for item in passports):
        raise RuntimeError("Live DataHub field governance is incomplete")
    return tuple(sorted({item.metadata_snapshot_hash for item in passports}))


def _current_policy_evidence(item: dict[str, object], catalog: object):
    from datetime import datetime, timezone

    from reglineage.analytics.policy_contract import resolve_policy_documents

    plan = item["plan"]
    purpose = item["purpose"]
    resolution = resolve_policy_documents(
        catalog.search_context_documents(purpose.business_question, 100),
        jurisdiction=purpose.jurisdiction,
        purpose=purpose.approved_purpose,
        requested_dataset_urns=plan.approved_datasets,
        requested_fields=tuple(item.identity for item in plan.field_decisions),
        requested_dimensions=plan.approved_grouping_dimensions,
        requested_output_class="AGGREGATE_ONLY",
        now=datetime.now(timezone.utc),
    )
    if resolution.evidence is None:
        raise PermissionError(
            "Current DataHub policy does not authorize this analysis: "
            + ",".join(item.code.value for item in resolution.failures)
        )
    return resolution.evidence


def _run_analytics_live(
    *,
    db_path: Path,
    tokenization_key: bytes,
    server: str,
    token: str | None,
    duckdb_path: Path | None,
    plan_reviewer: str,
    plan_rationale: str,
) -> dict[str, object]:
    from datetime import datetime, timezone

    from reglineage.analytics.duckdb_engine import DuckDBAnalyticsEngine
    from reglineage.analytics.execution_service import GovernedExecutionService
    from reglineage.analytics.fixtures import (
        build_purpose_contract,
        build_requested_fields,
        build_requested_joins,
    )
    from reglineage.analytics.service import AnalyticsWorkflowService
    from reglineage.analytics.store import AnalyticsStore
    from reglineage.analytics.policy_contract import resolve_policy_documents
    from reglineage.analytics.source_gateway import DuckDBSourceGateway
    from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway
    from reglineage.datahub.discovery import SDKCatalogDiscoveryGateway

    clock = datetime.now(timezone.utc)
    purpose = build_purpose_contract()
    if duckdb_path is None:
        raise RuntimeError("Live analytics requires REGLINEAGE_DUCKDB_PATH")
    source_gateway = DuckDBSourceGateway(duckdb_path)
    permission = source_gateway.permission_state(observed_at=clock)
    metadata = SDKAnalyticsMetadataGateway(server, token)
    catalog = SDKCatalogDiscoveryGateway(server, token)
    fields = build_requested_fields()
    policy_resolution = resolve_policy_documents(
        catalog.search_context_documents(purpose.business_question, 100),
        jurisdiction=purpose.jurisdiction,
        purpose=purpose.approved_purpose,
        requested_dataset_urns=tuple(
            sorted({item.asset_urn for item in fields})
        ),
        requested_fields=tuple(item.identity for item in fields),
        requested_dimensions=(
            "plan_difficulty",
            "workout_frequency_band",
            "subscription_tier",
            "recovery_trend_band",
        ),
        requested_output_class="AGGREGATE_ONLY",
        now=clock,
    )
    store = AnalyticsStore(db_path)
    try:
        workflow = AnalyticsWorkflowService(store)
        run = workflow.create(purpose, now=clock)
        run, gate = workflow.evaluate(
            run,
            purpose=purpose,
            permission_state=permission,
            requested_fields=fields,
            requested_joins=build_requested_joins(),
            metadata=metadata,
            policy_resolution=policy_resolution,
            now=clock,
        )
        if gate.plan is None:
            raise RuntimeError(
                "Live DataHub governance rejected the plan: "
                + ",".join(item.code.value for item in gate.rejections)
            )
        run, approval = workflow.approve_plan(
            run,
            gate.plan,
            reviewer_id=plan_reviewer,
            rationale=plan_rationale,
            current_policy_evidence=policy_resolution.evidence,
            now=clock,
        )
        run, manifest, result, package = GovernedExecutionService(
            store, DuckDBAnalyticsEngine()
        ).execute(
            run,
            plan=gate.plan,
            purpose=purpose,
            permission_state=permission,
            current_metadata_hashes=_metadata_hashes(metadata),
            current_policy_evidence=policy_resolution.evidence,
            plan_approval=approval,
            source_gateway=source_gateway,
            metadata=metadata,
            tokenization_key=tokenization_key,
            now=clock,
        )
        return {
            "analysis_id": run.analysis_id,
            "state": run.state.value,
            "metadata_capability": metadata.capabilities().field_property_mode,
            "plan_hash": gate.plan.plan_hash,
            "manifest_hash": manifest.manifest_hash,
            "attestation_hash": result.attestation.attestation_hash,
            "review_package_hash": package.package_hash,
            "next_action": (
                "Run analytics-approve-result with an explicit reviewer and rationale."
            ),
        }
    finally:
        store.close()


def _approve_analytics_result(
    db_path: Path,
    analysis_id: str,
    *,
    reviewer: str,
    rationale: str,
) -> dict[str, object]:
    from reglineage.analytics.fixtures import build_metadata_gateway
    from reglineage.analytics.service import AnalyticsWorkflowService
    from reglineage.analytics.store import AnalyticsStore
    from reglineage.config import Settings
    from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway
    from reglineage.datahub.context_fixtures import build_approved_context_documents
    from reglineage.datahub.discovery import (
        InMemoryCatalogDiscoveryGateway,
        SDKCatalogDiscoveryGateway,
    )

    settings = Settings.from_env()
    store = AnalyticsStore(db_path)
    try:
        item = _analytics_artifacts(store, analysis_id)
        if settings.live_datahub:
            metadata = SDKAnalyticsMetadataGateway(
                settings.datahub_gms_url, settings.datahub_gms_token
            )
            catalog = SDKCatalogDiscoveryGateway(
                settings.datahub_gms_url, settings.datahub_gms_token
            )
        else:
            metadata = build_metadata_gateway()
            catalog = InMemoryCatalogDiscoveryGateway(
                (), build_approved_context_documents()
            )
        current_metadata_hashes = _metadata_hashes(metadata)
        if set(current_metadata_hashes) != set(item["plan"].metadata_snapshot_hashes):
            raise PermissionError("DataHub metadata changed before result approval")
        policy_evidence = _current_policy_evidence(item, catalog)
        run, approval = AnalyticsWorkflowService(store).approve_result(
            item["run"],
            plan=item["plan"],
            manifest=item["manifest"],
            reviewer_id=reviewer,
            rationale=rationale,
            attestation=item["attestation"],
            compiled_query=item["compiled"],
            current_source_snapshots=item["attestation"].source_snapshots,
            current_policy_evidence=policy_evidence,
        )
        return {
            "analysis_id": analysis_id,
            "state": run.state.value,
            "manifest_hash": item["manifest"].manifest_hash,
            "result_approval_hash": approval.approval_hash,
        }
    finally:
        store.close()


def _publish_analytics_result(
    db_path: Path,
    analysis_id: str,
    *,
    requested_by: str,
    idempotency_key: str,
    in_memory: bool,
) -> dict[str, object]:
    from reglineage.analytics.fixtures import build_metadata_gateway
    from reglineage.analytics.publication_service import AnalyticsPublicationService
    from reglineage.analytics.store import AnalyticsStore
    from reglineage.config import Settings
    from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway
    from reglineage.datahub.analytics_publisher import (
        InMemoryAnalyticsPublisher,
        SDKAnalyticsPublisher,
    )
    from reglineage.datahub.context_fixtures import build_approved_context_documents
    from reglineage.datahub.discovery import (
        InMemoryCatalogDiscoveryGateway,
        SDKCatalogDiscoveryGateway,
    )

    settings = Settings.from_env()
    store = AnalyticsStore(db_path)
    try:
        item = _analytics_artifacts(store, analysis_id)
        if "result_approval" not in item:
            raise PermissionError("Analytics result has no explicit result approval")
        if in_memory:
            metadata = build_metadata_gateway()
            publisher = InMemoryAnalyticsPublisher()
            catalog = InMemoryCatalogDiscoveryGateway(
                (), build_approved_context_documents()
            )
        else:
            metadata = SDKAnalyticsMetadataGateway(
                settings.datahub_gms_url, settings.datahub_gms_token
            )
            publisher = SDKAnalyticsPublisher(
                settings.datahub_gms_url, settings.datahub_gms_token
            )
            catalog = SDKCatalogDiscoveryGateway(
                settings.datahub_gms_url, settings.datahub_gms_token
            )
        current_policy_evidence = _current_policy_evidence(item, catalog)
        run, receipt = AnalyticsPublicationService(store, publisher).publish(
            item["run"],
            purpose=item["purpose"],
            plan=item["plan"],
            manifest=item["manifest"],
            attestation=item["attestation"],
            compiled_query=item["compiled"],
            review_package=item["package"],
            result_approval=item["result_approval"],
            permission_state=item["permission"],
            current_metadata_hashes=_metadata_hashes(metadata),
            current_policy_evidence=current_policy_evidence,
            requested_by=requested_by,
            idempotency_key=idempotency_key,
        )
        return {
            "analysis_id": analysis_id,
            "state": run.state.value,
            "receipt": receipt,
        }
    finally:
        store.close()


def _show_analytics_publication(db_path: Path, analysis_id: str) -> dict[str, object]:
    from reglineage.analytics.store import AnalyticsStore

    store = AnalyticsStore(db_path)
    try:
        request, receipt = store.latest_publication(analysis_id)
        return {"request": request, "receipt": receipt}
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
