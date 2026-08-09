# Terminal-first implementation agent plan

Dependency graph (do not add workstreams or reorder):

**Agent 1 → Agents 2, 3, and 4 concurrently → Agent 5 → Agent 6 → optional Agent 7 → Agent 8**

## Shared ownership rule

Existing shared modules, dependency files, CLI files, configuration, composition, and existing tests are Agent 5-owned. Specialists request exact integration patches rather than edit them. Each specialist owns only the new roots and report listed below. `.agent-loop/state.yaml` remains root-orchestrator-owned.

## Agent 1 — capability runtime and contract bootstrap

- Source: `src/reglineage/runtime/**`
- Tests: `tests/capability/**`
- Architecture: `docs/architecture/capability-runtime-contract.md`
- Product contract and plan: `docs/NORTH_STAR.md`, `docs/implementation/AGENT_PLAN.md`
- Report: `docs/implementation/north-star/agent-01-capability-runtime.md`
- One-time skeleton ownership: the other seven reports under `docs/implementation/north-star/`

## Agent 2 — real data replay and registered tools

- New source root: `src/reglineage/replay/**`
- New test root: `tests/replay/**`
- New fixture root: `tests/fixtures/nyc_taxi/**`
- New example root: `examples/nyc_taxi/**`
- Skill/example root: `skills/reglineage-nyc-taxi/**`
- Report: `docs/implementation/north-star/agent-02-real-data-and-tools.md`
- Integration requests to Agent 5: exact CLI/configuration/composition exports needed to start replay or expose registered tools.

## Agent 3 — DataHub change polling and event production

- New source root: `src/reglineage/monitoring/**`
- New test root: `tests/monitoring/**`
- New fixture root: `tests/fixtures/governance_events/**`
- New example root: `examples/governance_events/**`
- Skill/example root: none; DataHub MCP/Skill remains read-oriented and is not duplicated.
- Report: `docs/implementation/north-star/agent-03-datahub-contextpatch.md`
- Integration requests to Agent 5: exact DataHub adapter, configuration, and runtime-composition calls needed for polling.

## Agent 4 — deterministic repair and verified ContextPatch publication

- New source root: `src/reglineage/repair/**`
- New test root: `tests/repair/**`
- New fixture root: `tests/fixtures/repairs/**`
- New example root: `examples/repairs/**`
- Skill/example root: `skills/reglineage-repair/**`
- Report: `docs/implementation/north-star/agent-04-mcp-terminal.md`
- Integration requests to Agent 5: exact database/DataHub adapter, CLI/configuration, approval-boundary, and composition calls required for candidate validation and verified activation.

## Agent 5 — shared integration and MCP

- Owns edits to existing shared source, dependency, CLI, configuration, composition, and shared test modules.
- Owns new integration roots selected after reviewing Agents 2–4 handoffs.
- Report: `docs/implementation/north-star/agent-05-integrated-vertical-slice.md`
- May create `docs/implementation/NORTH_STAR_STATUS.md` after specialist commits are merged.

## Agent 6 — demo evidence

- Owns the reproducible demo runner, evidence capture, and durable judge artifacts assigned after Agent 5 integration.
- Report: `docs/implementation/north-star/agent-06-benchmark-and-claims.md`

## Agent 7 — optional browser console

- Optional and begins only if the terminal/MCP proof is complete and deadline-safe.
- Owns the assigned secondary browser approval/evidence surface and its tests.
- Report: `docs/implementation/north-star/agent-07-approval-console.md`

## Agent 8 — release verdict

- Read-only verification except for its report and final status matrix updates explicitly assigned by the root.
- Report: `docs/implementation/north-star/agent-08-release-verdict.md`
