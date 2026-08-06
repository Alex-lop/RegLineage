# Current submission architecture

RegLineage is a deterministic governed-analysis workflow. Its fixed template needs no runtime model agent. Existing navigation-only model plumbing is optional and is not an authorization, execution, monitoring, publication, or submission capability. Codex has no runtime or analysis role and is excluded from the August submission.

```text
registered analysis
  → complete DataHub policy-set resolution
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

## Policy and DataHub boundary

The authorizing policy is canonical JSON inside a DataHub Context Document. Body, custom properties, related assets, timestamps, jurisdiction, status, and hashes must agree. Exactly one active, effective, published, human-approved policy must grant the exact purpose, four Datasets, fields, dimensions, aggregate output, threshold, and plan/result reviewer principals. The workflow validates the submitted principal against that list but does not authenticate the person's identity.

The plan embeds immutable policy evidence plus the complete relevant-document-set fingerprint. Historical inactive documents cannot authorize but still affect that fingerprint. Regulatory evidence is hash-bound and restrictive only. A new or changed relevant document invalidates approval.

DataHub field passports may tighten policy grants. RegLineage rereads both policy and metadata when the user takes plan, execution, result, publication, or receipt lifecycle actions. There is no watcher or continuous invalidation between actions, and no automatic rerun, reapproval, or republication.

## Source and execution boundary

Synthetic application mode explicitly selects `FixtureSourceGateway`. Live mode has no fixture fallback: `REGLINEAGE_DUCKDB_PATH` must identify an existing external database.

`DuckDBSourceGateway` opens it read-only, rejects any table/column/type outside the four-table allowlist, and compares every field with fresh DataHub schema metadata. It filters adults, `analytics_permission = TRUE`, and `sensitive_permission = TRUE` before aggregation. Raw rows remain opaque; email is HMAC-tokenized before joins. Only gateway identity, keyed table fingerprints, row counts, the unique exclusion count, aggregates, and suppression counts survive the boundary.

Those source permission flags are filters in the configured deterministic demo snapshot. RegLineage does not claim that they are fresh enterprise consent state or independently prove source correctness or completeness.

One compiler-owned SQL template analyzes `week_number = 2`. There is no text-to-SQL or arbitrary query input.

## Supporting publication and receipt boundary

Publication requires a current policy, current metadata, runtime attestation, source anchors, manifest-bound result approval, and exact aggregate output schema. Readback must observe the real DataFlow, DataJob, output Dataset, governed Context Document, four Job inlets, one outlet, five process edges, schema names/types, dataset lineage, and `fineGrainedLineages`. Missing state has no expected-value fallback.

Publication and the receipt support the decision workflow; they are not its headline value. The receipt proves snapshot integrity only. It does not prove legal compliance, legal advice, reviewer identity/non-repudiation, or source-data correctness/completeness. Optional MCP verification is separate read-only corroboration with `INDEPENDENT_MCP_VERIFIED`, `FAILED`, or non-claiming `SKIPPED` status.
