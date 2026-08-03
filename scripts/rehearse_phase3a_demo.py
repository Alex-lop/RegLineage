#!/usr/bin/env python3
"""Rehearse the judged Phase 3A synthetic demo path end-to-end.

Walks the runbook beats against an in-memory DataHub publisher:
  golden path → trust receipt
  plan-approval → Challenge: change policy → APPROVAL_INVALIDATED → reset
  unsupported-dimension capability boundary

Exit 0 only when every beat asserts. No live GMS required.
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path

from reglineage.agent.models import ScriptedAgentModel
from reglineage.agent.service import GuidedAgentService
from reglineage.analytics.fixtures import INPUT_URNS, build_metadata_gateway, build_passports
from reglineage.analytics.store import AnalyticsStore
from reglineage.datahub.analytics_publisher import InMemoryAnalyticsPublisher
from reglineage.datahub.context_fixtures import build_approved_context_documents
from reglineage.datahub.discovery import InMemoryCatalogDiscoveryGateway

QUESTION = (
    "Why are California fitness customers abandoning their plans in week two, "
    "and may we segment results by plan difficulty, workout frequency, "
    "subscription tier, and recovery trend?"
)
UNSUPPORTED = (
    "Why are California fitness customers abandoning their plans in week two, "
    "segmented by age band and coarse region?"
)
REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"
KEY = hashlib.sha256(b"phase-3a-demo-rehearsal-key").digest()


def _service(db_path: Path) -> tuple[GuidedAgentService, InMemoryAnalyticsPublisher]:
    publisher = InMemoryAnalyticsPublisher()
    documents = build_approved_context_documents()
    publisher.documents.update(documents)
    publisher.entities.update(documents)
    service = GuidedAgentService(
        store=AnalyticsStore(db_path),
        model=ScriptedAgentModel(),
        catalog=InMemoryCatalogDiscoveryGateway(build_passports(), publisher.documents),
        metadata=build_metadata_gateway(),
        publisher=publisher,
        tokenization_key=KEY,
    )
    return service, publisher


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _matrix_has(rows: list[dict[str, object]], *, field_substr: str, status: str) -> bool:
    for row in rows:
        if field_substr in str(row.get("field", "")) and status in row.get("statuses", ()):
            return True
    return False


def golden_path(service: GuidedAgentService) -> dict[str, object]:
    view = service.start(QUESTION)
    _require(view["state"] == "PLAN_AWAITING_REVIEW", f"expected plan review, got {view['state']}")
    _require(len(view["assets"]) == 4, f"expected 4 assets, got {len(view['assets'])}")
    discovered = {asset["urn"] for asset in view["assets"]}
    _require(discovered == set(INPUT_URNS), "discovered assets must match registered INPUT_URNS")
    _require(len(view["approved_contexts"]) == 2, "expected two approved Context Documents")
    kinds = {ctx["context_kind"] for ctx in view["approved_contexts"]}
    _require(
        "DATA_USE_POLICY" in kinds and "REGULATORY_IMPACT" in kinds,
        f"context kinds={kinds}",
    )

    _require(
        _matrix_has(view["field_matrix"], field_substr="#email", status="transformed"),
        "email must be tokenized/transformed",
    )
    _require(
        any(
            "secure-only" in row.get("statuses", ())
            for row in view["field_matrix"]
        ),
        "biometric fields must appear as secure-only",
    )
    _require(
        _matrix_has(view["field_matrix"], field_substr="customer-level", status="denied")
        or any(row.get("statuses") == ["denied"] for row in view["field_matrix"]),
        "customer-level output must be denied",
    )
    _require(
        any("template-unsupported" in row.get("statuses", ()) for row in view["field_matrix"]),
        "unsupported dimensions must appear in the matrix",
    )

    view = service.approve_plan(view["session_id"], REVIEWER, "Reviewed the governed plan and its limitations.")
    _require(view["state"] == "PLAN_APPROVED", f"expected PLAN_APPROVED, got {view['state']}")
    _require(view.get("query_preview"), "query preview must appear after plan approval")

    view = service.execute(view["session_id"])
    _require(view["state"] == "RESULT_AWAITING_REVIEW", f"expected result review, got {view['state']}")
    _require(view.get("result"), "aggregate result required")
    _require(view.get("execution"), "runtime attestation required")

    view = service.approve_result(
        view["session_id"], REVIEWER, "Reviewed the aggregate result and limitations."
    )
    _require(view["state"] == "RESULT_APPROVED", f"expected RESULT_APPROVED, got {view['state']}")

    view = service.publish(
        view["session_id"],
        requester=REVIEWER,
        idempotency_key="phase3a-demo-rehearsal-v1",
    )
    _require(view["state"] == "PUBLISHED", f"expected PUBLISHED, got {view['state']}")
    receipt = view["publication"]["receipt"]
    _require(receipt["document_urn"].startswith("urn:li:document:"), "document URN missing")
    _require(len(receipt["verified_lineage_edges"]) == 5, "expected five lineage edges")

    view = service.verify_publication(view["session_id"])
    trust = view["trust_receipt"]
    _require(trust["status"] == "VERIFIED", f"trust receipt not VERIFIED: {trust}")
    _require(trust["raw_sensitive_fields_released"] == 0, "raw sensitive fields must be zero")
    _require(len(trust["verified_lineage_edges"]) == 5, "verified lineage edge count")
    _require(trust.get("receipt_hash"), "receipt hash required")
    return view


def drift_challenge(service: GuidedAgentService) -> None:
    view = service.start(QUESTION)
    view = service.approve_plan(view["session_id"], REVIEWER, "Reviewed plan before challenge.")
    _require(view["state"] == "PLAN_APPROVED", "plan must be approved before challenge")
    view = service.simulate_governance_drift(view["session_id"])
    _require(
        view["state"] == "APPROVAL_INVALIDATED",
        f"expected APPROVAL_INVALIDATED, got {view['state']}",
    )
    service.reset_demo_governance()
    fresh = service.start(QUESTION)
    _require(fresh["state"] == "PLAN_AWAITING_REVIEW", "fresh session after reset must plan")


def unsupported_boundary(service: GuidedAgentService) -> None:
    view = service.start(UNSUPPORTED)
    _require(
        bool(view.get("unsupported_dimensions"))
        or view["state"] != "PLAN_AWAITING_REVIEW",
        f"unsupported age/region must not present an executable plan; got {view['state']}",
    )
    joined = " ".join(msg.get("sanitized_text", "") for msg in view.get("messages", []))
    _require(
        "EXECUTION_TEMPLATE_UNSUPPORTED" in joined or view.get("unsupported_dimensions"),
        "unsupported path must cite EXECUTION_TEMPLATE_UNSUPPORTED",
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "rehearsal.db"
        service, _publisher = _service(db_path)
        try:
            print("1/3 golden path (approve → execute → publish → verify)…")
            golden = golden_path(service)
            trust = golden["trust_receipt"]
            print(f"   VERIFIED receipt={trust['receipt_hash'][:16]}…")
            print(f"   document={golden['publication']['receipt']['document_urn']}")

            print("2/3 wildcard drift challenge…")
            drift_challenge(service)
            print("   APPROVAL_INVALIDATED → reset → fresh plan ready")

            print("3/3 unsupported-dimension boundary…")
            unsupported_boundary(service)
            print("   EXECUTION_TEMPLATE_UNSUPPORTED held")
        finally:
            service.close()
    print("Phase 3A judged-path rehearsal: PASS")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 — rehearsal surfaces the first failure
        print(f"Phase 3A judged-path rehearsal: FAIL\n{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
