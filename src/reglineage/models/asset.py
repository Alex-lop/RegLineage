"""Immutable snapshots of governed DataHub assets."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Any, Mapping


def _freeze_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType(
            {str(key): _freeze_value(item) for key, item in value.items()}
        )
    if isinstance(value, list):
        return tuple(_freeze_value(item) for item in value)
    if isinstance(value, set):
        return frozenset(_freeze_value(item) for item in value)
    return value


@dataclass(frozen=True, slots=True)
class AssetSnapshot:
    urn: str
    asset_type: str
    name: str
    owners: tuple[str, ...]
    domains: tuple[str, ...]
    glossary_terms: tuple[str, ...]
    structured_properties: Mapping[str, Any]
    snapshot_time: datetime

    def __post_init__(self) -> None:
        if not self.urn.startswith("urn:li:"):
            raise ValueError("Asset URN must be a DataHub URN")
        if not self.asset_type.strip() or not self.name.strip():
            raise ValueError("Asset type and name are required")
        if self.snapshot_time.tzinfo is None or self.snapshot_time.utcoffset() is None:
            raise ValueError("Asset snapshot time must be timezone-aware")
        object.__setattr__(
            self,
            "structured_properties",
            _freeze_value(self.structured_properties),
        )
