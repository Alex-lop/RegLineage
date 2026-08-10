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

Current evidence proves a fresh `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST` process can inherit repaired state. Actual Claude Code and Codex tool invocation remains `NOT_RUN` and is not inferred from configuration discovery/listing.

## Governance foundations retained

The legacy California fitness-retention workflow remains intact and tested: organization-approved policy resolution, `ACCESS`/`COMPUTE`/`MODEL_CONTEXT`/`DESCRIBE`/`PUBLISH` field decisions, plan/result approval, field minimization, tokenization, cohort suppression, append-only evidence, regulatory workflow, and strict DataHub publication/readback. It is a retained deterministic synthetic example, not the North-Star product proof.
