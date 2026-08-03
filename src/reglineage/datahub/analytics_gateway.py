"""Capability-explicit DataHub boundary for field governance metadata.

The policy engine consumes this narrow interface instead of SDK entities.  The live
adapter deliberately treats partially readable governance as missing: a field is
authorized only when its schema, classifications, asset governance, and every
RegLineage policy property can be normalized into one immutable passport.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, fields
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from reglineage.analytics.models import (
    DataUsePassport,
    PermissionCategory,
    ProcessingMode,
    with_canonical_hash,
)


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
    context_documents: bool = False
    document_search: bool = False
    field_property_mode: str = "unavailable"
    field_jsonprops_compat: bool = False

    @property
    def supports_policy_gate(self) -> bool:
        return all(
            (
                self.schema_fields,
                self.field_tags,
                self.field_glossary_terms,
                (self.field_structured_properties or self.field_jsonprops_compat),
                self.ownership,
                self.domain,
                self.quality_freshness,
                self.provenance,
            )
        )


@runtime_checkable
class AnalyticsMetadataGateway(Protocol):
    def capabilities(self) -> AnalyticsMetadataCapabilities: ...

    def get_field_passport(
        self, asset_urn: str, field_path: str
    ) -> DataUsePassport | None: ...


class InMemoryAnalyticsMetadataGateway:
    def __init__(self, passports: tuple[DataUsePassport, ...]) -> None:
        self._passports = {
            (passport.asset_urn, passport.field_path): passport
            for passport in passports
        }
        self._baseline = dict(self._passports)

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
            context_documents=True,
            document_search=True,
            field_property_mode="fixture",
            field_jsonprops_compat=False,
        )

    def get_field_passport(
        self, asset_urn: str, field_path: str
    ) -> DataUsePassport | None:
        return self._passports.get((asset_urn, field_path))

    def set_processing_modes(
        self,
        asset_urn: str,
        field_path: str,
        modes: tuple[ProcessingMode, ...],
    ) -> DataUsePassport:
        """Apply a reversible synthetic governance change for the demo challenge."""
        current = self._passports.get((asset_urn, field_path))
        if current is None:
            raise KeyError(f"Unknown governed field: {asset_urn}#{field_path}")
        values = {
            item.name: getattr(current, item.name)
            for item in fields(current)
            if item.name != "metadata_snapshot_hash"
        }
        values["allowed_processing_modes"] = modes
        values["metadata_source"] = "synthetic-governance-drift"
        changed = with_canonical_hash(DataUsePassport, **values)
        self._passports[(asset_urn, field_path)] = changed
        return changed

    def reset_demo_governance(self) -> None:
        self._passports = dict(self._baseline)


class SDKAnalyticsMetadataGateway:
    """Read normalized field passports from the pinned DataHub SDK.

    DataHub Core 1.5 installations differ in whether structured properties on a
    schema-field URN are returned through the experimental SDK.  Structured
    properties are preferred.  If none are exposed, the adapter reads the
    namespaced ``reglineage`` object in ``SchemaField.jsonProps``.  It never mixes
    a partial structured-property result with jsonProps.
    """

    _REQUIRED = frozenset(
        {
            "data_category",
            "sensitivity",
            "permitted_purposes",
            "prohibited_purposes",
            "allowed_processing_modes",
            "required_permissions",
            "jurisdictions",
            "retention_expires_at",
            "quality_score",
            "freshness_observed_at",
            "allowed_join_targets",
            "required_reviewers",
            "provenance",
            "source_system",
        }
    )

    def __init__(
        self,
        server: str | None = None,
        token: str | None = None,
        *,
        client: Any | None = None,
    ) -> None:
        if client is None:
            if not server:
                raise ValueError("A DataHub server or injected SDK client is required")
            from datahub.sdk import DataHubClient

            client = DataHubClient(server=server, token=token)
            client.test_connection()
        self._client = client
        self._observed_mode = "live-datahub-jsonprops-compat"

    def capabilities(self) -> AnalyticsMetadataCapabilities:
        return AnalyticsMetadataCapabilities(
            schema_fields=True,
            field_tags=True,
            field_glossary_terms=True,
            field_structured_properties=(
                self._observed_mode == "live-datahub-structured-properties"
            ),
            ownership=True,
            domain=True,
            lineage=True,
            quality_freshness=True,
            provenance=True,
            source=self._observed_mode,
            context_documents=True,
            document_search=True,
            field_property_mode=self._observed_mode,
            field_jsonprops_compat=(
                self._observed_mode == "live-datahub-jsonprops-compat"
            ),
        )

    @staticmethod
    def _aspect(entity: Any, name: str) -> dict[str, Any]:
        if entity is None:
            return {}
        aspects = (
            getattr(entity, "_aspects", None)
            or getattr(entity, "aspects", None)
            or (entity.get("aspects", {}) if isinstance(entity, dict) else {})
        )
        aspect = aspects.get(name) if isinstance(aspects, dict) else None
        if aspect is None:
            return {}
        value = aspect.to_obj() if hasattr(aspect, "to_obj") else aspect
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _associations(
        aspect: dict[str, Any], list_key: str, urn_key: str
    ) -> tuple[str, ...]:
        values: list[str] = []
        for item in aspect.get(list_key, []) or []:
            if isinstance(item, dict) and item.get(urn_key):
                values.append(str(item[urn_key]))
        return tuple(sorted(set(values)))

    @staticmethod
    def _classification(urn: str) -> str:
        value = urn.rsplit(":", 1)[-1]
        for prefix in ("reglineage_probe_", "reglineage_"):
            if value.startswith(prefix):
                value = value[len(prefix) :]
        return value

    @staticmethod
    def _property_name(urn: str) -> str:
        value = urn.rsplit(":", 1)[-1]
        for prefix in ("reglineage_probe_", "reglineage.", "reglineage_"):
            if value.startswith(prefix):
                return value[len(prefix) :]
        return value

    @staticmethod
    def _unwrap(value: Any) -> Any:
        if isinstance(value, dict):
            for key in ("string", "double", "long", "boolean"):
                if key in value:
                    return value[key]
        return value

    def _structured_values(self, entity: Any) -> dict[str, Any]:
        aspect = self._aspect(entity, "structuredProperties")
        result: dict[str, Any] = {}
        for assignment in aspect.get("properties", []) or []:
            if not isinstance(assignment, dict) or not assignment.get("propertyUrn"):
                continue
            raw_urn = str(assignment["propertyUrn"])
            tail = raw_urn.rsplit(":", 1)[-1]
            if not tail.startswith(("reglineage_probe_", "reglineage.", "reglineage_")):
                continue
            values = [self._unwrap(item) for item in assignment.get("values", [])]
            name = self._property_name(raw_urn)
            if name not in self._REQUIRED:
                continue
            result[name] = values[0] if len(values) == 1 else values
        return result

    @staticmethod
    def _strings(value: Any, *, allow_empty: bool = False) -> tuple[str, ...]:
        if not isinstance(value, (list, tuple)):
            raise ValueError("Expected an array of strings")
        normalized = tuple(sorted(set(str(item).strip() for item in value)))
        if any(not item for item in normalized) or (not allow_empty and not normalized):
            raise ValueError("Expected non-empty strings")
        return normalized

    @staticmethod
    def _datetime(value: Any) -> datetime:
        if not isinstance(value, str):
            raise ValueError("Expected an ISO-8601 timestamp")
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("Governance timestamp must be timezone-aware")
        return parsed

    def get_field_passport(
        self, asset_urn: str, field_path: str
    ) -> DataUsePassport | None:
        try:
            dataset = self._client.entities.get(asset_urn)
            if dataset is None:
                return None
            schema = self._aspect(dataset, "schemaMetadata")
            matches = [
                item
                for item in schema.get("fields", []) or []
                if isinstance(item, dict) and item.get("fieldPath") == field_path
            ]
            if len(matches) != 1:
                return None
            schema_field = matches[0]
            native_type = str(schema_field.get("nativeDataType") or "").strip()
            if not native_type:
                return None

            ownership = self._aspect(dataset, "ownership")
            owners = tuple(
                sorted(
                    str(item["owner"])
                    for item in ownership.get("owners", []) or []
                    if isinstance(item, dict) and item.get("owner")
                )
            )
            domains = tuple(
                sorted(
                    str(item)
                    for item in self._aspect(dataset, "domains").get("domains", [])
                    or []
                    if item
                )
            )

            field_urn = f"urn:li:schemaField:({asset_urn},{field_path})"
            try:
                field_entity = self._client.entities.get(field_urn)
            except Exception:
                field_entity = None
            tags = set(
                self._associations(schema_field.get("globalTags") or {}, "tags", "tag")
            )
            tags.update(
                self._associations(
                    self._aspect(field_entity, "globalTags"), "tags", "tag"
                )
            )
            terms = set(
                self._associations(
                    schema_field.get("glossaryTerms") or {}, "terms", "urn"
                )
            )
            terms.update(
                self._associations(
                    self._aspect(field_entity, "glossaryTerms"), "terms", "urn"
                )
            )
            classifications = tuple(
                sorted({self._classification(value) for value in (*tags, *terms)})
            )
            if (
                not owners
                or not domains
                or not tags
                or not terms
                or not classifications
            ):
                return None

            values = self._structured_values(field_entity)
            if values:
                if not self._REQUIRED.issubset(values):
                    return None
                self._observed_mode = "live-datahub-structured-properties"
                metadata_source = "datahub-field-governance:reglineage-v1"
            else:
                raw_json = schema_field.get("jsonProps")
                parsed = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
                if not isinstance(parsed, dict) or not isinstance(
                    parsed.get("reglineage"), dict
                ):
                    return None
                values = parsed["reglineage"]
                if set(values) != self._REQUIRED:
                    return None
                self._observed_mode = "live-datahub-jsonprops-compat"
                metadata_source = "datahub-field-governance:reglineage-v1"

            quality = values["quality_score"]
            if isinstance(quality, bool) or not isinstance(quality, (int, float)):
                return None
            return with_canonical_hash(
                DataUsePassport,
                passport_id=f"{asset_urn}#{field_path}",
                asset_urn=asset_urn,
                field_path=field_path,
                data_category=str(values["data_category"]).strip(),
                source_system=str(values["source_system"]).strip(),
                schema_field_type=native_type,
                provenance=self._strings(values["provenance"]),
                owners=owners,
                domains=domains,
                classifications=classifications,
                sensitivity=str(values["sensitivity"]).strip(),
                permitted_purposes=self._strings(values["permitted_purposes"]),
                prohibited_purposes=self._strings(values["prohibited_purposes"]),
                allowed_processing_modes=tuple(
                    ProcessingMode(item)
                    for item in self._strings(values["allowed_processing_modes"])
                ),
                required_permissions=tuple(
                    PermissionCategory(item)
                    for item in self._strings(values["required_permissions"])
                ),
                jurisdictions=self._strings(values["jurisdictions"]),
                retention_expires_at=self._datetime(values["retention_expires_at"]),
                quality_score=float(quality),
                freshness_observed_at=self._datetime(values["freshness_observed_at"]),
                required_reviewers=self._strings(
                    values["required_reviewers"], allow_empty=True
                ),
                allowed_join_targets=self._strings(
                    values["allowed_join_targets"], allow_empty=True
                ),
                metadata_source=metadata_source,
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return None


class UnverifiedLiveAnalyticsMetadataGateway:
    """Fail-closed boundary retained for deployments that have not run the probe."""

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
