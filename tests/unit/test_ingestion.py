from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path

from reglineage.config import PROJECT_ROOT, Settings
from reglineage.ingestion import (
    SourceIntegrityError,
    extract_7613_b_1,
    load_obligation,
    load_source_manifest,
    verify_source,
)
from reglineage.ingestion.pdf_evidence import extract_page_text


class PinnedSourceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.settings = Settings(project_root=PROJECT_ROOT)
        cls.manifest = load_source_manifest(
            PROJECT_ROOT / "fixtures/phase1a/cppa_source_manifest.json"
        )

    def test_source_manifest_and_pdf_validate(self) -> None:
        source_path = verify_source(self.manifest, self.settings)
        self.assertTrue(source_path.is_file())
        self.assertEqual(self.manifest.page_count, 16)
        self.assertEqual(self.manifest.effective_date, date(2026, 1, 1))

    def test_hash_mismatch_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "modified.pdf"
            source.write_bytes(b"not the pinned PDF")
            manifest = replace(self.manifest, local_path="modified.pdf")
            with self.assertRaises(SourceIntegrityError):
                verify_source(manifest, Settings(project_root=root))

    def test_exact_evidence_is_reproducible(self) -> None:
        source_path = verify_source(self.manifest, self.settings)
        evidence = extract_7613_b_1(self.manifest, source_path)
        page_text = extract_page_text(source_path, 11)
        self.assertEqual(evidence.page_number, 11)
        self.assertEqual(evidence.section, "11 CCR § 7613(b)(1)")
        self.assertEqual(
            page_text[evidence.start_offset : evidence.end_offset],
            evidence.quoted_text,
        )
        self.assertIn("Delete all consumer personal information", evidence.quoted_text)
        self.assertIn("(A) Notwithstanding paragraph (1)", evidence.quoted_text)
        self.assertIn("(B) Notwithstanding paragraph (1)", evidence.quoted_text)
        self.assertIn("(C) For purposes of this section", evidence.quoted_text)

    def test_fixed_obligation_references_evidence_and_qualifications(self) -> None:
        obligation = load_obligation(
            PROJECT_ROOT / "fixtures/phase1a/obligation_7613_b_1.json"
        )
        self.assertEqual(obligation.jurisdiction, "US-CA")
        self.assertEqual(obligation.effective_date, date(2026, 1, 1))
        self.assertEqual(obligation.modality, "must")
        self.assertEqual(
            obligation.source_evidence_ids,
            ("cppa_7613_b_1_page_11",),
        )
        self.assertEqual(len(obligation.qualifications), 3)


if __name__ == "__main__":
    unittest.main()
