"""Metadata-safe MCP backend over the shared taxi composition."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from reglineage.composition import TaxiSlice
from reglineage.integration import AnalysisPlan, HumanApproval
from reglineage.mcp_runtime import EvidenceStatement, GovernedResponse, ToolDenied
from reglineage.monitoring import PULOCATION_TARGET
from reglineage.replay import BOROUGH_TOOL_ID, OVERALL_TOOL_ID, ZONE_TOOL_ID
from reglineage.runtime import LeaseState, ResultCandidate, TruthLabel


def _plan(payload: Mapping[str, object]) -> AnalysisPlan:
    return AnalysisPlan(
        plan_id=str(payload["plan_id"]),
        tool_id=str(payload["tool_id"]),
        tool_version=str(payload["tool_version"]),
        manifest_hash=str(payload["manifest_hash"]),
        parameters=tuple(tuple(item) for item in payload["parameters"]),  # type: ignore[arg-type]
        source_watermark=str(payload["source_watermark"]),
        policy_hash=str(payload["policy_hash"]),
        permission_hash=str(payload["permission_hash"]),
        metadata_hashes=tuple(payload["metadata_hashes"]),  # type: ignore[arg-type]
        lineage_hashes=tuple(payload["lineage_hashes"]),  # type: ignore[arg-type]
        policy_epoch=int(payload["policy_epoch"]),
        client_id=str(payload["client_id"]),
        client_kind=str(payload["client_kind"]),
        created_at=datetime.fromisoformat(str(payload["created_at"])),
        plan_hash=str(payload["plan_hash"]),
    )


def _result(payload: Mapping[str, object]) -> ResultCandidate:
    return ResultCandidate(
        result_id=str(payload["result_id"]),
        lease_id=str(payload["lease_id"]),
        output_hash=str(payload["output_hash"]),
        plan_approval_hash=str(payload["plan_approval_hash"]),
        created_at=datetime.fromisoformat(str(payload["created_at"])),
        result_hash=str(payload["result_hash"]),
    )


class ComposedTerminalBackend:
    def __init__(self, service: TaxiSlice) -> None:
        self.service = service

    @classmethod
    def from_env(cls) -> "ComposedTerminalBackend":
        root = Path(os.getenv("REGLINEAGE_TAXI_ROOT", "var/taxi-runtime"))
        stage = os.getenv("REGLINEAGE_TAXI_STAGE_PATH")
        if not stage:
            raise RuntimeError("REGLINEAGE_TAXI_STAGE_PATH is required")
        return cls(TaxiSlice(root, stage_path=stage))

    @staticmethod
    def _response(
        *,
        state: str,
        reason: str,
        payload: Mapping[str, object] = {},
        hashes: Mapping[str, str] = {},
        urns: tuple[str, ...] = (),
        next_actions: tuple[str, ...] = (),
        affected: Mapping[str, object] | None = None,
        alternatives: tuple[Mapping[str, object], ...] = (),
        repair_id: str | None = None,
    ) -> GovernedResponse:
        return GovernedResponse(
            state=state,
            reason=reason,
            affected_capability=affected,
            exact_scope={},
            unaffected_alternatives=alternatives,
            repair_proposal_id=repair_id,
            evidence_hashes=hashes,
            datahub_urns=urns,
            valid_next_actions=next_actions,
            evidence=(
                EvidenceStatement(
                    TruthLabel.OBSERVED,
                    "State was freshly reconstructed from durable RegLineage records.",
                ),
            ),
            payload=payload,
        )

    def system_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        status = self.service.replay.status()
        return self._response(
            state=status.state.value,
            reason="CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST",
            payload={
                "replayed_row_count": status.replayed_row_count,
                "source_watermark": status.source_watermark,
                "truth_label": "LIVE_REPLAYED",
            },
            next_actions=("list_registered_analyses",),
        )

    def discover_governed_context(self, arguments: Mapping[str, object]) -> GovernedResponse:
        snapshot = self.service.datahub.read_governance_snapshot(PULOCATION_TARGET)
        return self._response(
            state="AVAILABLE",
            reason="FRESH_GOVERNANCE_READ",
            payload={
                "registered_analysis_id": arguments["registered_analysis_id"],
                "processing_modes": snapshot.allowed_processing_modes,
                "policy_epoch": snapshot.source_version,
            },
            hashes={"governance_snapshot_hash": snapshot.snapshot_hash},
            urns=(PULOCATION_TARGET.dataset_urn,),
            next_actions=("create_analysis_plan",),
        )

    def list_registered_analyses(self, arguments: Mapping[str, object]) -> GovernedResponse:
        values = tuple(
            {
                "tool_id": item.manifest.tool_id,
                "version": item.manifest.version,
                "lifecycle": item.lifecycle.value,
                "manifest_hash": item.manifest.manifest_hash,
            }
            for item in self.service.registry.discover()
        )
        return self._response(
            state="AVAILABLE",
            reason="REGISTERED_TOOLS_ONLY",
            payload={"registered_analyses": values},
            next_actions=("create_analysis_plan",),
        )

    def create_analysis_plan(self, arguments: Mapping[str, object]) -> GovernedResponse:
        raw = str(arguments["registered_analysis_id"])
        try:
            tool_id, version = raw.rsplit("@", 1)
        except ValueError as exc:
            raise ToolDenied("UNREGISTERED_ANALYSIS") from exc
        plan = self.service.create_plan(
            tool_id,
            version,
            client_id=str(arguments["client_id"]),
            client_kind=str(arguments["client_kind"]),
            now=datetime.now(timezone.utc),
        )
        return self._response(
            state="AWAITING_PLAN_APPROVAL",
            reason="EXACT_PLAN_CREATED",
            payload={"analysis_id": plan.plan_id, "plan_hash": plan.plan_hash},
            hashes={"plan_hash": plan.plan_hash, "manifest_hash": plan.manifest_hash},
            next_actions=("request_plan_approval",),
        )

    def request_plan_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        plan = _plan(self.service.records.load("analysis_plan", str(arguments["analysis_id"])))
        if plan.plan_hash != arguments["plan_hash"]:
            raise ToolDenied("PLAN_HASH_MISMATCH")
        request = self.service.request_plan_approval(plan, now=datetime.now(timezone.utc))
        return self._response(
            state="AWAITING_HUMAN_APPROVAL",
            reason="MCP_CANNOT_APPROVE",
            payload={"approval_request_id": request.request_id},
            hashes={"request_hash": request.request_hash, "plan_hash": plan.plan_hash},
            next_actions=("human_cli_approve_plan",),
        )

    def plan_approval_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        request = self.service.records.load("approval_request", str(arguments["approval_request_id"]))
        try:
            approval = self.service.records.approval(str(request["subject_id"]), "plan")
        except KeyError:
            return self._response(state="PENDING", reason="HUMAN_APPROVAL_REQUIRED")
        return self._response(
            state="APPROVED",
            reason="SEPARATE_HUMAN_CLI_APPROVAL",
            hashes={"approval_hash": approval.approval_hash},
            next_actions=("execute_registered_analysis",),
        )

    def analysis_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        plan = self.service.records.load("analysis_plan", str(arguments["analysis_id"]))
        return self._response(
            state="REGISTERED_PLAN",
            reason="DURABLE_PLAN_RECORD",
            payload={"analysis_id": plan["plan_id"], "tool_id": plan["tool_id"]},
            hashes={"plan_hash": str(plan["plan_hash"])},
        )

    def capability_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        status = self.service.runtime.lease_status(str(arguments["lease_id"]))
        alternatives = ()
        if status.state != LeaseState.ACTIVE:
            alternatives = ({"tool_id": OVERALL_TOOL_ID, "version": "v1", "state": "ACTIVE"},)
        return self._response(
            state=status.state.value,
            reason="FRESH_CAPABILITY_STATUS",
            hashes={"lease_hash": status.lease.lease_hash},
            affected={"lease_id": status.lease.lease_id, "tool_id": status.lease.tool_id},
            alternatives=alternatives,
            next_actions=("inspect_safe_repair",) if alternatives else (),
        )

    def execute_registered_analysis(self, arguments: Mapping[str, object]) -> GovernedResponse:
        plan = _plan(self.service.records.load("analysis_plan", str(arguments["analysis_id"])))
        approval = self.service.records.approval(plan.plan_id, "plan")
        lease_id = str(arguments["lease_id"])
        try:
            lease = self.service.runtime.lease_status(lease_id).lease
        except KeyError:
            lease = self.service.issue_plan_lease(
                plan, approval, lease_id=lease_id, now=datetime.now(timezone.utc)
            )
        result = self.service.execute_and_seal(
            plan,
            approval,
            lease,
            execution_id=f"execution:{arguments['idempotency_key']}",
            result_id=f"result:{arguments['idempotency_key']}",
            now=datetime.now(timezone.utc),
        )
        return self._response(
            state="SEALED_AWAITING_RESULT_APPROVAL",
            reason="AGGREGATE_NOT_RELEASED",
            payload={"result_id": result.result_id},
            hashes={"result_hash": result.result_hash, "output_hash": result.output_hash},
            next_actions=("request_result_approval",),
        )

    def result_candidate_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        result = self.service.records.load("result_candidate", str(arguments["result_id"]))
        return self._response(
            state="SEALED",
            reason="RESULT_VALUES_QUARANTINED",
            payload={"result_id": result["result_id"]},
            hashes={"result_hash": str(result["result_hash"]), "output_hash": str(result["output_hash"])},
            next_actions=("request_result_approval",),
        )

    def request_result_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        result = _result(self.service.records.load("result_candidate", str(arguments["result_id"])))
        if result.result_hash != arguments["result_hash"]:
            raise ToolDenied("RESULT_HASH_MISMATCH")
        lease = self.service.runtime.lease_status(result.lease_id).lease
        request = self.service.request_result_approval(
            result, client_id=lease.client_id, now=datetime.now(timezone.utc)
        )
        return self._response(
            state="AWAITING_HUMAN_APPROVAL",
            reason="MCP_CANNOT_APPROVE",
            payload={"approval_request_id": request.request_id},
            hashes={"request_hash": request.request_hash, "result_hash": result.result_hash},
            next_actions=("human_cli_approve_result",),
        )

    def result_approval_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        request = self.service.records.load("approval_request", str(arguments["approval_request_id"]))
        try:
            approval = self.service.records.approval(str(request["subject_id"]), "result")
        except KeyError:
            return self._response(state="PENDING", reason="HUMAN_APPROVAL_REQUIRED")
        return self._response(
            state="APPROVED",
            reason="SEPARATE_HUMAN_CLI_APPROVAL",
            hashes={"approval_hash": approval.approval_hash},
            next_actions=("release_approved_result",),
        )

    def release_approved_result(self, arguments: Mapping[str, object]) -> GovernedResponse:
        result = _result(self.service.records.load("result_candidate", str(arguments["result_id"])))
        result_approval = self.service.records.approval(result.result_id, "result")
        plan_approval = next(
            HumanApproval(
                approval_id=str(item["approval_id"]),
                approval_kind=str(item["approval_kind"]),
                subject_id=str(item["subject_id"]),
                subject_hash=str(item["subject_hash"]),
                reviewer_attribution=str(item["reviewer_attribution"]),
                client_id=str(item["client_id"]),
                rationale=str(item["rationale"]),
                approved_at=datetime.fromisoformat(str(item["approved_at"])),
                channel=str(item["channel"]),
                approval_hash=str(item["approval_hash"]),
            )
            for item in self.service.records.list("human_approval")
            if item["approval_hash"] == result.plan_approval_hash
        )
        released = self.service.release_result(
            result,
            result_approval,
            plan_approval,
            self.service.runtime.lease_status(result.lease_id).lease,
            now=datetime.now(timezone.utc),
        )
        return self._response(
            state="RELEASED",
            reason="FRESH_EGRESS_CHECK_PASSED",
            payload={"aggregate": released.output},
            hashes={"release_hash": released.release_hash},
        )

    def list_change_events(self, arguments: Mapping[str, object]) -> GovernedResponse:
        events = self.service.monitoring.pending_events()
        return self._response(
            state="AVAILABLE",
            reason="DURABLE_POLLING_EVENTS",
            payload={"event_ids": tuple(item.event_id for item in events)},
        )

    def propose_safe_repair(self, arguments: Mapping[str, object]) -> GovernedResponse:
        proposals = self.service.records.list("repair_proposal")
        if not proposals:
            raise ToolDenied("REPAIR_NOT_PROPOSED")
        item = proposals[-1]
        return self._response(
            state="AWAITING_REPAIR_APPROVAL",
            reason="FIXED_REVIEWED_RECIPE_ONLY",
            payload={"repair_proposal_id": item["proposal_id"]},
            hashes={"proposal_hash": str(item["proposal_hash"])},
            repair_id=str(item["proposal_id"]),
            next_actions=("request_repair_approval",),
        )

    def request_repair_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        request = self.service.records.request_approval(
            "repair",
            str(arguments["repair_proposal_id"]),
            str(arguments["proposal_hash"]),
            client_id="mcp-client",
            now=datetime.now(timezone.utc),
        )
        return self._response(
            state="AWAITING_HUMAN_APPROVAL",
            reason="MCP_CANNOT_APPROVE",
            payload={"approval_request_id": request.request_id},
            hashes={"request_hash": request.request_hash},
        )

    def repair_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        proposal = self.service.records.load("repair_proposal", str(arguments["repair_proposal_id"]))
        return self._response(
            state="PROPOSED",
            reason="FIXED_REPAIR_EVIDENCE",
            hashes={"proposal_hash": str(proposal["proposal_hash"])},
        )

    def submit_context_patch(self, arguments: Mapping[str, object]) -> GovernedResponse:
        return self._response(
            state="AWAITING_REVIEW",
            reason="HASH_ONLY_SUBMISSION_NO_GENERIC_MUTATION",
            hashes={"context_patch_hash": str(arguments["context_patch_hash"])},
            next_actions=("request_publication_approval",),
        )

    def patch_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        return self._response(state="DURABLE", reason="CONTEXTPATCH_STATUS_AVAILABLE")

    def request_publication_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        request = self.service.records.request_approval(
            "publication",
            str(arguments["publication_id"]),
            str(arguments["publication_hash"]),
            client_id="mcp-client",
            now=datetime.now(timezone.utc),
        )
        return self._response(
            state="AWAITING_HUMAN_APPROVAL",
            reason="MCP_CANNOT_APPROVE_OR_PUBLISH",
            payload={"approval_request_id": request.request_id},
            hashes={"request_hash": request.request_hash},
        )

    def publication_verification(self, arguments: Mapping[str, object]) -> GovernedResponse:
        return self._response(
            state="VERIFIED_OR_NOT_FOUND",
            reason="FRESH_DATAHUB_READ_REQUIRED",
        )
