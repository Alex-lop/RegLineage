# Purpose-bound evidence contract

## Authoritative policy

Store the Data Use Policy as canonical JSON in a DataHub Context Document body. Validate its schema version, policy ID and positive version, status, timezone-aware effective/expiry window, jurisdiction, authorized purposes, exact covered Dataset URNs, allowed/prohibited fields and dimensions, allowed output classes, minimum cohort, distinct plan/result reviewer roles with DataHub principal URNs, referenced regulatory snapshot hashes, and canonical contract hash.

Resolve every Context Document registered or returned as applicable to the registered template and known scope, not only the selected one. This bounded applicable set does not prove enterprise or legal-universe completeness. Exactly one fully applicable active policy may authorize. Bind the immutable evidence to policy URN/ID/version/hash, its Document snapshot, the applicable-set fingerprint, and every regulatory snapshot. A legacy plan without this evidence is unreadable and requires a new analysis.

Regulatory dispositions are restrictive: `NO_ADDITIONAL_RESTRICTION`, `REVIEW_REQUIRED`, or `POLICY_REPLACEMENT_REQUIRED`. They may block or invalidate but never grant authorization.

## Analysis plan and source boundary

Hash purpose, permissions, policy evidence, resolution-set fingerprint, metadata snapshots, field/join decisions, transformations, output contract, cohort threshold, reviewers, and expiration. Data passports may tighten policy grants only.

Before approval, execution, result approval, publication, and receipt construction, re-resolve policy and re-read metadata. Invalidate before source access on any drift.

When source evidence exists, record only gateway identity, keyed-HMAC accessed-projection fingerprints per table, row counts, the unique permission-exclusion count, and aggregate suppression count. Never include the path, source rows, identifier values, permission rows, biometric values, or the HMAC key.

## Verified DataHub Execution Receipt

Freshly observe the actual DataFlow, DataJob, output Dataset, governed Context Document, exact Job inlets/outlet, output schema names and types, dataset lineage, and `fineGrainedLineages`. Verify graph-integrity anchors and persistence of the execution-time source-anchor hash. Do not claim that this rereads current source tables or compares their current contents with the execution-time snapshot. Missing DataHub evidence has no expected-value fallback.

Bind policy, metadata, source, plan, manifest, runtime attestation, result approval, payload, request, and Context Document hashes. Include exact failures, observed evidence, read-back fingerprint, verification timestamp, permission-exclusion and suppression counts, `proves`, and `does_not_prove`.

Use `VERIFIED` only for the application verifier's complete fresh readback. Use `INDEPENDENT_MCP_VERIFIED` only for a complete read-only MCP verification. Use `FAILED` for any mismatch and `SKIPPED` when MCP prerequisites are absent. A failed receipt remains visible.
