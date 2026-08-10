# Deterministic verification examples

## Complete read-only verification

```yaml
status: INDEPENDENT_MCP_VERIFIED
verification_claim: true
checks:
  entities: PASS            # exact Flow, Job, Dataset, Document
  schema_names_types: PASS  # exact aggregate allowlist
  job_inlets_outlet: PASS
  dataset_lineage: PASS
  fine_grained_lineage: PASS
  integrity_anchors: PASS
  raw_sensitive_release: 0
permission_exclusion_count: 2
suppressed_group_count: 1
current_source_tables_reread: false
proves:
  - fresh DataHub readback verified the published graph and persistence of the execution-time source-anchor hash
does_not_prove:
  - current source-table freshness or continued equality with the execution-time snapshot
  - legal compliance or legal advice
  - reviewer identity or non-repudiation
  - source-data correctness or completeness
```

## Fail-closed examples

| Observation | Status | Exact reason |
|---|---|---|
| Output Dataset has no observed fine-grained lineage | `FAILED` | `FINE_GRAINED_LINEAGE_MISSING` |
| Observed schema differs by name or native type | `FAILED` | `OUTPUT_SCHEMA_DRIFT` or `OUTPUT_SCHEMA_TYPE_DRIFT` |
| Context Document lacks the policy contract hash | `FAILED` | `INTEGRITY_ANCHOR_MISMATCH:policy_contract_hash` |
| Manifest anchor is present but inconsistent | `FAILED` | `INTEGRITY_ANCHOR_MISMATCH:manifest_hash` |
| DataHub MCP URL or token is unavailable | `SKIPPED` | prerequisites absent; no verification claim |

Do not upgrade a partial pass, expected-value fallback, or `SKIPPED` result into a verification claim.
