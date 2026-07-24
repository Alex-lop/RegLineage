"""Load and fail-closed validation of checked-in Phase 1A fixtures."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from reglineage.canonical import sha256_bytes
from reglineage.config import Settings
from reglineage.models import RegulatoryObligation, SourceManifest


class SourceIntegrityError(RuntimeError):
    """Raised when pinned source bytes or metadata do not match the manifest."""


_SOURCE_FIELDS = {
    "source_id",
    "title",
    "publisher",
    "source_uri",
    "jurisdiction",
    "legislative_status",
    "effective_date",
    "local_path",
    "sha256",
    "page_count",
    "schema_version",
}

_OBLIGATION_FIELDS = {
    "obligation_id",
    "subject",
    "action",
    "object",
    "included_scope",
    "trigger",
    "jurisdiction",
    "effective_date",
    "modality",
    "qualifications",
    "source_evidence_ids",
    "schema_version",
}


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Fixture must contain a JSON object: {path}")
    return data


def _require_exact_fields(data: dict[str, Any], expected: set[str], label: str) -> None:
    missing = expected - data.keys()
    unexpected = data.keys() - expected
    if missing or unexpected:
        raise ValueError(
            f"{label} fields differ; missing={sorted(missing)}, "
            f"unexpected={sorted(unexpected)}"
        )


def load_source_manifest(path: Path) -> SourceManifest:
    data = _load_json(path)
    _require_exact_fields(data, _SOURCE_FIELDS, "Source manifest")
    return SourceManifest(
        **{**data, "effective_date": date.fromisoformat(data["effective_date"])}
    )


def verify_source(manifest: SourceManifest, settings: Settings) -> Path:
    source_path = settings.resolve_project_path(manifest.local_path)
    if not source_path.is_file():
        raise SourceIntegrityError(f"Pinned source does not exist: {source_path}")
    actual_hash = sha256_bytes(source_path.read_bytes())
    if actual_hash != manifest.sha256:
        raise SourceIntegrityError(
            f"Source hash mismatch for {manifest.source_id}: "
            f"expected {manifest.sha256}, got {actual_hash}"
        )
    reader = PdfReader(source_path)
    actual_pages = len(reader.pages)
    if actual_pages != manifest.page_count:
        raise SourceIntegrityError(
            f"Source page-count mismatch for {manifest.source_id}: "
            f"expected {manifest.page_count}, got {actual_pages}"
        )
    return source_path


def load_obligation(path: Path) -> RegulatoryObligation:
    data = _load_json(path)
    _require_exact_fields(data, _OBLIGATION_FIELDS, "Obligation")
    return RegulatoryObligation(
        obligation_id=data["obligation_id"],
        subject=data["subject"],
        action=data["action"],
        object=data["object"],
        included_scope=tuple(data["included_scope"]),
        trigger=data["trigger"],
        jurisdiction=data["jurisdiction"],
        effective_date=date.fromisoformat(data["effective_date"]),
        modality=data["modality"],
        qualifications=tuple(data["qualifications"]),
        source_evidence_ids=tuple(data["source_evidence_ids"]),
        schema_version=data["schema_version"],
    )
