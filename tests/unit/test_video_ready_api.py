from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from reglineage.agent.models import OpenAIAgentModel, ScriptedAgentModel
from reglineage.agent.service import GuidedAgentService, LIVE_MUTATION_CONFIRMATION
from reglineage.agent.web import create_app
from reglineage.analytics.fixtures import (
    CUSTOMER_PROFILES_URN,
    INPUT_URNS,
    build_metadata_gateway,
    build_passports,
)
from reglineage.analytics.models import ProcessingMode
from reglineage.analytics.store import AnalyticsStore
from reglineage.canonical import canonical_sha256
from reglineage.config import Settings
from reglineage.datahub.analytics_publisher import InMemoryAnalyticsPublisher
from reglineage.datahub.context_fixtures import build_approved_context_documents
from reglineage.datahub.discovery import InMemoryCatalogDiscoveryGateway

QUESTION = (
    "Why are California fitness customers abandoning their plans in week two, "
    "and may we segment results by plan difficulty, workout frequency, "
    "subscription tier, and recovery trend?"
)
REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"


def service_at(path: Path, *, settings: Settings | None = None, metadata=None):
    documents = build_approved_context_documents()
    return GuidedAgentService(
        store=AnalyticsStore(path),
        model=ScriptedAgentModel(),
        catalog=InMemoryCatalogDiscoveryGateway(build_passports(), documents),
        metadata=metadata or build_metadata_gateway(),
        publisher=InMemoryAnalyticsPublisher(),
        tokenization_key=hashlib.sha256(b"video-ready-test-key").digest(),
        settings=settings,
    )


def publish(service: GuidedAgentService) -> dict[str, object]:
    session = service.start(QUESTION)
    session_id = str(session["session_id"])
    service.approve_plan(session_id, REVIEWER, "Reviewed plan")
    service.execute(session_id)
    service.approve_result(session_id, REVIEWER, "Reviewed result")
    return service.publish(session_id, REVIEWER, "video-ready-test")


class _LiveMetadata:
    def __init__(self) -> None:
        self.inner = build_metadata_gateway()

    def capabilities(self):
        return self.inner.capabilities()

    def get_field_passport(self, asset_urn, field_path):
        return self.inner.get_field_passport(asset_urn, field_path)

    def deny_email(self) -> None:
        self.inner.set_processing_modes(
            CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
        )


class VideoReadyApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "video.db"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_status_static_assets_and_deep_links(self):
        service = service_at(self.db)
        with TestClient(create_app(service)) as client:
            status = client.get("/api/system/status").json()
            self.assertEqual(status["mode"], "synthetic")
            self.assertEqual(status["agent_provider"], "SCRIPTED")
            self.assertEqual(status["datahub_frontend_url"], "http://localhost:9002")
            self.assertEqual(status["mcp"]["role"], "EXTERNAL_READ_ONLY_VERIFIER")
            self.assertEqual(
                status["mcp"]["connection_status"], "NOT_INSPECTABLE_FROM_BROWSER"
            )
            service.model = OpenAIAgentModel("test-openai-key", "test-model")
            openai_status = client.get("/api/system/status").json()
            self.assertEqual(openai_status["agent_provider"], "OPENAI")
            self.assertNotIn("test-openai-key", json.dumps(openai_status))
            service.model = ScriptedAgentModel()
            page = client.get("/")
            self.assertIn("Governed Analyst Copilot", page.text)
            css = client.get("/static/app.css").text
            script = client.get("/static/app.js").text
            constellation = client.get("/static/constellation.js").text
            self.assertIn("16 / 9", css)
            self.assertIn("body.presenter", css)
            self.assertIn("MCP Handoff", script)
            self.assertIn("Connections and authority", script)
            self.assertIn("not inspectable from this browser", script)
            self.assertIn('id="evidence-drawer"', page.text)
            for dialog_id in (
                "plan-dialog",
                "result-dialog",
                "publication-dialog",
            ):
                self.assertIn(f'id="{dialog_id}"', page.text)
            self.assertIn(
                "from '/static/vendor/three.module.min.js'", constellation
            )
            self.assertNotIn("cdn.", page.text + script + constellation)
            self.assertEqual(
                client.get("/static/vendor/three.module.min.js").status_code, 200
            )
            self.assertEqual(
                client.get("/static/fonts/SpaceGrotesk-Variable.ttf").status_code,
                200,
            )
            self.assertEqual(
                client.get("/static/fonts/DMSans-Variable.ttf").status_code, 200
            )
            session = client.post("/api/sessions", json={"question": QUESTION}).json()
            self.assertEqual(len(session["assets"]), 4)
            for asset in session["assets"]:
                self.assertTrue(asset["datahub_url"].startswith("http://localhost:9002/dataset/"))
            for context in session["approved_contexts"]:
                self.assertTrue(context["datahub_url"].startswith("http://localhost:9002/document/"))

    def test_mcp_handoff_is_post_publication_safe_and_canonical(self):
        service = service_at(self.db)
        with TestClient(create_app(service)) as client:
            session = client.post("/api/sessions", json={"question": QUESTION}).json()
            session_id = session["session_id"]
            self.assertEqual(
                client.get(f"/api/sessions/{session_id}/mcp-handoff").status_code,
                409,
            )
            client.post(
                f"/api/sessions/{session_id}/plan-approval",
                json={"reviewer": REVIEWER, "rationale": "Reviewed plan"},
            )
            client.post(f"/api/sessions/{session_id}/execute")
            client.post(
                f"/api/sessions/{session_id}/result-approval",
                json={"reviewer": REVIEWER, "rationale": "Reviewed result"},
            )
            client.post(
                f"/api/sessions/{session_id}/publish",
                json={"requester": REVIEWER, "idempotency_key": "handoff-test"},
            )
            handoff = client.get(f"/api/sessions/{session_id}/mcp-handoff").json()
            self.assertEqual(len(handoff["expected_lineage_edges"]), 5)
            self.assertEqual(
                {edge[0] for edge in handoff["expected_lineage_edges"][:-1]},
                set(INPUT_URNS),
            )
            evidence = {
                key: handoff[key]
                for key in (
                    "context_document_urn",
                    "output_dataset_urn",
                    "expected_schema",
                    "expected_schema_types",
                    "expected_lineage_edges",
                    "expected_field_lineage",
                    "integrity_anchors",
                    "context_snapshot_hashes",
                )
            }
            self.assertEqual(handoff["canonical_bundle_hash"], canonical_sha256(evidence))
            self.assertIn("do not mutate DataHub", handoff["generated_mcp_prompt"])

    def test_active_pat_is_redacted_from_responses_and_sqlite(self):
        token = "secret-demo-pat-that-must-never-persist"
        with patch.dict(os.environ, {"DATAHUB_GMS_TOKEN": token}):
            service = service_at(
                self.db,
                settings=Settings(datahub_mode="live", datahub_gms_token=token),
            )
            with TestClient(create_app(service)) as client:
                status = client.get("/api/system/status").json()
                self.assertEqual(status["gms"]["authentication"], "AUTHENTICATED")
                self.assertNotIn(token, json.dumps(status))
                session = client.post(
                    "/api/sessions", json={"question": f"{QUESTION} {token}"}
                ).json()
                payload = json.dumps(session)
                self.assertNotIn(token, payload)
                self.assertIn("[DATAHUB TOKEN REDACTED]", payload)
                client.post(
                    f"/api/sessions/{session['session_id']}/plan-approval",
                    json={"reviewer": token, "rationale": token},
                )
            self.assertNotIn(token.encode(), self.db.read_bytes())

    def test_live_drift_guards_and_hash_change_before_invalidation(self):
        metadata = _LiveMetadata()
        enabled = Settings(
            datahub_mode="live",
            datahub_gms_url="http://localhost:8080",
            datahub_gms_token="test-only",
            live_demo_mutations_enabled=True,
        )
        service = service_at(self.db, settings=enabled, metadata=metadata)
        try:
            session_id = str(service.start(QUESTION)["session_id"])
            service.approve_plan(session_id, REVIEWER, "Reviewed plan")
            with self.assertRaises(PermissionError):
                service.simulate_governance_drift(
                    session_id,
                    target_urn=INPUT_URNS[1],
                    field_path="email",
                    confirmation=LIVE_MUTATION_CONFIRMATION,
                )
            with self.assertRaises(PermissionError):
                service.simulate_governance_drift(session_id)
            with patch(
                "reglineage.datahub.analytics_seed.SDKAnalyticsDataHubSeeder"
            ) as seeder:
                seeder.return_value.seed.side_effect = lambda **_: metadata.deny_email()
                drifted = service.simulate_governance_drift(
                    session_id,
                    confirmation=LIVE_MUTATION_CONFIRMATION,
                )
            self.assertEqual(drifted["state"], "APPROVAL_INVALIDATED")
        finally:
            service.close()


if __name__ == "__main__":
    unittest.main()
