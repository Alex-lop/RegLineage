"""Single-process FastAPI surface for the governed analysis workflow."""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from reglineage.agent.egress import EgressBoundary, EgressViolation, screen
from reglineage.agent.models import (
    AgentDirectiveError,
    OpenAIAgentModel,
    ScriptedAgentModel,
)
from reglineage.analytics.models import Capability
from reglineage.agent.service import (
    ActionConflictError,
    GuidedAgentError,
    GuidedAgentService,
)
from reglineage.analytics.fixtures import build_metadata_gateway, build_passports
from reglineage.analytics.store import AnalyticsStore
from reglineage.config import Settings
from reglineage.datahub.analytics_publisher import (
    InMemoryAnalyticsPublisher,
    SDKAnalyticsPublisher,
)
from reglineage.datahub.context_fixtures import build_approved_context_documents
from reglineage.datahub.discovery import (
    InMemoryCatalogDiscoveryGateway,
    SDKCatalogDiscoveryGateway,
)
from reglineage.datahub.publisher import IdempotencyConflictError
from reglineage.north_star_console import NorthStarConsole

STATIC_INDEX = Path(__file__).with_name("static") / "index.html"
STATIC_DIR = STATIC_INDEX.parent


class SessionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


class MessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class ApprovalRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=300)
    rationale: str = Field(min_length=1, max_length=2000)


class PublicationRequest(BaseModel):
    requester: str = Field(min_length=1, max_length=300)
    idempotency_key: str = Field(min_length=1, max_length=200)


class DemoMutationRequest(BaseModel):
    target_urn: str = "urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage_probe_customer_profiles,PROD)"
    field_path: str = "email"
    confirmation: str = ""


class ConsoleDecisionRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=500)
    request_hash: str = Field(pattern="^[0-9a-f]{64}$")
    decision: str = Field(pattern="^(approve|reject)$")
    reviewer: str = Field(min_length=1, max_length=300)
    rationale: str = Field(min_length=1, max_length=2000)


def build_default_service() -> GuidedAgentService:
    settings = Settings.from_env()
    db_path = Path(os.getenv("REGLINEAGE_AGENT_DB", "var/reglineage_agent.db"))
    api_key = os.getenv("OPENAI_API_KEY")
    model_name = os.getenv("REGLINEAGE_AGENT_MODEL")
    model = (
        OpenAIAgentModel(api_key, model_name)
        if api_key and model_name
        else ScriptedAgentModel()
    )
    key_text = os.getenv("REGLINEAGE_TOKENIZATION_KEY")
    key = (
        key_text.encode("utf-8")
        if key_text is not None
        else hashlib.sha256(os.urandom(32)).digest()
    )
    if settings.live_datahub:
        from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway

        metadata = SDKAnalyticsMetadataGateway(
            settings.datahub_gms_url, settings.datahub_gms_token
        )
        catalog = SDKCatalogDiscoveryGateway(
            settings.datahub_gms_url, settings.datahub_gms_token
        )
        publisher = SDKAnalyticsPublisher(
            settings.datahub_gms_url, settings.datahub_gms_token
        )
    else:
        metadata = build_metadata_gateway()
        publisher = InMemoryAnalyticsPublisher()
        publisher.documents.update(build_approved_context_documents())
        publisher.entities.update(publisher.documents)
        catalog = InMemoryCatalogDiscoveryGateway(
            build_passports(), publisher.documents
        )
    return GuidedAgentService(
        store=AnalyticsStore(db_path),
        model=model,
        catalog=catalog,
        metadata=metadata,
        publisher=publisher,
        tokenization_key=key,
        settings=settings,
    )


def create_app(
    service: GuidedAgentService | None = None,
    console: NorthStarConsole | None = None,
) -> FastAPI:
    active_service = service or build_default_service()
    active_console = console or NorthStarConsole.from_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        active_service.close()
        active_console.close()

    app = FastAPI(
        title="RegLineage Revocable Governed Insight", version="3A", lifespan=lifespan
    )
    app.state.service = active_service
    app.state.console = active_console
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.exception_handler(KeyError)
    async def not_found(_request, exc: KeyError):
        return JSONResponse({"detail": f"Session not found: {exc.args[0]}"}, 404)

    for error_type in (
        PermissionError,
        GuidedAgentError,
        ActionConflictError,
        IdempotencyConflictError,
    ):
        app.add_exception_handler(
            error_type,
            lambda _request, exc: JSONResponse({"detail": str(exc)}, 409),
        )

    @app.exception_handler(AgentDirectiveError)
    async def bad_directive(_request, exc: AgentDirectiveError):
        return JSONResponse({"detail": str(exc)}, 502)

    @app.exception_handler(ValueError)
    async def invalid_input(_request, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, 422)

    @app.exception_handler(EgressViolation)
    async def blocked_egress(_request, exc: EgressViolation):
        return JSONResponse({"detail": str(exc), "reason": exc.reason}, 409)

    @app.middleware("http")
    async def screen_response_egress(request, call_next):
        """Screen every API body leaving for the browser.

        The service already screens what reaches the model.  This is the second
        boundary: no response may carry a raw identifier or join key, whatever
        route produced it.
        """
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])
        try:
            screen(
                json.loads(body) if body else None,
                EgressBoundary.closed(Capability.MODEL_CONTEXT),
                where="response",
            )
        except EgressViolation as exc:
            return JSONResponse({"detail": str(exc), "reason": exc.reason}, 409)
        except json.JSONDecodeError:
            pass
        return Response(
            content=body,
            status_code=response.status_code,
            headers={
                key: value
                for key, value in response.headers.items()
                if key.lower() != "content-length"
            },
            media_type=response.media_type,
        )

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STATIC_INDEX)

    @app.get("/api/system/status")
    async def system_status():
        return app.state.service.system_status()

    @app.get("/api/north-star/console")
    async def north_star_console():
        return app.state.console.state()

    @app.post("/api/north-star/decision")
    async def north_star_decision(request: ConsoleDecisionRequest):
        return app.state.console.decide(
            request.request_id,
            request.request_hash,
            request.decision,
            request.reviewer,
            request.rationale,
        )

    @app.post("/api/sessions", status_code=201)
    async def create_session(request: SessionRequest):
        return app.state.service.start(request.question)

    @app.get("/api/sessions/{session_id}")
    async def get_session(session_id: str):
        return app.state.service.get_session(session_id)

    @app.post("/api/sessions/{session_id}/messages")
    async def continue_session(session_id: str, request: MessageRequest):
        return app.state.service.continue_session(session_id, request.message)

    @app.post("/api/sessions/{session_id}/plan-approval")
    async def approve_plan(session_id: str, request: ApprovalRequest):
        return app.state.service.approve_plan(
            session_id, request.reviewer, request.rationale
        )

    @app.post("/api/sessions/{session_id}/execute")
    async def execute(session_id: str):
        return app.state.service.execute(session_id)

    @app.post("/api/sessions/{session_id}/result-approval")
    async def approve_result(session_id: str, request: ApprovalRequest):
        return app.state.service.approve_result(
            session_id, request.reviewer, request.rationale
        )

    @app.post("/api/sessions/{session_id}/publish")
    async def publish(session_id: str, request: PublicationRequest):
        return app.state.service.publish(
            session_id, request.requester, request.idempotency_key
        )

    @app.post("/api/sessions/{session_id}/verify")
    async def verify_publication(session_id: str):
        return app.state.service.verify_publication(session_id)

    @app.get("/api/sessions/{session_id}/mcp-handoff")
    async def mcp_handoff(session_id: str):
        return app.state.service.mcp_handoff(session_id)

    @app.post("/api/sessions/{session_id}/simulate-governance-drift")
    async def simulate_governance_drift(
        session_id: str, request: DemoMutationRequest | None = None
    ):
        request = request or DemoMutationRequest()
        return app.state.service.simulate_governance_drift(
            session_id,
            target_urn=request.target_urn,
            field_path=request.field_path,
            confirmation=request.confirmation,
        )

    @app.post("/api/demo/reset-governance")
    async def reset_demo_governance(request: DemoMutationRequest | None = None):
        request = request or DemoMutationRequest()
        return app.state.service.reset_demo_governance(
            target_urn=request.target_urn,
            field_path=request.field_path,
            confirmation=request.confirmation,
        )

    return app
