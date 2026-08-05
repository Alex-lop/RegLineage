"""Phase 3B: the HTTP boundary screens every API body leaving for the browser."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from reglineage.agent.models import ScriptedAgentModel
from reglineage.agent.service import GuidedAgentService
from reglineage.agent.web import create_app
from reglineage.analytics.fixtures import build_metadata_gateway, build_passports
from reglineage.analytics.store import AnalyticsStore
from reglineage.analytics.synthetic_data import RAW_EMAIL_SENTINEL
from reglineage.datahub.analytics_publisher import InMemoryAnalyticsPublisher
from reglineage.datahub.context_fixtures import build_approved_context_documents
from reglineage.datahub.discovery import InMemoryCatalogDiscoveryGateway

QUESTION = (
    "Why are California fitness customers abandoning their plans in week two, "
    "and may we segment results by plan difficulty, workout frequency, "
    "subscription tier, and recovery trend?"
)
REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"


def build_service(path: Path) -> GuidedAgentService:
    documents = build_approved_context_documents()
    return GuidedAgentService(
        store=AnalyticsStore(path),
        model=ScriptedAgentModel(),
        catalog=InMemoryCatalogDiscoveryGateway(build_passports(), documents),
        metadata=build_metadata_gateway(),
        publisher=InMemoryAnalyticsPublisher(),
        tokenization_key=hashlib.sha256(b"egress-api-test-key").digest(),
    )


class ResponseScreenTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.service = build_service(Path(self.temp.name) / "egress.db")
        self.client = TestClient(create_app(self.service))

    def tearDown(self) -> None:
        self.service.close()
        self.temp.cleanup()

    def test_governed_workflow_bodies_pass_the_screen(self) -> None:
        created = self.client.post("/api/sessions", json={"question": QUESTION})
        self.assertEqual(created.status_code, 201, created.text)
        session_id = created.json()["session_id"]

        approved = self.client.post(
            f"/api/sessions/{session_id}/plan-approval",
            json={"reviewer": REVIEWER, "rationale": "Reviewed the field matrix"},
        )
        self.assertEqual(approved.status_code, 200, approved.text)

        executed = self.client.post(f"/api/sessions/{session_id}/execute")
        self.assertEqual(executed.status_code, 200, executed.text)

        for response in (created, approved, executed):
            self.assertNotIn(RAW_EMAIL_SENTINEL, response.text)
            self.assertNotIn("hmac-sha256:", response.text)

    def test_status_and_session_reads_pass_the_screen(self) -> None:
        self.assertEqual(self.client.get("/api/system/status").status_code, 200)
        created = self.client.post("/api/sessions", json={"question": QUESTION})
        session_id = created.json()["session_id"]
        fetched = self.client.get(f"/api/sessions/{session_id}")
        self.assertEqual(fetched.status_code, 200, fetched.text)

    def test_middleware_blocks_a_leaking_route(self) -> None:
        """A route that assembles a raw identifier is refused, not redacted."""
        app = create_app(self.service)

        @app.get("/api/leak")
        async def leak():
            return {"email": RAW_EMAIL_SENTINEL}

        response = TestClient(app).get("/api/leak")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["reason"], "RAW_IDENTIFIER_NOT_RELEASABLE")
        self.assertNotIn(RAW_EMAIL_SENTINEL, response.text)

    def test_middleware_blocks_a_leaking_identity_token(self) -> None:
        app = create_app(self.service)

        @app.get("/api/token-leak")
        async def token_leak():
            return {"cohorts": [{"identity_token": "hmac-sha256:" + "ef" * 32}]}

        response = TestClient(app).get("/api/token-leak")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["reason"], "IDENTITY_TOKEN_NOT_RELEASABLE")

    def test_non_api_routes_are_not_screened(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)


class MiddlewareIsolationTest(unittest.TestCase):
    """The screen is installed by create_app, not by the route handlers."""

    def test_plain_app_without_screen_would_leak(self) -> None:
        plain = FastAPI()

        @plain.get("/api/leak")
        async def leak():
            return {"email": RAW_EMAIL_SENTINEL}

        self.assertIn(RAW_EMAIL_SENTINEL, TestClient(plain).get("/api/leak").text)


if __name__ == "__main__":
    unittest.main()
