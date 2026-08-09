---
name: reglineage-runtime
description: Use the client-neutral RegLineage MCP runtime to discover registered governed analyses, request separate approvals, execute only registered tools, inspect selective invalidation and repairs, and verify publication. Do not use for arbitrary SQL, raw rows, self-approval, generic mutation, or legal determinations.
---

# RegLineage Runtime

Use RegLineage as a deterministic governed runtime. The host client handles conversation; it must not imitate a reviewer, generate SQL, or bypass a blocked capability.

## Boundaries

- Execute only IDs returned by `reglineage.list_registered_analyses`.
- Discover approved organizational context with `reglineage.discover_governed_context`. Use the existing DataHub Skill/MCP for broader read-only catalog navigation; RegLineage owns governed execution and enforcement.
- Treat client and reviewer names as attribution, not authenticated identity.
- Never send table names, field lists, SQL, raw rows, direct identifiers, credentials, reviewer overrides, suppressed values, or a mutation body.
- A plan, result, repair, ContextPatch, database mutation, and publication each require their own exact human approval outside this MCP client. Request and inspect; never claim to approve.
- Treat a sealed result candidate as unavailable data. Release it only with `reglineage.release_approved_result` after the exact result approval is observed; that call performs a fresh capability, policy-epoch, fence, and egress check.
- When a capability is `PENDING_REVALIDATION`, `SUSPENDED`, `SUPERSEDED`, `REVOKED`, or `EXPIRED`, follow only `valid_next_actions` and prefer an `unaffected_alternatives` entry when present.
- Preserve the response evidence labels exactly: `OBSERVED`, `INFERRED`, `HISTORICAL`, `LIVE_REPLAYED`, `INJECTED`, or `LEGACY_SYNTHETIC`. Polling is not CDC; live-replayed historical data is not current traffic.

## Workflow

1. Call `reglineage.system_status`, then list registered analyses and discover governed context for the selected registered ID.
2. Create the exact plan. Request plan approval with the returned hash, then inspect plan/analysis status until a separate human decision exists.
3. Execute the registered analysis under its exact lease. The result remains sealed.
4. Request result approval with the returned result ID/hash. Inspect status, then call the release tool only after approval.
5. If a governance event restricts the lease, report the affected capability, exact scope, reason, safe alternatives, hashes, and valid next actions. Do not retry around the fence.
6. Propose only the fixed repair returned by RegLineage, request its separate approval, and inspect repair/ContextPatch/publication verification status.

## Output

Return the MCP response envelope without weakening it: state, reason, affected capability, exact scope, unaffected alternatives, repair proposal ID, evidence hashes, DataHub URNs, valid next actions, truth-labeled evidence, and safe payload. State explicitly when evidence is only `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST` rather than an exercised Claude Code or Codex client.
