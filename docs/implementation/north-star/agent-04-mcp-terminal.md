# Agent 4 — MCP Terminal

- North-Star contract commit: PENDING_ACCEPTANCE
- Dependency commit: PENDING
- Status: NOT_STARTED
- Alignment: NOT_REVIEWED

## OWNED REQUIREMENTS

| ID | Obligation | Status | Implementation path | Evidence |
|---|---|---|---|---|
| DEMO-01 | Expose governed DataHub context and registered analyses through an isolated client-neutral MCP server/protocol | NOT_STARTED | `src/reglineage/mcp_runtime/**` | PENDING |
| DEMO-07 | Expose exact repair approval requests/status while keeping approval outside the MCP client | NOT_STARTED | `src/reglineage/mcp_runtime/**` | PENDING |
| DEMO-10 | Let fresh Claude/Codex processes discover and use the verified replacement through the same protocol | NOT_STARTED | `src/reglineage/mcp_runtime/**`; `skills/reglineage-runtime/**`; `examples/mcp_runtime/**` | PENDING |
| NS-08 | Expose only versioned registered tools and reviewed recipes, never arbitrary SQL | NOT_STARTED | `src/reglineage/mcp_runtime/**` | PENDING |
| NS-09 | Prevent MCP/client self-approval across every approval and mutation boundary | NOT_STARTED | `src/reglineage/mcp_runtime/**` | PENDING |
| NS-10 | Keep raw rows, identifiers, suppressed values, secrets, and overrides out of MCP results | NOT_STARTED | `src/reglineage/mcp_runtime/**` | PENDING |
| NS-13 | Preserve identical approved context and decision hashes across fresh client processes | NOT_STARTED | `src/reglineage/mcp_runtime/**` | PENDING |

## IMPLEMENTED BEHAVIOR

Not started. Record scope actually delivered, implementation paths and public interfaces, assumptions and handoff contracts, and truthful behavior labels here.

## VERIFICATION

| Command or test | Observed result | Evidence artifact |
|---|---|---|
| PENDING | NOT_RUN | PENDING |

## PRESERVED FOUNDATIONS

Record preservation of existing approvals, source/publication boundaries, DataHub discovery, and regulatory workflows.

## LIMITATIONS AND UNRESOLVED RISKS

Not yet assessed.

## NORTH-STAR TENSIONS

None.

## HANDOFF INTERFACES

Record exact MCP methods, protocol schemas, portable Skill/examples, and shared composition/dependency patches requested from Agent 5.

Final alignment verdict: **NOT_REVIEWED**.
