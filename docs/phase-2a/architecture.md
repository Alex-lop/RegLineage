# Phase 2A — governed analytics contracts

> **Historical Phase 2 record:** preserved as development evidence. The current external-source, policy-contract, and receipt boundaries are documented in the README and Phase 3A material; status and commands below may be superseded.

## Product thesis

RegLineage authorizes useful customer-data analytics before execution and later proves that
execution remained inside the approved purpose, fields, joins, transformations, permissions, and
governance metadata.

DataHub metadata is an authorization input. It is not merely attached to the result afterward.
DataHub supplies governance facts; the deterministic RegLineage policy gate makes the decision.

## Additive architecture

Phase 1A and 1B remain intact. The new `reglineage.analytics` package adds a separate analytics
domain rather than weakening the regulation-specific `ImpactAnalysis` model.

```text
PurposeContract + UserPermissionState
                    +
field-level DataUsePassports from an AnalyticsMetadataGateway
                    ↓
          deterministic policy gate
                    ↓
      field decisions + join decisions
                    ↓
          immutable AnalysisPlan
                    ↓
        plan review and approval
                    ↓
       [Phase 2B secure execution]
                    ↓
         immutable AnalysisManifest
                    ↓
       manifest validation and review
                    ↓
          result approval/publication
```

Every approval-relevant contract is immutable and canonically hashed. Analytics persistence uses
new SQLite tables and a separate hash-chained audit stream; it does not place analytics payloads in
Phase 1B's regulation-specific tables.

## Plan versus manifest

`AnalysisPlan` is the pre-execution authorization. It binds the Purpose Contract, permission
snapshot, DataHub metadata snapshots, datasets, field and join decisions, transformations,
secure-only inputs, visible outputs, minimum cohort size, reviewers, and expiration.

`AnalysisManifest` is the post-execution fact record. It binds the approved plan and records the
concrete assets, fields, joins, transformations, query hash, runtime, aggregates, findings,
suppressions, quality observations, reviewers, and expiration.

Manifest validation rejects unapproved assets, fields, joins, or transformations; changed purpose,
permission, or metadata hashes; missing required transformations; small unsuppressed cohorts; and
raw email in visible output.

## Field and join authorization

Field authorization does not authorize a join. Each join has its own decision, key metadata,
cardinality, identity-resolution purpose, restrictions, reason codes, and hash.

The synthetic fitness contract demonstrates:

- email and pseudonymous join keys are tokenized;
- raw resting-heart-rate values are secure-compute-only;
- age is derived into a band;
- model-visible output is limited to cohort aggregates and product recommendations;
- missing sensitive-data permission blocks biometric use;
- missing or low-quality governance metadata fails closed;
- owner review requirements flow into the plan; and
- cohorts smaller than 20 must be suppressed.

The contracts have no row-level or individual-output type. Raw values may eventually enter the
secure execution boundary, but the manifest exposes only aggregate records and findings.

## Two approval gates

The analytics lifecycle has separate boundaries:

1. A plan approval, bound to the plan, purpose, permission, and metadata hashes, is required before
   execution.
2. A result approval, bound to the final manifest hash, is required before publication.

A changed Purpose Contract, permission snapshot, metadata snapshot, plan, or manifest invalidates
the corresponding approval. Invalid lifecycle transitions fail explicitly.

## DataHub capability boundary

Phase 2A defines `AnalyticsMetadataGateway` separately from the existing Phase 1B gateway so current
implementations remain compatible.

| Capability | Phase 2A status |
| --- | --- |
| Asset ownership, domain, glossary terms, structured properties, lineage | Previously verified through the direct SDK gateway |
| Synthetic schema fields, field classifications, processing rules, quality, provenance | Implemented deterministically |
| Live schema-field tags, terms, properties, quality, and provenance | Interface defined; not yet verified |
| MCP-based discovery | Deferred |
| DataHub publication authority | Remains deterministic and non-LLM |

`UnverifiedLiveAnalyticsMetadataGateway` advertises missing field capabilities and always causes the
policy gate to fail closed. The synthetic gateway advertises only the fixture capabilities it
actually supplies.

## Synthetic graph contract

The fixture declares four inputs:

- `customer_profiles`
- `workout_sessions`
- `subscription_events`
- `biometric_summaries`

It also reserves stable probe identifiers for one secure analytics DataFlow, one DataJob, and the
`week_2_abandonment_cohorts` aggregate output dataset. No real customer data is included.

## Deferred to Phase 2B or later

- DuckDB execution and tokenization implementation
- SQL-plan compilation and runtime attestation
- DataHub live field-metadata verification and write-back
- MCP, LLMs, LangGraph, or agents
- real consent systems, multiple jurisdictions, or row-level enforcement
- unstructured text, medical recommendations, targeting, advertising, or a frontend

## Phase 2B entry condition

Phase 2B may add a small DuckDB slice when it preserves the Phase 2A contracts, validates the plan
immediately before execution, prevents raw sensitive values from entering model-visible output,
and produces a manifest that passes the deterministic validator.
