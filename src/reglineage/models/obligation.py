"""Normalized, evidence-bound regulatory obligations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


ALLOWED_MODALITIES = frozenset({"must", "must_not", "may", "should"})


@dataclass(frozen=True, slots=True)
class RegulatoryObligation:
    obligation_id: str
    subject: str
    action: str
    object: str
    included_scope: tuple[str, ...]
    trigger: str
    jurisdiction: str
    effective_date: date
    modality: str
    qualifications: tuple[str, ...]
    source_evidence_ids: tuple[str, ...]
    schema_version: str

    def __post_init__(self) -> None:
        required = (
            self.obligation_id,
            self.subject,
            self.action,
            self.object,
            self.trigger,
            self.jurisdiction,
            self.modality,
            self.schema_version,
        )
        if not all(value.strip() for value in required):
            raise ValueError("Obligation required fields cannot be blank")
        if self.modality not in ALLOWED_MODALITIES:
            raise ValueError(f"Unsupported obligation modality: {self.modality}")
        if not self.included_scope:
            raise ValueError("Obligation must preserve at least one included-scope value")
        if not self.qualifications:
            raise ValueError("Obligation qualifications cannot be omitted")
        if not self.source_evidence_ids:
            raise ValueError("Obligation requires at least one evidence reference")
