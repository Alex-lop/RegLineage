"""Emit a redacted live Phase 2C SDK capability report as JSON."""

from __future__ import annotations

import json

from reglineage.analytics.fixtures import build_requested_fields
from reglineage.config import Settings
from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway
from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder


def main() -> int:
    settings = Settings.from_env()
    report = SDKAnalyticsDataHubSeeder(
        settings.datahub_gms_url, settings.datahub_gms_token
    ).seed()
    gateway = SDKAnalyticsMetadataGateway(
        settings.datahub_gms_url, settings.datahub_gms_token
    )
    fields = build_requested_fields()
    readable = sum(
        gateway.get_field_passport(item.asset_urn, item.field_path) is not None
        for item in fields
    )
    print(
        json.dumps(
            {
                "gms_url": settings.datahub_gms_url,
                "token_present": bool(settings.datahub_gms_token),
                "seed": {
                    "upserted_urn_count": len(report.upserted_urns),
                    "verified_passport_count": report.verified_passport_count,
                    "field_property_mode": report.field_property_mode,
                },
                "requested_field_count": len(fields),
                "readable_requested_field_count": readable,
                "sdk_capabilities": canonical_capabilities(gateway),
                "mcp_status": "manual_cursor_verification_required",
                "mcp_tools_expected": [
                    "search",
                    "get_entities",
                    "list_schema_fields",
                    "get_lineage",
                    "search_documents",
                    "grep_documents",
                ],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def canonical_capabilities(gateway: SDKAnalyticsMetadataGateway) -> dict[str, object]:
    value = gateway.capabilities()
    return {
        "supports_policy_gate": value.supports_policy_gate,
        "schema_fields": value.schema_fields,
        "field_tags": value.field_tags,
        "field_glossary_terms": value.field_glossary_terms,
        "field_structured_properties": value.field_structured_properties,
        "field_jsonprops_compat": value.field_jsonprops_compat,
        "ownership": value.ownership,
        "domain": value.domain,
        "lineage": value.lineage,
        "context_documents": value.context_documents,
        "document_search": value.document_search,
        "source": value.source,
    }


if __name__ == "__main__":
    raise SystemExit(main())
