# DataHub capability matrix

Target:

- Local DataHub Core quickstart.
- Server `v1.5.0.6`, commit `d0fce948555c06b3083479d40e8fa270d156c71f`.
- GMS `http://localhost:8080`.
- Python client `acryl-datahub==1.6.0.6`.
- Authentication disabled.
- Probe result details: `docs/phase-0/datahub-probe-results.json`.
- Probe code: `scripts/probes/datahub_capability_probe.py`.

The high-level `datahub.sdk` API emitted an experimental warning. The tested calls work in this
environment, but the vertical slice should pin versions and isolate these calls behind a small
adapter.

| Capability | Result | Evidence | Exact API or method | Version | Fallback | Blocks MVP |
| --- | --- | --- | --- | --- | --- | --- |
| Retrieve Dataset by URN | `VERIFIED_WORKING` | Synthetic Dataset read back | `DataHubClient.entities.get` | client 1.6.0.6 / server 1.5.0.6 | None | Yes |
| Search synthetic entities | `VERIFIED_WORKING` | Search returned 10 known scratch URNs | `DataHubClient.search.get_urns` | same | Use exact configured URNs | No |
| Retrieve ownership | `VERIFIED_WORKING` | Dataset `ownership` aspect present | `entities.get` | same | Local snapshot | Yes |
| Retrieve Domain | `VERIFIED_WORKING` | Dataset `domains` aspect present | `entities.get` | same | Local snapshot | Yes |
| Retrieve Tags | `VERIFIED_WORKING` | Dataset `globalTags` aspect present | `entities.get` | same | Local snapshot | No |
| Retrieve Glossary Terms | `VERIFIED_WORKING` | Dataset `glossaryTerms` aspect present | `entities.get` | same | Local snapshot | No |
| Retrieve Structured Properties | `VERIFIED_WORKING` | Dataset `structuredProperties` aspect present | `entities.get` | same | Local typed metadata | No |
| Dataset → DataJob → Dataset lineage | `VERIFIED_WORKING` | Job at hop 1 and output Dataset at hop 2 in both directions | `DataHubClient.lineage.get_lineage` | same | No acceptable core fallback beyond pre-seeding valid DataHub lineage | Yes |
| DataFlow membership | `VERIFIED_WORKING` | `dataJobInfo.flowUrn` equals probe DataFlow | `entities.get` | same | Local fixture only for tests | Yes |
| Dashboard relationship | `VERIFIED_WORKING` | `dashboardInfo.datasetEdges` contains feature Dataset | `Dashboard(input_datasets=...)` and `entities.get` | same | Treat dashboard as context-only | No |
| ML model entity read | `VERIFIED_WORKING` | MLModel properties read back | `MLModel` and `entities.get` | same | Omit model entity | No |
| Dataset-to-ML-model relationship | `UNRESOLVED` | No supported Dataset→MLModel edge was asserted | `datahub.sdk.mlmodel.MLModel` | same | Keep model context-only | No |
| Context Document read | `VERIFIED_WORKING` | `documentInfo` and settings read back | `entities.get(DocumentUrn(...))` | same | External immutable artifact URL | Yes, unless fallback used |
| Context Document related assets | `VERIFIED_WORKING` | Both synthetic Dataset URNs in `documentInfo.relatedAssets` | `Document.create_document(related_assets=...)` | same | Store affected URNs externally | Yes, unless fallback used |
| Authorization on search/entity/document/lineage | `UNAVAILABLE` | Quickstart metadata authentication is disabled | `METADATA_SERVICE_AUTH_ENABLED` | server 1.5.0.6 | Synthetic-only demo; enable auth before confidential data | No for synthetic MVP; yes for production |
| Create/upsert Dataset | `VERIFIED_WORKING` | Entity created and read back | `DataHubClient.entities.upsert(Dataset)` | same | Low-level MCP/OpenAPI | Yes |
| Create DataFlow and DataJob | `VERIFIED_WORKING` | Entities and flow membership read back | `entities.upsert(DataFlow/DataJob)` | same | Low-level aspects | Yes |
| Add DataJob lineage | `VERIFIED_WORKING` | Two-hop path read back | `lineage.add_datajob_lineage` | same | Use current `add_lineage` or DataJob input/output aspects | Yes |
| Create Domain | `VERIFIED_WORKING` | Domain MCP accepted and association read back | `MetadataChangeProposalWrapper(DomainPropertiesClass)` | same | Existing Domain configured by URN | No |
| Create Glossary Term | `VERIFIED_WORKING` | Term upsert and association read back | `entities.upsert(GlossaryTerm)` | same | Existing term configured by URN | No |
| Create Structured Property | `VERIFIED_WORKING` | Definition and Dataset assignment read back | `StructuredPropertyDefinitionClass` MCP plus Dataset `structured_properties` | same | Local typed metadata | No |
| Create Context Document | `VERIFIED_WORKING` | Native published Document read back | `Document.create_document` + `entities.upsert` | same | External artifact link | Yes, unless fallback used |
| Link Document to assets | `VERIFIED_WORKING` | Related assets contain both Dataset URNs | `related_assets` / `documentInfo.relatedAssets` | same | Explicit affected-URN list externally | Yes, unless fallback used |
| Update Context Document | `VERIFIED_WORKING` | Text/title update read back | `Document.set_text`, `set_title`, `entities.upsert` | same | Immutable successor Document | No |
| Idempotent repeat write | `VERIFIED_WORKING` | Identical second pass completed; no duplicate lineage path observed | repeated `upsert` and lineage call | same | Application idempotency key | Yes |
| Mutation receipt/aspect concurrency | `UNRESOLVED` | High-level upsert returned no receipt or compare-and-set token | `entities.upsert` | same | Canonical hash, read-after-write, immutable IDs | No for MVP |
| Delete scratch entities | `VERIFIED_WORKING` | Cleanup command supported and run | `entities.delete(..., hard=True)` | same | Soft-delete/mark stale | No |

## MCP

| Capability | Result | Evidence | Exact method | Fallback | Blocks MVP |
| --- | --- | --- | --- | --- | --- |
| Cursor DataHub MCP authentication | `AUTHORIZATION_BLOCKED` | `user-datahub` exposed only `mcp_auth`; authentication timed out | MCP `mcp_auth` | Direct SDK | No |
| MCP read tools | `UNRESOLVED` | Tool inventory unavailable before authentication | MCP server discovery | Direct SDK | No |
| MCP mutation tools | `DOCUMENTED_NOT_TESTED` | Not enabled or tested; intentionally not exposed | DataHub MCP configuration | Dedicated SDK publisher | No |
| Local Agent Context Kit package | `DOCUMENTED_NOT_TESTED` | `datahub-agent-context==1.6.0.14` installed globally, not configured | package installation | Direct SDK | No |
| Analytics Agent | `NOT_NEEDED_FOR_MVP` | `datahub-analytics-agent==0.3.4` installed globally only | package installation | Plain typed functions | No |

## Probe limitations

- The server and client versions differ.
- The high-level SDK is experimental.
- `add_datajob_lineage` is deprecated in favor of `add_lineage`, although it worked.
- Search/lineage indexing showed brief eventual consistency during the first run.
- Authorization denial paths could not be tested.
- The probe does not establish production durability, concurrency, or multi-user isolation.
- No LLM received DataHub tools or credentials.
