# Phase 3A agent contract evidence

RegLineage executes these scenarios through the opt-in read-only
[`datahub_mcp_contract_probe.py`](../../scripts/probes/datahub_mcp_contract_probe.py).
The product runtime remains on narrow SDK gateways; MCP performs discovery and
verification only.

| Upstream scenario | RegLineage contract | Automated evidence |
|---|---|---|
| Search, filters, and limits | Positive, no-result, limit, PII-filter, and unrelated queries have asserted outcomes | MCP contract probe |
| Entity lookup by exact URN | Exact, batch, and missing URNs have asserted outcomes | MCP contract probe |
| Schema-field listing | Complete, keyword-filtered, limited, and paginated fields agree with SDK reads | MCP contract probe |
| Upstream/downstream lineage | Official healthcare branch directions, hop bounds, and both exact mart paths agree with SDK reads | MCP contract probe |
| Document search | RegLineage documents and `result_approval_hash` integrity anchors are discoverable | MCP contract probe |
| Authenticated integration | Opt-in live runs require a PAT; missing credentials or HTTP 401 fail the opted-in run | `test_agent_datahub_contract.LiveAgentDataHubContractTest` |
| Video-ready system contract | Status reports mode/auth without exposing secrets; DataHub links target the configured frontend | `test_video_ready_api.VideoReadyApiTest` |
| External MCP handoff | Handoff is blocked before publication and contains only canonical schema, lineage, hashes, and a read-only prompt | `test_mcp_handoff_is_post_publication_safe_and_canonical` |
| Live wildcard guard | Only loopback, explicitly enabled, exact-prefix email drift can invalidate an approval after a changed metadata hash | `test_live_drift_guards_and_hash_change_before_invalidation` |
| Secret persistence | The active PAT is redacted from responses and SQLite at every human text boundary | `test_active_pat_is_redacted_from_responses_and_sqlite` |

## Current result

- Offline contract: 204 unit, 11 capability, and 3 end-to-end tests passing.
- Authenticated live integration: 8 DataHub tests passing; the OpenAI provider smoke
  test remains separately opt-in.
- Authenticated MCP contract: 30/30 checks passing with `mcp-server-datahub==0.6.0`
  and the pinned official healthcare sample.
- No DataHub test code is vendored and no new test dependency is required.

Run the live contract only with an existing PAT:

```shell
RUN_DATAHUB_INTEGRATION=1 \
DATAHUB_GMS_TOKEN="<local-datahub-pat>" \
uv run python -m unittest tests.integration.test_agent_datahub_contract -v
```

The redacted MCP result is checked in as
[`mcp-contract-evidence.json`](mcp-contract-evidence.json). Missing credentials or
HTTP 401 are failures once the MCP or live DataHub checks are opted in.
