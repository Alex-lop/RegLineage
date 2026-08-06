# Phase 2B — policy-gated DuckDB execution and runtime attestation

> **Historical Phase 2 record:** preserved as development evidence. The current external-source, policy-contract, and receipt boundaries are documented in the README and Phase 3A material; status and commands below may be superseded.

## Decision

`PHASE_2B_COMPLETE`

Phase 2B adds one controlled execution path without changing the Phase 1 regulatory workflow or
making DuckDB a policy authority. The approved `AnalysisPlan` remains authoritative.

## Boundary model

```text
Raw synthetic fixture rows
        ↓ HMAC tokenization before registration
In-memory DuckDB secure execution
        ↓ biometric derivation + permission filtering
Cohort aggregation and small-cell suppression
        ↓ safe aggregate records only
Runtime attestation → Analysis Manifest → result review package
```

Raw fixture rows are held only by the in-process `SyntheticSources` object. They are not saved in
SQLite, audit events, the manifest, review package, CLI output, or the prepared publication
payload.

## Restricted compiler

The compiler accepts a typed `RestrictedAnalysisSpec`, not SQL. It validates the requested fields,
joins, grouping dimensions, aggregate metrics, transformations, and output schema against the
approved plan. Relation names, expressions, and SQL structure are compiler constants.

The compiled query is bound to the plan hash and records:

- accessed source assets and fields;
- three approved identity-resolution joins;
- required tokenization and derivation transformations;
- approved grouping dimensions and metrics;
- the released output schema; and
- a canonical query hash.

The compiler rejects unapproved fields or joins, missing tokenization requirements, output-schema
drift, individual-level query shapes, and secure-only fields in the released schema.

## Synthetic result

The fixture contains 55 synthetic users:

- 25 high-difficulty/low-completion users, one of whom lacks biometric permission;
- 25 moderate-difficulty/active users; and
- 5 experimental-plan users forming a small cohort.

After the permission exclusion, the observed publishable cohorts are:

- high/low/premium/elevated recovery trend: 18 of 24 abandoned (75%);
- moderate/active/standard/stable recovery trend: 5 of 25 abandoned (20%).

The five-person experimental cohort is suppressed. Current interpretation treats this historical
multifactor contrast only as motivation to design a randomized test that isolates one controllable
factor; it identifies neither cause nor expected lift and prohibits medical, individual-health,
ranking, targeting, and advertising interpretations.

## Identity and biometric controls

Email linkage uses HMAC-SHA256 with a caller-injected key of at least 32 bytes. No default or
source-controlled key exists. Raw emails are converted to pseudonymous tokens before tables are
registered in DuckDB. This is controlled pseudonymization, not anonymization.

Raw baseline and current resting-heart-rate values exist only in the secure DuckDB table. SQL
derives an `ELEVATED`, `STABLE`, or `IMPROVING` trend band. Raw values and identity tokens are never
part of the released output schema.

Population-level sensitive-data permission is required by the policy gate. For the first row-level
slice, biometric rows with `sensitive_permission = false` are excluded from the biometric-dependent
inner join. The attestation records only the exclusion count.

## Suppression

Groups below `AnalysisPlan.minimum_cohort_size` are removed before results leave the engine. The
released result contains one detail-free `SUPPRESSED` marker and the attestation records the number
of suppressed groups. No overall total is emitted, so the tested small cohort cannot be recovered
by simple subtraction.

This does not solve differencing attacks across multiple related queries, longitudinal releases,
or auxiliary-information attacks. Phase 2B permits only one fixed query shape; broader query
systems will require complementary suppression or formal disclosure controls.

## Runtime attestation and manifest

`RuntimeAttestation` canonically binds:

- run, plan, purpose, permission, and metadata hashes;
- compiled query hash;
- four source snapshot hashes and row counts;
- DuckDB identity and version;
- actual fields, joins, transformations, and secure-only accesses;
- released schema and aggregate output hash;
- input, exclusion, emitted-cohort, and suppression counts;
- expected DataHub DataFlow, DataJob, source, and output URNs; and
- execution status and timestamp.

The manifest is generated from the attestation and observed aggregate output. Enhanced validation
compares the manifest to the plan, compiled query, attestation, and current source snapshots. It
rejects fabricated field or join claims, query/source/metadata/permission drift, missing or extra
transformations, output-schema drift, output-hash mismatch, small unsuppressed cohorts, and secure
field leakage.

## Persistence and audit

Additive SQLite tables store compiled-query metadata, runtime attestations, aggregate output
metadata, manifests, and result-review packages. The hash-chained audit records execution request,
preflight result, invalidation, compilation, start, completion/blocking, suppression, manifest
creation/rejection, and result-review submission. Audit details contain counts and hashes only.

## DataHub relationship and Phase 2C boundary

The attestation and manifest reference the intended governed lineage:

```text
four input datasets → secure fitness analytics DataJob
                    → week_2_abandonment_cohorts
                    → approved analysis context
```

`build_publication_payload` prepares a hash-bound, raw-data-free payload and related-asset list.
Phase 2B does not mutate DataHub and does not claim live column-metadata verification.

## Demonstration

```shell
REGLINEAGE_TOKENIZATION_KEY="replace-with-a-secure-demo-key-of-32-bytes" \
  uv run python -m reglineage --db var/phase2b-demo.db analytics-demo
```

The command makes plan approval and execution visible, prints safe aggregates and evidence hashes,
and stops at `RESULT_AWAITING_REVIEW`. It never approves or publishes the result.

## Deferred

- live DataHub field-metadata reads and analytics publication;
- real consent-provider and warehouse integrations;
- key-management-service integration and key rotation;
- arbitrary analysis shapes or user-supplied SQL;
- cross-query statistical disclosure protection;
- LLMs, MCP orchestration, agents, LangGraph, APIs, or a frontend.
