# Agent 4 — MCP Terminal

- North-Star contract commit: `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3`
- Dependency commit: `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3`
- Canonical `docs/NORTH_STAR.md` Git blob hash: `672d24306b1ab8e6d3bdee7c972f591ca7776094`
- Status: PASS
- Alignment: ALIGNED

## OWNED REQUIREMENTS

| ID | Obligation | Status | Implementation path | Evidence |
|---|---|---|---|---|
| DEMO-01 | Provide the owned governed-context/registered-analysis MCP adapter and project-scoped Claude configuration | PASS | `src/reglineage/mcp_runtime/server.py`; `TerminalBackend.discover_governed_context`; `TerminalBackend.list_registered_analyses`; `examples/mcp_runtime/claude-code.json` | `test_initialize_modern_discovery_and_stable_schemas`; `test_real_newline_framing_initialization_and_tool_listing` |
| DEMO-01 downstream | Exercise integrated DataHub discovery from an approved real Claude process | SKIPPED_BY_SCOPE | Agent 5/6 integration and client evidence | Claude configuration was discovered but remained pending explicit approval; no inheritance claim |
| DEMO-05 | Return the exact restricted capability, blocked scope, safe alternatives, and valid next actions | PASS | uniform `GovernedResponse`; `reglineage.capability_status` | `test_suspended_capability_exposes_unaffected_alternative_and_next_actions`; `test_event_between_result_approval_and_release_fails_fresh_egress` |
| DEMO-07 | Expose exact repair approval requests/status while keeping approval outside the MCP client | PASS | `reglineage.propose_safe_repair`; `request_repair_approval`; `repair_status` | `test_repair_and_context_patch_requests_never_grant_approval` |
| DEMO-10 adapter | Provide a client-neutral, restart-safe portability interface and project-scoped Claude/Codex setup | PASS | dual-era STDIO server; portable Skill; client examples; durable backend contract | `test_restart_and_two_durable_processes_share_decision_hashes`; real client configuration checks |
| DEMO-10 downstream | Exercise a DataHub-verified repaired tool from fresh approved Claude/Codex processes | SKIPPED_BY_SCOPE | Agent 5/6 composition and end-to-end evidence | no real repaired-tool invocation or inherited-context claim |
| NS-08 | Expose only versioned registered tools and reviewed recipes, never arbitrary SQL | PASS | closed JSON Schemas; 21 named tools; no generic query or mutation handler | `test_malformed_arbitrary_sql_and_self_approval_calls_fail_before_backend`; tool-list schema assertion |
| NS-09 | Prevent MCP/client self-approval across plan, result, repair, ContextPatch, and publication boundaries | PASS | request/status-only approval tools; no approval-grant method | `test_result_is_sealed_until_separate_exact_human_approval`; `test_repair_and_context_patch_requests_never_grant_approval`; self-approval/override call assertions |
| NS-10 | Keep raw rows, identifiers, suppressed values, secrets, credentials, and overrides out of MCP results | PASS | closed input schemas; recursive response egress screen; safe internal-error envelope | `test_safe_egress_blocks_backend_rows_identifiers_and_internal_details`; `test_safe_egress_blocks_nested_mixed_case_rows`; `test_safe_egress_blocks_nested_ssn_and_phone_but_allows_aggregate_text`; arbitrary-SQL/override assertions |
| NS-13 adapter | Keep client state outside the MCP process and reproduce identical context/decision hashes across fresh processes | PASS | injected durable `TerminalBackend`; stateless server adapter | `test_restart_and_two_durable_processes_share_decision_hashes` proves two simultaneous processes plus restart |
| NS-13 downstream | Prove DataHub-backed institutional memory across real approved Claude/Codex invocations | SKIPPED_BY_SCOPE | Agent 5/6 integration and evidence | explicitly not claimed |
| NS-14 | Preserve the exact truth-label vocabulary and avoid overclaiming client or traffic evidence | PASS | `EvidenceStatement` requires Agent 1 `TruthLabel`; Skill and examples require truthful labels | instruction/schema tests; client evidence labeled `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST`, Codex listing, and Claude pending approval rather than context inheritance |

## IMPLEMENTED BEHAVIOR

`reglineage.mcp_runtime` is a thin client-neutral adapter, not an agent loop. It implements newline-delimited STDIO JSON-RPC, the MCP `2026-07-28` `server/discover` path, legacy `2025-11-25`/`2025-06-18`/`2025-03-26` initialization, tool/resource listing, structured tool responses, and an injected typed `TerminalBackend`. Every modern success result across discovery, tool list/call, and resource list/read carries mandatory `resultType: "complete"`; unsupported per-request protocol versions return `-32022` with exact supported/requested data. It does not own conversation, approval authority, arbitrary data access, SQL, or a generic mutation endpoint.

The first 512 instruction characters state registered/versioned-tools-only execution, separate exact human approval, and the prohibition on arbitrary SQL/generic mutation. Every tool has a closed input schema and the same typed response envelope: state, reason, affected capability, exact scope, unaffected alternatives, repair proposal ID, evidence hashes, DataHub URNs, valid next actions, truth-labeled evidence, and a safe payload.

The 21 tools cover system status; governed context; registered analyses; plan creation/request/status; analysis and capability status; registered execution; sealed result status; result approval request/status and freshly fenced release; change events; fixed repair proposal/request/status; hash-only ContextPatch submission/status; publication approval request; and fresh publication verification. The release boundary is explicitly non-read-only and non-idempotent in tool annotations. There is no tool that grants approval, accepts SQL, accepts caller-supplied tables/fields, accepts a ContextPatch body, exposes credentials, or performs generic mutation.

The acceptance backend under `tests/mcp_runtime/support.py` is deliberately test-only. It uses the real Agent 1 `CapabilityRuntime` for source/post-execution/result-release boundaries, sealed `ResultCandidate` records, selective event invalidation, result staleness, suspension, and the unaffected overall-revenue lease. A separate SQLite store simulates externally granted human approval and proves two processes/restarts see identical durable requests and decision hashes. Its fixed aggregate is protocol evidence, not NYC Taxi execution or DataHub evidence.

Public interfaces:

- `MCPServer(backend).handle(message)` for deterministic protocol tests and embedding;
- `serve_stdio(backend)` and `python -m reglineage.mcp_runtime --factory module:function` as the isolated stdlib compatibility/acceptance path pending Agent 5's official-SDK boundary;
- `TerminalBackend`, `GovernedResponse`, `EvidenceStatement`, and `ToolDenied` for Agent 5 integration;
- project-scoped Claude Code and Codex examples plus `skills/reglineage-runtime/SKILL.md`.

## VERIFICATION

| Command or test | Observed result | Evidence artifact |
|---|---|---|
| Dependency refresh merge; `git status --short --branch`; `git rev-parse HEAD:docs/NORTH_STAR.md` | accepted Agent 1 dependency `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3`; protected blob remains `672d24306b1ab8e6d3bdee7c972f591ca7776094`; no Agent 1 public API delta | Git output reproduced in handoff |
| `uv run --locked python -m unittest discover -s tests/mcp_runtime -v` | PASS, 14 tests after the direct-identifier owner patch | `tests/mcp_runtime/test_protocol.py`; `tests/mcp_runtime/test_stdio.py`; `tests/mcp_runtime/support.py` |
| `uv run --locked python -m unittest discover -s tests/capability -v` | PASS, 35 tests | `tests/capability/**` |
| locked 141-test governance command from Agent 1 report | PASS, 141 tests after implementation | existing named unit modules in the handoff command |
| `uv run --locked python -m unittest tests.unit.test_egress tests.unit.test_egress_api tests.unit.test_agent_phase3a tests.unit.test_video_ready_api` | PASS, 40 tests | existing agent/egress/API tests |
| `uv run --locked python -m compileall -q src/reglineage/mcp_runtime tests/mcp_runtime` | PASS | owned source/test roots |
| Compare `git diff 14cdd770ebb4ad439b6612b0dc792cc0753c2e9c..410739197878a6583e1cb967147163218d2386b5 -- src/reglineage/mcp_runtime/server.py` with this owner patch | PASS, exact SSN/US-phone shared `_screen` hardening; nested identifiers denied and benign aggregate text allowed | `test_safe_egress_blocks_nested_ssn_and_phone_but_allows_aggregate_text` |
| Owner-patch compile/diff/blob/ownership gates | PASS; protected blob `672d24306b1ab8e6d3bdee7c972f591ca7776094`; exactly the Agent 4 server, MCP regression, and this report changed | Git output reproduced in handoff |
| `uv pip install --dry-run --python .venv/bin/python 'mcp==2.0.0'` | PASS; resolved 28 packages and would add 12 without conflict | exact reproduction command; shared dependency files unchanged |
| `codex -c <project-scoped reglineage MCP overrides> mcp list` and `... mcp get reglineage` | real Codex CLI listed `reglineage` enabled over STDIO; this did not invoke a tool or prove inherited context | exact command in handoff; label `CODEX_CONFIG_LISTING_ONLY` |
| temporary-project `claude mcp add --scope project ...`; `claude mcp list` | real Claude Code CLI wrote only a temporary `/private/tmp` project config, discovered `reglineage`, and reported `Pending approval`; no global or repository config changed | exact command in handoff; label `CLAUDE_CONFIG_DISCOVERED_PENDING_APPROVAL` |
| first-512-character assertion | PASS inside MCP suite | `test_instructions_first_512_characters_state_hard_boundaries` |
| `git diff --cached --check && git diff --check` | PASS, no whitespace errors | Git output reproduced in handoff |
| ownership and protected-blob audits | PASS, all 13 changed paths are in Agent 4 roots; protected blob unchanged | Git output reproduced in handoff |

Gate 1 blocker dispositions:

| Blocker | Disposition | Evidence |
|---|---|---|
| Modern `resultType` and unsupported per-request version | RESOLVED | `test_initialize_modern_discovery_and_stable_schemas`; `test_unsupported_per_request_protocol_version_has_specific_error` cover discovery, tool list/call, and resource list/read |
| Official SDK decision and Agent 5 handoff | RESOLVED | clean `mcp==2.0.0` dry-run plus the exact dependency/composition request below; stdlib is narrowly retained only until Agent 5 owns the pin |
| Result release annotations | RESOLVED | `test_release_tool_is_not_advertised_read_only_or_idempotent` |
| Owned-scope status and verdict | RESOLVED | owned adapter/protocol/Skill/examples scope is `PASS`/`ALIGNED`; Agent 5/6-only end-to-end evidence remains `SKIPPED_BY_SCOPE` |

Truthful behavior labels:

- `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST`: all tool behavior, approvals, restart, two-process, fencing, and egress assertions;
- `CODEX_CONFIG_LISTING_ONLY`: actual Codex CLI listing/get, without a tool invocation;
- `CLAUDE_CONFIG_DISCOVERED_PENDING_APPROVAL`: actual Claude project-config discovery, without user approval or a tool invocation;
- `INJECTED`: the acceptance governance change;
- no claim of live DataHub, current traffic, real NYC Taxi replay, authenticated identity, Claude/Codex context inheritance, or full MCP conformance.

## PRESERVED FOUNDATIONS

No shared dependency/configuration/CLI/composition file, DataHub Skill, workflow store, capability runtime, or DataHub adapter/publisher was edited. The dependency refresh from Agent 1's earlier accepted head to `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3` preserves the North-Star blob and Agent 1 public API; it changes only Agent 1-owned runtime consistency internals, tests, and report. The adapter imports Agent 1's truth vocabulary only; its acceptance backend routes through the existing immutable capability runtime. The existing deterministic governance engine, `ACCESS`/`COMPUTE`/`MODEL_CONTEXT`/`DESCRIBE`/`PUBLISH` decisions, independent plan/result approvals, source boundary, field minimization, tokenization, cohort suppression, append-only evidence, strict DataHub readback, regulatory workflow, and legacy fitness workflow remain unchanged. The 35-, 141-, and 40-test locked suites passed after the egress hardening.

The new runtime Skill explicitly preserves the division of responsibility: the existing DataHub Skill/MCP remains the broader read-only organizational discovery surface; RegLineage MCP owns registered execution, capability enforcement, approval requests/status, repair orchestration requests, and publication verification.

## LIMITATIONS AND UNRESOLVED RISKS

- Agent 5 has not yet supplied the shared `python -m reglineage mcp` composition. The examples intentionally point at that pending official-SDK entry point. The isolated stdlib server is executable today only with an injected backend such as the acceptance fixture.
- Agent 2 replay/registered tools and Agent 3 polling/ContextPatch/publication packages were concurrent and unavailable at this dependency commit. Real NYC Taxi execution, DataHub polling/writeback/readback, replacement activation, and repaired-tool discovery are not claimed here.
- Actual Claude Code did not approve the temporary project MCP configuration. Codex only listed/read the configuration. Neither actual client invoked a tool, inherited a decision hash, or used a repaired capability.
- The stable official Python MCP SDK `mcp==2.0.0` is absent from `pyproject.toml`/`uv.lock`, which are Agent 5-owned. A dry-run resolves cleanly on Python 3.11 with 12 additions. This specialist commit narrowly retains the stdlib component until Agent 5 owns that pin and moves the production transport/schema boundary to the official SDK. It does not claim the official MCP conformance suite.
- STDIO client attribution is self-reported metadata, not authenticated identity. Production reviewer identity and approval remain outside MCP.
- The response egress screen is a final denylist guard, not a substitute for constructing metadata-only domain responses. Agent 5's backend must never assemble raw or suppressed values before returning `GovernedResponse`.

## NORTH-STAR TENSIONS

None. End-to-end DataHub and real-client evidence is `SKIPPED_BY_SCOPE` for Agent 4 and remains assigned to Agents 5/6; this is not a request to change `docs/NORTH_STAR.md`.

## HANDOFF INTERFACES

### Exact Agent 5 composition request

1. Add the exact dependency pin in Agent 5-owned shared files, regenerate the lock, and verify the locked environment:

```diff
diff --git a/pyproject.toml b/pyproject.toml
@@
dependencies = [
+  "mcp==2.0.0",
]
```

Run `uv lock`, `uv sync --locked`, and `uv run --locked python -c 'import mcp'`. The observed pre-handoff command `uv pip install --dry-run --python .venv/bin/python 'mcp==2.0.0'` resolved cleanly on Python 3.11 with 12 additions and no conflict.

2. Create the shared factory at exactly `reglineage.composition:create_mcp_backend` with no arguments and return an object satisfying `TerminalBackend`. Keep all durable services outside the MCP server instance so restart/new-client reads reconstruct the same records.
3. Put the official SDK at the production transport/schema boundary: build a low-level `mcp.server.Server` using the existing `INSTRUCTIONS`, `TOOLS`, `GovernedResponse`, and injected backend contract; register the SDK's list-tools, call-tool, list-resources, and read-resource handlers; and run it over the SDK STDIO transport. Keep the stdlib `MCPServer` only as an isolated compatibility/protocol acceptance component, not the production conformance claim.
4. Inject Agent 1 `CapabilityRuntime`, Agent 2 registered analysis/replay/execution/repair services, Agent 3 monitoring/ContextPatch/publication services, the existing separate approval stores, and strict DataHub fresh-readback services. Do not have the adapter approve anything.
5. Implement the exact 21 method names declared on `TerminalBackend`. Map discovery/context/publication reads to DataHub-backed observed records; map registered analysis/execute/fixed repair to Agent 2; map capability status/release fences to Agent 1; map change/ContextPatch/publication state to Agent 3; map request/status methods to append-only external human approval records.
6. Before result release, require the exact separately approved result hash, reject any `ResultImpact`, and call `CapabilityRuntime.enforce_boundary(..., Boundary.RESULT_RELEASE, ...)` with the current expected lease hash, lease-bound plan approval hash, fencing epoch, and policy epoch. Perform equivalent fresh Agent 1 boundary checks before database commit and DataHub publication in the integrated workflow.
7. Return only `GovernedResponse`. Provide the exact affected lease/tool/version/state/scope, unaffected active alternatives, repair ID, canonical hashes, DataHub URNs, valid next actions, and truth labels. Never return raw rows, suppressed values, direct identifiers, secrets, credentials, source paths, reviewer overrides, query text, or internal exception text.
8. Add the shared CLI entry without changing this package:

```diff
diff --git a/src/reglineage/cli.py b/src/reglineage/cli.py
@@
+    sub.add_parser("mcp", help="Run the governed RegLineage STDIO MCP server")
@@
+    if args.command == "mcp":
+        from reglineage.composition import run_mcp_stdio
+
+        run_mcp_stdio()
+        return 0
```

9. Verify through the official SDK boundary with an in-process or real STDIO SDK client: all 21 tool schemas; the release tool's non-read-only/non-idempotent annotations; the instruction prefix; modern discovery/tool/resource results; unsupported protocol-version rejection; approval separation; and a fresh release fence. Then run all locked MCP, capability, egress, approval, restart, and legacy regression suites. Both owned project-scoped examples already invoke `uv run --locked python -m reglineage mcp`.

### Dependency/configuration pins

- Dependency patch: pin exactly `mcp==2.0.0` in `pyproject.toml` and regenerate `uv.lock`; no version range or alternate SDK.
- Configuration patch: the factory must use Agent 5's shared durable database/configuration paths. Do not accept database paths, credentials, table names, or fields through MCP arguments.

Final alignment verdict: **ALIGNED** for Agent 4's owned adapter/protocol/Skill/examples scope. Full DataHub-backed DEMO-01, repaired-tool DEMO-10, and real-client NS-13 inheritance evidence is explicitly `SKIPPED_BY_SCOPE` here and remains assigned to Agents 5/6; none is claimed by this report.
