# RegLineage architecture and trust boundaries

RegLineage is a deterministic governed-capability runtime. The host MCP client handles conversation; RegLineage owns registered authorization, execution, invalidation, repair, evidence, and publication. No autonomous LLM loop exists inside the service.

```text
MCP host (conversation; self-reported client attribution)
  -> 21 closed request/status/registered-execution tools
  -> durable analysis plan + external exact plan approval
  -> immutable scoped capability lease
  -> fresh DataHub governance + runtime fence at SOURCE_OPEN
  -> fixed registered DuckDB aggregate
  -> fresh fence at POST_EXECUTION -> sealed result candidate
  -> external exact result approval
  -> fresh RESULT_RELEASE fence -> aggregate-only egress

DataHub complete-snapshot poll
  -> deterministic dataset/field/operation/tool/lineage intersection
  -> affected lease PENDING_REVALIDATION -> SUSPENDED/REVOKED
  -> unrelated leases remain ACTIVE
  -> fixed ContextPatch repair proposal
  -> external repair approval -> DATABASE_COMMIT fence
  -> physical candidate + validation -> QUARANTINED
  -> external publication approval -> DATAHUB_PUBLICATION fence
  -> Dataset/Flow/Jobs/lineage/documents write + fresh semantic readback
  -> new replacement lease + activation -> old lease SUPERSEDED
```

## Responsibility split

- **DataHub** stores native governance aspects and durable organizational context: schema, ownership, quality/profile, classifications, domains, policy properties, lineage, the published taxi graph, fine-grained lineage, and Context Documents.
- **RegLineage** reads that state, computes exact deterministic impact, enforces immutable leases at every boundary, executes only reviewed registered tools/repair recipes, persists append-only evidence, and requires fresh readback before activation.
- **The MCP host** may discover, request, execute registered work, and inspect status. It cannot approve, submit arbitrary SQL, provide database paths/credentials/fields, or perform generic mutation.
- **The approval terminal** is a distinct direct store boundary. Reviewer labels are attribution only; identity is not authenticated in this demo.

Regulatory evidence can restrict or escalate. It does not authorize by itself, establish lawfulness, or provide legal advice.

## Capability lifecycle

Each lease binds the tool/version, purpose, jurisdiction, datasets, fields, operations, transformations, row/cohort constraints, output class, policy/permission hashes, native metadata and lineage hashes, source watermark, approvals, policy epoch, issue/expiry times, and client attribution.

Relevant ambiguity first enters `PENDING_REVALIDATION`, blocking only intersecting boundaries. Confirmed repairable restriction becomes `SUSPENDED`; explicit prohibition, consent withdrawal, permission expiry, or critical breach may become `REVOKED`. Old leases are never revived. A verified repair issues a new lease and terminally `SUPERSEDED` the old one.

## Source and egress boundary

The pinned January 2024 TLC Parquet and taxi-zone lookup are verified before a derived DuckDB stage is rebuilt. Python never receives the broad input row. Registered execution projects only the approved columns and runs fixed compiler-owned SQL. A candidate result is sealed and hash-bound before approval; release recomputes stored output integrity and checks the runtime again.

Only cohort-suppressed aggregates may leave. Recursive egress screening denies raw-row containers, taxi source identifiers, SSNs/phone numbers, suppressed values, secrets, credentials, reviewer overrides, query text, and internal exception details.

## Monitoring and repair boundary

The detector performs measured complete-snapshot polling—not CDC. It requires seven native aspects and compares their semantic fingerprints. Exact dataset, field, operation, tool, and lineage intersection prevents irrelevant changes from suspending unrelated capabilities. An unpolled native governance change is still caught by fresh boundary reads.

The borough repair is one immutable recipe. Approval binds its event, source snapshots, reviewed DDL, validation specification, candidate manifest, and replacement scope. Database validation checks schema, counts, nulls, lookup cardinality, missing zones, deduplication, metric equality, cohorts, and candidate-content hash, but does not activate the candidate.

## ContextPatch and publication boundary

The ContextPatch records the affected event/metrics/tools/purposes/jurisdictions, prior/proposed behavior, evidence and approvals, tool/Skill versions, validation results, owner, and expiry. A separate publication approval binds the exact patch and manifest.

Fresh readback verifies actual schemas, ownership, domains, classifications, quality properties, DataJob inlets/outlets, graph edges, fine-grained mappings/transformations, document bodies, publication state, relations, and binding properties. Caller-provided expected hashes cannot substitute for observed semantic content.

DataHub exposes no atomic transaction spanning every aspect, graph edge, document, and the local runtime. The adapter therefore performs optimistic compare-read-write-fresh-read conflict detection and fails closed on drift.

## Durability and portability

SQLite transactions, unique fences, canonical hashes, and append-only audit chains make local evidence reconstructable across restarts and processes. The official Python MCP SDK exposes the production STDIO path; durable state lives outside the server process. Client attribution is not authentication.

The Agent 6 benchmark ran two official-SDK STDIO read-only processes on each of five independent repaired roots. Every pair returned the same registered payload, governed-context payload, decision, and governance snapshot; context hash `a5bbb0a753b21ec2129c0a55a06f46c69126f118e5a56476c9fcf98d05b858a6` and decision hash `6a6a24a8f7f7fd5f77ebc9687e848cca5fbbb2e378a9718d071301be74769cfb` matched throughout. This is `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST` evidence. Actual Claude Code and Codex tool invocation remains `NOT_RUN` and is not inferred from role labels or configuration discovery/listing.

## Evidence boundary and measured scope

The Agent 6 raw benchmark is bound to candidate `fdff02727844f63e911a42ffa061c550d14602a7`. Two full executions matched functional hash `96ad6de21a709147b81f704cb8641740f34bdf1b1f8b63b55c4ef8e25d93095e`; 24/24 affected/control cases, 30/30 timing roots, 5/5 complete repairs, and all 12 zero-violation release targets passed.

Those observations cross four deliberately separate evidence boundaries:

- Agent 5 `LOCAL_LIVE_REPLAY`: 2,964,606 checksum-bound historical trip rows and 265 lookup rows through the full strict-adapter terminal loop;
- Agent 6 `LOCAL_RUNTIME_TIMING`: in-memory governance gateway plus durable poll/observation and capability stores, no network, with p95 event-to-enforcement of 4.672041 ms;
- Agent 6 `OFFLINE_REAL_FIXTURE`: five strict-adapter repairs on 35 exact trip rows and seven exact lookup rows;
- Agent 5 `LIVE_DATAHUB`: three focused native-aspect/publication/readback tests against local GMS 1.5.0.6.

The local timing is not a production SLA. The strict-adapter repairs are not presented as live GMS, and none of these modes proves current traffic, authenticated identity, or named-client invocation.

## Governance foundations retained

The legacy California fitness-retention workflow remains intact and tested: organization-approved policy resolution, `ACCESS`/`COMPUTE`/`MODEL_CONTEXT`/`DESCRIBE`/`PUBLISH` field decisions, plan/result approval, field minimization, tokenization, cohort suppression, append-only evidence, regulatory workflow, and strict DataHub publication/readback. It is a retained deterministic synthetic example, not the North-Star product proof.
