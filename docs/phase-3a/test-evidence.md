# Phase 3A agent contract evidence

RegLineage borrows contract scenarios—not implementation code—from DataHub's
[MCP integration suite](https://github.com/acryldata/mcp-server-datahub/blob/main/tests/test_mcp_integration.py).
The product runtime remains on the narrow SDK gateways.

| Upstream scenario | RegLineage contract | Automated evidence |
|---|---|---|
| Empty search and result limits | Empty/zero-limit discovery returns no assets; limits are honored | `test_catalog_contract_rejects_empty_missing_and_unapproved_context` |
| Entity lookup by exact URN | Only registered source URNs may be inspected; missing, invented, and mismatched URNs fail closed | `test_directive_order_limit_and_mismatched_catalog_fail_closed` |
| Schema-field listing | Every discovered source has readable governed fields; missing passports reject the asset | offline catalog contract plus opt-in live contract |
| Upstream/downstream lineage | The published aggregate has exactly the four source-to-job edges and job-to-output edge | fresh trust-receipt test plus opt-in live contract |
| Document search | Only explicit, current, approved, hash-matching RegLineage Context Documents become policy context | offline catalog contract plus opt-in live contract |
| Authenticated integration | Opt-in live runs require a PAT; missing credentials or HTTP 401 fail the opted-in run | `test_agent_datahub_contract.LiveAgentDataHubContractTest` |

## Current result

- Offline agent contract: 14 tests passing.
- Live agent contract: skipped unless `RUN_DATAHUB_INTEGRATION=1`; the current local
  GMS previously returned HTTP 401 without a token.
- No DataHub test code is vendored and no new test dependency is required.

Run the live contract only with an existing PAT:

```shell
RUN_DATAHUB_INTEGRATION=1 \
DATAHUB_GMS_TOKEN="<local-datahub-pat>" \
uv run python -m unittest tests.integration.test_agent_datahub_contract -v
```
