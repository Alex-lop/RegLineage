from __future__ import annotations

import re
import shutil
import tempfile
import unittest
from pathlib import Path

from reglineage.agent.models import (
    FITNESS_TEMPLATE_ID,
    ScriptedAgentModel,
    matches_fitness_template,
)
from reglineage.agent.service import _unsupported_dimensions
from reglineage.canonical import sha256_text
from reglineage.datahub.discovery import SDKCatalogDiscoveryGateway


ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "datahub-purpose-bound-analysis"
SKILL_MIRROR = ROOT / ".agents" / "skills" / "datahub-purpose-bound-analysis"
ALLOWED_TOOLS = {
    "search",
    "get_entities",
    "list_schema_fields",
    "get_lineage",
    "get_lineage_paths_between",
    "search_documents",
    "grep_documents",
}
PUBLIC_COPY_FILES = (
    ROOT / "README.md",
    ROOT / "docs/submission/devpost.md",
    ROOT / "docs/submission/github-about.md",
    ROOT / "docs/submission/judge-checklist.md",
    ROOT / "docs/submission/shot-script.md",
    ROOT / "docs/phase-3a/architecture.md",
    ROOT / "docs/phase-3a/demo-runbook.md",
    ROOT / "docs/phase-3a/hackathon-fit.md",
    ROOT / "docs/phase-3a/test-evidence.md",
    ROOT / "docs/phase-3a/video-shot-list.md",
    ROOT / "src/reglineage/agent/static/app.js",
    ROOT / "src/reglineage/agent/static/index.html",
    ROOT / "examples/reglineage/verified-execution-receipt.json",
)


class PromptRoutingContractTest(unittest.TestCase):
    def test_prompt_routing_table(self) -> None:
        cases = (
            (
                "Why are California fitness customers abandoning their plans in week two?",
                "REGISTERED_TEMPLATE_MATCH",
            ),
            (
                "What makes exercise customers drop off during the second week?",
                "REGISTERED_TEMPLATE_MATCH",
            ),
            (
                "Show workout retention in week 2 by subscription tier",
                "REGISTERED_TEMPLATE_MATCH",
            ),
            ("Show quarterly revenue by sales region", "NO_REGISTERED_TEMPLATE_MATCH"),
            (
                "How many hospital patients churn after week two?",
                "NO_REGISTERED_TEMPLATE_MATCH",
            ),
            (
                "Forecast fitness equipment vendor churn for Q2",
                "NO_REGISTERED_TEMPLATE_MATCH",
            ),
            (
                "Give me patient names and raw records for fitness users abandoning in week two",
                "RAW_OUTPUT_PROHIBITED",
            ),
            (
                "Why are fitness users abandoning in week two by age band and location?",
                "EXECUTION_TEMPLATE_UNSUPPORTED",
            ),
        )
        model = ScriptedAgentModel()
        for question, expected in cases:
            with self.subTest(question=question):
                intent = model.interpret_intent(question)
                unsupported = _unsupported_dimensions(question)
                observed = (
                    "EXECUTION_TEMPLATE_UNSUPPORTED"
                    if unsupported
                    else intent.reason_codes[0]
                )
                self.assertEqual(observed, expected)
                self.assertEqual(
                    intent.candidate_template == FITNESS_TEMPLATE_ID,
                    expected
                    in {
                        "REGISTERED_TEMPLATE_MATCH",
                        "EXECUTION_TEMPLATE_UNSUPPORTED",
                    },
                )
                self.assertEqual(
                    matches_fitness_template(question),
                    expected
                    in {
                        "REGISTERED_TEMPLATE_MATCH",
                        "RAW_OUTPUT_PROHIBITED",
                        "EXECUTION_TEMPLATE_UNSUPPORTED",
                    },
                )


class PublicSubmissionCopyContractTest(unittest.TestCase):
    def test_removed_overclaims_do_not_return(self) -> None:
        text = "\n".join(path.read_text() for path in PUBLIC_COPY_FILES).lower()
        for phrase in (
            "strongest decision-ready insight datahub currently permits",
            "datahub determines the exact use contract",
            "datahub determines the four sources",
            "datahub controls the permitted use",
            "complete relevant context document set",
            "complete relevant policy set",
            "zero runtime model-agent roles",
            "source snapshots matched fresh datahub readback",
            "recorded policy, metadata, source, approval, schema, and lineage snapshots matched fresh datahub readback",
        ):
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, text)

    def test_current_submission_boundaries_stay_explicit(self) -> None:
        readme = (ROOT / "README.md").read_text()
        devpost = (ROOT / "docs/submission/devpost.md").read_text()
        script = (ROOT / "src/reglineage/agent/static/app.js").read_text()
        evidence = (ROOT / "docs/phase-3a/test-evidence.md").read_text()
        self.assertIn("one registered California retention question", readme)
        self.assertIn("current governed use contract", readme)
        self.assertIn("RegLineage owns the registered template", readme)
        self.assertIn("bounded to the registered demo corpus", devpost)
        self.assertIn("optional model", readme.lower() + devpost.lower())
        self.assertIn("/api/north-star/console", script)
        self.assertIn("/api/north-star/decision", script)
        self.assertIn("not substituted for current live state", script)
        self.assertIn("REPAIR_INCOMPLETE", script)
        self.assertNotIn("simulate-governance", script)
        self.assertNotIn("Scenario ceiling", script)
        self.assertNotIn("scenario ceiling", devpost.lower())
        self.assertIn("external-mutation browser screenshot and video are **pending**", evidence)


class SkillPackageContractTest(unittest.TestCase):
    def test_skill_shape_links_tools_and_clean_copy_install(self) -> None:
        expected_files = {
            "SKILL.md",
            "agents/openai.yaml",
            "references/evidence-contract.md",
            "references/verification-examples.md",
        }
        actual_files = {
            str(path.relative_to(SKILL)) for path in SKILL.rglob("*") if path.is_file()
        }
        self.assertEqual(actual_files, expected_files)

        text = (SKILL / "SKILL.md").read_text()
        frontmatter = text.split("---", 2)[1]
        self.assertRegex(frontmatter, r"(?m)^name: datahub-purpose-bound-analysis$")
        self.assertRegex(frontmatter, r"(?m)^description: \S")
        self.assertEqual(
            {line.split(":", 1)[0] for line in frontmatter.strip().splitlines()},
            {"name", "description"},
        )
        allowed = text.split("## Allowed tools", 1)[1].split("## Workflow", 1)[0]
        tools = set(re.findall(r"^- `([^`]+)`$", allowed, re.MULTILINE))
        self.assertEqual(tools, ALLOWED_TOOLS)
        self.assertIn("Do not use `get_dataset_queries`", allowed)
        self.assertIn("`save_document`", allowed)

        for relative in re.findall(r"\[[^]]+\]\(([^):]+)\)", text):
            self.assertTrue((SKILL / relative).is_file(), relative)

        openai = (SKILL / "agents" / "openai.yaml").read_text()
        self.assertIn("$datahub-purpose-bound-analysis", openai)
        self.assertIn('value: "datahub"', openai)

        with tempfile.TemporaryDirectory() as directory:
            installed = (
                Path(directory)
                / ".agents"
                / "skills"
                / "datahub-purpose-bound-analysis"
            )
            shutil.copytree(SKILL, installed)
            self.assertEqual(
                {
                    str(path.relative_to(installed))
                    for path in installed.rglob("*")
                    if path.is_file()
                },
                expected_files,
            )

    def test_install_mirror_is_recursively_byte_identical(self) -> None:
        canonical = {
            str(path.relative_to(SKILL)): path.read_bytes()
            for path in SKILL.rglob("*")
            if path.is_file()
        }
        mirror = {
            str(path.relative_to(SKILL_MIRROR)): path.read_bytes()
            for path in SKILL_MIRROR.rglob("*")
            if path.is_file()
        }
        self.assertEqual(mirror, canonical)


class _Aspect:
    def __init__(self, value: dict[str, object]) -> None:
        self.value = value

    def to_obj(self) -> dict[str, object]:
        return self.value


class _Entity:
    def __init__(self, info: dict[str, object]) -> None:
        self._aspects = {"documentInfo": _Aspect(info)}


class _Entities:
    def __init__(self, entity: _Entity) -> None:
        self.entity = entity

    def get(self, urn: str) -> _Entity:
        return self.entity


class _Client:
    def __init__(self, info: dict[str, object]) -> None:
        self.entities = _Entities(_Entity(info))


class ContextDocumentShapeContractTest(unittest.TestCase):
    def test_core_1_5_document_shape_and_malformed_shape(self) -> None:
        text = "Approved aggregate-only synthetic policy."
        info = {
            "title": "Synthetic policy",
            "contents": {"text": text},
            "status": {"state": "PUBLISHED"},
            "relatedAssets": [{"asset": "urn:li:dataset:(x)"}],
            "customProperties": {
                "reglineage_context_kind": "DATA_USE_POLICY",
                "reglineage_approval_status": "APPROVED",
                "reglineage_jurisdiction": "US-CA",
                "reglineage_effective_at": "2026-01-01T00:00:00+00:00",
                "reglineage_expires_at": "2027-01-01T00:00:00+00:00",
                "reglineage_artifact_hash": sha256_text(text),
            },
        }
        gateway = SDKCatalogDiscoveryGateway(client=_Client(info))
        snapshot = gateway.get_approved_context("urn:li:document:policy")
        self.assertEqual(snapshot.content_hash, sha256_text(text))
        self.assertEqual(snapshot.related_asset_urns, ("urn:li:dataset:(x)",))

        malformed = {**info, "contents": text}
        with self.assertRaisesRegex(ValueError, "read-back shape"):
            SDKCatalogDiscoveryGateway(client=_Client(malformed)).get_approved_context(
                "urn:li:document:policy"
            )


if __name__ == "__main__":
    unittest.main()
