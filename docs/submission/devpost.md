# Devpost submission draft

> Draft only. Video, hosted-demo, and homepage links are intentionally omitted until they resolve and can be verified safely.

## Title

RegLineage — Revocable governed decision briefs on DataHub

## Tagline

DataHub changed. RegLineage refused to touch the data.

## Inspiration

Product and operations leaders need to know what to test next, but sensitive-data work can otherwise require separate analytics and privacy-review projects. RegLineage turns DataHub governance into an exact, revocable execution contract so a useful aggregate insight exists only while that contract remains current.

## What it does

The user selects one registered California fitness-retention analysis and the decision to determine what to test next. RegLineage resolves a canonical Data Use Policy and restrictive regulatory evidence from DataHub, reads field governance, presents the exact aggregate-only use contract, and waits at an explicit demo plan gate. The submitted reviewer principal is checked against the contract but is not authenticated.

Immediately before source access, RegLineage rereads DataHub. Relevant drift permanently invalidates the approval before the external read-only DuckDB gateway is called. Revalidation is action-triggered; there is no continuous watcher between lifecycle actions.

When the contract is fresh, the fixed template filters adults and configured source permission flags, tokenizes email before joins, and returns an Insight Brief: week-two abandonment is 78.3% (18 of 23) in one approved cohort versus 20.0% (5 of 25) in another, a 58.3-point and 3.9× descriptive gap. The demo flags are not claimed as fresh enterprise consent state. About 13 fewer abandonments per 23 is a scenario ceiling, not forecasted lift. The brief proposes a randomized week-one adaptive-difficulty test measured by week-two abandonment versus randomized control; it claims no numeric lift target and does not recommend rollout, individual targeting, or biometric assignment.

Two permission-ineligible records are excluded and one small cohort is withheld without revealing its dimensions or size. The measurement is strong for the deterministic synthetic snapshot, but causal confidence and generalizability are low; there is no historical trend, persistence estimate, revenue value, or ROI. A separate unauthenticated result gate precedes explicit publication. DataHub graph publication, strict readback, and the scoped receipt are supporting evidence rather than the headline product.

## The judge moment

Open on the completed 3.9× Insight Brief, then start a fresh registered analysis and approve its exact use contract. Outside RegLineage, use a direct DataHub-admin action to change `reglineage_probe_customer_profiles#email` processing governance and show the changed aspect in DataHub. Click Execute: the browser refetches persisted `APPROVAL_INVALIDATED` and shows **DataHub changed. Source gateway not called. Prior approval revoked. Fresh plan required.** The source-load count remains unchanged. Restore DataHub, create and approve a new plan, execute, review the bounded brief, approve the result separately, and publish one governed result.

## How we built it

- DataHub Core/SDK for Context Documents, schema, field governance, ownership, quality, publication, and fresh readback
- A canonical hash-validated policy contract with complete relevant-set fingerprinting
- Python 3.11 and a deterministic state machine with separate plan/result approvals
- DuckDB 1.3.2 behind an exact four-table, read-only source gateway
- Keyed-HMAC source fingerprints and HMAC-tokenized joins
- FastAPI review UI on port 8000
- Zero runtime model-agent roles; Codex has no runtime or analysis role in this submission
- A portable read-only `datahub-purpose-bound-analysis` Skill as the agent-facing open-source contribution, with an optional supporting MCP verifier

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

## What's next

Build the smallest persistent decision workspace: versioned insight runs with accountable owners, actions, outcomes, and revalidation whenever a user opens or acts on an insight. Add two or three registered templates before a generalized registry, and add event-driven monitoring only after portfolio objects and invalidation states exist. Production authentication and separation of duties remain required before real reviewers rely on the gates.

## Built with

DataHub, Python, DuckDB, FastAPI, uv, Docker, SVG, and a DataHub Skill. The read-only DataHub MCP verifier is optional supporting evidence and is claimed only when a current run returns `INDEPENDENT_MCP_VERIFIED`.
