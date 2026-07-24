"""Recorded DataHub lineage edges and ordered paths."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class LineageEdge:
    upstream_urn: str
    downstream_urn: str
    relationship_type: str
    source: str
    observed_at: datetime

    def __post_init__(self) -> None:
        if not self.upstream_urn.startswith("urn:li:"):
            raise ValueError("Lineage upstream must be a DataHub URN")
        if not self.downstream_urn.startswith("urn:li:"):
            raise ValueError("Lineage downstream must be a DataHub URN")
        if self.upstream_urn == self.downstream_urn:
            raise ValueError("Lineage self-edges are not allowed")
        if not self.relationship_type.strip() or not self.source.strip():
            raise ValueError("Lineage relationship type and source are required")
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("Lineage observation time must be timezone-aware")


@dataclass(frozen=True, slots=True)
class LineagePath:
    ordered_urns: tuple[str, ...]
    ordered_edges: tuple[LineageEdge, ...]
    start_urn: str
    end_urn: str
    max_depth_used: int
    snapshot_time: datetime
    snapshot_fingerprint: str

    def __post_init__(self) -> None:
        if not self.ordered_urns:
            raise ValueError("Lineage path must contain at least one URN")
        if self.max_depth_used < 0:
            raise ValueError("Maximum depth cannot be negative")
        if self.snapshot_time.tzinfo is None or self.snapshot_time.utcoffset() is None:
            raise ValueError("Lineage snapshot time must be timezone-aware")
        if not self.snapshot_fingerprint.strip():
            raise ValueError("Lineage snapshot fingerprint is required")
