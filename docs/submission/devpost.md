# Devpost submission draft

> Draft only. Video, hosted-demo, and homepage links are intentionally omitted until they resolve and can be verified safely. Automated live loopback integration has passed; the external-mutation browser capture is pending and no capture file is currently committed.

## Title

RegLineage — A decision-ready Insight Brief under a revocable use contract

## Tagline

Decision-ready insight under a contract that can be revoked.

## Inspiration

Product and operations leaders need to know what to test next, but sensitive-data work can otherwise require separate analytics and privacy-review projects. RegLineage turns one registered retention question into a decision-ready Insight Brief under a governed use contract, then refuses stale approval before source access.

## What it does

The product lead selects one registered California fitness-retention analysis: which eligible cohort shows higher week-two abandonment, and what should the team test next? Organization-approved policy and explicit human workflow gates define the allowed use; regulatory evidence may only restrict it; configured source permission flags determine eligible demo records. DataHub stores and serves that evidence with schema, field governance, ownership, quality, lineage, and drift state. RegLineage owns the template, resolves and enforces the current contract, executes the fixed analysis, and frames the cautious proposal. Neither DataHub nor RegLineage determines legal compliance or lawfulness. Policy-context completeness is bounded to the registered demo corpus and known applicable documents, not the enterprise or legal universe.

RegLineage presents the aggregate-only contract and waits at an explicit demo plan gate. The submitted reviewer principal is checked against the contract but is not authenticated.

Immediately before source access, RegLineage rereads DataHub. Relevant drift permanently invalidates the approval before the external read-only DuckDB gateway is called. Revalidation is action-triggered; there is no continuous watcher between lifecycle actions.

When the contract is current, the fixed template filters adults and configured source permission flags, tokenizes email before joins, and returns an Insight Brief: week-two abandonment is 78.3% (18 of 23) in one eligible cohort versus 20.0% (5 of 25) in another, a 58.3-point and 3.9× descriptive gap. The cohorts differ across plan difficulty, workout frequency, subscription tier, and recovery trend. The brief proposes designing—not rolling out—a randomized test that isolates one plan-experience factor. A product decision is still required; the multifactor contrast identifies neither cause, the best factor to test, nor expected lift.

Two permission-ineligible records are excluded and one small cohort is withheld without revealing its dimensions or size. The configured flags are not claimed as fresh enterprise consent state, and the deterministic synthetic snapshot supports no historical trend, persistence estimate, revenue value, ROI, causal effect, or generalization. A separate unauthenticated result gate precedes explicit publication. Fresh DataHub readback verifies the published graph and persisted execution-time source-anchor hash at receipt construction; it does not reread current source tables or establish current source freshness. Publication and the scoped receipt are supporting evidence rather than the headline product.

## The judge moment

Open on the completed 3.9× descriptive Insight Brief, then start a fresh registered analysis and approve its exact use contract. Outside RegLineage, use a direct DataHub-admin action to change `reglineage_probe_customer_profiles#email` processing governance and show the changed aspect in DataHub. Click Execute: the browser refetches persisted `APPROVAL_INVALIDATED`, backend telemetry shows **0 gateway invocations, 0 source opens, and 0 successful loads**, and a refresh preserves both. The spoken conclusion is: **This analysis was approved. DataHub changed. RegLineage refused to touch the data.** After a short restoration/fresh-plan evidence beat, jump to the cautious experiment-design proposal, its limits, and one governed DataHub publication.

## How we built it

- DataHub Core/SDK for Context Documents, schema, field governance, ownership, quality, publication, and fresh readback
- A canonical hash-validated policy contract with a fingerprint of the registered applicable context
- Python 3.11 and a deterministic state machine with separate plan/result approvals
- DuckDB 1.3.2 behind an exact four-table, read-only source gateway
- Keyed-HMAC source fingerprints and HMAC-tokenized joins
- FastAPI review UI on port 8000
- Deterministic recorded-demo guidance; when separately configured, an optional model may return typed intent/navigation directives that the service validates, but it cannot authorize, author policy or SQL, access source rows, approve, execute, publish, mutate DataHub, or directly set or bypass workflow state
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

Build the smallest persistent decision workspace: versioned insight runs with accountable owners, actions, outcomes, and revalidation whenever a user opens or acts on an insight. Add two or three registered templates before a generalized registry, and add event-driven monitoring only after portfolio objects and invalidation states exist. Production authentication and separation of duties remain required before real reviewers rely on the gates.

## Built with

DataHub, Python, DuckDB, FastAPI, uv, Docker, SVG, and a DataHub Skill.

Any hosted walkthrough uses synthetic application mode and is labeled synthetic; it is not live DataHub evidence.
