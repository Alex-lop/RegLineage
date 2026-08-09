# Agent 4 — MCP Terminal

- North-Star contract commit: `69737275382cdf0352958d208c94636dcb53a634`
- Dependency commit: `69737275382cdf0352958d208c94636dcb53a634`
- Canonical `docs/NORTH_STAR.md` Git blob hash: `672d24306b1ab8e6d3bdee7c972f591ca7776094`
- Status: PARTIAL
- Alignment: PARTIALLY_ALIGNED

## OWNED REQUIREMENTS

| ID | Obligation | Status | Implementation path | Evidence |
|---|---|---|---|---|
| DEMO-01 | Expose governed DataHub context and registered analyses through an isolated client-neutral MCP server/protocol | PARTIAL | `src/reglineage/mcp_runtime/server.py`; `TerminalBackend.discover_governed_context`; `TerminalBackend.list_registered_analyses` | `test_initialize_modern_discovery_and_stable_schemas`; `test_real_newline_framing_initialization_and_tool_listing`; Claude Code configured the server but left it pending explicit project approval, so no Claude context-inheritance claim is made |
| DEMO-05 | Return the exact restricted capability, blocked scope, safe alternatives, and valid next actions | PASS | uniform `GovernedResponse`; `reglineage.capability_status` | `test_suspended_capability_exposes_unaffected_alternative_and_next_actions`; `test_event_between_result_approval_and_release_fails_fresh_egress` |
| DEMO-07 | Expose exact repair approval requests/status while keeping approval outside the MCP client | PASS | `reglineage.propose_safe_repair`; `request_repair_approval`; `repair_status` | `test_repair_and_context_patch_requests_never_grant_approval` |
| DEMO-10 | Let fresh Claude/Codex processes discover and use the verified replacement through the same protocol | PARTIAL | dual-era STDIO server; portable Skill; Claude/Codex setup examples; durable backend contract | `test_restart_and_two_durable_processes_share_decision_hashes`; real Codex CLI listed the injected server as enabled; real Claude CLI discovered a project-scoped server but reported `Pending approval`; no real repaired-tool invocation occurred |
| NS-08 | Expose only versioned registered tools and reviewed recipes, never arbitrary SQL | PASS | closed JSON Schemas; 21 named tools; no generic query or mutation handler | `test_malformed_arbitrary_sql_and_self_approval_calls_fail_before_backend`; tool-list schema assertion |
| NS-09 | Prevent MCP/client self-approval across plan, result, repair, ContextPatch, and publication boundaries | PASS | request/status-only approval tools; no approval-grant method | `test_result_is_sealed_until_separate_exact_human_approval`; `test_repair_and_context_patch_requests_never_grant_approval`; self-approval/override call assertions |
| NS-10 | Keep raw rows, identifiers, suppressed values, secrets, credentials, and overrides out of MCP results | PASS | closed input schemas; recursive response egress screen; safe internal-error envelope | `test_safe_egress_blocks_backend_rows_identifiers_and_internal_details`; arbitrary-SQL/override assertions |
| NS-13 | Preserve identical approved context and decision hashes across fresh client processes | PARTIAL | backend is injected and durable rather than session-owned; server holds no institutional state | `test_restart_and_two_durable_processes_share_decision_hashes` proves two simultaneous processes plus restart; real Claude/Codex and DataHub inheritance await Agent 5 integration |
| NS-14 | Preserve the exact truth-label vocabulary and avoid overclaiming client or traffic evidence | PASS | `EvidenceStatement` requires Agent 1 `TruthLabel`; Skill and examples require truthful labels | instruction/schema tests; client evidence labeled `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST`, Codex listing, and Claude pending approval rather than context inheritance |

## IMPLEMENTED BEHAVIOR

`reglineage.mcp_runtime` is a thin client-neutral adapter, not an agent loop. It implements newline-delimited STDIO JSON-RPC, the MCP `2026-07-28` `server/discover` path, legacy `2025-11-25`/`2025-06-18`/`2025-03-26` initialization, tool/resource listing, structured tool responses, and an injected typed `TerminalBackend`. It does not own conversation, approval authority, arbitrary data access, SQL, or a generic mutation endpoint.

The first 512 instruction characters state registered/versioned-tools-only execution, separate exact human approval, and the prohibition on arbitrary SQL/generic mutation. Every tool has a closed input schema and the same typed response envelope: state, reason, affected capability, exact scope, unaffected alternatives, repair proposal ID, evidence hashes, DataHub URNs, valid next actions, truth-labeled evidence, and a safe payload.

The 21 tools cover system status; governed context; registered analyses; plan creation/request/status; analysis and capability status; registered execution; sealed result status; result approval request/status and freshly fenced release; change events; fixed repair proposal/request/status; hash-only ContextPatch submission/status; publication approval request; and fresh publication verification. There is no tool that grants approval, accepts SQL, accepts caller-supplied tables/fields, accepts a ContextPatch body, exposes credentials, or performs generic mutation.

The acceptance backend under `tests/mcp_runtime/support.py` is deliberately test-only. It uses the real Agent 1 `CapabilityRuntime` for source/post-execution/result-release boundaries, sealed `ResultCandidate` records, selective event invalidation, result staleness, suspension, and the unaffected overall-revenue lease. A separate SQLite store simulates externally granted human approval and proves two processes/restarts see identical durable requests and decision hashes. Its fixed aggregate is protocol evidence, not NYC Taxi execution or DataHub evidence.

Public interfaces:

- `MCPServer(backend).handle(message)` for deterministic protocol tests and embedding;
- `serve_stdio(backend)` for real STDIO framing;
- `python -m reglineage.mcp_runtime --factory module:function` for trusted local composition;
- `TerminalBackend`, `GovernedResponse`, `EvidenceStatement`, and `ToolDenied` for Agent 5 integration;
- project-scoped Claude Code and Codex examples plus `skills/reglineage-runtime/SKILL.md`.

## VERIFICATION

| Command or test | Observed result | Evidence artifact |
|---|---|---|
| Pre-edit `git rev-parse HEAD`; `git status --short --branch`; `git rev-parse HEAD:docs/NORTH_STAR.md` | exact dependency `69737275382cdf0352958d208c94636dcb53a634`; clean branch; blob `672d24306b1ab8e6d3bdee7c972f591ca7776094` | Git output reproduced in handoff |
| `uv run --locked python -m unittest discover -s tests/mcp_runtime -v` | PASS, 10 tests | `tests/mcp_runtime/test_protocol.py`; `tests/mcp_runtime/test_stdio.py`; `tests/mcp_runtime/support.py` |
| `uv run --locked python -m unittest discover -s tests/capability -v` | PASS, 33 tests | `tests/capability/**` |
| locked 141-test governance command from Agent 1 report | PASS, 141 tests after implementation | existing named unit modules in the handoff command |
| `uv run --locked python -m unittest tests.unit.test_egress tests.unit.test_egress_api tests.unit.test_agent_phase3a tests.unit.test_video_ready_api` | PASS, 40 tests | existing agent/egress/API tests |
| `uv run --locked python -m compileall -q src/reglineage/mcp_runtime tests/mcp_runtime` | PASS | owned source/test roots |
| `codex -c <project-scoped reglineage MCP overrides> mcp list` and `... mcp get reglineage` | real Codex CLI listed `reglineage` enabled over STDIO; this did not invoke a tool or prove inherited context | exact command in handoff; label `CODEX_CONFIG_LISTING_ONLY` |
| temporary-project `claude mcp add --scope project ...`; `claude mcp list` | real Claude Code CLI wrote only a temporary `/private/tmp` project config, discovered `reglineage`, and reported `Pending approval`; no global or repository config changed | exact command in handoff; label `CLAUDE_CONFIG_DISCOVERED_PENDING_APPROVAL` |
| first-512-character assertion | PASS inside MCP suite | `test_instructions_first_512_characters_state_hard_boundaries` |
| `git diff --cached --check && git diff --check` | PASS, no whitespace errors | Git output reproduced in handoff |
| ownership and protected-blob audits | PASS, all 13 changed paths are in Agent 4 roots; protected blob unchanged | Git output reproduced in handoff |

Truthful behavior labels:

- `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST`: all tool behavior, approvals, restart, two-process, fencing, and egress assertions;
- `CODEX_CONFIG_LISTING_ONLY`: actual Codex CLI listing/get, without a tool invocation;
- `CLAUDE_CONFIG_DISCOVERED_PENDING_APPROVAL`: actual Claude project-config discovery, without user approval or a tool invocation;
- `INJECTED`: the acceptance governance change;
- no claim of live DataHub, current traffic, real NYC Taxi replay, authenticated identity, Claude/Codex context inheritance, or full MCP conformance.

## PRESERVED FOUNDATIONS

No existing source, shared dependency/configuration/CLI/composition file, existing test, DataHub Skill, workflow store, capability runtime, or DataHub adapter/publisher was edited. The adapter imports Agent 1's truth vocabulary only; its acceptance backend routes through the existing immutable capability runtime. The existing deterministic governance engine, `ACCESS`/`COMPUTE`/`MODEL_CONTEXT`/`DESCRIBE`/`PUBLISH` decisions, independent plan/result approvals, source boundary, field minimization, tokenization, cohort suppression, append-only evidence, strict DataHub readback, regulatory workflow, and legacy fitness workflow remain unchanged. The 33-, 141-, and 40-test locked suites passed after implementation.

The new runtime Skill explicitly preserves the division of responsibility: the existing DataHub Skill/MCP remains the broader read-only organizational discovery surface; RegLineage MCP owns registered execution, capability enforcement, approval requests/status, repair orchestration requests, and publication verification.

## LIMITATIONS AND UNRESOLVED RISKS

- Agent 5 has not yet supplied `reglineage.composition:create_mcp_backend`; the examples intentionally point at that missing shared integration factory. The isolated server is executable today only with an injected backend such as the acceptance fixture.
- Agent 2 replay/registered tools and Agent 3 polling/ContextPatch/publication packages were concurrent and unavailable at this dependency commit. Real NYC Taxi execution, DataHub polling/writeback/readback, replacement activation, and repaired-tool discovery are not claimed here.
- Actual Claude Code did not approve the temporary project MCP configuration. Codex only listed/read the configuration. Neither actual client invoked a tool, inherited a decision hash, or used a repaired capability.
- The official Python MCP SDK is absent from `pyproject.toml`/`uv.lock`, which are Agent 5-owned. This implementation therefore uses the Python standard library and tests the required tools/resources subset against the current wire shapes. It does not claim the official MCP conformance suite. No dependency pin is required by this commit.
- STDIO client attribution is self-reported metadata, not authenticated identity. Production reviewer identity and approval remain outside MCP.
- The response egress screen is a final denylist guard, not a substitute for constructing metadata-only domain responses. Agent 5's backend must never assemble raw or suppressed values before returning `GovernedResponse`.

## NORTH-STAR TENSIONS

None. The PARTIAL items are integration/client-evidence dependencies already assigned to Agent 5/6, not requests to change `docs/NORTH_STAR.md`.

## HANDOFF INTERFACES

### Exact Agent 5 composition request

1. Create the shared factory at exactly `reglineage.composition:create_mcp_backend` with no arguments and return an object satisfying `TerminalBackend`. Keep all durable services outside the MCP server instance so restart/new-client reads reconstruct the same records.
2. Inject Agent 1 `CapabilityRuntime`, Agent 2 registered analysis/replay/execution/repair services, Agent 3 monitoring/ContextPatch/publication services, the existing separate approval stores, and strict DataHub fresh-readback services. Do not have the adapter approve anything.
3. Implement the exact 21 method names declared on `TerminalBackend`. Map discovery/context/publication reads to DataHub-backed observed records; map registered analysis/execute/fixed repair to Agent 2; map capability status/release fences to Agent 1; map change/ContextPatch/publication state to Agent 3; map request/status methods to append-only external human approval records.
4. Before result release, require the exact separately approved result hash, reject any `ResultImpact`, and call `CapabilityRuntime.enforce_boundary(..., Boundary.RESULT_RELEASE, ...)` with the current expected lease hash, lease-bound plan approval hash, fencing epoch, and policy epoch. Perform equivalent fresh Agent 1 boundary checks before database commit and DataHub publication in the integrated workflow.
5. Return only `GovernedResponse`. Provide the exact affected lease/tool/version/state/scope, unaffected active alternatives, repair ID, canonical hashes, DataHub URNs, valid next actions, and truth labels. Never return raw rows, suppressed values, direct identifiers, secrets, credentials, source paths, reviewer overrides, query text, or internal exception text.
6. Add the shared CLI entry without changing this package:

```diff
diff --git a/src/reglineage/cli.py b/src/reglineage/cli.py
@@
+    sub.add_parser("mcp", help="Run the governed RegLineage STDIO MCP server")
@@
+    if args.command == "mcp":
+        from reglineage.composition import create_mcp_backend
+        from reglineage.mcp_runtime import serve_stdio
+
+        backend = create_mcp_backend()
+        try:
+            serve_stdio(backend)
+        finally:
+            close = getattr(backend, "close", None)
+            if callable(close):
+                close()
+        return 0
```

7. Keep `python -m reglineage.mcp_runtime --factory reglineage.composition:create_mcp_backend` working because both project-scoped examples use it. If Agent 5 prefers `python -m reglineage mcp`, update both owned examples after cherry-pick or ask Agent 4/root to do so before final merge.

### Dependency/configuration pins

- Dependency patch: **none**. The isolated server uses only the standard library and existing RegLineage packages; do not add the MCP SDK solely for this implementation.
- Configuration patch: the factory must use Agent 5's shared durable database/configuration paths. Do not accept database paths, credentials, table names, or fields through MCP arguments.

Final alignment verdict: **PARTIALLY_ALIGNED**. The isolated governed protocol, approval separation, selective restriction, safe egress, restart, and two-process contracts pass. Full DEMO-01/DEMO-10 and NS-13 require Agent 5 integration plus separately approved real Claude/Codex invocations against shared DataHub-backed state.
