# Current submission architecture

RegLineage is a deterministic governed-analysis workflow. The recorded demo uses deterministic guidance. When separately configured, an optional model may interpret bounded intent and return typed navigation directives; the service validates every directive. The model cannot authorize, author policy or SQL, access source rows, approve, execute, publish, mutate DataHub, or directly set or bypass workflow state.

```text
registered analysis
  → registered applicable DataHub context resolution
  → immutable ApplicablePolicyEvidence
  → fresh field-governance reads
  → aggregate AnalysisPlan
  → explicit plan workflow gate (identity unauthenticated)
  → policy + metadata drift recheck
  → read-only external DuckDB SourceGateway
  → fixed week-two compiler + protected execution
  → bounded aggregate Insight Brief + runtime attestation
  → explicit result workflow gate (identity unauthenticated)
  → policy + metadata drift recheck
  → DataHub Dataset + Flow + Job + dataset/column lineage + Context Document
  → strict fresh entity/aspect readback
  → supporting Verified DataHub Execution Receipt
```

## Responsibility split

Organization-approved policy and explicit human workflow gates define the allowed use. Regulatory evidence may only restrict it, and configured source permission flags determine eligible demo records. DataHub stores and serves that governing evidence with schema, field governance, ownership, quality, lineage, and drift state. RegLineage owns the registered template, resolves and enforces the current contract, executes the fixed analysis, and frames the cautious proposal. Neither DataHub nor RegLineage determines legal compliance or lawfulness. Policy-context completeness is bounded to the registered demo corpus and known applicable documents; it is not a claim about the entire enterprise or legal universe.

## Policy and DataHub boundary

The authorizing policy is canonical JSON inside a DataHub Context Document. Body, custom properties, related assets, timestamps, jurisdiction, status, and hashes must agree. Exactly one active, effective, published, human-approved policy must grant the exact purpose, four Datasets, fields, dimensions, aggregate output, threshold, and plan/result reviewer principals. The workflow validates the submitted principal against that list but does not authenticate the person's identity.

The plan embeds immutable policy evidence plus the registered applicable-document-set fingerprint. Historical inactive documents in that bounded corpus cannot authorize but still affect the fingerprint. Regulatory evidence is hash-bound and restrictive only. A new or changed registered applicable document invalidates approval.

Organization-defined field passports stored in DataHub may tighten policy grants. RegLineage rereads both policy and metadata when the user takes plan, execution, result, publication, or receipt lifecycle actions. There is no watcher or continuous invalidation between actions, and no automatic rerun, reapproval, or republication.

## Source and execution boundary

Synthetic application mode explicitly selects `FixtureSourceGateway`. Live mode has no fixture fallback: `REGLINEAGE_DUCKDB_PATH` must identify an existing external database.

`DuckDBSourceGateway` opens it read-only, rejects any table/column/type outside the four-table allowlist, and compares every field with fresh DataHub schema metadata. It filters adults, `analytics_permission = TRUE`, and `sensitive_permission = TRUE` before aggregation. Raw rows remain opaque; email is HMAC-tokenized before joins. Only gateway identity, keyed table fingerprints, row counts, the unique exclusion count, aggregates, and suppression counts survive the boundary.

Those source permission flags are filters in the configured deterministic demo snapshot. RegLineage does not claim that they are fresh enterprise consent state or independently prove source correctness or completeness.

One compiler-owned SQL template analyzes `week_number = 2`. There is no text-to-SQL or arbitrary query input.

The visible cohorts differ across plan difficulty, workout frequency, subscription tier, and recovery trend. The result therefore supports only a proposal to design a randomized test that isolates one plan-experience factor; a product decision remains required, and the observation identifies neither cause, the best factor, nor expected lift.

## Supporting publication and receipt boundary

Publication requires a current policy, current metadata, runtime attestation, source anchors, manifest-bound result approval, and exact aggregate output schema. Readback must observe the real DataFlow, DataJob, output Dataset, governed Context Document, four Job inlets, one outlet, five process edges, schema names/types, dataset lineage, and `fineGrainedLineages`. Missing state has no expected-value fallback.

Publication and the receipt support the decision workflow; they are not its headline value. Fresh DataHub readback verifies the published entities, schema and lineage, persisted approved Context Document, graph-integrity anchors, and persistence of the execution-time source-anchor hash. It does not reread current source tables or prove that current contents match the execution-time snapshot. The receipt also does not prove legal compliance or advice, reviewer identity/non-repudiation, or source-data correctness/completeness. A separately configured read-only MCP verifier remains technical optional tooling; its current submission status is non-claiming `SKIPPED`, and it is not submission evidence.
