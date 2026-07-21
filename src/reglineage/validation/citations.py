"""Exact, structured citation validation."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from reglineage.canonical import sha256_text
from reglineage.models import EvidenceSpan, SourceManifest


@dataclass(frozen=True, slots=True)
class CitationValidationResult:
    passed: bool
    failure_codes: tuple[str, ...]
    checked_fields: tuple[str, ...]


def normalize_quote(text: str) -> str:
    """Normalize Unicode and whitespace only; do not alter punctuation or case."""

    normalized = unicodedata.normalize("NFC", text)
    return re.sub(r"\s+", " ", normalized).strip()


def validate_citation(
    claimed: EvidenceSpan,
    expected: EvidenceSpan,
    manifest: SourceManifest,
    extracted_page_text: str,
) -> CitationValidationResult:
    failures: list[str] = []
    checked = (
        "source_id",
        "source_sha256",
        "page_number",
        "section",
        "quoted_text",
        "quote_sha256",
        "offsets",
        "extractor_version",
    )

    if claimed.source_id != manifest.source_id or claimed.source_id != expected.source_id:
        failures.append("SOURCE_ID_MISMATCH")
    if (
        claimed.source_sha256 != manifest.sha256
        or claimed.source_sha256 != expected.source_sha256
    ):
        failures.append("SOURCE_HASH_MISMATCH")
    if claimed.page_number != expected.page_number:
        failures.append("PAGE_MISMATCH")
    if claimed.section != expected.section:
        failures.append("SECTION_MISMATCH")
    if normalize_quote(claimed.quoted_text) != normalize_quote(expected.quoted_text):
        failures.append("QUOTE_MISMATCH")
    if claimed.quote_sha256 != sha256_text(claimed.quoted_text):
        failures.append("QUOTE_HASH_INVALID")
    if claimed.quote_sha256 != expected.quote_sha256:
        failures.append("QUOTE_HASH_MISMATCH")

    offsets_valid = (
        0 <= claimed.start_offset < claimed.end_offset <= len(extracted_page_text)
    )
    if not offsets_valid:
        failures.append("OFFSET_RANGE_INVALID")
    elif normalize_quote(
        extracted_page_text[claimed.start_offset : claimed.end_offset]
    ) != normalize_quote(claimed.quoted_text):
        failures.append("OFFSET_TEXT_MISMATCH")

    if not claimed.extractor_version.strip():
        failures.append("EXTRACTOR_VERSION_MISSING")

    return CitationValidationResult(
        passed=not failures,
        failure_codes=tuple(dict.fromkeys(failures)),
        checked_fields=checked,
    )
