# Devpost submission draft

> Draft only. Video, hosted-demo, and homepage links are intentionally omitted until they resolve and can be verified safely. Historical Phase 3A live loopback analytics integration passed; the new runtime correction round-trip and terminal/MCP capture are pending, and no capture file is currently committed.

## Title

RegLineage — Governed capabilities and repair handoffs for coding agents

## Tagline

Agents inherit approved corrections, not stale context.

## Inspiration

Coding agents can inherit a plan and move quickly while the DataHub or source evidence underneath it changes. A stale approval should not become ambient authority, and a model should not be allowed to repair governance by inventing SQL or mutating controls. RegLineage makes that boundary executable.

## What it does

RegLineage is a terminal-first governed MCP runtime for Claude Code, Codex, and other agents. An explicit human-approved plan issues immutable capabilities for `ACCESS`, `COMPUTE`, `MODEL_CONTEXT`, `DESCRIBE`, and `PUBLISH`. An action-triggered check compares the plan-bound policy set, exact DataHub field evidence, and keyed source snapshots. A relevant change suspends only operations whose registered resources intersect the change. Its exact agent surface is `list_registered_analyses`, `get_capability`, `issue_capability`, `check_capability`, `execute_registered`, `get_repair_proposal`, `get_correction_handoff`, and `inherit_correction`.

The runtime has one fixed repair recipe: for the registered demo field only, restore an observed `DENY` processing control to the registered `ALLOW_TOKENIZED` control. The proposal accepts no caller-selected target, value, SQL, or policy text. Repair approval and application are terminal-only and hash-bound. Application performs compare-before-write, changes only that control, and requires fresh post-read of its exact expected hash. It changes no source row and opens a replacement analysis whose plan and result require independent approvals. After the existing strict analytics publication succeeds, a separate terminal action publishes and reads back one correction Context Document and builds an immutable handoff. Another agent freshly verifies that handoff and receives only a no-broader `MODEL_CONTEXT`/`DESCRIBE` successor—not approval authority or authenticated identity. Source drift is detected and selectively suspended, but this slice has no automatic source-repair recipe.

The product lead selects one registered California fitness-retention analysis: which eligible cohort shows higher week-two abandonment, and what should the team test next? Organization-approved policy and explicit human workflow gates define the allowed use; regulatory evidence may only restrict it; configured source permission flags determine eligible demo records. DataHub stores and serves that evidence with schema, field governance, ownership, quality, lineage, and drift state. RegLineage owns the template, resolves and enforces the current contract, executes the fixed analysis, and frames the cautious proposal. Neither DataHub nor RegLineage determines legal compliance or lawfulness. Policy-context completeness is bounded to the registered demo corpus and known applicable documents, not the enterprise or legal universe.

RegLineage presents the aggregate-only contract and waits at an explicit demo plan gate. The submitted reviewer principal is checked against the contract but is not authenticated.

In the preserved browser fitness workflow, RegLineage rereads DataHub immediately before source access. Relevant drift permanently invalidates the approval before the external read-only DuckDB gateway is called. Revalidation is action-triggered; there is no continuous watcher between lifecycle actions.

When the contract is current, the fixed template filters adults and configured source permission flags, tokenizes email before joins, and returns an Insight Brief: week-two abandonment is 78.3% (18 of 23) in one eligible cohort versus 20.0% (5 of 25) in another, a 58.3-point and 3.9× descriptive gap. The cohorts differ across plan difficulty, workout frequency, subscription tier, and recovery trend. The brief proposes designing—not rolling out—a randomized test that isolates one plan-experience factor. A product decision is still required; the multifactor contrast identifies neither cause, the best factor to test, nor expected lift.

Two permission-ineligible records are excluded and one small cohort is withheld without revealing its dimensions or size. The configured flags are not claimed as fresh enterprise consent state, and the deterministic synthetic snapshot supports no historical trend, persistence estimate, revenue value, ROI, causal effect, or generalization. A separate unauthenticated result gate precedes explicit publication. Fresh DataHub readback verifies the published graph and persisted execution-time source-anchor hash at receipt construction; it does not reread current source tables or establish current source freshness. Publication and the scoped receipt are supporting evidence rather than the headline product.

## The judge moment

An agent receives scoped capabilities from an independently approved plan. Change `reglineage_probe_customer_profiles#email` governance outside RegLineage, then explicitly call the MCP change check. It records the changed field and suspends only affected operations before source access. MCP can derive the deterministic repair proposal, but cannot approve or apply it. The workflow requires an operator to enter the exact proposal through an interactive, hash-bound terminal gate; this is not authenticated identity proof. Compare-before-write restoration is freshly read back and opens a replacement session while the old approval stays behind. The replacement must earn a new plan approval, execute under current capabilities, pass result review, publish through the existing strict writer, and obtain verified correction-Document readback before a handoff can be built. A second agent then inherits it with `approval_transfer: false`.

## How we built it

- DataHub Core/SDK for Context Documents, schema, field governance, ownership, quality, publication, and fresh readback
- A canonical hash-validated policy contract with a fingerprint of the registered applicable context
- Python 3.11 and a deterministic state machine with separate plan/result approvals
- DuckDB 1.3.2 behind an exact four-table, read-only source gateway
- Keyed-HMAC source fingerprints and HMAC-tokenized joins
- FastAPI review UI on port 8000
- Deterministic recorded-demo guidance; when separately configured, an optional model may return typed intent/navigation directives that the service validates, but it cannot authorize, author policy or SQL, access source rows, approve, execute, publish, mutate DataHub, or directly set or bypass workflow state
- A dependency-free stdio MCP server with an exact eight-tool allowlist and no approval, repair-application, SQL, policy-authoring, arbitrary-mutation, or DataHub-publication action
- Insert-only capability, change, repair, correction, and handoff records in SQLite
- A portable read-only `datahub-purpose-bound-analysis` Skill as the agent-facing open-source contribution

## Challenges

The central challenge was eliminating authorization by absence. An empty document search, malformed relevant document, historical collision, or missing readback aspect must not fall through to a usable plan or successful receipt. Live DataHub versions also expose field governance and fine-grained lineage through different aspect shapes, so the verifier had to observe actual state without expected-value fallbacks.

## Accomplishments

- Exact zero-policy regression fails closed.
- Live mode cannot fall back to fixture rows and requires `REGLINEAGE_DUCKDB_PATH`.
- Governance drift invalidates before a source query.
- The exact 78.3% versus 20.0%, +58.3-point, 3.9× comparison is derived from approved aggregates.
- Two permission exclusions are counted; one small cohort is withheld without dimensions, size, or a reconstructive total.
- Publication requires the actual Flow, Job, Dataset, Document, schema, inlets/outlet, dataset lineage, fine-grained lineage, and integrity anchors.
- Six redacted deterministic artifacts are regenerated only by an explicit flag and byte-compared in normal runs.

## What we learned

Hash binding is useful only when every relevant input participates and every boundary rereads the authority. “Expected lineage” is not observed lineage. Regulatory evidence should restrict or escalate, never quietly become an authorization grant. A useful receipt must also state what it does not prove.

## What's next (roadmap, not current capability)

Production authentication and separation of duties remain required before real reviewers rely on the gates. Add a fixed source-repair recipe only when a concrete registered source demands one, add two or three templates before a generalized registry, and add event-driven monitoring only after the explicit action-triggered ledger proves useful. The current runtime deliberately has one template and one fixed control-repair recipe.

## Built with

DataHub, Python, DuckDB, FastAPI, uv, Docker, SVG, and a DataHub Skill.

Any hosted walkthrough uses synthetic application mode and is labeled synthetic; it is not live DataHub evidence.
The new CLI control repair and correction publication paths are limited to explicitly enabled loopback DataHub; synthetic correction publication remains an in-process test boundary.
