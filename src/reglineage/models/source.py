"""Version-pinned source metadata."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class SourceManifest:
    source_id: str
    title: str
    publisher: str
    source_uri: str
    jurisdiction: str
    legislative_status: str
    effective_date: date
    local_path: str
    sha256: str
    page_count: int
    schema_version: str

    def __post_init__(self) -> None:
        required = (
            self.source_id,
            self.title,
            self.publisher,
            self.source_uri,
            self.jurisdiction,
            self.legislative_status,
            self.local_path,
            self.schema_version,
        )
        if not all(value.strip() for value in required):
            raise ValueError("Source manifest required fields cannot be blank")
        if not _SHA256.fullmatch(self.sha256):
            raise ValueError("Source SHA-256 must be 64 lowercase hexadecimal characters")
        if self.page_count < 1:
            raise ValueError("Source page count must be positive")
