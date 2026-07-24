from __future__ import annotations

import json
import unittest
from dataclasses import replace
from datetime import datetime, timezone

from reglineage.canonical import canonical_sha256, sha256_text
from reglineage.config import PROJECT_ROOT, Settings
from reglineage.datahub.gateway import InMemoryDataHubGateway
from reglineage.datahub.seed import (
    CUSTOMER_EVENTS_URN,
    CUSTOMER_FEATURES_URN,
    JOB_URN,
    MLMODEL_URN,
)
from reglineage.ingestion import extract_7613_b_1, load_source_manifest, verify_source
from reglineage.ingestion.pdf_evidence import extract_page_text
from reglineage.models import LineageEdge, LineagePath
from reglineage.validation import validate_citation, validate_graph_path


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def path(urns: tuple[str, ...], edges: tuple[LineageEdge, ...], depth: int) -> LineagePath:
    return LineagePath(
        ordered_urns=urns,
        ordered_edges=edges,
        start_urn=urns[0],
        end_urn=urns[-1],
        max_depth_used=depth,
        snapshot_time=NOW,
        snapshot_fingerprint=canonical_sha256(
            {
                "urns": urns,
                "edges": [
                    {
                        "upstream": edge.upstream_urn,
                        "downstream": edge.downstream_urn,
                        "relationship_type": edge.relationship_type,
                        "source": edge.source,
                    }
                    for edge in edges
                ],
            }
        ),
    )


class CitationValidationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = load_source_manifest(
            PROJECT_ROOT / "fixtures/phase1a/cppa_source_manifest.json"
        )
        source_path = verify_source(
            cls.manifest,
            Settings(project_root=PROJECT_ROOT),
        )
        cls.evidence = extract_7613_b_1(cls.manifest, source_path)
        cls.page_text = extract_page_text(source_path, 11)

    def test_exact_citation_passes(self) -> None:
        result = validate_citation(
            self.evidence,
            self.evidence,
            self.manifest,
            self.page_text,
        )
        self.assertTrue(result.passed)
        self.assertEqual(result.failure_codes, ())

    def test_wrong_page_fixture_is_rejected(self) -> None:
        fixture = json.loads(
            (
                PROJECT_ROOT / "tests/fixtures/wrong_page_citation.json"
            ).read_text(encoding="utf-8")
        )
        claimed = replace(
            self.evidence,
            page_number=fixture["claimed_page_number"],
        )
        result = validate_citation(
            claimed,
            self.evidence,
            self.manifest,
            self.page_text,
        )
        self.assertFalse(result.passed)
        self.assertIn(fixture["expected_failure_code"], result.failure_codes)

    def test_modified_quote_is_rejected(self) -> None:
        modified = self.evidence.quoted_text.replace("Delete all", "Delete some", 1)
        claimed = replace(
            self.evidence,
            quoted_text=modified,
            quote_sha256=sha256_text(modified),
        )
        result = validate_citation(
            claimed,
            self.evidence,
            self.manifest,
            self.page_text,
        )
        self.assertFalse(result.passed)
        self.assertIn("QUOTE_MISMATCH", result.failure_codes)
        self.assertIn("OFFSET_TEXT_MISMATCH", result.failure_codes)


class GraphPathValidationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.first = LineageEdge(
            CUSTOMER_EVENTS_URN,
            JOB_URN,
            "DATASET_TO_DATAJOB",
            "fake",
            NOW,
        )
        self.second = LineageEdge(
            JOB_URN,
            CUSTOMER_FEATURES_URN,
            "DATAJOB_TO_DATASET",
            "fake",
            NOW,
        )
        self.gateway = InMemoryDataHubGateway(
            edges=[self.first, self.second],
            snapshot_time=NOW,
        )

    def test_continuous_recorded_path_passes(self) -> None:
        claimed = path(
            (CUSTOMER_EVENTS_URN, JOB_URN, CUSTOMER_FEATURES_URN),
            (self.first, self.second),
            2,
        )
        result = validate_graph_path(claimed, self.gateway, max_depth=2)
        self.assertTrue(result.passed)
        self.assertEqual(result.coverage, "VERIFIED")

    def test_dataset_shortcut_is_rejected(self) -> None:
        shortcut_edge = LineageEdge(
            CUSTOMER_EVENTS_URN,
            CUSTOMER_FEATURES_URN,
            "DATASET_TO_DATASET",
            "claimed",
            NOW,
        )
        claimed = path(
            (CUSTOMER_EVENTS_URN, CUSTOMER_FEATURES_URN),
            (shortcut_edge,),
            2,
        )
        result = validate_graph_path(claimed, self.gateway, max_depth=2)
        self.assertFalse(result.passed)
        self.assertIn("EDGE_NOT_FOUND", result.failure_codes)
        self.assertIn("SHORTCUT_INFERRED", result.failure_codes)

    def test_fabricated_model_shortcut_returns_unknown_coverage(self) -> None:
        fixture = json.loads(
            (
                PROJECT_ROOT / "tests/fixtures/fabricated_shortcut.json"
            ).read_text(encoding="utf-8")
        )
        edge = LineageEdge(
            fixture["start_urn"],
            fixture["end_urn"],
            "DATASET_TO_MLMODEL",
            "claimed",
            NOW,
        )
        claimed = path(tuple(fixture["ordered_urns"]), (edge,), 2)
        result = validate_graph_path(claimed, self.gateway, max_depth=2)
        self.assertFalse(result.passed)
        self.assertEqual(result.coverage, "UNKNOWN")
        self.assertIn(fixture["expected_failure_code"], result.failure_codes)

    def test_discontinuous_edge_is_rejected(self) -> None:
        claimed = path(
            (CUSTOMER_EVENTS_URN, JOB_URN, CUSTOMER_FEATURES_URN),
            (
                self.first,
                LineageEdge(
                    CUSTOMER_EVENTS_URN,
                    CUSTOMER_FEATURES_URN,
                    "DATASET_TO_DATASET",
                    "claimed",
                    NOW,
                ),
            ),
            2,
        )
        result = validate_graph_path(claimed, self.gateway, max_depth=2)
        self.assertFalse(result.passed)
        self.assertIn("DISCONTINUOUS_EDGE", result.failure_codes)


if __name__ == "__main__":
    unittest.main()
