"""Fixed, non-OCR extraction for the § 7613(b)(1) benchmark."""

from __future__ import annotations

from pathlib import Path

import pypdf
from pypdf import PdfReader

from reglineage.canonical import sha256_bytes, sha256_text
from reglineage.models import EvidenceSpan, SourceManifest


EXTRACTION_METHOD = "pypdf.extract_text.normalized_lines/1"
EVIDENCE_ID = "cppa_7613_b_1_page_11"
SECTION = "11 CCR § 7613(b)(1)"
PAGE_NUMBER = 11
_START = "(1)  Delete all consumer personal information"
_END = "\n(c)  For deletion requests"


def normalize_extracted_page(text: str) -> str:
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def extract_page_text(source_path: Path, page_number: int) -> str:
    reader = PdfReader(source_path)
    if page_number < 1 or page_number > len(reader.pages):
        raise ValueError(f"Page {page_number} is outside the stored PDF")
    extracted = reader.pages[page_number - 1].extract_text()
    if not extracted:
        raise ValueError(f"No text layer found on stored page {page_number}")
    return normalize_extracted_page(extracted)


def extract_7613_b_1(
    manifest: SourceManifest,
    source_path: Path,
) -> EvidenceSpan:
    actual_hash = sha256_bytes(source_path.read_bytes())
    if actual_hash != manifest.sha256:
        raise ValueError("Source hash changed before evidence extraction")

    page_text = extract_page_text(source_path, PAGE_NUMBER)
    start_offset = page_text.find(_START)
    if start_offset < 0:
        raise ValueError(f"Expected § 7613(b)(1) start marker not found on page {PAGE_NUMBER}")
    end_offset = page_text.find(_END, start_offset)
    if end_offset < 0:
        raise ValueError(f"Expected § 7613(b)(1) end marker not found on page {PAGE_NUMBER}")

    quoted_text = page_text[start_offset:end_offset]
    return EvidenceSpan(
        evidence_id=EVIDENCE_ID,
        source_id=manifest.source_id,
        source_sha256=manifest.sha256,
        page_number=PAGE_NUMBER,
        section=SECTION,
        start_offset=start_offset,
        end_offset=end_offset,
        quoted_text=quoted_text,
        quote_sha256=sha256_text(quoted_text),
        extraction_method=EXTRACTION_METHOD,
        extractor_version=f"pypdf/{pypdf.__version__}",
    )
