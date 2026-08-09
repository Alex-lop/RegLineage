"""Capability-explicit DataHub boundary for field governance metadata.

The policy engine consumes this narrow interface instead of SDK entities.  The live
adapter deliberately treats partially readable governance as missing: a field is
authorized only when its schema, classifications, asset governance, and every
RegLineage policy property can be normalized into one immutable passport.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable

from reglineage.analytics.models import (
    CAPABILITY_ORDER,
    CAPABILITY_PROPERTY_KEYS,
    CapabilityDecision,
    DataUsePassport,
    PermissionCategory,
    ProcessingMode,
    capability_property_name,
    with_canonical_hash,
)
from reglineage.canonical import canonical_sha256


def _field_aspect_types() -> dict[str, Any]:
    """Aspect classes read from a schemaField entity, resolved lazily."""
    from datahub.metadata.schema_classes import (
        GlobalTagsClass,
        GlossaryTermsClass,
        StructuredPropertiesClass,
    )

    return {
        "structuredProperties": StructuredPropertiesClass,
        "globalTags": GlobalTagsClass,
        "glossaryTerms": GlossaryTermsClass,
    }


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

    def reset_demo_governance(
        self, asset_urn: str | None = None, field_path: str | None = None
    ) -> None:
        if asset_urn is None and field_path is None:
            self._passports = dict(self._baseline)
            return
        if asset_urn is None or field_path is None:
            raise ValueError("Both asset_urn and field_path are required")
        key = (asset_urn, field_path)
        if key not in self._baseline:
            raise KeyError(f"Unknown governed field: {asset_urn}#{field_path}")
        self._passports[key] = self._baseline[key]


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
            "allowed_join_targets",
            "required_reviewers",
            "provenance",
            "source_system",
        }
    )
    # The five capability grants. Required on the structured-property path so
    # DataHub is the authority for them; optional on the jsonProps compatibility
    # path, which predates them.
    _CAPABILITY_KEYS = frozenset(CAPABILITY_PROPERTY_KEYS)
    _READABLE = _REQUIRED | _CAPABILITY_KEYS
    # Empty is a meaningful value for these, and DataHub stores no empty
    # assignment, so their absence means "none" rather than "unreadable".
    _OPTIONAL_EMPTY = frozenset({"required_reviewers", "allowed_join_targets"})
    # Multi-valued properties stay lists even when they hold a single value.
    _MULTI_VALUED = frozenset(
        {
            "permitted_purposes",
            "prohibited_purposes",
            "allowed_processing_modes",
            "required_permissions",
            "jurisdictions",
            "allowed_join_targets",
            "required_reviewers",
            "provenance",
        }
    )

    def __init__(
        self,
        server: str | None = None,
        token: str | None = None,
        *,
        client: Any | None = None,
        graph: Any | None = None,
    ) -> None:
        if client is None:
            if not server:
                raise ValueError("A DataHub server or injected SDK client is required")
            from datahub.sdk import DataHubClient

            client = DataHubClient(server=server, token=token)
            client.test_connection()
        self._client = client
        self._graph = graph or getattr(client, "_graph", None)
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
            quality_freshness=self._graph is not None,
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

    def _field_aspects(self, field_urn: str) -> dict[str, Any] | None:
        """Read a schemaField's aspects through the graph client.

        ``entities.get`` raises ``Entity type schemaField is not yet supported``
        on the pinned SDK, which is why field-level structured properties looked
        unavailable.  The graph client reads the same aspects directly.
        """

        graph = getattr(self._client, "_graph", None)
        if graph is None or not hasattr(graph, "get_aspect"):
            return None
        aspects: dict[str, Any] = {}
        for name, aspect_type in _field_aspect_types().items():
            try:
                aspect = graph.get_aspect(entity_urn=field_urn, aspect_type=aspect_type)
            except Exception:
                continue
            if aspect is not None:
                aspects[name] = aspect
        return {"aspects": aspects} if aspects else None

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
            if name not in self._READABLE:
                continue
            if name in self._MULTI_VALUED:
                result[name] = values
            else:
                result[name] = values[0] if len(values) == 1 else values
        return result

    @staticmethod
    def _capability_grants(values: dict[str, Any]) -> tuple[tuple[str, str], ...]:
        """Read the capability ceiling DataHub holds for this field.

        An unreadable or unknown decision becomes DENY rather than being
        skipped, so a malformed catalog value narrows what the agent may do
        instead of silently widening it.
        """
        grants: list[tuple[str, str]] = []
        for capability in CAPABILITY_ORDER:
            key = capability_property_name(capability)
            if key not in values:
                continue
            raw = values[key]
            if isinstance(raw, (list, tuple)):
                raw = raw[0] if len(raw) == 1 else None
            decision = str(raw).strip() if isinstance(raw, str) else ""
            if decision not in {item.value for item in CapabilityDecision}:
                decision = CapabilityDecision.DENY.value
            grants.append((capability.value, decision))
        return tuple(grants)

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

    def _field_profile(
        self, asset_urn: str, field_path: str
    ) -> tuple[float, datetime, dict[str, Any]] | None:
        if self._graph is None:
            return None
        from datahub.metadata.schema_classes import DatasetProfileClass

        try:
            profile = self._graph.get_latest_timeseries_value(
                asset_urn, DatasetProfileClass, {}
            )
        except Exception:
            return None
        if profile is None:
            return None
        value = profile.to_obj() if hasattr(profile, "to_obj") else profile
        if not isinstance(value, dict):
            return None
        timestamp = value.get("timestampMillis")
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
            return None
        matches = [
            item
            for item in value.get("fieldProfiles", []) or []
            if isinstance(item, dict) and item.get("fieldPath") == field_path
        ]
        if len(matches) != 1:
            return None
        field_profile = matches[0]
        proportion = field_profile.get("nullProportion")
        if (
            isinstance(proportion, bool)
            or not isinstance(proportion, (int, float))
            or not 0.0 <= float(proportion) <= 1.0
        ):
            return None
        observed_at = datetime.fromtimestamp(float(timestamp) / 1000, timezone.utc)
        evidence = {
            "timestampMillis": int(timestamp),
            "messageId": str(value.get("messageId") or ""),
            "rowCount": value.get("rowCount"),
            "columnCount": value.get("columnCount"),
            "fieldProfile": {
                "fieldPath": field_path,
                "nullCount": field_profile.get("nullCount"),
                "nullProportion": float(proportion),
            },
        }
        return 1.0 - float(proportion), observed_at, evidence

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
            field_entity = self._field_aspects(field_urn)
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
                # DataHub stores no empty assignment, so absence here means the
                # owner listed nothing rather than that the read failed.
                for key in self._OPTIONAL_EMPTY:
                    values.setdefault(key, [])
                if not self._READABLE.issubset(values):
                    return None
                self._observed_mode = "live-datahub-structured-properties"
            else:
                raw_json = schema_field.get("jsonProps")
                parsed = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
                if not isinstance(parsed, dict) or not isinstance(
                    parsed.get("reglineage"), dict
                ):
                    return None
                values = parsed["reglineage"]
                if set(values) - self._CAPABILITY_KEYS != self._REQUIRED:
                    return None
                self._observed_mode = "live-datahub-jsonprops-compat"

            profile = self._field_profile(asset_urn, field_path)
            if profile is None:
                return None
            quality, freshness, profile_evidence = profile
            provenance = self._strings(values["provenance"])
            permitted = self._strings(values["permitted_purposes"])
            prohibited = self._strings(values["prohibited_purposes"])
            modes = tuple(
                ProcessingMode(item)
                for item in self._strings(values["allowed_processing_modes"])
            )
            permissions = tuple(
                PermissionCategory(item)
                for item in self._strings(values["required_permissions"])
            )
            jurisdictions = self._strings(values["jurisdictions"])
            retention = self._datetime(values["retention_expires_at"])
            reviewers = self._strings(values["required_reviewers"], allow_empty=True)
            join_targets = self._strings(
                values["allowed_join_targets"], allow_empty=True
            )
            capability_grants = self._capability_grants(values)
            policy_evidence = {
                "data_category": str(values["data_category"]).strip(),
                "source_system": str(values["source_system"]).strip(),
                "sensitivity": str(values["sensitivity"]).strip(),
                "provenance": provenance,
                "permitted_purposes": permitted,
                "prohibited_purposes": prohibited,
                "allowed_processing_modes": tuple(item.value for item in modes),
                "required_permissions": tuple(item.value for item in permissions),
                "jurisdictions": jurisdictions,
                "retention_expires_at": retention,
                "required_reviewers": reviewers,
                "allowed_join_targets": join_targets,
                "capability_grants": capability_grants,
            }
            aspect_fingerprints = (
                (
                    "schemaMetadata",
                    canonical_sha256(
                        {"fieldPath": field_path, "nativeDataType": native_type}
                    ),
                ),
                ("ownership", canonical_sha256(owners)),
                ("domains", canonical_sha256(domains)),
                (
                    "classification",
                    canonical_sha256(
                        {
                            "tags": tuple(sorted(tags)),
                            "terms": tuple(sorted(terms)),
                            "classifications": classifications,
                        }
                    ),
                ),
                ("policyProperties", canonical_sha256(policy_evidence)),
                ("datasetProfile", canonical_sha256(profile_evidence)),
            )
            return with_canonical_hash(
                DataUsePassport,
                passport_id=f"{asset_urn}#{field_path}",
                asset_urn=asset_urn,
                field_path=field_path,
                data_category=str(values["data_category"]).strip(),
                source_system=str(values["source_system"]).strip(),
                schema_field_type=native_type,
                provenance=provenance,
                owners=owners,
                domains=domains,
                classifications=classifications,
                sensitivity=str(values["sensitivity"]).strip(),
                permitted_purposes=permitted,
                prohibited_purposes=prohibited,
                allowed_processing_modes=modes,
                required_permissions=permissions,
                jurisdictions=jurisdictions,
                retention_expires_at=retention,
                quality_score=quality,
                freshness_observed_at=freshness,
                required_reviewers=reviewers,
                allowed_join_targets=join_targets,
                metadata_source="datahub-versioned-aspects+datasetProfile:reglineage-v2",
                capability_grants=capability_grants,
                aspect_fingerprints=aspect_fingerprints,
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError, RuntimeError):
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
