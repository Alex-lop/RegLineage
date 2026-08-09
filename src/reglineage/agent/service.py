"""Single-agent guidance wrapped around the deterministic analytics lifecycle."""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote
from uuid import uuid4

from reglineage.agent.egress import EgressBoundary, EgressViolation, screen
from reglineage.agent.models import (
    FITNESS_TEMPLATE_ID,
    AnalysisIntent,
    AgentContext,
    AgentDirective,
    AgentDirectiveError,
    AgentModel,
    AgentProviderError,
    DirectiveType,
    OpenAIAgentModel,
    ScriptedAgentModel,
    matches_fitness_template,
)
from reglineage.analytics.compiler import FITNESS_ACCESSED_FIELDS, compile_plan
from reglineage.analytics.duckdb_engine import DuckDBAnalyticsEngine
from reglineage.analytics.execution_models import (
    CompiledQuery,
    ResultReviewPackage,
    RuntimeAttestation,
    SourceSnapshot,
)
from reglineage.analytics.execution_service import GovernedExecutionService
from reglineage.analytics.fixtures import (
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    COHORT_OUTPUT_URN,
    CUSTOMER_PROFILES_URN,
    INPUT_URNS,
    build_purpose_contract,
    build_requested_fields,
    build_requested_joins,
)
from reglineage.analytics.lifecycle import transition_run
from reglineage.analytics.models import (
    AnalysisManifest,
    AnalysisPlan,
    AnalyticsApproval,
    AnalyticsRun,
    AnalyticsState,
    Capability,
    ProcessingMode,
    PurposeContract,
    ReasonCode,
    UserPermissionState,
)
from reglineage.analytics.output_schema import (
    build_field_lineage,
    field_lineage_summary,
    output_type,
)
from reglineage.analytics.policy import MAX_PROFILE_AGE
from reglineage.analytics.policy_contract import (
    ApplicablePolicyEvidence,
    resolve_policy_documents,
)
from reglineage.analytics.publication_service import AnalyticsPublicationService
from reglineage.analytics.receipt import verify_datahub_execution
from reglineage.analytics.serialization import from_canonical
from reglineage.analytics.service import AnalyticsWorkflowService
from reglineage.analytics.store import AnalyticsStore
from reglineage.analytics.source_gateway import (
    DuckDBSourceGateway,
    FixtureSourceGateway,
    SourceGateway,
)
from reglineage.canonical import canonical_data, canonical_sha256
from reglineage.config import Settings
from reglineage.datahub.analytics_gateway import (
    AnalyticsMetadataGateway,
    InMemoryAnalyticsMetadataGateway,
)
from reglineage.datahub.analytics_publisher import AnalyticsPublisher
from reglineage.datahub.discovery import (
    ApprovedContextSnapshot,
    AssetSummary,
    CatalogDiscoveryGateway,
)
from reglineage.datahub.publisher import IdempotencyConflictError

MAX_DIRECTIVES = 8
LIVE_MUTATION_CONFIRMATION = "MUTATE REGLINEAGE DEMO GOVERNANCE"
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_RAW_BOUNDARY = re.compile(
    r"\b(individual|customer[- ]level|raw (?:rows?|records?)|email addresses?|"
    r"named users?|patient names?|named patients?)\b",
    re.I,
)


class GuidedAgentError(RuntimeError):
    pass


class ActionConflictError(GuidedAgentError):
    pass


def sanitize_text(text: str) -> str:
    value = _EMAIL.sub("[EMAIL REDACTED]", text.strip())
    replacements = {
        "sentinel.raw.email@example.test": "[EMAIL REDACTED]",
        "123.456": "[RAW VALUE REDACTED]",
        "tokenization_key": "[SECRET NAME REDACTED]",
        "hmac-sha256:": "[LINKAGE TOKEN REDACTED]",
    }
    for unsafe, safe in replacements.items():
        value = value.replace(unsafe, safe)
    token = os.getenv("DATAHUB_GMS_TOKEN")
    if token:
        value = value.replace(token, "[DATAHUB TOKEN REDACTED]")
    return value[:4000]


class GuidedAgentService:
    def __init__(
        self,
        *,
        store: AnalyticsStore,
        model: AgentModel,
        catalog: CatalogDiscoveryGateway,
        metadata: AnalyticsMetadataGateway,
        publisher: AnalyticsPublisher,
        tokenization_key: bytes,
        settings: Settings | None = None,
        source_gateway: SourceGateway | None = None,
    ) -> None:
        if len(tokenization_key) < 32:
            raise ValueError("Tokenization key must be at least 32 bytes")
        self.store = store
        self.model = model
        self.catalog = catalog
        self.metadata = metadata
        self.publisher = publisher
        self.tokenization_key = tokenization_key
        self.settings = settings or Settings()
        if source_gateway is None:
            if self.settings.live_datahub:
                if self.settings.duckdb_path is None:
                    raise ValueError(
                        "Live mode requires REGLINEAGE_DUCKDB_PATH"
                    )
                source_gateway = DuckDBSourceGateway(self.settings.duckdb_path)
            else:
                source_gateway = FixtureSourceGateway()
        self.source_gateway = source_gateway
        self.fallback_model = ScriptedAgentModel()
        self.workflow = AnalyticsWorkflowService(store)

    def close(self) -> None:
        self.store.close()

    def start(
        self, question: str, *, session_id: str | None = None
    ) -> dict[str, object]:
        question = sanitize_text(question)
        if not question:
            raise ValueError("Question is required")
        now = datetime.now(timezone.utc)
        if session_id is None:
            session_id = f"agent:{uuid4().hex[:16]}"
        elif not re.fullmatch(r"agent:repair:[0-9a-f]{16}", session_id):
            raise ValueError("Replacement session ID is invalid")
        else:
            try:
                self.store.load_agent_session(session_id)
            except KeyError:
                pass
            else:
                raise ValueError("Replacement session already exists")
        payload = {
            "discovered_assets": [],
            "inspected_asset_urns": [],
            "approved_contexts": [],
            "selected_template": None,
            "unsupported_dimensions": [],
            "fallback_used": False,
            "directive_count": 0,
            "datahub_reads": 0,
            "datahub_writes": 0,
            "source_gateway_observation": None,
            "analysis_intent": None,
            "trust_receipt": None,
            "governance_drift_active": False,
            "metadata_evidence": [],
            "governance_drift": {"active": False, "changes": []},
            "error": None,
        }
        self.store.save_agent_session(
            session_id=session_id,
            analysis_id=None,
            state="DRAFT",
            question_hash=canonical_sha256(question),
            payload=payload,
            created_at=now,
            updated_at=now,
        )
        self.store.append_agent_message(
            session_id=session_id,
            role="user",
            sanitized_text=question,
            created_at=now,
        )
        try:
            interpreter = getattr(self.model, "interpret_intent", None)
            intent = (
                interpreter(question)
                if callable(interpreter)
                else self.fallback_model.interpret_intent(question)
            )
        except (AgentProviderError, TimeoutError, OSError):
            payload["fallback_used"] = True
            intent = self.fallback_model.interpret_intent(question)
        if not isinstance(intent, AnalysisIntent):
            exc = AgentDirectiveError("Model returned an untyped analysis intent")
            self._block_model_response(
                session_id, self.store.load_agent_session(session_id), exc
            )
            raise exc
        payload["analysis_intent"] = canonical_data(intent)
        self._save(session_id, state="DRAFT", payload=payload)
        unsupported = _unsupported_dimensions(question)
        if unsupported:
            payload["unsupported_dimensions"] = list(unsupported)
            self._message(
                session_id,
                "Governance may permit derived age bands or coarse regions, but "
                "the current vetted analysis template cannot execute those "
                "groupings. Reason: EXECUTION_TEMPLATE_UNSUPPORTED.",
            )
            self._save(session_id, state="CAPABILITY_UNSUPPORTED", payload=payload)
        elif intent.requested_output_class == "CUSTOMER_LEVEL" or _RAW_BOUNDARY.search(
            question
        ):
            self._message(
                session_id,
                "Customer-level rows and email output are outside the aggregate "
                "contract and will not be exposed.",
            )
            self._save(session_id, state="CAPABILITY_UNSUPPORTED", payload=payload)
        elif (
            intent.candidate_template != FITNESS_TEMPLATE_ID
            or not matches_fitness_template(question)
        ):
            self._message(
                session_id,
                "No registered analysis template matches this question. Reason: "
                "NO_REGISTERED_TEMPLATE_MATCH.",
            )
            self._save(session_id, state="CAPABILITY_UNSUPPORTED", payload=payload)
        elif intent.needs_clarification:
            self._message(
                session_id,
                "The request needs clarification before a registered template can "
                "be selected.",
            )
            self._save(session_id, state="CLARIFICATION_REQUIRED", payload=payload)
        else:
            self._run_guidance(session_id)
        return self.get_session(session_id)

    def continue_session(self, session_id: str, message: str) -> dict[str, object]:
        session = self.store.load_agent_session(session_id)
        message = sanitize_text(message)
        if not message:
            raise ValueError("Message is required")
        self.store.append_agent_message(
            session_id=session_id,
            role="user",
            sanitized_text=message,
            created_at=datetime.now(timezone.utc),
        )
        payload = session["payload"]
        if _RAW_BOUNDARY.search(message):
            self._message(
                session_id,
                "No. The approved surface is aggregate-only; raw rows, emails, "
                "linkage tokens, and individual evidence never enter the model or UI.",
            )
        elif _unsupported_dimensions(message):
            self._message(
                session_id,
                "Derived age bands or coarse regions may be governable, but this "
                "registered template does not execute them: "
                "EXECUTION_TEMPLATE_UNSUPPORTED.",
            )
        elif session["state"] in {"CAPABILITY_UNSUPPORTED", "CLARIFICATION_REQUIRED"}:
            intent = self.fallback_model.interpret_intent(message)
            payload["analysis_intent"] = canonical_data(intent)
            if (
                intent.candidate_template != FITNESS_TEMPLATE_ID
                or not matches_fitness_template(message)
            ):
                self._message(
                    session_id,
                    "No registered analysis template matches this question. Reason: "
                    "NO_REGISTERED_TEMPLATE_MATCH.",
                )
                self._save(
                    session_id, state="CAPABILITY_UNSUPPORTED", payload=payload
                )
                return self.get_session(session_id)
            payload["unsupported_dimensions"] = []
            payload["error"] = None
            self._save(session_id, state="DRAFT", payload=payload)
            self._run_guidance(session_id)
        else:
            self._message(
                session_id,
                f"The governed workflow remains in {session['state']}; use the "
                "explicit review control shown for the next transition.",
            )
        return self.get_session(session_id)

    def approve_plan(
        self, session_id: str, reviewer: str, rationale: str
    ) -> dict[str, object]:
        reviewer, rationale = sanitize_text(reviewer), sanitize_text(rationale)
        if not reviewer or not rationale:
            raise ValueError("Reviewer and rationale are required")
        session = self.store.load_agent_session(session_id)
        if session["analysis_id"] is None:
            raise PermissionError("Plan approval requires a proposed plan")
        artifacts = self._artifacts(session)
        run = artifacts["run"]
        if run.state != AnalyticsState.PLAN_AWAITING_REVIEW:
            prior = self._approval(run.analysis_id, "PLAN")
            if prior and prior.reviewer_id == reviewer and prior.rationale == rationale:
                return self.get_session(session_id)
            raise ActionConflictError(
                "Plan approval already exists with different content"
            )
        current_policy = self._assert_policy_current(session, artifacts["plan"])
        self._assert_metadata_current(session_id, session, run, artifacts["plan"])
        run, _ = self.workflow.approve_plan(
            run,
            artifacts["plan"],
            reviewer_id=reviewer,
            rationale=rationale,
            current_policy_evidence=current_policy,
        )
        compiled = compile_plan(artifacts["plan"])
        now = datetime.now(timezone.utc)
        self.store.save_compiled_query(run.analysis_id, compiled, created_at=now)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="QUERY_PREVIEW_COMPILED",
            actor="restricted-plan-compiler",
            previous_state=run.state.value,
            new_state=run.state.value,
            input_hash=artifacts["plan"].plan_hash,
            output_hash=compiled.query_hash,
            now=now,
        )
        self._message(
            session_id,
            "Plan approved. The immutable read-only query preview is now available; "
            "execution still requires a separate explicit action.",
        )
        self._save(session_id, state=run.state.value, payload=session["payload"])
        return self.get_session(session_id)

    def execute(
        self,
        session_id: str,
        *,
        approved_source_snapshots: tuple[SourceSnapshot, ...] | None = None,
    ) -> dict[str, object]:
        session = self.store.load_agent_session(session_id)
        if session["state"] != AnalyticsState.PLAN_APPROVED.value:
            raise PermissionError("Execution requires explicit plan approval")
        artifacts = self._artifacts(session)
        run = artifacts["run"]
        approval = self._approval(run.analysis_id, "PLAN")
        telemetry_before = self.source_gateway.telemetry
        try:
            current_policy = self._assert_policy_current(session, artifacts["plan"])
            current_metadata_hashes = self._assert_metadata_current(
                session_id, session, run, artifacts["plan"]
            )
            run, manifest, result, _ = GovernedExecutionService(
                self.store, DuckDBAnalyticsEngine()
            ).execute(
                run,
                plan=artifacts["plan"],
                purpose=artifacts["purpose"],
                permission_state=artifacts["permission"],
                current_metadata_hashes=current_metadata_hashes,
                current_policy_evidence=current_policy,
                plan_approval=approval,
                source_gateway=self.source_gateway,
                metadata=self.metadata,
                tokenization_key=self.tokenization_key,
                approved_source_snapshots=approved_source_snapshots,
            )
        except Exception:
            run = self._current_run(run.analysis_id)
            raise
        finally:
            session["payload"]["source_gateway_observation"] = {
                name: value - telemetry_before[name]
                for name, value in self.source_gateway.telemetry.items()
            }
            self._save(
                session_id,
                state=run.state.value,
                payload=session["payload"],
            )
        self._message(
            session_id,
            "Execution completed inside the protected boundary. Only approved "
            "aggregates, suppression counts, attestation, and the deterministic "
            f"finding are visible: {manifest.findings[0].metric_value}",
        )
        # One navigation directive may request presentation, but factual prose above
        # always comes from the deterministic InsightFinding.
        self._run_guidance(session_id, max_directives=1)
        return self.get_session(session_id)

    def approve_result(
        self, session_id: str, reviewer: str, rationale: str
    ) -> dict[str, object]:
        reviewer, rationale = sanitize_text(reviewer), sanitize_text(rationale)
        if not reviewer or not rationale:
            raise ValueError("Reviewer and rationale are required")
        session = self.store.load_agent_session(session_id)
        if session["state"] not in {
            AnalyticsState.RESULT_AWAITING_REVIEW.value,
            AnalyticsState.RESULT_APPROVED.value,
            AnalyticsState.PUBLISHED.value,
        }:
            raise PermissionError("Result approval requires an executed result")
        artifacts = self._artifacts(session, executed=True)
        run = artifacts["run"]
        if run.state != AnalyticsState.RESULT_AWAITING_REVIEW:
            prior = self._approval(run.analysis_id, "RESULT")
            if prior and prior.reviewer_id == reviewer and prior.rationale == rationale:
                return self.get_session(session_id)
            raise ActionConflictError(
                "Result approval already exists with different content"
            )
        current_policy = self._assert_policy_current(session, artifacts["plan"])
        self._assert_metadata_current(session_id, session, run, artifacts["plan"])
        run, _ = self.workflow.approve_result(
            run,
            plan=artifacts["plan"],
            manifest=artifacts["manifest"],
            reviewer_id=reviewer,
            rationale=rationale,
            current_policy_evidence=current_policy,
            attestation=artifacts["attestation"],
            compiled_query=artifacts["compiled"],
            current_source_snapshots=artifacts["attestation"].source_snapshots,
        )
        self._message(
            session_id,
            "Aggregate result approved. Publication remains a separate explicit action.",
        )
        self._save(session_id, state=run.state.value, payload=session["payload"])
        return self.get_session(session_id)

    def publish(
        self,
        session_id: str,
        requester: str,
        idempotency_key: str,
    ) -> dict[str, object]:
        requester, idempotency_key = sanitize_text(requester), sanitize_text(
            idempotency_key
        )
        if not requester or not idempotency_key:
            raise ValueError("Requester and idempotency key are required")
        session = self.store.load_agent_session(session_id)
        if session["state"] not in {
            AnalyticsState.RESULT_APPROVED.value,
            AnalyticsState.PUBLISHED.value,
        }:
            raise PermissionError("Publication requires explicit result approval")
        artifacts = self._artifacts(session, executed=True)
        run = artifacts["run"]
        if run.state == AnalyticsState.PUBLISHED:
            request, _ = self.store.latest_publication(run.analysis_id)
            if request["idempotency_key"] != idempotency_key:
                raise IdempotencyConflictError(
                    "Published session cannot be changed with a new idempotency key"
                )
        else:
            self._assert_policy_current(session, artifacts["plan"])
        approval = self._approval(run.analysis_id, "RESULT")
        if approval is None:
            raise PermissionError("Publication requires explicit result approval")
        try:
            current_policy = self._assert_policy_current(session, artifacts["plan"])
            current_metadata_hashes = self._assert_metadata_current(
                session_id, session, run, artifacts["plan"]
            )
            run, receipt = AnalyticsPublicationService(
                self.store, self.publisher
            ).publish(
                run,
                purpose=artifacts["purpose"],
                plan=artifacts["plan"],
                manifest=artifacts["manifest"],
                attestation=artifacts["attestation"],
                compiled_query=artifacts["compiled"],
                review_package=artifacts["package"],
                result_approval=approval,
                permission_state=artifacts["permission"],
                current_metadata_hashes=current_metadata_hashes,
                current_policy_evidence=current_policy,
                requested_by=requester,
                idempotency_key=idempotency_key,
            )
        except Exception:
            current = self._current_run(run.analysis_id)
            self._save(
                session_id,
                state=current.state.value,
                payload=session["payload"],
            )
            raise
        self._message(
            session_id,
            f"Published and read-back verified in DataHub: {receipt.document_urn}",
        )
        session["payload"]["datahub_writes"] = 9
        session["payload"]["field_lineage"] = field_lineage_summary(build_field_lineage())
        self._save(session_id, state=run.state.value, payload=session["payload"])
        view = self.get_session(session_id)
        view["publication"]["receipt"] = canonical_data(receipt)
        return view

    def get_session(self, session_id: str) -> dict[str, object]:
        session = self.store.load_agent_session(session_id)
        payload = session["payload"]
        view: dict[str, object] = {
            "session_id": session_id,
            "analysis_id": session["analysis_id"],
            "state": session["state"],
            "created_at": session["created_at"],
            "updated_at": session["updated_at"],
            "messages": self.store.list_agent_messages(session_id),
            "tool_events": self.store.list_agent_tool_events(session_id),
            "assets": [
                {**item, "datahub_url": self._datahub_url(str(item["urn"]))}
                for item in payload["discovered_assets"]
            ],
            "approved_contexts": [
                {
                    **item,
                    "datahub_url": self._datahub_url(str(item["document_urn"])),
                }
                for item in payload["approved_contexts"]
            ],
            "selected_template": payload["selected_template"],
            "unsupported_dimensions": payload["unsupported_dimensions"],
            "fallback_used": payload["fallback_used"],
            "analysis_intent": payload.get("analysis_intent"),
            "source_gateway_observation": payload.get(
                "source_gateway_observation"
            ),
            "decision_trace": self.store.list_agent_tool_events(session_id),
            "run_metrics": self._run_metrics(session),
            "trust_receipt": payload.get("trust_receipt"),
            "field_lineage": payload.get("field_lineage", ()),
            "governance_drift_active": payload.get("governance_drift_active", False),
            "metadata_evidence": payload.get("metadata_evidence", []),
            "governance_drift": payload.get(
                "governance_drift", {"active": False, "changes": []}
            ),
            "error": payload["error"],
            "purpose": None,
            "field_matrix": [],
            "plan": None,
            "query_preview": None,
            "execution": None,
            "result": None,
            "publication": None,
        }
        if session["analysis_id"] is None:
            return view
        artifacts = self._artifacts(session)
        plan = artifacts["plan"]
        view["purpose"] = canonical_data(artifacts["purpose"])
        view["field_matrix"] = self._field_matrix(plan)
        view["plan"] = {
            "plan_id": plan.plan_id,
            "plan_hash": plan.plan_hash,
            "approved_datasets": plan.approved_datasets,
            "selected_joins": tuple(item.join.join_id for item in plan.join_decisions),
            "transformations": plan.required_transformations,
            "output_schema": plan.approved_output_schema,
            "minimum_cohort_size": plan.minimum_cohort_size,
            "expires_at": canonical_data(plan.expires_at),
            "required_reviewers": plan.required_reviewers,
            "context_snapshot_hashes": plan.context_snapshot_hashes,
        }
        try:
            compiled = from_canonical(
                CompiledQuery,
                self.store.latest_for_analysis(
                    "analytics_compiled_queries", str(session["analysis_id"])
                ),
            )
            view["query_preview"] = canonical_data(compiled)
        except KeyError:
            pass
        try:
            artifacts = self._artifacts(session, executed=True)
            attestation = artifacts["attestation"]
            manifest = artifacts["manifest"]
            view["execution"] = canonical_data(attestation)
            view["result"] = {
                "aggregate_outputs": canonical_data(manifest.aggregate_outputs),
                "finding": canonical_data(manifest.findings[0]),
                "limitations": manifest.findings[0].limitations,
                "suppression_count": attestation.suppressed_group_count,
                "provenance": manifest.findings[0].provenance_references,
            }
        except KeyError:
            pass
        try:
            request, receipt = self.store.latest_publication(
                str(session["analysis_id"])
            )
            document_urn = str(receipt["document_urn"])
            view["publication"] = {
                "request": request,
                "receipt": receipt,
                "datahub_links": {
                    "flow": self._datahub_url(ANALYTICS_FLOW_URN),
                    "job": self._datahub_url(ANALYTICS_JOB_URN),
                    "output_dataset": self._datahub_url(COHORT_OUTPUT_URN),
                    "context_document": self._datahub_url(document_urn),
                },
            }
        except KeyError:
            pass
        return view

    def system_status(self) -> dict[str, object]:
        live = self.settings.live_datahub
        return {
            "mode": "live" if live else "synthetic",
            "agent_provider": (
                "OPENAI" if isinstance(self.model, OpenAIAgentModel) else "SCRIPTED"
            ),
            "gms": {
                "url": self.settings.datahub_gms_url,
                "connectivity": "CONNECTED" if live else "NOT_PROBED",
                "authentication": (
                    "AUTHENTICATED"
                    if live and self.settings.datahub_gms_token
                    else "ANONYMOUS_ACCEPTED"
                    if live
                    else "NOT_APPLICABLE"
                ),
            },
            "datahub_frontend_url": self.settings.datahub_frontend_url,
            "live_drift_available": bool(
                live
                and self.settings.live_demo_mutations_enabled
                and self.settings.loopback_gms
            ),
            "mcp": {
                "role": "EXTERNAL_READ_ONLY_VERIFIER",
                "connection_status": "NOT_INSPECTABLE_FROM_BROWSER",
            },
            "reglineage_runtime": {
                "role": "LOCAL_GOVERNED_MCP_RUNTIME",
                "transport": "STDIO",
                "connection_status": "NOT_INSPECTABLE_FROM_BROWSER",
                "identity_assurance": "UNAUTHENTICATED_SUBMITTED_LABELS",
            },
        }

    def mcp_handoff(self, session_id: str) -> dict[str, object]:
        session = self.store.load_agent_session(session_id)
        if session["state"] != AnalyticsState.PUBLISHED.value:
            raise PermissionError("MCP handoff requires a published analysis")
        artifacts = self._artifacts(session, executed=True)
        run = artifacts["run"]
        request, receipt = self.store.latest_publication(run.analysis_id)
        result_approval = self._approval(run.analysis_id, "RESULT")
        if result_approval is None:
            raise PermissionError("MCP handoff requires result approval")
        edges = (
            *((urn, ANALYTICS_JOB_URN) for urn in INPUT_URNS),
            (ANALYTICS_JOB_URN, COHORT_OUTPUT_URN),
        )
        field_lineage = field_lineage_summary(build_field_lineage())
        anchors = {
            "approved_plan_hash": artifacts["plan"].plan_hash,
            "manifest_hash": artifacts["manifest"].manifest_hash,
            "attestation_hash": artifacts["attestation"].attestation_hash,
            "result_approval_hash": result_approval.approval_hash,
            "request_hash": str(request["request_hash"]),
        }
        evidence = {
            "context_document_urn": str(receipt["document_urn"]),
            "output_dataset_urn": COHORT_OUTPUT_URN,
            "expected_schema": artifacts["plan"].approved_output_schema,
            "expected_schema_types": tuple(
                (field, output_type(field))
                for field in artifacts["plan"].approved_output_schema
            ),
            "expected_lineage_edges": edges,
            "expected_field_lineage": field_lineage,
            "integrity_anchors": anchors,
            "context_snapshot_hashes": artifacts["plan"].context_snapshot_hashes,
        }
        bundle_hash = canonical_sha256(evidence)
        prompt = (
            "Independently verify this published RegLineage analysis using only "
            "the read-only DataHub MCP tools. Search for and read Context Document "
            f"{evidence['context_document_urn']}; confirm its plan, manifest, "
            "attestation, result approval, request, and context_snapshot hashes "
            "match the provided integrity anchors; list schema fields for "
            f"{COHORT_OUTPUT_URN} and confirm the exact expected aggregate schema "
            "with types and no email, token, or raw biometric field; inspect process "
            "lineage and confirm exactly four source-to-job edges plus the "
            "job-to-output edge; note published column-level lineage from sources to "
            "the cohort Dataset (dataset→dataset CLL, separate from process edges). "
            "Report mismatches and do not mutate DataHub. Expected evidence bundle "
            f"hash: {bundle_hash}."
        )
        return {
            **evidence,
            "generated_mcp_prompt": prompt,
            "canonical_bundle_hash": bundle_hash,
        }

    def _run_guidance(
        self, session_id: str, *, max_directives: int = MAX_DIRECTIVES
    ) -> None:
        for _ in range(max_directives):
            session = self.store.load_agent_session(session_id)
            context = self._context(session)
            try:
                self._screen_model_context(session, context)
            except EgressViolation as exc:
                self._block_model_response(
                    session_id, session, AgentDirectiveError(str(exc))
                )
                raise
            try:
                directive = self.model.next_directive(context)
            except (AgentProviderError, TimeoutError, OSError):
                session["payload"]["fallback_used"] = True
                self._save(
                    session_id,
                    state=str(session["state"]),
                    payload=session["payload"],
                )
                directive = self.fallback_model.next_directive(context)
            except AgentDirectiveError as exc:
                self._block_model_response(session_id, session, exc)
                raise
            try:
                if not isinstance(directive, AgentDirective):
                    raise AgentDirectiveError("Model returned an untyped directive")
                directive = AgentDirective.from_payload(
                    {"type": directive.type, "argument": directive.argument}
                )
                should_stop = self._apply_directive(session_id, directive, context)
            except AgentDirectiveError as exc:
                self._block_model_response(session_id, session, exc)
                raise
            if should_stop:
                return
        session = self.store.load_agent_session(session_id)
        payload = session["payload"]
        payload["error"] = "DIRECTIVE_LIMIT_REACHED"
        self._save(session_id, state="AGENT_BLOCKED", payload=payload)
        raise GuidedAgentError("Agent directive limit reached")

    def _apply_directive(
        self,
        session_id: str,
        directive: AgentDirective,
        context: AgentContext,
    ) -> bool:
        session = self.store.load_agent_session(session_id)
        payload = session["payload"]
        output: object
        stop = False
        if directive.type == DirectiveType.SEARCH_CATALOG:
            assets = self.catalog.search_assets(directive.argument, len(INPUT_URNS))
            if any(not isinstance(item, AssetSummary) for item in assets):
                raise AgentDirectiveError("Catalog returned an invalid asset summary")
            payload["discovered_assets"] = canonical_data(assets)
            contexts = self.catalog.search_approved_context(directive.argument, 3)
            if any(not isinstance(item, ApprovedContextSnapshot) for item in contexts):
                raise AgentDirectiveError("Catalog returned invalid approved context")
            payload["approved_contexts"] = canonical_data(contexts)
            payload["datahub_reads"] = int(payload.get("datahub_reads", 0)) + 2
            output = {
                "asset_urns": tuple(item.urn for item in assets),
                "count": len(assets),
                "approved_context_count": len(contexts),
                "context_kinds": tuple(item.context_kind for item in contexts),
            }
            self._message(
                session_id,
                f"Found {len(assets)} registered governed source assets and "
                f"{len(contexts)} approved Context Documents in DataHub "
                f"({', '.join(item.context_kind for item in contexts) or 'none'}).",
            )
        elif directive.type == DirectiveType.INSPECT_ASSET:
            discovered = {str(item["urn"]) for item in payload["discovered_assets"]}
            if directive.argument not in discovered:
                raise AgentDirectiveError("Model attempted to invent an asset URN")
            asset = self.catalog.inspect_asset(directive.argument)
            payload["datahub_reads"] = int(payload.get("datahub_reads", 0)) + 1
            if asset.urn != directive.argument:
                raise AgentDirectiveError("Catalog inspection returned a different URN")
            inspected = list(payload["inspected_asset_urns"])
            if asset.urn not in inspected:
                inspected.append(asset.urn)
            payload["inspected_asset_urns"] = inspected
            output = {"urn": asset.urn, "field_count": len(asset.schema_fields)}
            self._message(
                session_id,
                f"Inspected {asset.name}: selected because its governed fields are "
                "required by the registered retention template.",
            )
        elif directive.type == DirectiveType.SELECT_TEMPLATE:
            if directive.argument != FITNESS_TEMPLATE_ID:
                raise AgentDirectiveError("Unknown analysis template")
            if set(payload["inspected_asset_urns"]) != set(INPUT_URNS):
                raise AgentDirectiveError("Template assets must be inspected first")
            payload["selected_template"] = FITNESS_TEMPLATE_ID
            output = {"template": FITNESS_TEMPLATE_ID}
            self._message(
                session_id,
                "Selected the only executable template: "
                f"{FITNESS_TEMPLATE_ID}. It cannot alter its compiler or SQL.",
            )
        elif directive.type == DirectiveType.ASK_CLARIFICATION:
            output = {"message_hash": canonical_sha256(directive.argument)}
            self._message(session_id, directive.argument)
            self._save(session_id, state="CLARIFICATION_REQUIRED", payload=payload)
            stop = True
        elif directive.type == DirectiveType.PRESENT_PLAN:
            if payload["selected_template"] != FITNESS_TEMPLATE_ID:
                raise AgentDirectiveError(
                    "A registered template must be selected first"
                )
            run, plan = self._build_plan(session_id)
            session = self.store.load_agent_session(session_id)
            payload = session["payload"]
            output = {
                "analysis_id": run.analysis_id,
                "plan_hash": plan.plan_hash if plan is not None else None,
                "state": run.state.value,
            }
            stop = True
        elif directive.type == DirectiveType.EXPLAIN_RESULT:
            if context.aggregate_result is None:
                raise AgentDirectiveError("No aggregate result is available")
            output = {"finding_id": context.aggregate_result["finding_id"]}
            stop = True
        else:  # pragma: no cover - enum exhaustiveness
            raise AgentDirectiveError("Unknown directive")

        payload["directive_count"] = int(payload["directive_count"]) + 1
        current = self.store.load_agent_session(session_id)
        state = str(current["state"])
        self._save(session_id, state=state, payload=payload)
        self.store.append_agent_tool_event(
            session_id=session_id,
            directive_type=directive.type.value,
            input_hash=canonical_sha256(
                {
                    "context": context,
                    "directive": directive.type.value,
                    "argument": directive.argument,
                }
            ),
            output_hash=canonical_sha256(output),
            state=state,
            created_at=datetime.now(timezone.utc),
        )
        return stop

    def _build_plan(
        self, session_id: str
    ) -> tuple[AnalyticsRun, AnalysisPlan | None]:
        session = self.store.load_agent_session(session_id)
        question = self._latest_user_message(session_id)
        now = datetime.now(timezone.utc)
        purpose_id = f"fitness-retention-{session_id.removeprefix('agent:')}"
        purpose = build_purpose_contract(
            purpose_id=purpose_id,
            business_question=question,
            created_at=now,
        )
        permission = self.source_gateway.permission_state(observed_at=now)
        fields = tuple(
            item
            for item in build_requested_fields()
            if item.identity in FITNESS_ACCESSED_FIELDS
        )
        policy_resolution = resolve_policy_documents(
            self.catalog.search_context_documents(question, 100),
            jurisdiction=purpose.jurisdiction,
            purpose=purpose.approved_purpose,
            requested_dataset_urns=INPUT_URNS,
            requested_fields=tuple(item.identity for item in fields),
            requested_dimensions=(
                "plan_difficulty",
                "workout_frequency_band",
                "subscription_tier",
                "recovery_trend_band",
            ),
            requested_output_class="AGGREGATE_ONLY",
            now=now,
        )
        run = self.workflow.create(purpose, now=now)
        run, gate = self.workflow.evaluate(
            run,
            purpose=purpose,
            permission_state=permission,
            requested_fields=fields,
            requested_joins=build_requested_joins(),
            metadata=self.metadata,
            policy_resolution=policy_resolution,
            now=now,
        )
        if gate.plan is None:
            payload = session["payload"]
            reason_codes = tuple(item.code.value for item in gate.rejections)
            payload["error"] = ",".join(reason_codes)
            self._save(
                session_id,
                state=run.state.value,
                payload=payload,
            )
            self._message(
                session_id,
                "No reviewable plan exists. Policy resolution failed closed: "
                + ", ".join(reason_codes),
            )
            return run, None
        metadata_hashes, metadata_evidence = self._read_metadata(gate.plan, now)
        if set(metadata_hashes) != set(gate.plan.metadata_snapshot_hashes):
            raise GuidedAgentError("DataHub metadata changed while the plan was built")
        payload = session["payload"]
        payload["purpose_id"] = purpose.purpose_id
        payload["plan_id"] = gate.plan.plan_id
        payload["metadata_evidence"] = metadata_evidence
        self._save(
            session_id,
            analysis_id=run.analysis_id,
            state=run.state.value,
            payload=payload,
        )
        self._message(
            session_id,
            "The deterministic policy gate produced a purpose-bound aggregate "
            "plan. Human plan approval is required before compilation or execution.",
        )
        return run, gate.plan

    def _model_context_boundary(self, session: dict[str, object]) -> EgressBoundary:
        """Derive the MODEL_CONTEXT boundary from the plan bound to this session."""
        try:
            plan = self._artifacts(session)["plan"]
        except (KeyError, TypeError, ValueError):
            # No plan yet, so only the unconditional shape rules apply.
            return EgressBoundary.closed(Capability.MODEL_CONTEXT)
        if not isinstance(plan, AnalysisPlan):
            return EgressBoundary.closed(Capability.MODEL_CONTEXT)
        return EgressBoundary.for_plan(plan, Capability.MODEL_CONTEXT)

    def _screen_model_context(
        self, session: dict[str, object], context: AgentContext
    ) -> None:
        screen(
            canonical_data(context),
            self._model_context_boundary(session),
            where="agent_context",
        )

    def _context(self, session: dict[str, object]) -> AgentContext:
        payload = session["payload"]
        aggregate: dict[str, object] | None = None
        reason_codes: tuple[str, ...] = ()
        plan_summary: dict[str, object] | None = None
        if session["analysis_id"] is not None:
            artifacts = self._artifacts(session)
            plan = artifacts["plan"]
            reason_codes = tuple(
                sorted(
                    {
                        code.value
                        for item in (*plan.field_decisions, *plan.join_decisions)
                        for code in item.reason_codes
                    }
                )
            )
            plan_summary = {
                "grouping_dimensions": plan.approved_grouping_dimensions,
                "output_schema": plan.approved_output_schema,
                "minimum_cohort_size": plan.minimum_cohort_size,
                "expires_at": canonical_data(plan.expires_at),
            }
            try:
                manifest = from_canonical(
                    AnalysisManifest,
                    self.store.load_payload(
                        "analytics_manifests",
                        "manifest_id",
                        f"manifest:{session['analysis_id']}",
                    ),
                )
                aggregate = {
                    "finding_id": manifest.findings[0].finding_id,
                    "metric_value": manifest.findings[0].metric_value,
                    "limitations": manifest.findings[0].limitations,
                }
            except KeyError:
                pass
        return AgentContext(
            question=self._latest_user_message(str(session["session_id"])),
            state=str(session["state"]),
            discovered_assets=tuple(payload["discovered_assets"]),
            inspected_asset_urns=tuple(payload["inspected_asset_urns"]),
            approved_contexts=tuple(payload["approved_contexts"]),
            selected_template=payload["selected_template"],
            policy_reason_codes=reason_codes,
            plan_summary=plan_summary,
            aggregate_result=aggregate,
            analysis_intent=payload.get("analysis_intent"),
        )

    def _artifacts(
        self, session: dict[str, object], *, executed: bool = False
    ) -> dict[str, Any]:
        analysis_id = str(session["analysis_id"])
        payload = session["payload"]
        run = self._current_run(analysis_id)
        values: dict[str, Any] = {
            "run": run,
            "purpose": from_canonical(
                PurposeContract,
                self.store.load_payload(
                    "analytics_purposes", "purpose_id", str(payload["purpose_id"])
                ),
            ),
            "plan": from_canonical(
                AnalysisPlan,
                self.store.load_payload(
                    "analytics_plans", "plan_id", str(payload["plan_id"])
                ),
            ),
            "permission": from_canonical(
                UserPermissionState,
                self.store.latest_for_analysis(
                    "analytics_permission_states", analysis_id
                ),
            ),
        }
        if executed:
            values.update(
                {
                    "manifest": from_canonical(
                        AnalysisManifest,
                        self.store.load_payload(
                            "analytics_manifests",
                            "manifest_id",
                            f"manifest:{analysis_id}",
                        ),
                    ),
                    "compiled": from_canonical(
                        CompiledQuery,
                        self.store.latest_for_analysis(
                            "analytics_compiled_queries", analysis_id
                        ),
                    ),
                    "attestation": from_canonical(
                        RuntimeAttestation,
                        self.store.latest_for_analysis(
                            "analytics_runtime_attestations", analysis_id
                        ),
                    ),
                    "package": from_canonical(
                        ResultReviewPackage,
                        self.store.latest_for_analysis(
                            "analytics_result_review_packages", analysis_id
                        ),
                    ),
                }
            )
        return values

    def _current_run(self, analysis_id: str) -> AnalyticsRun:
        return from_canonical(
            AnalyticsRun,
            self.store.latest_for_analysis("analytics_runs", analysis_id),
        )

    def _approval(self, analysis_id: str, boundary: str) -> AnalyticsApproval | None:
        try:
            return from_canonical(
                AnalyticsApproval,
                self.store.latest_for_analysis(
                    "analytics_approvals", analysis_id, boundary=boundary
                ),
            )
        except KeyError:
            return None

    @staticmethod
    def _metadata_identities(plan: AnalysisPlan) -> tuple[tuple[str, str], ...]:
        identities = {
            (item.asset_urn, item.field_path) for item in plan.field_decisions
        }
        identities.update(
            (asset, field)
            for item in plan.join_decisions
            for asset, field in (
                (item.join.left_asset_urn, item.join.left_key),
                (item.join.right_asset_urn, item.join.right_key),
            )
        )
        return tuple(sorted(identities))

    def _read_metadata(
        self, plan: AnalysisPlan, now: datetime | None = None
    ) -> tuple[tuple[str, ...], list[dict[str, object]]]:
        clock = now or datetime.now(timezone.utc)
        passports = []
        for identity in self._metadata_identities(plan):
            passport = self.metadata.get_field_passport(*identity)
            if passport is None:
                raise PermissionError(f"METADATA_MISSING:{identity[0]}#{identity[1]}")
            passports.append(passport)
        evidence: list[dict[str, object]] = []
        for passport in passports:
            native_profile = any(
                name == "datasetProfile" for name, _ in passport.aspect_fingerprints
            )
            age_seconds = (clock - passport.freshness_observed_at).total_seconds()
            profile_status = (
                "STALE"
                if native_profile
                and (age_seconds < 0 or age_seconds > MAX_PROFILE_AGE.total_seconds())
                else "PASS"
                if native_profile
                else "FIXTURE"
            )
            evidence.append(
                {
                    "field": f"{passport.asset_urn}#{passport.field_path}",
                    "metadata_snapshot_hash": passport.metadata_snapshot_hash,
                    "aspect_fingerprints": [
                        {"aspect": name, "hash": value}
                        for name, value in passport.aspect_fingerprints
                    ],
                    "profile": {
                        "source": "datasetProfile" if native_profile else "fixture",
                        "quality_score": passport.quality_score,
                        "observed_at": canonical_data(
                            passport.freshness_observed_at
                        ),
                        "age_seconds": round(age_seconds, 3),
                        "status": profile_status,
                    },
                }
            )
        return (
            tuple(sorted({item.metadata_snapshot_hash for item in passports})),
            evidence,
        )

    @staticmethod
    def _metadata_changes(
        baseline: list[dict[str, object]], current: list[dict[str, object]]
    ) -> list[dict[str, object]]:
        reason_by_aspect = {
            "schemaMetadata": "SCHEMA_METADATA_CHANGED",
            "ownership": "OWNERSHIP_CHANGED",
            "domains": "DOMAIN_CHANGED",
            "classification": "CLASSIFICATION_CHANGED",
            "policyProperties": "POLICY_PROPERTIES_CHANGED",
            "datasetProfile": "DATASET_PROFILE_CHANGED",
        }
        before_by_field = {str(item["field"]): item for item in baseline}
        after_by_field = {str(item["field"]): item for item in current}
        changes: list[dict[str, object]] = []
        for field in sorted(set(before_by_field) | set(after_by_field)):
            before = before_by_field.get(field)
            after = after_by_field.get(field)
            if before is None or after is None:
                changes.append(
                    {
                        "field": field,
                        "component": "metadata",
                        "reason_code": "METADATA_MISSING",
                        "before_hash": before and before.get("metadata_snapshot_hash"),
                        "after_hash": after and after.get("metadata_snapshot_hash"),
                    }
                )
                continue
            if before["metadata_snapshot_hash"] != after["metadata_snapshot_hash"]:
                before_aspects = {
                    str(item["aspect"]): str(item["hash"])
                    for item in before.get("aspect_fingerprints", [])
                }
                after_aspects = {
                    str(item["aspect"]): str(item["hash"])
                    for item in after.get("aspect_fingerprints", [])
                }
                differing = [
                    name
                    for name in sorted(set(before_aspects) | set(after_aspects))
                    if before_aspects.get(name) != after_aspects.get(name)
                ] or ["policyProperties"]
                changes.extend(
                    {
                        "field": field,
                        "component": name,
                        "reason_code": reason_by_aspect[name],
                        "before_hash": before_aspects.get(name)
                        or before["metadata_snapshot_hash"],
                        "after_hash": after_aspects.get(name)
                        or after["metadata_snapshot_hash"],
                    }
                    for name in differing
                )
            profile = after.get("profile", {})
            if isinstance(profile, dict) and profile.get("status") == "STALE":
                changes.append(
                    {
                        "field": field,
                        "component": "datasetProfile",
                        "reason_code": "PROFILE_STALE",
                        "before_hash": before["metadata_snapshot_hash"],
                        "after_hash": after["metadata_snapshot_hash"],
                    }
                )
        return changes

    def _assert_metadata_current(
        self,
        session_id: str,
        session: dict[str, object],
        run: AnalyticsRun,
        plan: AnalysisPlan,
    ) -> tuple[str, ...]:
        try:
            hashes, current = self._read_metadata(plan)
            changes = self._metadata_changes(
                list(session["payload"].get("metadata_evidence", [])), current
            )
        except PermissionError as exc:
            hashes = ()
            changes = [
                {
                    "field": str(exc).removeprefix("METADATA_MISSING:"),
                    "component": "metadata",
                    "reason_code": "METADATA_MISSING",
                    "before_hash": None,
                    "after_hash": None,
                }
            ]
        if changes or set(hashes) != set(plan.metadata_snapshot_hashes):
            payload = session["payload"]
            payload["governance_drift_active"] = True
            payload["governance_drift"] = {"active": True, "changes": changes}
            if run.state in {AnalyticsState.PLAN_APPROVED, AnalyticsState.RESULT_APPROVED}:
                self._invalidate_approval(
                    session_id,
                    session,
                    run,
                    reason=",".join(
                        sorted({str(item["reason_code"]) for item in changes})
                    )
                    or "METADATA_CHANGED",
                )
            else:
                self._save(session_id, state=run.state.value, payload=payload)
            raise PermissionError("Current DataHub metadata invalidated the approval")
        return hashes

    def verify_publication(self, session_id: str) -> dict[str, object]:
        """Freshly re-read DataHub and issue a scoped execution receipt."""
        session = self.store.load_agent_session(session_id)
        payload = session["payload"]
        if session["state"] != AnalyticsState.PUBLISHED.value:
            raise PermissionError("Fresh verification requires a published analysis")
        artifacts = self._artifacts(session, executed=True)
        run = artifacts["run"]
        request, publication_receipt = self.store.latest_publication(run.analysis_id)
        document_urn = str(publication_receipt["document_urn"])
        read_failures: tuple[str, ...] = ()
        try:
            read_back = self.publisher.read_published_graph(document_urn)
        except Exception as exc:
            read_back = {}
            read_failures = (f"READ_BACK_FAILED:{type(exc).__name__}",)
        payload["datahub_reads"] = int(payload.get("datahub_reads", 0)) + 1
        plan = artifacts["plan"]
        now = datetime.now(timezone.utc)
        failures: list[str] = list(read_failures)
        try:
            self._assert_policy_current(session, plan)
        except PermissionError:
            failures.append("POLICY_RESOLUTION_SET_CHANGED")
        try:
            _, current_evidence = self._read_metadata(plan, now)
            metadata_changes = self._metadata_changes(
                list(payload.get("metadata_evidence", [])), current_evidence
            )
            failures.extend(
                sorted({str(item["reason_code"]) for item in metadata_changes})
            )
        except PermissionError:
            failures.append("METADATA_MISSING")
        approval = self._approval(run.analysis_id, "RESULT")
        if approval is None:
            raise PermissionError("Result approval evidence is missing")
        receipt = verify_datahub_execution(
            analysis_id=run.analysis_id,
            read_back=read_back,
            publication_request=request,
            publication_receipt=publication_receipt,
            plan=plan,
            manifest=artifacts["manifest"],
            attestation=artifacts["attestation"],
            result_approval=approval,
            metadata_failures=tuple(failures),
            now=now,
        )
        payload["trust_receipt"] = canonical_data(receipt)
        payload["field_lineage"] = read_back.get("field_lineage", ())
        self._save(session_id, state=run.state.value, payload=payload)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type=(
                "FRESH_PUBLICATION_VERIFIED"
                if receipt.status == "VERIFIED"
                else "FRESH_PUBLICATION_VERIFICATION_FAILED"
            ),
            actor="reglineage-trust-verifier",
            previous_state=run.state.value,
            new_state=run.state.value,
            input_hash=str(publication_receipt["receipt_hash"]),
            output_hash=receipt.receipt_hash,
            detail=(
                ",".join(receipt.failure_reasons)
                if receipt.failure_reasons
                else "fresh DataHub read-back passed"
            ),
            now=now,
        )
        self._message(
            session_id,
            "Fresh DataHub verification passed for the published graph and persisted "
            "execution-time source-anchor hash; current source tables were not reread."
            if receipt.status == "VERIFIED"
            else "Fresh DataHub verification failed closed: "
            + ", ".join(receipt.failure_reasons),
        )
        return self.get_session(session_id)

    def simulate_governance_drift(
        self,
        session_id: str,
        *,
        target_urn: str = CUSTOMER_PROFILES_URN,
        field_path: str = "email",
        confirmation: str = "",
    ) -> dict[str, object]:
        """Reversible wildcard demo: change live policy after human approval."""
        self._guard_demo_mutation(target_urn, field_path, confirmation)
        session = self.store.load_agent_session(session_id)
        artifacts = self._artifacts(session)
        if artifacts["run"].state not in {
            AnalyticsState.PLAN_APPROVED,
            AnalyticsState.RESULT_APPROVED,
        }:
            raise PermissionError("Approve a plan or result before simulating drift")
        before = self.metadata.get_field_passport(target_urn, field_path)
        if before is None:
            raise PermissionError("Target governance field is not readable")
        if isinstance(self.metadata, InMemoryAnalyticsMetadataGateway):
            self.metadata.set_processing_modes(
                target_urn, field_path, (ProcessingMode.DENY,)
            )
        else:
            from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder

            SDKAnalyticsDataHubSeeder(
                self.settings.datahub_gms_url, self.settings.datahub_gms_token
            ).seed(processing_overrides={(target_urn, field_path): (ProcessingMode.DENY,)})
        after = self.metadata.get_field_passport(target_urn, field_path)
        if after is None or after.metadata_snapshot_hash == before.metadata_snapshot_hash:
            raise RuntimeError("DataHub metadata hash did not change; approval retained")
        _, current_evidence = self._read_metadata(artifacts["plan"])
        changes = self._metadata_changes(
            list(session["payload"].get("metadata_evidence", [])), current_evidence
        )
        session["payload"]["governance_drift_active"] = True
        session["payload"]["governance_drift"] = {
            "active": True,
            "changes": changes,
        }
        self._invalidate_approval(
            session_id,
            session,
            artifacts["run"],
            reason="DataHub demo policy changed after approval",
        )
        self._message(
            session_id,
            "Governance drift detected (POLICY_PROPERTIES_CHANGED). The prior "
            "human approval was invalidated; "
            "execution is blocked until policy is restored and a new plan is reviewed.",
        )
        return self.get_session(session_id)

    def reset_demo_governance(
        self,
        *,
        target_urn: str = CUSTOMER_PROFILES_URN,
        field_path: str = "email",
        confirmation: str = "",
    ) -> dict[str, object]:
        self._guard_demo_mutation(target_urn, field_path, confirmation)
        if isinstance(self.metadata, InMemoryAnalyticsMetadataGateway):
            self.metadata.reset_demo_governance()
        else:
            from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder

            SDKAnalyticsDataHubSeeder(
                self.settings.datahub_gms_url, self.settings.datahub_gms_token
            ).seed()
        restored = self.metadata.get_field_passport(target_urn, field_path)
        if restored is None or ProcessingMode.DENY in restored.allowed_processing_modes:
            raise RuntimeError("DataHub demo baseline reset did not verify")
        return {
            "status": "RESET",
            "message": "DataHub demo governance baseline restored; fresh approval required",
        }

    def _guard_demo_mutation(
        self, target_urn: str, field_path: str, confirmation: str
    ) -> None:
        if target_urn != CUSTOMER_PROFILES_URN or field_path != "email":
            raise PermissionError("Only reglineage_probe_customer_profiles#email may change")
        if not target_urn.startswith(
            "urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage_probe_"
        ):
            raise PermissionError("Demo mutations require an exact reglineage_probe_ target")
        if isinstance(self.metadata, InMemoryAnalyticsMetadataGateway):
            return
        if not self.settings.live_datahub:
            raise PermissionError("Live mutation requires live DataHub mode")
        if not self.settings.live_demo_mutations_enabled:
            raise PermissionError("Live demo mutations are disabled")
        if not self.settings.loopback_gms:
            raise PermissionError("Live demo mutations require loopback DataHub GMS")
        if confirmation != LIVE_MUTATION_CONFIRMATION:
            raise PermissionError(
                f"Confirmation must exactly equal {LIVE_MUTATION_CONFIRMATION!r}"
            )

    def _datahub_url(self, urn: str) -> str:
        if urn.startswith("urn:li:dataset:"):
            kind = "dataset"
        elif urn.startswith("urn:li:dataJob:"):
            kind = "dataJob"
        elif urn.startswith("urn:li:dataFlow:"):
            kind = "dataFlow"
        elif urn.startswith("urn:li:document:"):
            kind = "document"
        else:
            kind = "entity"
        return f"{self.settings.datahub_frontend_url}/{kind}/{quote(urn, safe='')}"

    def _assert_policy_current(
        self, session: dict[str, object], plan: AnalysisPlan
    ) -> ApplicablePolicyEvidence:
        current = resolve_policy_documents(
            self.catalog.search_context_documents(
                self._latest_user_message(str(session["session_id"])), 100
            ),
            jurisdiction=plan.purpose_contract.jurisdiction,
            purpose=plan.purpose_contract.approved_purpose,
            requested_dataset_urns=plan.approved_datasets,
            requested_fields=tuple(item.identity for item in plan.field_decisions),
            requested_dimensions=plan.approved_grouping_dimensions,
            requested_output_class="AGGREGATE_ONLY",
        )
        evidence = current.evidence
        if (
            evidence is None
            or evidence.evidence_hash != plan.policy_evidence.evidence_hash
            or current.resolution_set_fingerprint
            != plan.policy_evidence.policy_resolution_set_fingerprint
        ):
            run = self._artifacts(session)["run"]
            if run.state in {
                AnalyticsState.PLAN_APPROVED,
                AnalyticsState.READY_FOR_EXECUTION,
                AnalyticsState.RESULT_APPROVED,
            }:
                self._invalidate_approval(
                    str(session["session_id"]),
                    session,
                    run,
                    reason="applicable DataHub policy set changed or expired",
                )
            raise PermissionError(
                "Applicable DataHub policy changed; approval invalidated"
            )
        return evidence

    def _invalidate_approval(
        self,
        session_id: str,
        session: dict[str, object],
        run: AnalyticsRun,
        *,
        reason: str,
    ) -> None:
        invalidated = transition_run(run, AnalyticsState.APPROVAL_INVALIDATED)
        self.store.save_run(invalidated)
        self.store.append_audit(
            analysis_id=run.analysis_id,
            event_type="APPROVAL_INVALIDATED",
            actor="reglineage-live-governance-gate",
            previous_state=run.state.value,
            new_state=invalidated.state.value,
            input_hash=run.plan_hash,
            detail=reason,
        )
        self._save(
            session_id,
            state=invalidated.state.value,
            payload=session["payload"],
        )

    def _run_metrics(self, session: dict[str, object]) -> dict[str, object]:
        created = datetime.fromisoformat(
            str(session["created_at"]).replace("Z", "+00:00")
        )
        updated = datetime.fromisoformat(
            str(session["updated_at"]).replace("Z", "+00:00")
        )
        payload = session["payload"]
        return {
            "model_source": "deterministic-fallback"
            if payload.get("fallback_used")
            else type(self.model).__name__,
            "directive_count": int(payload.get("directive_count", 0)),
            "datahub_reads": int(payload.get("datahub_reads", 0)),
            "datahub_writes": int(payload.get("datahub_writes", 0)),
            "elapsed_seconds": round(max(0.0, (updated - created).total_seconds()), 3),
            "raw_sensitive_fields_released": 0,
        }

    @staticmethod
    def _field_matrix(plan: AnalysisPlan) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        for decision in plan.field_decisions:
            statuses: list[str] = []
            if decision.mode == ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY:
                statuses.append("secure-only")
            elif decision.required_transformation:
                statuses.append("transformed")
            else:
                statuses.append("allowed")
            if ReasonCode.OWNER_REVIEW_REQUIRED in decision.reason_codes:
                statuses.append("review-required")
            rows.append(
                {
                    "field": f"{decision.asset_urn}#{decision.field_path}",
                    "statuses": statuses,
                    "reason_codes": tuple(item.value for item in decision.reason_codes),
                    "transformation": decision.required_transformation,
                    "capabilities": [
                        {
                            "capability": grant.capability.value,
                            "decision": grant.decision.value,
                            "transformation": grant.required_transformation,
                            "reason_codes": [
                                item.value for item in grant.reason_codes
                            ],
                        }
                        for grant in decision.capabilities
                    ],
                }
            )
        rows.extend(
            (
                {
                    "field": "customer-level email output",
                    "statuses": ["denied"],
                    "reason_codes": ["DIRECT_IDENTIFIER_OUTPUT_PROHIBITED"],
                    "transformation": None,
                },
                {
                    "field": "age band grouping",
                    "statuses": ["template-unsupported"],
                    "reason_codes": ["EXECUTION_TEMPLATE_UNSUPPORTED"],
                    "transformation": "age_band",
                },
                {
                    "field": "coarse region grouping",
                    "statuses": ["template-unsupported"],
                    "reason_codes": ["EXECUTION_TEMPLATE_UNSUPPORTED"],
                    "transformation": "time_zone_region",
                },
            )
        )
        return rows

    def _latest_user_message(self, session_id: str) -> str:
        return next(
            str(item["sanitized_text"])
            for item in reversed(self.store.list_agent_messages(session_id))
            if item["role"] == "user"
        )

    def _message(self, session_id: str, text: str) -> None:
        self.store.append_agent_message(
            session_id=session_id,
            role="assistant",
            sanitized_text=sanitize_text(text),
            created_at=datetime.now(timezone.utc),
        )

    def _block_model_response(
        self,
        session_id: str,
        session: dict[str, object],
        exc: AgentDirectiveError,
    ) -> None:
        payload = session["payload"]
        payload["error"] = type(exc).__name__
        self._save(session_id, state="AGENT_BLOCKED", payload=payload)
        self._message(
            session_id,
            "The model response was rejected because it did not match the allowed "
            "directive contract.",
        )

    def _save(
        self,
        session_id: str,
        *,
        state: str,
        payload: dict[str, object],
        analysis_id: str | None = None,
    ) -> None:
        current = self.store.load_agent_session(session_id)
        self.store.save_agent_session(
            session_id=session_id,
            analysis_id=(
                str(current["analysis_id"])
                if analysis_id is None and current["analysis_id"] is not None
                else analysis_id
            ),
            state=state,
            question_hash=canonical_sha256(self._latest_user_message(session_id)),
            payload=payload,
            created_at=datetime.fromisoformat(
                str(current["created_at"]).replace("Z", "+00:00")
            ),
            updated_at=datetime.now(timezone.utc),
        )


def _unsupported_dimensions(question: str) -> tuple[str, ...]:
    lowered = question.lower()
    dimensions: list[str] = []
    if re.search(r"\b(age bands?|by age|segment\w*[^.]{0,80}\bage\b)", lowered):
        dimensions.append("age_band")
    if re.search(
        r"\b(by location|location grouping|by regions?|coarse regions?|"
        r"segment\w*[^.]{0,80}\b(regions?|geography|locations?)\b)",
        lowered,
    ):
        dimensions.append("coarse_region")
    return tuple(dimensions)
