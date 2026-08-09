"""CLI commands for regulatory review and governed analytics publication."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from reglineage.canonical import canonical_data
from reglineage.config import Settings
from reglineage.datahub.publisher import InMemoryDataHubPublisher
from reglineage.workflow.service import WorkflowService, default_db_path
from reglineage.workflow.store import WorkflowStore


def _print(value: object) -> None:
    print(json.dumps(canonical_data(value), indent=2, ensure_ascii=False))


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
    entered = input(
        f'Submitted identity labels are not authenticated. Type "{phrase}" to continue: '
    )
    if entered != phrase:
        raise PermissionError("Confirmation phrase did not match the bound record")


def _terminal_tokenization_key() -> bytes:
    value = os.getenv("REGLINEAGE_TOKENIZATION_KEY")
    if value is None or len(value.encode("utf-8")) < 32:
        raise RuntimeError(
            "REGLINEAGE_TOKENIZATION_KEY must contain at least 32 bytes"
        )
    return value.encode("utf-8")


def _require_live_loopback_write(settings: Settings, action: str) -> None:
    if (
        not settings.live_datahub
        or not settings.loopback_gms
        or not settings.live_demo_mutations_enabled
    ):
        raise RuntimeError(
            f"{action} requires live loopback DataHub and explicit "
            "demo-mutation enablement"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reglineage",
        description=(
            "RegLineage deterministic governance CLI. Technical review and "
            "governed demo analytics. Not legal advice."
        ),
    )
    parser.add_argument(
        "--db",
        help=(
            "SQLite path (workflow default: var/reglineage_workflow.db; "
            "analytics default: var/reglineage_analytics_workflow.db; "
            "agent/runtime default: REGLINEAGE_AGENT_DB or var/reglineage_agent.db)"
        ),
    )
    parser.add_argument(
        "--in-memory-publisher",
        action="store_true",
        help=(
            "Use the in-memory publisher for regulatory workflow commands and "
            "analytics-publish; ignored by agent/runtime/MCP commands"
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the Phase 3A governed insight web app")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))

    sub.add_parser("mcp", help="Serve the governed runtime over newline JSON-RPC stdio")
    agent_start = sub.add_parser("agent-start", help="Start a registered analysis")
    agent_start.add_argument("question")
    agent_status = sub.add_parser("agent-status", help="Show a governed agent session")
    agent_status.add_argument("session")
    approve_plan = sub.add_parser(
        "agent-approve-plan", help="Interactive operator plan approval"
    )
    approve_plan.add_argument("session")
    approve_plan.add_argument("--expected-plan-hash", required=True)
    approve_plan.add_argument("--reviewer", required=True)
    approve_plan.add_argument("--rationale", required=True)
    sub.add_parser("runtime-list", help="List registered governed analyses")
    runtime_get = sub.add_parser("runtime-get", help="Read one scoped capability")
    runtime_get.add_argument("capability")
    runtime_issue = sub.add_parser(
        "runtime-issue", help="Issue capabilities from an approved registered plan"
    )
    runtime_issue.add_argument("session")
    runtime_issue.add_argument("--client-label", required=True)
    runtime_check = sub.add_parser(
        "runtime-check", help="Check current evidence and suspend affected operations"
    )
    runtime_check.add_argument("capability")
    runtime_propose = sub.add_parser(
        "runtime-propose", help="Get the fixed deterministic repair proposal"
    )
    runtime_propose.add_argument("change")
    runtime_execute = sub.add_parser(
        "runtime-execute", help="Execute the fixed compiler under one capability"
    )
    runtime_execute.add_argument("capability")
    approve_result = sub.add_parser(
        "agent-approve-result", help="Interactive operator result approval"
    )
    approve_result.add_argument("session")
    approve_result.add_argument("--expected-manifest-hash", required=True)
    approve_result.add_argument("--reviewer", required=True)
    approve_result.add_argument("--rationale", required=True)
    agent_publish = sub.add_parser(
        "agent-publish", help="Interactive operator DataHub publication"
    )
    agent_publish.add_argument("session")
    agent_publish.add_argument("--expected-result-approval-hash", required=True)
    agent_publish.add_argument("--requester", required=True)
    agent_publish.add_argument("--idempotency-key", required=True)
    agent_verify = sub.add_parser(
        "agent-verify", help="Freshly verify a published DataHub graph"
    )
    agent_verify.add_argument("session")
    approve_repair = sub.add_parser(
        "runtime-approve-repair", help="Interactive operator repair approval"
    )
    approve_repair.add_argument("proposal")
    approve_repair.add_argument("--reviewer", required=True)
    approve_repair.add_argument("--rationale", required=True)
    apply_repair = sub.add_parser(
        "runtime-apply-repair",
        help="Interactive operator application of an approved repair",
    )
    apply_repair.add_argument("approval")
    apply_repair.add_argument("--applied-by", required=True)
    publish_correction = sub.add_parser(
        "runtime-publish-correction",
        help="Interactive operator correction Context Document publication",
    )
    publish_correction.add_argument("application")
    publish_correction.add_argument("capability")
    publish_correction.add_argument("--idempotency-key", required=True)
    build_handoff = sub.add_parser(
        "runtime-build-handoff", help="Build a verified immutable correction handoff"
    )
    build_handoff.add_argument("receipt")
    get_handoff = sub.add_parser(
        "runtime-get-handoff", help="Freshly verify a correction handoff"
    )
    get_handoff.add_argument("handoff")
    inherit = sub.add_parser(
        "runtime-inherit", help="Inherit a verified no-broader correction capability"
    )
    inherit.add_argument("handoff")
    inherit.add_argument("--client-label", required=True)
    runtime_audit = sub.add_parser("runtime-audit", help="Read runtime audit evidence")
    runtime_audit.add_argument("analysis_id")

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

    args = parser.parse_args(argv)
    if args.command == "serve":
        import uvicorn

        from reglineage.agent.web import build_default_service, create_app

        db_path = Path(args.db) if args.db else None
        uvicorn.run(
            create_app(build_default_service(db_path)), host=args.host, port=args.port
        )
        return 0

    terminal_commands = {
        "mcp",
        "agent-start",
        "agent-status",
        "agent-approve-plan",
        "runtime-list",
        "runtime-get",
        "runtime-issue",
        "runtime-check",
        "runtime-propose",
        "runtime-execute",
        "agent-approve-result",
        "agent-publish",
        "agent-verify",
        "runtime-approve-repair",
        "runtime-apply-repair",
        "runtime-publish-correction",
        "runtime-build-handoff",
        "runtime-get-handoff",
        "runtime-inherit",
        "runtime-audit",
    }
    if args.command in terminal_commands:
        from reglineage.agent.web import build_default_service

        try:
            key = _terminal_tokenization_key()
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        agent = build_default_service(
            Path(args.db) if args.db else None, tokenization_key=key
        )
        runtime_store = None
        try:
            if args.command == "agent-start":
                result = agent.start(args.question)
            elif args.command == "agent-status":
                result = agent.get_session(args.session)
            elif args.command == "agent-approve-plan":
                session = agent.store.load_agent_session(args.session)
                plan = agent._artifacts(session)["plan"]
                if plan.plan_hash != args.expected_plan_hash:
                    raise PermissionError("Expected plan hash does not match")
                _confirm("APPROVE PLAN", args.expected_plan_hash)
                result = agent.approve_plan(
                    args.session, args.reviewer, args.rationale
                )
            elif args.command == "agent-approve-result":
                session = agent.store.load_agent_session(args.session)
                manifest = agent._artifacts(session, executed=True)["manifest"]
                if manifest.manifest_hash != args.expected_manifest_hash:
                    raise PermissionError("Expected manifest hash does not match")
                _confirm("APPROVE RESULT", args.expected_manifest_hash)
                result = agent.approve_result(
                    args.session, args.reviewer, args.rationale
                )
            elif args.command == "agent-publish":
                session = agent.store.load_agent_session(args.session)
                approval = agent._approval(str(session["analysis_id"]), "RESULT")
                if (
                    approval is None
                    or approval.approval_hash
                    != args.expected_result_approval_hash
                ):
                    raise PermissionError("Expected result approval hash does not match")
                _confirm("PUBLISH RESULT", args.expected_result_approval_hash)
                result = agent.publish(
                    args.session, args.requester, args.idempotency_key
                )
            elif args.command == "agent-verify":
                result = agent.verify_publication(args.session)
            else:
                from reglineage.datahub.analytics_publisher import (
                    InMemoryAnalyticsPublisher,
                )
                from reglineage.runtime.datahub import (
                    InMemoryCorrectionPublisher,
                    SDKCorrectionPublisher,
                    SDKRegisteredRepairControl,
                )
                from reglineage.runtime.models import (
                    ChangeSet,
                    GovernanceSnapshot,
                    RepairApproval,
                    RepairProposal,
                )
                from reglineage.runtime.service import GovernedRuntime
                from reglineage.runtime.store import RuntimeStore

                runtime_store = RuntimeStore(agent.store.db_path)
                settings = Settings.from_env()
                correction_publisher = None
                if args.command in {
                    "mcp",
                    "runtime-publish-correction",
                    "runtime-build-handoff",
                    "runtime-get-handoff",
                    "runtime-inherit",
                }:
                    if settings.live_datahub:
                        correction_publisher = SDKCorrectionPublisher(
                            settings, graph=agent.publisher
                        )
                    elif isinstance(agent.publisher, InMemoryAnalyticsPublisher):
                        correction_publisher = InMemoryCorrectionPublisher(
                            agent.publisher
                        )
                    else:
                        raise RuntimeError("Unsupported correction publisher")
                runtime = GovernedRuntime(
                    agent,
                    runtime_store,
                    correction_publisher=correction_publisher,
                )
                if args.command == "mcp":
                    from reglineage.runtime.mcp import serve_stdio

                    serve_stdio(runtime)
                    return 0
                if args.command == "runtime-list":
                    result = runtime.list_registered_analyses()
                elif args.command == "runtime-get":
                    result = runtime.get_capability(args.capability)
                elif args.command == "runtime-issue":
                    result = runtime.issue_capability(
                        args.session, args.client_label
                    )
                elif args.command == "runtime-check":
                    result = runtime.check_capability(args.capability)
                elif args.command == "runtime-propose":
                    result = runtime.get_repair_proposal(args.change)
                elif args.command == "runtime-execute":
                    result = runtime.execute(args.capability)
                elif args.command == "runtime-approve-repair":
                    _confirm("APPROVE REPAIR", args.proposal)
                    result = runtime.approve_repair(
                        args.proposal, args.reviewer, args.rationale
                    )
                elif args.command == "runtime-apply-repair":
                    _confirm("APPLY REPAIR", args.approval)
                    _require_live_loopback_write(settings, "Repair application")
                    approval = runtime_store.get(RepairApproval, args.approval)
                    proposal = runtime_store.get(
                        RepairProposal, approval.proposal_hash
                    )
                    change = runtime_store.get(ChangeSet, proposal.change_hash)
                    approved = runtime_store.get(
                        GovernanceSnapshot, change.before_snapshot_hash
                    )
                    runtime.repair_control = SDKRegisteredRepairControl(
                        settings, approved, metadata=agent.metadata
                    )
                    result = runtime.apply_repair(args.approval, args.applied_by)
                elif args.command == "runtime-publish-correction":
                    _confirm(
                        "PUBLISH CORRECTION",
                        f"{args.application}:{args.capability}:{args.idempotency_key}",
                    )
                    _require_live_loopback_write(
                        settings, "Correction publication"
                    )
                    result = runtime.publish_correction(
                        args.application,
                        args.capability,
                        args.idempotency_key,
                    )
                elif args.command == "runtime-build-handoff":
                    _confirm("BUILD HANDOFF", args.receipt)
                    result = runtime.build_handoff(args.receipt)
                elif args.command == "runtime-get-handoff":
                    result = runtime.get_correction_handoff(args.handoff)
                elif args.command == "runtime-audit":
                    result = runtime_store.list_audit(args.analysis_id)
                else:
                    result = runtime.inherit_correction(
                        args.handoff, args.client_label
                    )
            _print(result)
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 2
        finally:
            if runtime_store is not None:
                runtime_store.close()
            agent.close()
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
