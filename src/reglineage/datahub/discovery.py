"""Narrow, read-only catalog and approved-context discovery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from reglineage.analytics.fixtures import INPUT_URNS
from reglineage.analytics.models import DataUsePassport
from reglineage.analytics.policy_contract import (
    ContextEvidenceSnapshot,
    RegulatoryDisposition,
    snapshot_context_document,
)
from reglineage.canonical import canonical_sha256, sha256_text


class ContextKind(StrEnum):
    REGULATORY_IMPACT = "REGULATORY_IMPACT"
    DATA_USE_POLICY = "DATA_USE_POLICY"
    GOVERNED_ANALYSIS = "GOVERNED_ANALYSIS"


@dataclass(frozen=True, slots=True)
class AssetFieldSummary:
    name: str
    native_type: str
    classifications: tuple[str, ...]
    quality_status: str
    freshness_status: str


@dataclass(frozen=True, slots=True)
class AssetSummary:
    urn: str
    entity_type: str
    name: str
    owners: tuple[str, ...]
    domain: str | None
    schema_fields: tuple[AssetFieldSummary, ...]
    classifications: tuple[str, ...]
    quality_status: str
    freshness_status: str
    lineage: tuple[str, ...]

    def __post_init__(self) -> None:
        prefixes = {
            "dataset": "urn:li:dataset:",
            "document": "urn:li:document:",
        }
        if self.entity_type not in prefixes or not self.urn.startswith(
            prefixes[self.entity_type]
        ):
            raise ValueError("Unsupported catalog entity summary")


@dataclass(frozen=True, slots=True)
class ApprovedContextSnapshot:
    """Safe metadata-only view of a human-approved DataHub Context Document."""

    document_urn: str
    title: str
    context_kind: ContextKind
    approval_status: str
    jurisdiction: str
    related_asset_urns: tuple[str, ...]
    effective_at: datetime
    expires_at: datetime
    content_hash: str
    source_hash: str | None
    regulatory_disposition: RegulatoryDisposition | None
    snapshot_hash: str

    def __post_init__(self) -> None:
        if not self.document_urn.startswith("urn:li:document:"):
            raise ValueError("Approved context requires a Document URN")
        if self.approval_status != "APPROVED":
            raise ValueError("Approved context must be human approved")
        if self.effective_at.tzinfo is None or self.expires_at.tzinfo is None:
            raise ValueError("Approved context timestamps must be timezone-aware")
        if self.expires_at <= self.effective_at:
            raise ValueError("Approved context must have a valid time window")
        ContextEvidenceSnapshot(
            document_urn=self.document_urn,
            context_kind=self.context_kind.value,
            publication_status="PUBLISHED",
            approval_status=self.approval_status,
            jurisdiction=self.jurisdiction,
            related_asset_urns=self.related_asset_urns,
            effective_at=self.effective_at,
            expires_at=self.expires_at,
            content_hash=self.content_hash,
            source_hash=self.source_hash,
            regulatory_disposition=self.regulatory_disposition,
            snapshot_hash=self.snapshot_hash,
        )


@runtime_checkable
class CatalogDiscoveryGateway(Protocol):
    def search_assets(self, query: str, limit: int) -> tuple[AssetSummary, ...]: ...

    def inspect_asset(self, urn: str) -> AssetSummary: ...

    def search_approved_context(
        self, query: str, limit: int
    ) -> tuple[ApprovedContextSnapshot, ...]: ...

    def get_approved_context(self, document_urn: str) -> ApprovedContextSnapshot: ...

    def search_context_documents(
        self, query: str, limit: int
    ) -> dict[str, dict[str, object]]: ...


class InMemoryCatalogDiscoveryGateway:
    def __init__(
        self,
        passports: tuple[DataUsePassport, ...],
        documents: dict[str, dict[str, object]] | None = None,
    ) -> None:
        self._passports = passports
        self._documents = documents if documents is not None else {}

    def search_assets(self, query: str, limit: int) -> tuple[AssetSummary, ...]:
        if not query.strip() or limit < 1:
            return ()
        return tuple(self.inspect_asset(urn) for urn in INPUT_URNS[:limit])

    def inspect_asset(self, urn: str) -> AssetSummary:
        if urn not in INPUT_URNS:
            raise KeyError(urn)
        passports = tuple(item for item in self._passports if item.asset_urn == urn)
        if not passports:
            raise ValueError("Catalog asset has no readable governance passports")
        name = urn.split(",")[-2].removeprefix("reglineage_probe_")
        fields = tuple(_field_summary(item) for item in passports)
        return AssetSummary(
            urn=urn,
            entity_type="dataset",
            name=name,
            owners=passports[0].owners,
            domain=passports[0].domains[0],
            schema_fields=fields,
            classifications=tuple(
                sorted({value for item in passports for value in item.classifications})
            ),
            quality_status=_quality(passports),
            freshness_status=_freshness(passports),
            lineage=("selected as a governed source for the registered template",),
        )

    def search_approved_context(
        self, query: str, limit: int
    ) -> tuple[ApprovedContextSnapshot, ...]:
        if not query.strip() or limit < 1:
            return ()
        terms = set(query.lower().split())
        found: list[tuple[int, ApprovedContextSnapshot]] = []
        for urn, document in self._documents.items():
            try:
                snapshot = _snapshot_from_document(urn, document)
            except (KeyError, TypeError, ValueError):
                continue
            searchable = set(snapshot.title.lower().split())
            searchable.update(snapshot.context_kind.lower().replace("_", " ").split())
            searchable.update(snapshot.jurisdiction.lower().replace("-", " ").split())
            score = len(terms.intersection(searchable))
            if terms and score == 0:
                continue
            found.append((score, snapshot))
        found.sort(key=lambda item: (-item[0], item[1].document_urn))
        return tuple(item[1] for item in found[:limit])

    def get_approved_context(self, document_urn: str) -> ApprovedContextSnapshot:
        try:
            document = self._documents[document_urn]
        except KeyError as exc:
            raise KeyError(document_urn) from exc
        return _snapshot_from_document(document_urn, document)

    def search_context_documents(
        self, query: str, limit: int
    ) -> dict[str, dict[str, object]]:
        if not query.strip() or limit < 1:
            return {}
        return {
            urn: dict(document)
            for urn, document in sorted(self._documents.items())[:limit]
        }


class SDKCatalogDiscoveryGateway:
    """Targeted SDK reads; descriptions and document bodies are never returned."""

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
        from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway

        self._metadata = SDKAnalyticsMetadataGateway(client=client)

    @staticmethod
    def _aspect(entity: Any, name: str) -> dict[str, Any]:
        from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway

        return SDKAnalyticsMetadataGateway._aspect(entity, name)

    def search_assets(self, query: str, limit: int) -> tuple[AssetSummary, ...]:
        if not query.strip() or limit < 1:
            return ()
        # The registry is intentionally one template, so broad search results cannot
        # introduce assets the deterministic compiler does not know.
        searched = {
            str(urn)
            for urn in self._client.search.get_urns(query=query, skip_cache=True)
            if str(urn).startswith(("urn:li:dataset:", "urn:li:document:"))
        }
        candidates = [urn for urn in INPUT_URNS if urn in searched]
        for urn in INPUT_URNS:
            if urn in candidates:
                continue
            try:
                if self._client.entities.get(urn) is not None:
                    candidates.append(urn)
            except Exception:
                pass
        return tuple(self.inspect_asset(urn) for urn in candidates[:limit])

    def inspect_asset(self, urn: str) -> AssetSummary:
        if urn not in INPUT_URNS:
            raise KeyError(urn)
        entity = self._client.entities.get(urn)
        if entity is None:
            raise KeyError(urn)
        properties = self._aspect(entity, "datasetProperties")
        ownership = self._aspect(entity, "ownership")
        owners = tuple(
            sorted(
                str(item["owner"])
                for item in ownership.get("owners", []) or []
                if isinstance(item, dict) and item.get("owner")
            )
        )
        domains = tuple(
            str(item)
            for item in self._aspect(entity, "domains").get("domains", []) or []
        )
        schema = self._aspect(entity, "schemaMetadata")
        schema_fields = tuple(
            field
            for field in schema.get("fields", []) or []
            if isinstance(field, dict) and field.get("fieldPath")
        )
        passports = tuple(
            passport
            for field in schema_fields
            for passport in (
                self._metadata.get_field_passport(urn, str(field["fieldPath"])),
            )
            if passport is not None
        )
        if not schema_fields or len(passports) != len(schema_fields):
            raise ValueError("Catalog asset governance is incomplete")
        lineage: set[str] = set()
        for direction in ("upstream", "downstream"):
            try:
                lineage.update(
                    str(item.urn)
                    for item in self._client.lineage.get_lineage(
                        source_urn=urn, direction=direction, max_hops=1
                    )
                )
            except Exception:
                pass
        return AssetSummary(
            urn=urn,
            entity_type="dataset",
            name=str(properties.get("name") or urn),
            owners=owners,
            domain=domains[0] if domains else None,
            schema_fields=tuple(_field_summary(item) for item in passports),
            classifications=tuple(
                sorted({value for item in passports for value in item.classifications})
            ),
            quality_status=_quality(passports),
            freshness_status=_freshness(passports),
            lineage=tuple(sorted(lineage)),
        )

    def search_approved_context(
        self, query: str, limit: int
    ) -> tuple[ApprovedContextSnapshot, ...]:
        if not query.strip() or limit < 1:
            return ()
        found: list[ApprovedContextSnapshot] = []
        for urn in self._client.search.get_urns(query=query, skip_cache=True):
            document_urn = str(urn)
            if not document_urn.startswith("urn:li:document:"):
                continue
            try:
                snapshot = self.get_approved_context(document_urn)
            except (KeyError, TypeError, ValueError):
                continue
            found.append(snapshot)
        ordered = sorted(found, key=lambda item: item.effective_at, reverse=True)
        selected: list[ApprovedContextSnapshot] = []
        seen_kinds: set[ContextKind] = set()
        for snapshot in ordered:
            if snapshot.context_kind not in seen_kinds:
                selected.append(snapshot)
                seen_kinds.add(snapshot.context_kind)
            if len(selected) == limit:
                return tuple(selected)
        selected.extend(item for item in ordered if item not in selected)
        return tuple(selected[:limit])

    def get_approved_context(self, document_urn: str) -> ApprovedContextSnapshot:
        return _snapshot_from_document(document_urn, self._raw_document(document_urn))

    def _raw_document(self, document_urn: str) -> dict[str, object]:
        entity = self._client.entities.get(document_urn)
        if entity is None:
            raise KeyError(document_urn)
        info = self._aspect(entity, "documentInfo")
        contents = info.get("contents")
        custom_properties = info.get("customProperties")
        related_assets = info.get("relatedAssets")
        if not isinstance(contents, dict) or not isinstance(
            custom_properties, dict
        ) or not isinstance(related_assets, (list, tuple)):
            raise ValueError("Context Document read-back shape is malformed")
        text = str(contents.get("text") or "")
        related = tuple(
            sorted(
                str(item.get("asset") or item.get("urn") or item.get("destinationUrn"))
                for item in related_assets
                if isinstance(item, dict)
                and (item.get("asset") or item.get("urn") or item.get("destinationUrn"))
            )
        )
        document = {
            "title": str(info.get("title") or document_urn),
            "text": text,
            "status": _status(info.get("status")),
            "related_asset_urns": related,
            "custom_properties": {
                str(key): str(value)
                for key, value in custom_properties.items()
            },
        }
        return document

    def search_context_documents(
        self, query: str, limit: int
    ) -> dict[str, dict[str, object]]:
        if not query.strip() or limit < 1:
            return {}
        from reglineage.datahub.context_fixtures import (
            DATA_USE_POLICY_DOCUMENT_URN,
            REGULATORY_IMPACT_DOCUMENT_URN,
        )

        urns = {
            str(urn)
            for urn in self._client.search.get_urns(query=query, skip_cache=True)
            if str(urn).startswith("urn:li:document:")
        }
        urns.update((DATA_USE_POLICY_DOCUMENT_URN, REGULATORY_IMPACT_DOCUMENT_URN))
        found: dict[str, dict[str, object]] = {}
        for urn in sorted(urns):
            try:
                found[urn] = self._raw_document(urn)
            except KeyError:
                continue
            if len(found) == limit:
                break
        return found


def _status(value: object) -> str:
    if isinstance(value, dict):
        return str(value.get("state") or "PUBLISHED")
    return str(value or "PUBLISHED")


def _parse_time(value: object, fallback: datetime) -> datetime:
    if not value:
        return fallback
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Context timestamp must be timezone-aware")
    return parsed


def _snapshot_from_document(
    document_urn: str, document: dict[str, object]
) -> ApprovedContextSnapshot:
    evidence = snapshot_context_document(document_urn, document)
    if evidence.publication_status != "PUBLISHED":
        raise ValueError("Context Document is not published")
    approval = evidence.approval_status
    if approval != "APPROVED":
        raise ValueError("Context Document is not approved")
    kind = ContextKind(evidence.context_kind)
    now = datetime.now(timezone.utc)
    effective = evidence.effective_at
    expires = evidence.expires_at
    if not (effective <= now < expires):
        raise ValueError("Context Document is not currently effective")
    values = {
        "document_urn": document_urn,
        "title": str(document.get("title") or document_urn),
        "context_kind": kind,
        "approval_status": approval,
        "jurisdiction": evidence.jurisdiction,
        "related_asset_urns": evidence.related_asset_urns,
        "effective_at": effective,
        "expires_at": expires,
        "content_hash": evidence.content_hash,
        "source_hash": evidence.source_hash,
        "regulatory_disposition": evidence.regulatory_disposition,
    }
    return ApprovedContextSnapshot(**values, snapshot_hash=evidence.snapshot_hash)


def _field_summary(passport: DataUsePassport) -> AssetFieldSummary:
    return AssetFieldSummary(
        name=passport.field_path,
        native_type=passport.schema_field_type,
        classifications=passport.classifications,
        quality_status="PASS" if passport.quality_score >= 0.8 else "FAIL",
        freshness_status=f"OBSERVED:{passport.freshness_observed_at.date().isoformat()}",
    )


def _quality(passports: tuple[DataUsePassport, ...]) -> str:
    if not passports:
        return "UNKNOWN"
    return "PASS" if min(item.quality_score for item in passports) >= 0.8 else "FAIL"


def _freshness(passports: tuple[DataUsePassport, ...]) -> str:
    if not passports:
        return "UNKNOWN"
    return f"OBSERVED:{min(item.freshness_observed_at for item in passports).date().isoformat()}"
