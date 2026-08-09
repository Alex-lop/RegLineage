# Judge checklist

> **Current status:** the locked local runtime, legacy suites, and deterministic rehearsal pass. A live SDK correction round-trip and terminal/MCP capture are still pending; do not label synthetic evidence live.

## Before recording

- [ ] The exact submission commit passes the locked unit, capability, e2e, and rehearsal commands.
- [ ] A stable 32+ byte `REGLINEAGE_TOKENIZATION_KEY` is present in every process sharing the runtime database.
- [ ] Live mode, loopback GMS, external DuckDB, and explicit mutation enablement are configured only if the recording actually uses live DataHub.
- [ ] Claude Code and Codex are separate MCP processes pointed at the same runtime database and DataHub, with no secrets visible.
- [ ] The terminal is interactive; submitted client and reviewer names are visibly described as unauthenticated labels.
- [ ] The exact eight MCP tools are visible and no approval, repair-application, SQL, policy-authoring, mutation, or publication tool appears.

## Required proof beats

- [ ] Terminal starts the one registered fitness analysis and shows its deterministic aggregate-only plan.
- [ ] An operator enters the exact displayed plan hash through the interactive terminal gate; the gate is absent from MCP and is visibly described as unauthenticated.
- [ ] The first client lists the registry, issues a five-operation scoped capability, and shows its field-grant and governance hashes.
- [ ] An administrator outside RegLineage changes only `customer_profiles#email` from `ALLOW_TOKENIZED` to `DENY`, and the changed control is visible in DataHub.
- [ ] `check_capability` records the exact changed field and suspends only the intersecting operations before another source load; unaffected `MODEL_CONTEXT` and `DESCRIBE` scopes remain unchanged.
- [ ] `get_repair_proposal` returns the sole fixed `DENY` → `ALLOW_TOKENIZED` recipe with exact before/after hashes and no caller-selected target, value, SQL, or policy text.
- [ ] A person approves the proposal hash in the terminal. Applying it performs compare-before-write, changes only that control, and proves the exact postcondition through a fresh read.
- [ ] Repair opens a distinct `PLAN_AWAITING_REVIEW` replacement session; no old plan or result approval transfers.
- [ ] The replacement separately receives plan approval, scoped execution, result approval, and strict base DataHub publication/readback.
- [ ] Terminal correction publication writes only one Context Document related to the existing graph, then freshly verifies the exact schema, types, inlets/outlet, five lineage edges, fine lineage, and anchors.
- [ ] Terminal builds the receipt-bound handoff. The second client freshly verifies and inherits it with `approval_transfer: false` and no `ACCESS`, `COMPUTE`, or `PUBLISH` fields.
- [ ] No raw row, email, direct identifier, linkage token, suppressed cohort, credential, reviewer override, or source path appears.

## Before submission

- [ ] Every shown result is labeled `SYNTHETIC`, `LOCAL_DETERMINISTIC`, or genuinely observed live SDK evidence.
- [ ] The narration makes no compliance, legal, causal, continuous-monitoring, or authenticated-identity claim.
- [ ] Screenshot and video files exist, were inspected, contain no secrets, and match the exact public commit.
- [ ] Public repository, CI, project, and video links are added only after each resolves successfully.
