# RegLineage North Star

This document is the protected product contract for the terminal-first RegLineage pivot. After the Agent 1 contract commit is accepted, implementation evidence may request a product-level change but must not silently weaken, reinterpret, or expand this contract.

## Product thesis

RegLineage is the real-time regulatory control layer for AI data agents. It is a client-neutral, governed MCP runtime that deterministically authorizes registered analyses, detects relevant policy, permission, consent, schema, lineage, or quality changes, restricts only affected capabilities, proposes a safe repair, requires exact human approval, changes the database or control, verifies DataHub writeback, and lets later Claude Code, Codex, or other clients inherit the approved correction.

The host client handles conversation. RegLineage handles authorization, execution, invalidation, repair, evidence, and publication. RegLineage does not contain another autonomous LLM loop.

## Judge-facing proof

A live-replayed historical data change or injected DataHub governance change made one approved analysis unsafe; RegLineage caught the downstream impact, suspended only the affected capability, kept an unrelated fallback active, repaired the data contract after human approval, wrote the verified decision and lineage to DataHub, and a fresh second client inherited the safer context.

## Required demo loop

- **DEMO-01 — Governed discovery.** A Claude-facing MCP client discovers governed DataHub context and registered analyses.
- **DEMO-02 — Replay, execution, and release gates.** Checksum-verified, real historical NYC Taxi rows replay under an accelerated clock; an approved registered plan executes into a sealed, hash-bound result candidate; and a separate human result approval plus a fresh boundary check occurs before the useful aggregate is released.
- **DEMO-03 — External governance mutation.** An external administrator injects a DataHub governance change affecting `PULocationID`.
- **DEMO-04 — Detection and deterministic impact.** Polling detects the changed fingerprint and deterministic impact analysis finds the intersecting lease, fields, tool, and lineage.
- **DEMO-05 — Selective restriction.** The intersecting zone lease enters `PENDING_REVALIDATION` when the event is accepted, affected boundaries fail closed during revalidation, deterministic confirmation transitions it to `SUSPENDED` rather than `REVOKED`, and the overall-revenue lease remains `ACTIVE`.
- **DEMO-06 — Bound repair proposal.** RegLineage proposes a fixed, deterministic borough-aggregation repair bound to the event, snapshots, DDL, tests, and hashes.
- **DEMO-07 — Separate repair approval.** A human approves the exact repair through a separate terminal or browser boundary.
- **DEMO-08 — Inactive physical candidate.** RegLineage creates and validates a physical candidate view without activating it prematurely.
- **DEMO-09 — Verified institutional writeback.** RegLineage publishes and freshly reads back with hash verification the Dataset, Flow, Job, fine-grained field lineage, decision DataHub Context Document, and defined ContextPatch representation.
- **DEMO-10 — Replacement and portability.** After verified readback, the versioned borough-repair tool becomes available, a new replacement lease activates, the old lease becomes `SUPERSEDED`, and a fresh Codex-facing process discovers the repaired tool, obtains a fresh plan approval, executes a sealed result candidate, obtains separate result approval, passes the final egress check, and uses the corrected context.

## Non-negotiable invariants

- **NS-01 — Scoped enforcement.** The enforcement unit is an immutable, scoped capability lease, not the entire Claude or Codex client.
- **NS-02 — Complete lease binding.** A lease binds tool and version, purpose, jurisdiction, datasets, fields, operations, transformations, row/cohort constraints, output class, policy and permission hashes, metadata and lineage hashes, source watermark, approvals, issue time, expiry, and client attribution.
- **NS-03 — Selectivity.** Irrelevant changes do not suspend a lease or unrelated tools.
- **NS-04 — Ambiguity fails closed at affected boundaries.** Ambiguous relevant changes enter `PENDING_REVALIDATION` and block only intersecting source, egress, release, mutation, or publication boundaries.
- **NS-05 — Exact suspension or revocation.** Confirmed restrictions suspend the exact affected capability. Explicit prohibition, consent withdrawal, permission expiry, or confirmed critical breach may revoke that exact capability.
- **NS-06 — Replacement, never revival.** Revalidation or repair issues a new lease. An old lease or approval is never mutated, revived, or silently reused.
- **NS-07 — Fresh boundary enforcement.** Recheck the lease and monotonic policy epoch before source open, after execution, before result release, before database commit, and before DataHub publication. An event arriving during execution or before release stops affected egress.
- **NS-08 — Registered execution only.** Only versioned registered tools and fixed reviewed repair recipes may execute. No arbitrary or model-authored SQL.
- **NS-09 — Separation of duties.** An LLM or MCP client may request approval and inspect status, but may not approve its own plan, result, repair, ContextPatch, database mutation, or publication.
- **NS-10 — Safe egress.** No raw rows, direct identifiers, suppressed values, secrets, credentials, or reviewer overrides may leave the runtime.
- **NS-11 — Verified writeback before activation.** Database validation without successful DataHub publication and fresh readback never activates a replacement capability.
- **NS-12 — Durable, reconstructable evidence.** Decisions, transitions, approvals, evidence, and ContextPatches are immutable or append-only, canonical-hash-bound, idempotent, and reconstructable after restart.
- **NS-13 — Shared institutional memory.** DataHub is durable institutional memory. Claude and Codex observe the same approved context and decision hashes from separate processes.
- **NS-14 — Truthful evidence labels.** Every claim is truthfully labeled as observed, inferred, historical, live-replayed, injected, or legacy-synthetic. Polling is not called CDC and historical replay is not called current traffic.
- **NS-15 — Preserve the governance foundation.** Preserve the existing deterministic governance engine, `ACCESS`/`COMPUTE`/`MODEL_CONTEXT`/`DESCRIBE`/`PUBLISH` decisions, plan and result approvals, metadata binding, field minimization, tokenization, cohort suppression, append-only evidence, DataHub readback, regulatory workflow, legacy fitness workflow, and their tests.

## Truth rules

- Use **OBSERVED** only for state directly read or measured at the stated boundary.
- Use **INFERRED** only for deterministic conclusions derived from identified observed inputs.
- Use **HISTORICAL** for source records whose event time precedes the demonstration.
- Use **LIVE_REPLAYED** for checksum-verified historical records emitted during the demonstration under an accelerated clock; this is not current traffic.
- Use **INJECTED** for a deliberate external test or demonstration change.
- Use **LEGACY_SYNTHETIC** for the preserved fitness workflow and its generated fixtures.
- Describe the required governance detector as polling. Do not call it CDC.
- Do not claim legal compliance, lawful use, authenticated identity, current traffic, or autonomous legal determination unless separately and genuinely implemented and proven.

## Scope cuts

- No generic chatbot, generic analytics dashboard, prompt database, policy-search product, or arbitrary text-to-SQL system.
- No Kafka, Debezium, Bank of Anthos, Postgres migration, LangGraph, vector database, or additional dataset before the deadline.
- No autonomous legal or compliance determination.
- No runtime rewriting of `SKILL.md`, `CLAUDE.md`, or `AGENTS.md` from user feedback.
- No authenticated-identity claim unless authentication is genuinely implemented.
- Claude Code is the primary demonstration client; Codex is the portability proof.
- The terminal/MCP vertical slice is required. The browser is an optional secondary approval and evidence console.
- DataHub MCP and Skills remain available for read-oriented organizational discovery. RegLineage MCP owns governed source execution, capability enforcement, approval requests, repair execution, and publication verification. Do not rebuild DataHub's general navigator.

## Deadline priority

The terminal/MCP vertical slice and the judge-facing proof are the priority for the August 10, 2026, 5:00 p.m. EDT deadline. Optional browser work, new infrastructure, broader datasets, and generalized abstractions must not displace the required demo loop or its evidence.

## Preserved working foundations

- deterministic policy resolution;
- `ACCESS`, `COMPUTE`, `MODEL_CONTEXT`, `DESCRIBE`, and `PUBLISH` field decisions;
- independent plan and result approvals;
- immutable typed snapshots and canonical hashes;
- fail-closed source and publication boundaries;
- source-boundary telemetry;
- tokenization and cohort suppression;
- append-only evidence;
- strict DataHub publication and fresh readback;
- existing regulatory and legacy fitness workflows.

## Implementation-evidence index

| Agent | Evidence report | Responsibility |
|---|---|---|
| 1 | [Capability runtime contract](implementation/north-star/agent-01-capability-runtime.md) | North-Star bootstrap; immutable leases, impact, state transitions, fencing, boundary checks, SQLite replay |
| 2 | [Real data and tools](implementation/north-star/agent-02-real-data-and-tools.md) | Checksum-verified NYC Taxi replay, registered tools, fixed repair recipe, and inactive physical candidate |
| 3 | [DataHub and ContextPatch](implementation/north-star/agent-03-datahub-contextpatch.md) | DataHub polling, deterministic impact, demo mutation, ContextPatch, and publication representation |
| 4 | [MCP terminal](implementation/north-star/agent-04-mcp-terminal.md) | Isolated client-neutral MCP server/protocol plus portable Skill and examples |
| 5 | [Integrated vertical slice](implementation/north-star/agent-05-integrated-vertical-slice.md) | Shared composition, configuration, CLI, dependencies, and end-to-end wiring |
| 6 | [Benchmark and claims](implementation/north-star/agent-06-benchmark-and-claims.md) | Reproducible judge loop, durable proof, benchmark, and claim audit |
| 7 | [Approval console](implementation/north-star/agent-07-approval-console.md) | Optional secondary approval/evidence console |
| 8 | [Release verdict](implementation/north-star/agent-08-release-verdict.md) | Independent final verification and truthful release decision |
