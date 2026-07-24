"""Machine-readable candidate impacts without legal conclusions."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from reglineage.models.lineage import LineagePath


class CandidateStatus(StrEnum):
    MATCHED_DIRECT = "MATCHED_DIRECT"
    MATCHED_DOWNSTREAM = "MATCHED_DOWNSTREAM"
    CONTEXT_ONLY = "CONTEXT_ONLY"
    EXCLUDED = "EXCLUDED"
    UNKNOWN_REQUIRES_REVIEW = "UNKNOWN_REQUIRES_REVIEW"


@dataclass(frozen=True, slots=True)
class CandidateImpact:
    candidate_id: str
    obligation_id: str
    asset_urn: str
    impact_scope: str
    rule_hits: tuple[str, ...]
    unresolved_dimensions: tuple[str, ...]
    lineage_path: LineagePath | None
    evidence_ids: tuple[str, ...]
    status: CandidateStatus

    def __post_init__(self) -> None:
        if not self.candidate_id.strip() or not self.obligation_id.strip():
            raise ValueError("Candidate and obligation IDs are required")
        if not self.asset_urn.startswith("urn:li:"):
            raise ValueError("Candidate asset must be a DataHub URN")
        if not self.impact_scope.strip():
            raise ValueError("Candidate impact scope is required")
        if not self.evidence_ids:
            raise ValueError("Candidate impact requires source evidence")
