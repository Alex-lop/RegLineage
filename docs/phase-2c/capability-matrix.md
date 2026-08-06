# Phase 2C capability matrix

> **Historical Phase 2 record:** preserved as development evidence. The current external-source, policy-contract, and receipt boundaries are documented in the README and Phase 3A material; status and commands below may be superseded.

Status reflects this repository checkout on 2026-08-02. The SDK integration suite completed against local DataHub Core. Cursor MCP is a distinct authenticated surface and remains explicitly unverified from this workspace.

| Capability | Status | Evidence / fallback |
|---|---|---|
| Pinned `acryl-datahub==1.5.0.6` | Verified locally | Locked dependency and capability tests |
| Dataset schema-field read | Verified live | `SDKAnalyticsMetadataGateway`; all requested fields read back; missing or duplicate field fails closed |
| Field tags and glossary terms | Verified live | Both are required and normalized as classifications |
| Schema-field structured properties | Verified compatibility fallback | Local Core used the exact `SchemaField.jsonProps.reglineage` object; complete structured-property reads remain preferred by the adapter |
| Asset ownership and domain | Verified live | Both are required in every passport hash |
| Synthetic quality and freshness | Verified live | Explicit DataHub properties, not warehouse observations |
| Governance change → policy change | Verified live | Changing the email processing mode changed its passport hash and denied the plan; idempotent seed restored it |
| Dataset → DataJob → output Dataset lineage | Verified live | All four sources → secure DataJob → aggregate output, five edges total |
| Searchable Context Document | Verified live | Global search found it; content/properties/related assets and hashes read back |
| MCP `search` / `get_entities` | Cursor verification required | Read-only PAT configuration is intentionally not checked in |
| MCP `list_schema_fields` / `get_lineage` | Cursor verification required | Expected transcript below |
| MCP `search_documents` / `grep_documents` | Cursor verification required | Expected transcript below |

Run the Cursor steps in `mcp-discovery-transcript.md` to promote only the remaining MCP rows. Never add PATs or local MCP configuration to the repository.
