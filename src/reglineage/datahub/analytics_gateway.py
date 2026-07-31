"""Capability-explicit DataHub boundary for field governance metadata."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from reglineage.analytics.models import DataUsePassport


@dataclass(frozen=True, slots=True)
class AnalyticsMetadataCapabilities:
    schema_fields: bool
    field_tags: bool
    field_glossary_terms: bool
    field_structured_properties: bool
    ownership: bool
    domain: bool
    lineage: bool
    quality_freshness: bool
    provenance: bool
    source: str

    @property
    def supports_policy_gate(self) -> bool:
        return all(
            (
                self.schema_fields,
                self.field_tags,
                self.field_glossary_terms,
                self.field_structured_properties,
                self.ownership,
                self.quality_freshness,
                self.provenance,
            )
        )


@runtime_checkable
class AnalyticsMetadataGateway(Protocol):
    def capabilities(self) -> AnalyticsMetadataCapabilities:
        ...

    def get_field_passport(
        self, asset_urn: str, field_path: str
    ) -> DataUsePassport | None:
        ...


class InMemoryAnalyticsMetadataGateway:
    def __init__(self, passports: tuple[DataUsePassport, ...]) -> None:
        self._passports = {
            (passport.asset_urn, passport.field_path): passport
            for passport in passports
        }

    def capabilities(self) -> AnalyticsMetadataCapabilities:
        return AnalyticsMetadataCapabilities(
            schema_fields=True,
            field_tags=True,
            field_glossary_terms=True,
            field_structured_properties=True,
            ownership=True,
            domain=True,
            lineage=True,
            quality_freshness=True,
            provenance=True,
            source="synthetic-fixture",
        )

    def get_field_passport(
        self, asset_urn: str, field_path: str
    ) -> DataUsePassport | None:
        return self._passports.get((asset_urn, field_path))


class UnverifiedLiveAnalyticsMetadataGateway:
    """Fail-closed placeholder until live field metadata reads are verified."""

    def capabilities(self) -> AnalyticsMetadataCapabilities:
        return AnalyticsMetadataCapabilities(
            schema_fields=False,
            field_tags=False,
            field_glossary_terms=False,
            field_structured_properties=False,
            ownership=True,
            domain=True,
            lineage=True,
            quality_freshness=False,
            provenance=False,
            source="live-datahub-unverified-field-boundary",
        )

    def get_field_passport(
        self, asset_urn: str, field_path: str
    ) -> DataUsePassport | None:
        return None
