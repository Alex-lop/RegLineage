"""CLI human-review and publication commands for Phase 1B."""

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reglineage",
        description=(
            "RegLineage Phase 1B CLI. Technical potential-impact review only. "
            "Not legal advice."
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

    analytics_demo = sub.add_parser(
        "analytics-demo",
        help="Run the governed Phase 2B DuckDB slice through result review",
    )
    analytics_demo.add_argument(
        "--tokenization-key-env",
        default="REGLINEAGE_TOKENIZATION_KEY",
        help="Environment variable containing a 32+ byte HMAC tokenization key",
    )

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


if __name__ == "__main__":
    raise SystemExit(main())
