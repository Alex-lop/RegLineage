"""Read-only North-Star projection plus a separate local demo review boundary."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from typing import Any
from urllib.parse import urlparse

import duckdb

from reglineage.canonical import canonical_data, canonical_sha256
from reglineage.composition import TaxiSlice
from reglineage.config import Settings
from reglineage.monitoring import PULOCATION_TARGET
from reglineage.replay import BOROUGH_TOOL_ID, OVERALL_TOOL_ID, ZONE_TOOL_ID
from reglineage.replay.store import coordinated
from reglineage.runtime import LeaseState


_ZONE_LEASE = "lease:zone:v1"
_OVERALL_LEASE = "lease:overall:v1"
_REPLACEMENT_LEASE = "lease:borough-registration:v2"
_REVIEW_CHANNEL = "LOCAL_DEMO_BROWSER_UNAUTHENTICATED"
_MUTATION_ID = "taxi-pulocation-borough-only"
_LOCAL_POLLING = "LOCAL_CONSOLE_POLLING"
_PREPARATION_COMMAND = """DEMO_CACHE="$(pwd)/var/demo-cache"
DEMO_RUN="$(mktemp -d "${TMPDIR:-/tmp}/reglineage-demo.XXXXXX")"
uv run --locked python -m reglineage demo --cache-dir "$DEMO_CACHE" --work-dir "$DEMO_RUN" --evidence "$DEMO_RUN/rehearsal.json" --host 127.0.0.1 --port 8000"""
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
        readiness: dict[str, Any] | None = None,
    ) -> None:
        self.service = service
        self.reason = reason
        self.owns_service = owns_service
        self.readiness = readiness
        self._identity: dict[str, str] | None = None
        self._schema_checks: tuple[dict[str, str], ...] | None = None

    @classmethod
    def from_settings(cls) -> "NorthStarConsole":
        settings = Settings.from_env()
        stage = settings.taxi_stage_path
        required = {
            "integration.sqlite": settings.taxi_root / "integration.sqlite",
            "runtime.sqlite": settings.taxi_root / "runtime.sqlite",
            "monitoring.sqlite": settings.taxi_root / "monitoring.sqlite",
            "taxi-replay.duckdb": settings.taxi_root / "taxi-replay.duckdb",
            "datahub.sqlite": settings.taxi_root / "datahub.sqlite",
            "configured stage": stage,
        }
        checks = [
            {
                "name": name,
                "status": "PASS" if path is not None and path.is_file() else "MISSING",
                "detail": "Present" if path is not None and path.is_file() else "Required durable file is missing",
            }
            for name, path in required.items()
        ]
        missing = tuple(item["name"] for item in checks if item["status"] != "PASS")
        if missing:
            return cls(
                None,
                reason=(
                    "Demo runtime is not ready; missing " + ", ".join(missing) + "."
                ),
                readiness={"status": "NOT_READY", "checks": tuple(checks)},
            )
        schema_checks = cls._sqlite_store_checks(settings.taxi_root)
        checks.extend(schema_checks)
        invalid = tuple(
            item["name"] for item in schema_checks if item["status"] != "PASS"
        )
        if invalid:
            return cls(
                None,
                reason=(
                    "Demo runtime is not coherent; invalid " + ", ".join(invalid) + "."
                ),
                readiness={"status": "INCOHERENT", "checks": tuple(checks)},
            )
        try:
            service = TaxiSlice(
                settings.taxi_root,
                stage_path=stage,
                datahub_server=(
                    settings.datahub_gms_url if settings.live_datahub else None
                ),
                datahub_token=settings.datahub_gms_token,
            )
        except (OSError, RuntimeError, ValueError, duckdb.Error) as exc:
            return cls(
                None,
                reason=f"Demo runtime identity check failed: {exc}",
                readiness={"status": "INCOHERENT", "checks": tuple(checks)},
            )
        return cls(service, owns_service=True)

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

    @staticmethod
    def _preparation() -> dict[str, str]:
        return {
            "label": "Prepare and launch the deterministic taxi demo",
            "command": _PREPARATION_COMMAND,
            "result": "The command prints http://127.0.0.1:8000/?demo=1 after the verified rehearsal.",
        }

    @staticmethod
    def _finalize(payload: dict[str, Any]) -> dict[str, Any]:
        return {**payload, "revision": canonical_sha256(payload)}

    def _mode_labels(self) -> dict[str, str]:
        if self.service is None:
            return {
                "refresh_mode": _LOCAL_POLLING,
                "datahub_mode": "NOT_CONFIGURED",
                "evidence_mode": "NOT_AVAILABLE",
            }
        server = self.service.datahub.server
        if server is None:
            datahub_mode = "STRICT_LOCAL_SEMANTIC_ADAPTER"
            evidence_mode = "DURABLE_STRICT_LOCAL_EVIDENCE"
        else:
            hostname = urlparse(server).hostname
            datahub_mode = (
                "LIVE_LOCAL_DATAHUB_GMS"
                if hostname in {"127.0.0.1", "::1", "localhost"}
                else "LIVE_DATAHUB_GMS"
            )
            evidence_mode = "LIVE_DATAHUB_FRESH_READBACK"
        return {
            "refresh_mode": _LOCAL_POLLING,
            "datahub_mode": datahub_mode,
            "evidence_mode": evidence_mode,
        }

    @staticmethod
    def _sqlite_store_checks(root: Path) -> tuple[dict[str, str], ...]:
        expected = {
            "integration.sqlite": ("integration_records", False),
            "runtime.sqlite": ("capability_leases", False),
            "monitoring.sqlite": ("monitor_snapshots", False),
            "datahub.sqlite": ("taxi_governance", True),
        }
        checks = []
        for name, (table, require_row) in expected.items():
            try:
                with sqlite3.connect(
                    (root / name).resolve().as_uri() + "?mode=ro", uri=True
                ) as connection:
                    exists = connection.execute(
                        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                        (table,),
                    ).fetchone()
                    populated = (
                        exists is not None
                        and (
                            not require_row
                            or connection.execute(
                                f'SELECT 1 FROM "{table}" LIMIT 1'
                            ).fetchone()
                            is not None
                        )
                    )
            except sqlite3.Error:
                populated = False
            checks.append(
                {
                    "name": f"{name} schema",
                    "status": "PASS" if populated else "MISMATCH",
                    "detail": (
                        f"Expected durable table {table} is available"
                        if populated
                        else f"Expected durable table {table} is missing or empty"
                    ),
                }
            )
        return tuple(checks)

    def _durable_readiness(self) -> dict[str, Any]:
        assert self.service is not None
        root = self.service.root.resolve()
        paths: dict[str, Path] = {
            "integration.sqlite": self.service.records.path,
            "runtime.sqlite": self.service.runtime.db_path,
            "monitoring.sqlite": self.service.monitoring.db_path,
            "taxi-replay.duckdb": self.service.replay.db_path,
            "datahub.sqlite": self.service.datahub.path,
            "configured stage": self.service.replay.stage_path,
        }
        checks = [
            {
                "name": name,
                "status": "PASS" if path.is_file() else "MISSING",
                "detail": "Present" if path.is_file() else "Required durable file is missing",
            }
            for name, path in paths.items()
        ]
        expected = {
            name: root / name
            for name in (
                "integration.sqlite",
                "runtime.sqlite",
                "monitoring.sqlite",
                "taxi-replay.duckdb",
                "datahub.sqlite",
            )
        }
        coherent_paths = all(paths[name].resolve() == path for name, path in expected.items())
        checks.append(
            {
                "name": "coherent store root",
                "status": "PASS" if coherent_paths else "MISMATCH",
                "detail": "All five durable stores share the configured TaxiSlice root",
            }
        )
        if any(item["status"] != "PASS" for item in checks):
            return {"status": "NOT_READY", "checks": tuple(checks)}

        if self._schema_checks is None:
            self._schema_checks = self._sqlite_store_checks(root)
        checks.extend(self._schema_checks)
        if any(item["status"] != "PASS" for item in self._schema_checks):
            return {"status": "INCOHERENT", "checks": tuple(checks)}

        if self._identity is None:
            with coordinated(paths["configured stage"], write=False):
                stage = duckdb.connect(str(paths["configured stage"]), read_only=True)
                try:
                    stage_binding = stage.execute(
                        "SELECT manifest_hash, source_sha256, zones_sha256, "
                        "stage_content_hash, source_row_count FROM cache_metadata WHERE singleton"
                    ).fetchone()
                finally:
                    stage.close()
            with coordinated(paths["taxi-replay.duckdb"], write=False):
                replay = duckdb.connect(str(paths["taxi-replay.duckdb"]), read_only=True)
                try:
                    replay_binding = replay.execute(
                        "SELECT manifest_hash, source_sha256, zones_sha256, "
                        "stage_content_hash, source_row_count, clock_started_at "
                        "FROM replay_configuration WHERE singleton"
                    ).fetchone()
                finally:
                    replay.close()
            if stage_binding is None or replay_binding is None or tuple(stage_binding) != tuple(replay_binding[:5]):
                checks.append(
                    {
                        "name": "stage/replay identity",
                        "status": "MISMATCH",
                        "detail": "Replay configuration does not bind the configured verified stage",
                    }
                )
                return {"status": "INCOHERENT", "checks": tuple(checks)}
            self._identity = {
                "run_identity": canonical_sha256(
                    {
                        "root_binding": canonical_sha256(str(root)),
                        "stage_binding": tuple(stage_binding),
                        "clock_started_at": str(replay_binding[5]),
                    }
                ),
                "manifest_hash": str(stage_binding[0]),
                "source_sha256": str(stage_binding[1]),
                "stage_content_hash": str(stage_binding[3]),
            }
        checks.append(
            {
                "name": "stage/replay identity",
                "status": "PASS",
                "detail": "Manifest, source, lookup, stage content, row count, and replay clock are bound",
            }
        )
        return {"status": "READY", "checks": tuple(checks), **self._identity}

    def _unavailable(
        self, status: str, reason: str, readiness: dict[str, Any]
    ) -> dict[str, Any]:
        return self._finalize({
            "status": status,
            "reason": reason,
            "modes": self._mode_labels(),
            "readiness": readiness,
            "preparation": self._preparation(),
            "next_terminal_action": {
                "kind": "PREPARE_DEMO",
                "label": "Run the exact preparation command",
                "command": _PREPARATION_COMMAND,
            },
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
        })

    def _unconfigured(self) -> dict[str, Any]:
        return self._unavailable(
            "UNCONFIGURED",
            self.reason,
            self.readiness or {"status": "NOT_READY", "checks": ()},
        )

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

    @staticmethod
    def _review_copy(kind: str) -> dict[str, str]:
        copy = {
            "repair": {
                "kicker": "Exact repair decision",
                "title": "Review the exact repair binding",
                "summary": "Fixed proposal, event, observation, DDL, and tests",
                "rationale": "Reviewed the exact bound repair evidence.",
                "approve_label": "Approve repair",
                "reject_label": "Reject repair",
            },
            "publication": {
                "kicker": "Separate publication decision",
                "title": "Review the exact publication binding",
                "summary": "Quarantined candidate, ContextPatch, manifest, and readback contract",
                "rationale": "Reviewed the exact bound publication evidence.",
                "approve_label": "Approve publication",
                "reject_label": "Reject publication",
            },
        }.get(kind)
        if copy is None:
            raise PermissionError("Unsupported durable approval kind")
        return copy

    def _subject_decision(self, kind: str, subject_id: str | None) -> str:
        assert self.service is not None
        if subject_id is None:
            return "NOT_REACHED"
        try:
            self.service.records.rejection(subject_id, kind)
        except KeyError:
            pass
        else:
            return "REJECTED"
        try:
            self.service.records.approval(subject_id, kind)
        except KeyError:
            return "PENDING"
        return "APPROVED"

    def _chronology(self, event: object | None) -> tuple[dict[str, object], ...]:
        assert self.service is not None
        if event is None:
            return ()
        event_id = str(getattr(event, "event_id"))
        observations = tuple(
            item
            for item in self.service.monitoring.observations(
                PULOCATION_TARGET.stream_id
            )
            if item.event_id == event_id
        )
        if len(observations) != 1:
            raise PermissionError("Observed change does not have one durable observation")
        observation = observations[0]
        delivered = self.service.monitoring.event_delivered(event_id)
        bound = self.service.monitoring.mutation_event(_MUTATION_ID) == event_id
        return (
            {
                "label": "OBSERVED",
                "state": "COMPLETE",
                "id": observation.observation_id,
                "hash": observation.observation_hash,
                "at": observation.observed_at,
                "truth_label": observation.truth_label.value,
            },
            {
                "label": "DELIVERED",
                "state": "COMPLETE" if delivered else "PENDING",
                "id": event_id,
                "at": getattr(event, "observed_at"),
                "truth_label": getattr(event, "truth_label").value,
            },
            {
                "label": "BOUND",
                "state": "COMPLETE" if bound else "PENDING",
                "id": event_id if bound else None,
                "at": getattr(event, "observed_at") if bound else None,
                "truth_label": "OBSERVED" if bound else "NOT_AVAILABLE",
            },
        )

    @staticmethod
    def _gate(label: str, state: str, detail: str) -> dict[str, str]:
        return {"label": label, "state": state, "detail": detail}

    @staticmethod
    def _terminal_action(
        repair_state: str, event_id: str | None, approval_kind: str | None
    ) -> dict[str, str | None]:
        resume = (
            None
            if event_id is None
            else "uv run --locked python -m reglineage taxi-repair "
            f"{_ZONE_LEASE} --event-id {event_id}"
        )
        if repair_state == "AWAITING_LOCAL_DEMO_APPROVAL":
            return {
                "kind": "BROWSER_REVIEW",
                "label": f"Record the exact {approval_kind} decision",
                "command": None,
            }
        if repair_state == "REJECTED":
            return {
                "kind": "NONE",
                "label": "No resume action; the exact request was rejected",
                "command": None,
            }
        if repair_state == "ACTIVE":
            return {
                "kind": "COMPLETE",
                "label": "Verified lifecycle complete",
                "command": None,
            }
        if resume is not None:
            return {
                "kind": "TERMINAL_RESUME",
                "label": "Continue the exact event-bound lifecycle in the terminal",
                "command": resume,
            }
        return {
            "kind": "TERMINAL",
            "label": "Continue in the governed terminal",
            "command": None,
        }

    def state(self) -> dict[str, Any]:
        if self.service is None:
            return self._unconfigured()

        readiness = self._durable_readiness()
        if readiness["status"] != "READY":
            return self._unavailable(
                "INCOHERENT",
                "The configured TaxiSlice does not have one complete, coherent durable store set.",
                readiness,
            )

        zone = self._lease(_ZONE_LEASE)
        overall = self._lease(_OVERALL_LEASE)
        replacement = self._lease(_REPLACEMENT_LEASE)
        request = self._review_request()
        decision = self._decision(request)
        proposals = self.service.records.list("repair_proposal")
        manifests = self.service.records.list("publication_manifest")
        proposal = None if not proposals else proposals[-1]
        manifest = None if not manifests else manifests[-1]

        mutation = event = restoration = None
        event_id = None
        try:
            mutation = self.service.monitoring.mutation(_MUTATION_ID)
            event_id = self.service.monitoring.mutation_event(mutation.mutation_id)
            event = None if event_id is None else self.service.monitoring.event(event_id)
            restoration = self.service.monitoring.restoration(mutation.mutation_id)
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
        zone_transitions = (
            () if zone is None else self.service.runtime.transitions(_ZONE_LEASE)
        )
        suspended_transition = next(
            (
                item
                for item in zone_transitions
                if item.to_state == LeaseState.SUSPENDED
            ),
            None,
        )
        targeted_stop_state = (
            LeaseState.SUSPENDED.value
            if suspended_transition is not None
            else zone_state
        )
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
        if mutation is None:
            current_state = "BASELINE_CURRENT"
        elif (
            restoration is not None
            and previous is not None
            and current.allowed_processing_modes == previous.allowed_processing_modes
            and (
                current.snapshot_hash == restoration.restored_snapshot_hash
                or self.service.datahub.server is not None
            )
        ):
            current_state = "RESTORED_CURRENT"
        elif (
            current.allowed_processing_modes == ("ALLOW_TRANSFORMED: borough_only",)
            and (
                current.snapshot_hash == mutation.injected_snapshot_hash
                or self.service.datahub.server is not None
            )
        ):
            current_state = "RESTRICTED_CURRENT"
        else:
            current_state = "CURRENT_STATE_CONTRADICTION"
        if current_state == "CURRENT_STATE_CONTRADICTION":
            failed = {
                **readiness,
                "status": "INCOHERENT",
                "checks": (
                    *readiness["checks"],
                    {
                        "name": "current governance binding",
                        "status": "MISMATCH",
                        "detail": "Current governance matches neither the injected restriction nor its verified restoration",
                    },
                ),
            }
            return self._unavailable(
                "INCOHERENT",
                "Current governance contradicts the durable injection/restoration evidence.",
                failed,
            )

        analysis_client = None
        if zone is not None:
            analysis_client = {
                "client_id": zone.lease.client_id,
                "client_kind": zone.lease.client_kind,
                "authenticated": False,
            }
        review = None
        if request is not None:
            approval_kind = str(request["approval_kind"])
            review = {
                "approval_kind": approval_kind,
                "request_id": request["request_id"],
                "request_hash": request["request_hash"],
                "subject_id": request["subject_id"],
                "subject_hash": request["subject_hash"],
                "decision": decision,
                "copy": self._review_copy(approval_kind),
                "orchestrator_attribution": {
                    "client_id": request["client_id"],
                    "authenticated": False,
                },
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
        readback_status = (
            "FAILED"
            if failed_readback
            else "VERIFIED"
            if receipts and all(item.verified for item in receipts)
            else "NOT_RUN"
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
            "context_patch_summary": None
            if patch is None
            else {
                "correction": patch.correction,
                "affected_fields": patch.affected_fields,
                "affected_tools": patch.affected_tools,
                "status": self.service.monitoring.patch_status(patch.patch_hash).value,
            },
            "readback_status": readback_status,
        }
        bindings = self.service.records.list("repair_event_binding")
        binding = None if not bindings else bindings[-1]
        repair_decision = self._subject_decision(
            "repair", None if binding is None else str(binding["binding_id"])
        )
        publication_decision = self._subject_decision(
            "publication", None if manifest is None else str(manifest["manifest_id"])
        )
        gates = (
            self._gate(
                "Fixed proposal",
                "BOUND" if proposal is not None else "NOT_REACHED",
                "Event + observation + reviewed DDL",
            ),
            self._gate("Repair approval", repair_decision, "Exact separate decision"),
            self._gate(
                "Physical candidate",
                "QUARANTINED" if manifest is not None else "NOT_REACHED",
                "Validated but inactive",
            ),
            self._gate(
                "Publication approval",
                publication_decision,
                "Separate exact decision",
            ),
            self._gate(
                "DataHub readback",
                readback_status,
                "Fresh graph + ContextPatch verification",
            ),
            self._gate(
                "Replacement",
                replacement.state.value if replacement_active else "NOT_ACTIVE",
                "borough-v2 after verified readback only",
            ),
        )
        next_terminal_action = self._terminal_action(
            repair_state,
            None if event is None else str(event.event_id),
            None if request is None else str(request["approval_kind"]),
        )
        replay_status = self.service.replay.status()
        chronology = self._chronology(event)
        hashes = {
            "event": None if event is None else event.event_hash,
            "observation": None
            if event is None
            else next(
                item["hash"]
                for item in chronology
                if item["label"] == "OBSERVED"
            ),
            "proposal": None if proposal is None else proposal["proposal_hash"],
            "manifest": None if manifest is None else manifest["manifest_hash"],
            "context_patch": None if patch is None else patch.patch_hash,
            "readback_receipt": None if not receipts else receipts[-1].receipt_hash,
            "decision": None
            if decision is None
            else decision.get("decision_hash"),
        }
        payload = {
            "status": "READY",
            "reason": "Freshly reconstructed from the configured durable TaxiSlice.",
            "modes": self._mode_labels(),
            "readiness": readiness,
            "next_terminal_action": next_terminal_action,
            "review_boundary": {
                "label": "Local demo approval gate",
                "authenticated": False,
                "channel": _REVIEW_CHANNEL,
            },
            "views": {
                "session": {
                    "state": "AVAILABLE",
                    "question": _QUESTION,
                    "analysis_client_attribution": analysis_client,
                    "repair_orchestrator_attribution": None
                    if request is None
                    else {
                        "client_id": request["client_id"],
                        "authenticated": False,
                    },
                    "client_attribution": "not available"
                    if analysis_client is None
                    else f"{analysis_client['client_id']} (attribution only)",
                    "registered_tool": ZONE_TOOL_ID,
                    "unrelated_tool": OVERALL_TOOL_ID,
                    "dataset": {
                        "label": "January 2024 NYC Taxi",
                        "row_count": replay_status.source_row_count,
                        "source_sha256": replay_status.source_sha256,
                        "source_truth": "HISTORICAL",
                        "emission_truth": "LIVE_REPLAYED",
                    },
                    "modes": self._mode_labels(),
                    "run_identity": readiness["run_identity"],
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
                    "summary": f"zone-v1 {targeted_stop_state} · overall-v1 {overall_state}",
                    "message": "One affected capability stopped; the agent and unrelated capability did not.",
                    "selective_stop": {
                        "label": "HISTORICAL_TARGETED_STOP"
                        if zone_state != targeted_stop_state
                        else "CURRENT_TARGETED_STOP",
                        "affected": {
                            "label": "zone-v1",
                            "state": targeted_stop_state,
                            "occurred_at": None
                            if suspended_transition is None
                            else suspended_transition.occurred_at,
                        },
                        "unrelated": {
                            "label": "overall-v1",
                            "state": overall_state,
                        },
                        "current_affected_state": zone_state,
                        "truth_label": "OBSERVED",
                    },
                    "injected_before": None
                    if previous is None
                    else {
                        "label": "INJECTED BEFORE",
                        "processing_modes": previous.allowed_processing_modes,
                        "snapshot_hash": previous.snapshot_hash,
                        "truth_label": previous.truth_label.value,
                    },
                    "observed_restriction": None
                    if mutation is None
                    else {
                        "label": "OBSERVED RESTRICTION",
                        "processing_modes": ("ALLOW_TRANSFORMED: borough_only",),
                        "snapshot_hash": mutation.injected_snapshot_hash,
                        "truth_label": mutation.truth_label.value,
                        "current": current_state == "RESTRICTED_CURRENT",
                    },
                    "current_governance": {
                        "label": current_state,
                        "processing_modes": current.allowed_processing_modes,
                        "snapshot_hash": current.snapshot_hash,
                        "truth_label": current.truth_label.value,
                    },
                    "restoration": {
                        "state": "NOT_RUN" if restoration is None else "VERIFIED",
                        "snapshot_hash": None
                        if restoration is None
                        else restoration.restored_snapshot_hash,
                        "receipt_hash": None
                        if restoration is None
                        else restoration.receipt_hash,
                        "restored_at": None
                        if restoration is None
                        else restoration.restored_at,
                    },
                    "chronology": chronology,
                    "blast_radius": None if event is None else canonical_data(event),
                    "affected_lease": {
                        "lease_id": _ZONE_LEASE,
                        "label": "zone-v1",
                        "state": zone_state,
                    },
                    "unrelated_lease": {
                        "lease_id": _OVERALL_LEASE,
                        "label": "overall-v1",
                        "state": overall_state,
                    },
                },
                "repair": {
                    "state": repair_state,
                    "headline": (
                        "Verified replacement activated during the restricted run."
                        if repair_state == "ACTIVE" and current_state == "RESTRICTED_CURRENT"
                        else "Verified repair is historical; current governance was restored after capture."
                        if repair_state == "ACTIVE"
                        else "Database candidate exists. DataHub verification failed. No replacement activated."
                        if repair_state == "REPAIR_INCOMPLETE"
                        else "The exact request was rejected. The affected capability remains stopped."
                        if repair_state == "REJECTED"
                        else "A fixed borough repair waits at exact human and publication gates."
                    ),
                    "capture_state": current_state,
                    "gates": gates,
                    "next_terminal_action": next_terminal_action,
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
                            "current_governance": current_state,
                        }
                        if replacement_active
                        else None
                    ),
                },
                "evidence": {
                    "state": "AVAILABLE",
                    "approval_binding": review,
                    "publication": publication,
                    "hashes": hashes,
                    "run_identity": readiness,
                    "audit_events": audit,
                    "recorded_artifacts": self._artifact_links(),
                },
            },
        }
        return self._finalize(payload)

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
        requested_at = request["requested_at"]
        if isinstance(requested_at, str):
            requested_at = datetime.fromisoformat(requested_at.replace("Z", "+00:00"))
        method(
            request_id,
            reviewer=reviewer,
            rationale=rationale,
            now=max(
                datetime.now(timezone.utc),
                requested_at + timedelta(microseconds=1),
            ),
            channel=_REVIEW_CHANNEL,
        )
        return self.state()
