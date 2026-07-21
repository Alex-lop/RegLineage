"""Exact source evidence records."""

from __future__ import annotations

import re
from dataclasses import dataclass


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class EvidenceSpan:
    evidence_id: str
    source_id: str
    source_sha256: str
    page_number: int
    section: str
    start_offset: int
    end_offset: int
    quoted_text: str
    quote_sha256: str
    extraction_method: str
    extractor_version: str

    def __post_init__(self) -> None:
        if not all(
            value.strip()
            for value in (
                self.evidence_id,
                self.source_id,
                self.section,
                self.quoted_text,
                self.extraction_method,
                self.extractor_version,
            )
        ):
            raise ValueError("Evidence required fields cannot be blank")
        if not _SHA256.fullmatch(self.source_sha256):
            raise ValueError("Evidence source SHA-256 is invalid")
        if not _SHA256.fullmatch(self.quote_sha256):
            raise ValueError("Evidence quote SHA-256 is invalid")
        if self.page_number < 1:
            raise ValueError("Evidence page number must be positive")
        if self.start_offset < 0 or self.end_offset <= self.start_offset:
            raise ValueError("Evidence offsets must define a non-empty forward span")
