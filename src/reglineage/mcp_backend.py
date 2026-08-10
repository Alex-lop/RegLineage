"""Metadata-safe MCP backend over the shared taxi composition."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping

from reglineage.canonical import canonical_data, canonical_sha256
from reglineage.composition import TaxiSlice
from reglineage.integration import AnalysisPlan, HumanApproval
from reglineage.mcp_runtime import EvidenceStatement, GovernedResponse, ToolDenied
from reglineage.monitoring import PULOCATION_TARGET
from reglineage.replay import OVERALL_TOOL_ID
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


def _approval_binds(approval: HumanApproval, request: Mapping[str, object]) -> bool:
    return (
        approval.request_id == request["request_id"]
        and approval.request_hash == request["request_hash"]
        and approval.approval_kind == request["approval_kind"]
        and approval.subject_id == request["subject_id"]
        and approval.subject_hash == request["subject_hash"]
        and approval.client_id == request["client_id"]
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

    @staticmethod
    def _stored_response(payload: Mapping[str, object]) -> GovernedResponse:
        return GovernedResponse(
            state=str(payload["state"]),
            reason=str(payload["reason"]),
            affected_capability=payload["affected_capability"],  # type: ignore[arg-type]
            exact_scope=payload["exact_scope"],  # type: ignore[arg-type]
            unaffected_alternatives=tuple(payload["unaffected_alternatives"]),  # type: ignore[arg-type]
            repair_proposal_id=payload["repair_proposal_id"],  # type: ignore[arg-type]
            evidence_hashes=payload["evidence_hashes"],  # type: ignore[arg-type]
            datahub_urns=tuple(payload["datahub_urns"]),  # type: ignore[arg-type]
            valid_next_actions=tuple(payload["valid_next_actions"]),  # type: ignore[arg-type]
            evidence=tuple(
                EvidenceStatement(TruthLabel(item["label"]), str(item["statement"]))
                for item in payload["evidence"]  # type: ignore[union-attr]
            ),
            payload=payload["payload"],  # type: ignore[arg-type]
        )

    def _idempotent(
        self,
        operation: str,
        arguments: Mapping[str, object],
        action: Callable[[], GovernedResponse],
    ) -> GovernedResponse:
        key = str(arguments["idempotency_key"])
        record_id = f"mcp:{key}"
        request_fingerprint = canonical_sha256(
            {"operation": operation, "arguments": arguments}
        )
        try:
            prior = self.service.records.load("mcp_idempotency", record_id)
        except KeyError:
            response = action()
            body = {
                "idempotency_id": record_id,
                "request_fingerprint": request_fingerprint,
                "response": response.as_dict(),
            }
            self.service.records.save(
                "mcp_idempotency",
                {**body, "record_hash": canonical_sha256(body)},
                actor="mcp-client",
                created_at=datetime.now(timezone.utc),
            )
            return response
        if prior["request_fingerprint"] != request_fingerprint:
            raise ToolDenied("IDEMPOTENCY_KEY_REUSED")
        return self._stored_response(prior["response"])  # type: ignore[arg-type]

    def _load(self, kind: str, record_id: object, reason: str) -> dict[str, object]:
        try:
            return self.service.records.load(kind, str(record_id))
        except KeyError as exc:
            raise ToolDenied(reason) from exc

    def _lease(self, lease_id: object):
        try:
            return self.service.runtime.lease_status(str(lease_id))
        except KeyError as exc:
            raise ToolDenied("LEASE_NOT_FOUND") from exc

    def _event(self, event_id: object):
        try:
            return self.service.monitoring.event(str(event_id))
        except KeyError as exc:
            raise ToolDenied("EVENT_NOT_FOUND") from exc

    @staticmethod
    def _event_binds_lease(event, lease) -> bool:
        scope = lease.scope
        return (
            bool(set(scope.datasets) & set(event.affected_datasets))
            and (not event.affected_tools or lease.tool_id in event.affected_tools)
            and (not event.affected_fields or bool(set(scope.fields) & set(event.affected_fields)))
            and (
                not event.affected_operations
                or bool(set(scope.operations) & set(event.affected_operations))
            )
            and (
                not event.affected_lineage_urns
                or bool(set(scope.lineage_urns) & set(event.affected_lineage_urns))
            )
        )

    def system_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        status = self.service.replay.status()
        return self._response(
            state=status.state.value,
            reason="FRESH_RUNTIME_STATUS",
            payload={
                "replayed_row_count": status.replayed_row_count,
                "source_watermark": status.source_watermark,
                "truth_label": "LIVE_REPLAYED",
                "evidence_mode": "CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST",
            },
            next_actions=("list_registered_analyses",),
        )

    def discover_governed_context(self, arguments: Mapping[str, object]) -> GovernedResponse:
        raw = str(arguments["registered_analysis_id"])
        try:
            tool_id, version = raw.rsplit("@", 1)
            self.service.registry.resolve(tool_id, version)
        except (KeyError, ValueError) as exc:
            raise ToolDenied("UNREGISTERED_ANALYSIS") from exc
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
        status = self.service.replay.status()
        if status.source_watermark is None:
            raise ToolDenied("REPLAY_NOT_READY")
        plan_id = (
            f"plan:{arguments['client_id']}:{tool_id}:{version}:"
            f"{status.source_watermark[:16]}"
        )
        try:
            existing = _plan(self.service.records.load("analysis_plan", plan_id))
        except KeyError:
            existing = None
        if existing is not None:
            if existing.client_kind != arguments["client_kind"]:
                raise ToolDenied("ANALYSIS_ID_CONFLICT")
            plan = existing
        else:
            try:
                plan = self.service.create_plan(
                    tool_id,
                    version,
                    client_id=str(arguments["client_id"]),
                    client_kind=str(arguments["client_kind"]),
                    now=datetime.now(timezone.utc),
                )
            except KeyError as exc:
                raise ToolDenied("UNREGISTERED_ANALYSIS") from exc
        return self._response(
            state="AWAITING_PLAN_APPROVAL",
            reason="EXACT_PLAN_CREATED",
            payload={"analysis_id": plan.plan_id, "plan_hash": plan.plan_hash},
            hashes={"plan_hash": plan.plan_hash, "manifest_hash": plan.manifest_hash},
            next_actions=("request_plan_approval",),
        )

    def request_plan_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        def request() -> GovernedResponse:
            plan = _plan(self._load("analysis_plan", arguments["analysis_id"], "ANALYSIS_NOT_FOUND"))
            if plan.plan_hash != arguments["plan_hash"]:
                raise ToolDenied("PLAN_HASH_MISMATCH")
            approval_request = self.service.request_plan_approval(
                plan, now=datetime.now(timezone.utc)
            )
            return self._response(
                state="AWAITING_HUMAN_APPROVAL",
                reason="MCP_CANNOT_APPROVE",
                payload={"approval_request_id": approval_request.request_id},
                hashes={
                    "request_hash": approval_request.request_hash,
                    "plan_hash": plan.plan_hash,
                },
                next_actions=("human_cli_approve_plan",),
            )

        return self._idempotent("request_plan_approval", arguments, request)

    def plan_approval_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        request = self._load(
            "approval_request", arguments["approval_request_id"], "APPROVAL_REQUEST_NOT_FOUND"
        )
        if request["approval_kind"] != "plan":
            raise ToolDenied("FOREIGN_APPROVAL_REQUEST")
        plan = self._load(
            "analysis_plan", request["subject_id"], "APPROVAL_SUBJECT_NOT_FOUND"
        )
        if request["subject_hash"] != plan["plan_hash"]:
            raise ToolDenied("FOREIGN_APPROVAL_REQUEST")
        try:
            approval = self.service.records.approval(str(request["subject_id"]), "plan")
        except KeyError:
            return self._response(state="PENDING", reason="HUMAN_APPROVAL_REQUIRED")
        if not _approval_binds(approval, request):
            raise ToolDenied("FOREIGN_APPROVAL_REQUEST")
        return self._response(
            state="APPROVED",
            reason="SEPARATE_HUMAN_CLI_APPROVAL",
            hashes={"approval_hash": approval.approval_hash},
            next_actions=("execute_registered_analysis",),
        )

    def analysis_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        plan = self._load("analysis_plan", arguments["analysis_id"], "ANALYSIS_NOT_FOUND")
        return self._response(
            state="REGISTERED_PLAN",
            reason="DURABLE_PLAN_RECORD",
            payload={"analysis_id": plan["plan_id"], "tool_id": plan["tool_id"]},
            hashes={"plan_hash": str(plan["plan_hash"])},
        )

    def capability_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        status = self._lease(arguments["lease_id"])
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
        def execute() -> GovernedResponse:
            plan = _plan(
                self._load("analysis_plan", arguments["analysis_id"], "ANALYSIS_NOT_FOUND")
            )
            try:
                approval = self.service.records.approval(plan.plan_id, "plan")
            except KeyError as exc:
                raise ToolDenied("EXACT_HUMAN_PLAN_APPROVAL_REQUIRED") from exc
            lease_id = str(arguments["lease_id"])
            try:
                lease = self.service.runtime.lease_status(lease_id).lease
            except KeyError:
                lease = self.service.issue_plan_lease(
                    plan, approval, lease_id=lease_id, now=datetime.now(timezone.utc)
                )
            if (
                lease.tool_id != plan.tool_id
                or lease.tool_version != plan.tool_version
                or lease.client_id != plan.client_id
                or approval.approval_hash not in lease.approval_hashes
                or lease.source_watermark != plan.source_watermark
            ):
                raise ToolDenied("FOREIGN_LEASE")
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

        return self._idempotent("execute_registered_analysis", arguments, execute)

    def result_candidate_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        result = self._load(
            "result_candidate", arguments["result_id"], "RESULT_CANDIDATE_NOT_FOUND"
        )
        return self._response(
            state="SEALED",
            reason="RESULT_VALUES_QUARANTINED",
            payload={"result_id": result["result_id"]},
            hashes={"result_hash": str(result["result_hash"]), "output_hash": str(result["output_hash"])},
            next_actions=("request_result_approval",),
        )

    def request_result_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        def request() -> GovernedResponse:
            result = _result(
                self._load(
                    "result_candidate", arguments["result_id"], "RESULT_CANDIDATE_NOT_FOUND"
                )
            )
            if result.result_hash != arguments["result_hash"]:
                raise ToolDenied("RESULT_HASH_MISMATCH")
            lease = self._lease(result.lease_id).lease
            approval_request = self.service.request_result_approval(
                result, client_id=lease.client_id, now=datetime.now(timezone.utc)
            )
            return self._response(
                state="AWAITING_HUMAN_APPROVAL",
                reason="MCP_CANNOT_APPROVE",
                payload={"approval_request_id": approval_request.request_id},
                hashes={
                    "request_hash": approval_request.request_hash,
                    "result_hash": result.result_hash,
                },
                next_actions=("human_cli_approve_result",),
            )

        return self._idempotent("request_result_approval", arguments, request)

    def result_approval_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        request = self._load(
            "approval_request", arguments["approval_request_id"], "APPROVAL_REQUEST_NOT_FOUND"
        )
        if request["approval_kind"] != "result":
            raise ToolDenied("FOREIGN_APPROVAL_REQUEST")
        result = self._load(
            "result_candidate", request["subject_id"], "APPROVAL_SUBJECT_NOT_FOUND"
        )
        if request["subject_hash"] != result["result_hash"]:
            raise ToolDenied("FOREIGN_APPROVAL_REQUEST")
        try:
            approval = self.service.records.approval(str(request["subject_id"]), "result")
        except KeyError:
            return self._response(state="PENDING", reason="HUMAN_APPROVAL_REQUIRED")
        if not _approval_binds(approval, request):
            raise ToolDenied("FOREIGN_APPROVAL_REQUEST")
        return self._response(
            state="APPROVED",
            reason="SEPARATE_HUMAN_CLI_APPROVAL",
            hashes={"approval_hash": approval.approval_hash},
            next_actions=("release_approved_result",),
        )

    def release_approved_result(self, arguments: Mapping[str, object]) -> GovernedResponse:
        result = _result(
            self._load("result_candidate", arguments["result_id"], "RESULT_CANDIDATE_NOT_FOUND")
        )
        request = self._load(
            "approval_request", arguments["approval_request_id"], "APPROVAL_REQUEST_NOT_FOUND"
        )
        if (
            request["approval_kind"] != "result"
            or request["subject_id"] != result.result_id
            or request["subject_hash"] != result.result_hash
        ):
            raise ToolDenied("FOREIGN_APPROVAL_REQUEST")
        try:
            result_approval = self.service.records.approval(result.result_id, "result")
        except KeyError as exc:
            raise ToolDenied("EXACT_HUMAN_RESULT_APPROVAL_REQUIRED") from exc
        try:
            plan_approval = next(
                HumanApproval(
                    approval_id=str(item["approval_id"]),
                    approval_kind=str(item["approval_kind"]),
                    request_id=str(item["request_id"]),
                    request_hash=str(item["request_hash"]),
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
        except StopIteration as exc:
            raise ToolDenied("PLAN_APPROVAL_NOT_FOUND") from exc
        released = self.service.release_result(
            result,
            result_approval,
            plan_approval,
            self._lease(result.lease_id).lease,
            now=datetime.now(timezone.utc),
        )
        return self._response(
            state="RELEASED",
            reason="FRESH_EGRESS_CHECK_PASSED",
            payload={"aggregate": released.output},
            hashes={"release_hash": released.release_hash},
        )

    def list_change_events(self, arguments: Mapping[str, object]) -> GovernedResponse:
        events = self.service.monitoring.events()
        if "lease_id" in arguments:
            lease = self._lease(arguments["lease_id"]).lease
            events = tuple(
                (item, delivered)
                for item, delivered in events
                if self._event_binds_lease(item, lease)
            )
        return self._response(
            state="AVAILABLE",
            reason="DURABLE_POLLING_EVENTS",
            payload={
                "event_ids": tuple(item.event_id for item, _ in events),
                "events": tuple(
                    {**canonical_data(item), "delivered": delivered}
                    for item, delivered in events
                ),
            },
        )

    def propose_safe_repair(self, arguments: Mapping[str, object]) -> GovernedResponse:
        event = self._event(arguments["event_id"])
        lease = self._lease(arguments["lease_id"]).lease
        if not self._event_binds_lease(event, lease):
            raise ToolDenied("FOREIGN_EVENT_LEASE")
        try:
            item = self.service.records.load(
                "repair_proposal", f"borough-repair:{event.event_id}:v1"
            )
        except KeyError:
            raise ToolDenied("REPAIR_NOT_PROPOSED")
        if item["event_id"] != event.event_id or item["event_hash"] != event.event_hash:
            raise ToolDenied("FOREIGN_REPAIR_SCOPE")
        repair_binding = self._load(
            "repair_event_binding", item["proposal_id"], "REPAIR_SCOPE_NOT_BOUND"
        )
        if (
            repair_binding["event_id"] != event.event_id
            or repair_binding["event_hash"] != event.event_hash
            or repair_binding["lease_id"] != lease.lease_id
            or repair_binding["lease_hash"] != lease.lease_hash
            or repair_binding["proposal_hash"] != item["proposal_hash"]
        ):
            raise ToolDenied("FOREIGN_REPAIR_SCOPE")
        mcp_binding = {
            "repair_binding_id": str(item["proposal_id"]),
            "event_ref": event.event_id,
            "lease_ref": lease.lease_id,
        }
        try:
            self.service.records.save(
                "mcp_repair_binding",
                {**mcp_binding, "binding_hash": canonical_sha256(mcp_binding)},
                actor="mcp-client",
                created_at=datetime.now(timezone.utc),
            )
        except ValueError as exc:
            raise ToolDenied("FOREIGN_REPAIR_SCOPE") from exc
        return self._response(
            state="AWAITING_REPAIR_APPROVAL",
            reason="FIXED_REVIEWED_RECIPE_ONLY",
            payload={"repair_proposal_id": item["proposal_id"]},
            hashes={
                "proposal_hash": str(item["proposal_hash"]),
                "binding_hash": str(repair_binding["binding_hash"]),
            },
            repair_id=str(item["proposal_id"]),
            next_actions=("request_repair_approval",),
        )

    def request_repair_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        def request() -> GovernedResponse:
            proposal = self._load(
                "repair_proposal", arguments["repair_proposal_id"], "REPAIR_NOT_FOUND"
            )
            binding = self._load(
                "repair_event_binding",
                arguments["repair_proposal_id"],
                "REPAIR_SCOPE_NOT_BOUND",
            )
            mcp_binding = self._load(
                "mcp_repair_binding",
                arguments["repair_proposal_id"],
                "REPAIR_SCOPE_NOT_BOUND",
            )
            if proposal["proposal_hash"] != arguments["proposal_hash"]:
                raise ToolDenied("PROPOSAL_HASH_MISMATCH")
            if (
                mcp_binding["event_ref"] != binding["event_id"]
                or mcp_binding["lease_ref"] != binding["lease_id"]
            ):
                raise ToolDenied("FOREIGN_REPAIR_SCOPE")
            request_id = f"repair-request:{arguments['repair_proposal_id']}"
            approval_request = self._load(
                "approval_request", request_id, "REPAIR_NOT_STAGED"
            )
            if (
                approval_request["approval_kind"] != "repair"
                or approval_request["subject_id"] != arguments["repair_proposal_id"]
                or approval_request["subject_hash"] != binding["binding_hash"]
                or binding["proposal_hash"] != arguments["proposal_hash"]
            ):
                raise ToolDenied("FOREIGN_REPAIR_APPROVAL")
            try:
                approval = self.service.records.approval(
                    str(arguments["repair_proposal_id"]), "repair"
                )
            except KeyError:
                approval = None
            if approval is not None and not _approval_binds(
                approval, approval_request
            ):
                raise ToolDenied("FOREIGN_REPAIR_APPROVAL")
            return self._response(
                state="APPROVED" if approval is not None else "AWAITING_HUMAN_APPROVAL",
                reason=(
                    "EXACT_EXTERNAL_APPROVAL_OBSERVED"
                    if approval is not None
                    else "MCP_CANNOT_APPROVE"
                ),
                payload={"approval_request_id": approval_request["request_id"]},
                hashes={
                    "request_hash": str(approval_request["request_hash"]),
                    "binding_hash": str(binding["binding_hash"]),
                    **(
                        {"approval_hash": approval.approval_hash}
                        if approval is not None
                        else {}
                    ),
                },
            )

        return self._idempotent("request_repair_approval", arguments, request)

    def repair_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        proposal = self._load(
            "repair_proposal", arguments["repair_proposal_id"], "REPAIR_NOT_FOUND"
        )
        self._load(
            "mcp_repair_binding", arguments["repair_proposal_id"], "REPAIR_SCOPE_NOT_BOUND"
        )
        request = self._load(
            "approval_request",
            f"repair-request:{arguments['repair_proposal_id']}",
            "REPAIR_NOT_STAGED",
        )
        binding = self._load(
            "repair_event_binding",
            arguments["repair_proposal_id"],
            "REPAIR_SCOPE_NOT_BOUND",
        )
        if (
            binding["proposal_hash"] != proposal["proposal_hash"]
            or request["subject_hash"] != binding["binding_hash"]
        ):
            raise ToolDenied("FOREIGN_REPAIR_APPROVAL")
        try:
            approval = self.service.records.approval(
                str(arguments["repair_proposal_id"]), "repair"
            )
        except KeyError:
            approval = None
        if approval is not None and not _approval_binds(approval, request):
            raise ToolDenied("FOREIGN_REPAIR_APPROVAL")
        state = "APPROVED" if approval is not None else "AWAITING_HUMAN_APPROVAL"
        try:
            binding = self.service.records.load(
                "repair_publication_binding", str(arguments["repair_proposal_id"])
            )
        except KeyError:
            binding = None
        if binding is not None:
            if binding["proposal_hash"] != proposal["proposal_hash"]:
                raise ToolDenied("FOREIGN_PUBLICATION")
            publication = self._load(
                "approval_request",
                f"publication-request:{binding['publication_id']}",
                "PUBLICATION_NOT_FOUND",
            )
            if publication["subject_hash"] != binding["publication_hash"]:
                raise ToolDenied("FOREIGN_PUBLICATION")
            try:
                publication_approval = self.service.records.approval(
                    str(publication["subject_id"]), "publication"
                )
            except KeyError:
                state = "AWAITING_PUBLICATION_APPROVAL"
            else:
                if not _approval_binds(publication_approval, publication):
                    raise ToolDenied("FOREIGN_PUBLICATION")
                state = "PUBLICATION_APPROVED"
        return self._response(
            state=state,
            reason="EXTERNAL_APPROVAL_STATUS_ONLY",
            hashes={
                "proposal_hash": str(proposal["proposal_hash"]),
                **(
                    {"approval_hash": approval.approval_hash}
                    if approval is not None
                    else {"request_hash": str(request["request_hash"])}
                ),
            },
        )

    def submit_context_patch(self, arguments: Mapping[str, object]) -> GovernedResponse:
        def submit() -> GovernedResponse:
            try:
                patch = self.service.monitoring.patch(str(arguments["context_patch_hash"]))
            except KeyError as exc:
                raise ToolDenied("CONTEXTPATCH_NOT_FOUND") from exc
            if patch.patch_id != arguments["context_patch_id"]:
                raise ToolDenied("FOREIGN_CONTEXTPATCH")
            mapping = {
                "context_patch_id": patch.patch_id,
                "context_patch_hash": patch.patch_hash,
            }
            try:
                self.service.records.save(
                    "mcp_context_patch",
                    {**mapping, "mapping_hash": canonical_sha256(mapping)},
                    actor="mcp-client",
                    created_at=datetime.now(timezone.utc),
                )
            except ValueError as exc:
                raise ToolDenied("FOREIGN_CONTEXTPATCH") from exc
            state = self.service.monitoring.patch_status(patch.patch_hash).value
            return self._response(
                state=state,
                reason="HASH_ONLY_SUBMISSION_NO_GENERIC_MUTATION",
                hashes={"context_patch_hash": patch.patch_hash},
                next_actions=("request_publication_approval",)
                if state == "AWAITING_REVIEW"
                else (),
            )

        return self._idempotent("submit_context_patch", arguments, submit)

    def patch_status(self, arguments: Mapping[str, object]) -> GovernedResponse:
        mapping = self._load(
            "mcp_context_patch", arguments["context_patch_id"], "CONTEXTPATCH_NOT_FOUND"
        )
        try:
            patch = self.service.monitoring.patch(str(mapping["context_patch_hash"]))
        except KeyError as exc:
            raise ToolDenied("CONTEXTPATCH_NOT_FOUND") from exc
        if patch.patch_id != arguments["context_patch_id"]:
            raise ToolDenied("FOREIGN_CONTEXTPATCH")
        return self._response(
            state=self.service.monitoring.patch_status(patch.patch_hash).value,
            reason="CONTEXTPATCH_STATUS_AVAILABLE",
            hashes={"context_patch_hash": patch.patch_hash},
        )

    def request_publication_approval(self, arguments: Mapping[str, object]) -> GovernedResponse:
        def request() -> GovernedResponse:
            approval_request = self._load(
                "approval_request",
                f"publication-request:{arguments['publication_id']}",
                "PUBLICATION_NOT_FOUND",
            )
            if (
                approval_request["approval_kind"] != "publication"
                or approval_request["subject_id"] != arguments["publication_id"]
                or approval_request["subject_hash"] != arguments["publication_hash"]
            ):
                raise ToolDenied("FOREIGN_PUBLICATION")
            try:
                approval = self.service.records.approval(
                    str(arguments["publication_id"]), "publication"
                )
            except KeyError:
                approval = None
            if approval is not None and not _approval_binds(
                approval, approval_request
            ):
                raise ToolDenied("FOREIGN_PUBLICATION")
            return self._response(
                state="APPROVED" if approval is not None else "AWAITING_HUMAN_APPROVAL",
                reason=(
                    "EXACT_EXTERNAL_APPROVAL_OBSERVED"
                    if approval is not None
                    else "MCP_CANNOT_APPROVE_OR_PUBLISH"
                ),
                payload={"approval_request_id": approval_request["request_id"]},
                hashes={
                    "request_hash": str(approval_request["request_hash"]),
                    **(
                        {"approval_hash": approval.approval_hash}
                        if approval is not None
                        else {}
                    ),
                },
            )

        return self._idempotent("request_publication_approval", arguments, request)

    def publication_verification(self, arguments: Mapping[str, object]) -> GovernedResponse:
        try:
            readback = self.service.datahub.read_context_patch(str(arguments["publication_id"]))
        except KeyError as exc:
            raise ToolDenied("PUBLICATION_NOT_FOUND") from exc
        if readback["manifest_id"] != arguments["publication_id"]:
            raise ToolDenied("FOREIGN_PUBLICATION")
        return self._response(
            state="VERIFIED",
            reason="FRESH_DATAHUB_READ_VERIFIED",
            hashes={
                "manifest_hash": str(readback["manifest_hash"]),
                "context_patch_hash": str(readback["patch_hash"]),
                "repair_validation_hash": str(readback["repair_validation_hash"]),
            },
        )
