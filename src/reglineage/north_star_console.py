"""Read-only North-Star projection plus a separate local demo review boundary."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from reglineage.canonical import canonical_data
from reglineage.composition import TaxiSlice
from reglineage.config import Settings
from reglineage.monitoring import PULOCATION_TARGET
from reglineage.replay import BOROUGH_TOOL_ID, OVERALL_TOOL_ID, ZONE_TOOL_ID
from reglineage.runtime import LeaseState


_ZONE_LEASE = "lease:zone:v1"
_OVERALL_LEASE = "lease:overall:v1"
_REPLACEMENT_LEASE = "lease:borough-registration:v2"
_REVIEW_CHANNEL = "LOCAL_DEMO_BROWSER_UNAUTHENTICATED"
_QUESTION = (
    "What was January 2024 NYC Taxi revenue by pickup zone, and how does the "
    "approved analysis change when PULocationID becomes borough-only?"
)


class NorthStarConsole:
    """Project existing durable taxi state; never execute or advance the repair."""

    def __init__(
        self,
        service: TaxiSlice | None,
        *,
        reason: str = "",
        owns_service: bool = False,
    ) -> None:
        self.service = service
        self.reason = reason
        self.owns_service = owns_service

    @classmethod
    def from_settings(cls) -> "NorthStarConsole":
        settings = Settings.from_env()
        stage = settings.taxi_stage_path
        required = (
            settings.taxi_root / "integration.sqlite",
            settings.taxi_root / "runtime.sqlite",
            settings.taxi_root / "monitoring.sqlite",
            settings.taxi_root / "taxi-replay.duckdb",
        )
        if stage is None or not stage.is_file() or any(not path.is_file() for path in required):
            return cls(
                None,
                reason=(
                    "Configure an existing staged TaxiSlice with "
                    "REGLINEAGE_TAXI_ROOT and REGLINEAGE_TAXI_STAGE_PATH."
                ),
            )
        return cls(
            TaxiSlice(
                settings.taxi_root,
                stage_path=stage,
                datahub_server=(
                    settings.datahub_gms_url if settings.live_datahub else None
                ),
                datahub_token=settings.datahub_gms_token,
            ),
            owns_service=True,
        )

    def close(self) -> None:
        if self.service is not None and self.owns_service:
            self.service.close()

    @staticmethod
    def _artifact_links() -> tuple[dict[str, str], ...]:
        return (
            {
                "label": "Recorded Agent 5 terminal rehearsal",
                "path": "evidence/north-star/agent-05-rehearsal.json",
                "status": "RECORDED_LOCAL_EVIDENCE",
            },
            {
                "label": "Recorded Agent 6 adversarial benchmark",
                "path": "evidence/north-star/agent-06-benchmark.json",
                "status": "RECORDED_LOCAL_EVIDENCE",
            },
        )

    def _unconfigured(self) -> dict[str, Any]:
        return {
            "status": "UNCONFIGURED",
            "reason": self.reason,
            "review_boundary": {
                "label": "Local demo approval gate",
                "authenticated": False,
                "channel": _REVIEW_CHANNEL,
            },
            "views": {
                "session": {"state": "NOT_AVAILABLE"},
                "change": {"state": "NOT_AVAILABLE"},
                "repair": {"state": "NOT_AVAILABLE", "replacement": None},
                "evidence": {
                    "state": "NOT_AVAILABLE",
                    "recorded_artifacts": self._artifact_links(),
                },
            },
        }

    def _lease(self, lease_id: str):
        assert self.service is not None
        try:
            return self.service.runtime.lease_status(lease_id)
        except KeyError:
            return None

    def _review_request(self) -> dict[str, object] | None:
        assert self.service is not None
        manifests = self.service.records.list("publication_manifest")
        proposals = self.service.records.list("repair_proposal")
        if manifests:
            subject = manifests[-1]
            kind = "publication"
            subject_id = str(subject["manifest_id"])
            subject_hash = str(subject["manifest_hash"])
        elif proposals:
            subject = proposals[-1]
            kind = "repair"
            binding = self.service.records.load(
                "repair_event_binding", str(subject["proposal_id"])
            )
            if (
                binding["proposal_id"] != subject["proposal_id"]
                or binding["proposal_hash"] != subject["proposal_hash"]
            ):
                raise PermissionError(
                    "Repair binding does not bind the current durable proposal"
                )
            subject_id = str(binding["binding_id"])
            subject_hash = str(binding["binding_hash"])
        else:
            return None
        try:
            request = self.service.records.load(
                "approval_request", f"{kind}-request:{subject_id}"
            )
        except KeyError:
            return None
        if (
            request["approval_kind"] != kind
            or request["subject_id"] != subject_id
            or request["subject_hash"] != subject_hash
            or request["client_id"] != "repair-orchestrator"
        ):
            raise PermissionError("Review request does not bind the current durable subject")
        return request

    def _decision(self, request: dict[str, object] | None) -> dict[str, object] | None:
        assert self.service is not None
        if request is None:
            return None
        subject_id = str(request["subject_id"])
        kind = str(request["approval_kind"])
        try:
            rejection = self.service.records.rejection(subject_id, kind)
        except KeyError:
            pass
        else:
            if not self._decision_binds(rejection, request):
                raise PermissionError("Stored rejection does not bind the displayed request")
            return {
                "state": "REJECTED",
                "reviewer_attribution": rejection.reviewer_attribution,
                "channel": rejection.channel,
                "decision_hash": rejection.rejection_hash,
            }
        try:
            approval = self.service.records.approval(subject_id, kind)
        except KeyError:
            return {"state": "PENDING"}
        if not self._decision_binds(approval, request):
            raise PermissionError("Stored approval does not bind the displayed request")
        return {
            "state": "APPROVED",
            "reviewer_attribution": approval.reviewer_attribution,
            "channel": approval.channel,
            "decision_hash": approval.approval_hash,
        }

    @staticmethod
    def _decision_binds(decision: object, request: dict[str, object]) -> bool:
        return all(
            getattr(decision, name) == request[name]
            for name in (
                "request_id",
                "request_hash",
                "approval_kind",
                "subject_id",
                "subject_hash",
                "client_id",
            )
        )

    def state(self) -> dict[str, Any]:
        if self.service is None:
            return self._unconfigured()

        zone = self._lease(_ZONE_LEASE)
        overall = self._lease(_OVERALL_LEASE)
        replacement = self._lease(_REPLACEMENT_LEASE)
        request = self._review_request()
        decision = self._decision(request)
        proposals = self.service.records.list("repair_proposal")
        manifests = self.service.records.list("publication_manifest")
        proposal = None if not proposals else proposals[-1]
        manifest = None if not manifests else manifests[-1]

        mutation = event = None
        try:
            mutation = self.service.monitoring.mutation(
                "taxi-pulocation-borough-only"
            )
            event_id = self.service.monitoring.mutation_event(mutation.mutation_id)
            event = None if event_id is None else self.service.monitoring.event(event_id)
        except KeyError:
            pass

        patch = None
        receipts = ()
        if manifest is not None:
            try:
                patch = self.service.monitoring.patch(str(manifest["patch_hash"]))
                receipts = self.service.monitoring.publication_receipts(patch.patch_hash)
            except KeyError:
                pass

        replacement_active = (
            replacement is not None and replacement.state == LeaseState.ACTIVE
        )
        failed_readback = any(not item.verified for item in receipts)
        if replacement_active:
            repair_state = "ACTIVE"
        elif failed_readback:
            repair_state = "REPAIR_INCOMPLETE"
        elif decision is not None and decision["state"] == "REJECTED":
            repair_state = "REJECTED"
        elif request is not None:
            repair_state = (
                "APPROVED_AWAITING_TERMINAL_RESUME"
                if decision is not None and decision["state"] == "APPROVED"
                else "AWAITING_LOCAL_DEMO_APPROVAL"
            )
        elif proposal is not None:
            repair_state = "PROPOSED"
        else:
            repair_state = "NOT_PROPOSED"

        zone_state = "NOT_ISSUED" if zone is None else zone.state.value
        overall_state = "NOT_ISSUED" if overall is None else overall.state.value
        capabilities = tuple(
            {
                "capability": name,
                "affected": zone_state,
                "unrelated_control": overall_state,
            }
            for name in ("ACCESS", "COMPUTE", "MODEL_CONTEXT", "DESCRIBE", "PUBLISH")
        )
        previous = None if mutation is None else mutation.previous_snapshot
        current = self.service.datahub.read_governance_snapshot(PULOCATION_TARGET)
        review = None
        if request is not None:
            review = {
                "approval_kind": request["approval_kind"],
                "request_id": request["request_id"],
                "request_hash": request["request_hash"],
                "subject_id": request["subject_id"],
                "subject_hash": request["subject_hash"],
                "decision": decision,
            }

        audit = () if zone is None else tuple(
            {
                "action": item.action,
                "actor": item.actor,
                "output_hash": item.output_hash,
                "occurred_at": item.occurred_at,
            }
            for item in self.service.runtime.audit_trail(_ZONE_LEASE)
        )
        publication = {
            "entities": 0 if manifest is None else len(manifest["entities"]),
            "memberships": 0 if manifest is None else len(manifest["memberships"]),
            "dataset_lineage": 0
            if manifest is None
            else len(manifest["dataset_lineage"]),
            "field_lineage": 0
            if manifest is None
            else len(manifest["field_lineage"]),
            "documents": 0 if manifest is None else len(manifest["documents"]),
            "context_patch": None if patch is None else canonical_data(patch),
            "readback_status": (
                "FAILED"
                if failed_readback
                else "VERIFIED"
                if receipts and all(item.verified for item in receipts)
                else "NOT_RUN"
            ),
        }
        return {
            "status": "READY",
            "reason": "Freshly reconstructed from the configured durable TaxiSlice.",
            "review_boundary": {
                "label": "Local demo approval gate",
                "authenticated": False,
                "channel": _REVIEW_CHANNEL,
            },
            "views": {
                "session": {
                    "state": "AVAILABLE",
                    "question": _QUESTION,
                    "client_attribution": (
                        "not available"
                        if request is None
                        else f"{request['client_id']} (attribution only)"
                    ),
                    "registered_tool": ZONE_TOOL_ID,
                    "unrelated_tool": OVERALL_TOOL_ID,
                    "truth_labels": (
                        "HISTORICAL source",
                        "LIVE_REPLAYED emissions",
                        "INJECTED governance change",
                        "INFERRED deterministic impact",
                        "OBSERVED durable states",
                    ),
                    "capabilities": capabilities,
                },
                "change": {
                    "state": "NOT_OBSERVED" if event is None else "OBSERVED",
                    "before": None
                    if previous is None
                    else {
                        "processing_modes": previous.allowed_processing_modes,
                        "snapshot_hash": previous.snapshot_hash,
                    },
                    "after": {
                        "processing_modes": current.allowed_processing_modes,
                        "snapshot_hash": current.snapshot_hash,
                    },
                    "blast_radius": None if event is None else canonical_data(event),
                    "affected_lease": {
                        "lease_id": _ZONE_LEASE,
                        "state": zone_state,
                    },
                    "unrelated_lease": {
                        "lease_id": _OVERALL_LEASE,
                        "state": overall_state,
                    },
                },
                "repair": {
                    "state": repair_state,
                    "proposal": None
                    if proposal is None
                    else {
                        "proposal_id": proposal["proposal_id"],
                        "proposal_hash": proposal["proposal_hash"],
                        "candidate_view": proposal["candidate_manifest"]["output_asset_urn"],
                        "ddl_hash": proposal["ddl_hash"],
                        "removed_fields": ("PULocationID",),
                        "transformed_fields": ("PULocationID → borough",),
                        "validation_plan": proposal["validation_spec"]["checks"],
                        "rollback_plan": (
                            "Keep the candidate quarantined; retain the suspended zone lease; "
                            "restore the exact injected governance snapshot separately."
                        ),
                    },
                    "review": review,
                    "candidate_status": "NOT_CREATED" if manifest is None else "QUARANTINED",
                    "replacement": (
                        {
                            "lease_id": _REPLACEMENT_LEASE,
                            "state": replacement.state.value,
                            "lease_hash": replacement.lease.lease_hash,
                            "tool_id": BOROUGH_TOOL_ID,
                        }
                        if replacement_active
                        else None
                    ),
                },
                "evidence": {
                    "state": "AVAILABLE",
                    "approval_binding": review,
                    "publication": publication,
                    "audit_events": audit,
                    "recorded_artifacts": self._artifact_links(),
                },
            },
        }

    def decide(
        self,
        request_id: str,
        request_hash: str,
        decision: str,
        reviewer: str,
        rationale: str,
    ) -> dict[str, Any]:
        if self.service is None:
            raise PermissionError(self.reason)
        request = self._review_request()
        if request is None:
            raise PermissionError("No durable repair or publication request is available")
        if (
            request_id != request["request_id"]
            or request_hash != request["request_hash"]
            or self.service.records.load("approval_request", request_id) != request
        ):
            raise PermissionError("Reviewed request is stale or foreign")
        method = {
            "approve": self.service.records.approve,
            "reject": self.service.records.reject,
        }.get(decision)
        if method is None:
            raise ValueError("Decision must be approve or reject")
        method(
            request_id,
            reviewer=reviewer,
            rationale=rationale,
            now=datetime.now(timezone.utc),
            channel=_REVIEW_CHANNEL,
        )
        return self.state()
