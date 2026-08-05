# Purpose-bound evidence contract

## Approved context snapshot

Capture the Context Document URN, context kind, approval status, jurisdiction, related asset URNs, effective and expiration timestamps, content hash, optional source hash, and a canonical snapshot hash. Pass metadata to the model; keep full policy prose outside the model boundary unless the user explicitly needs a cited summary.

Recommended kinds:

- `DATA_USE_POLICY`: may authorize a specific data purpose when approved and applicable.
- `REGULATORY_IMPACT`: informs controls and interpretation but is not authorization.
- `GOVERNED_ANALYSIS`: published aggregate result and integrity anchor.

## Analysis plan

The plan hash should cover purpose, population, jurisdiction, permission snapshot, metadata snapshot hashes, approved-context snapshot hashes, field and join decisions, transformations, output schema, cohort threshold, required reviewers, and expiration.

Re-read current metadata and approved context immediately before execution and publication. Any hash mismatch, expiry, missing entity, or approval-status change invalidates prior approval.

## Trust receipt

Issue a trust receipt from a fresh graph read after publication. Verify:

1. the output schema exactly matches the approved schema and contains no sensitive raw field;
2. all expected source-to-job and job-to-output lineage edges exist, with no substituted target;
3. the published Context Document is readable, globally discoverable when required, and related to the approved assets;
4. its plan, manifest, runtime attestation, review, payload, and publication request anchors match stored approved artifacts;
5. its approved-context snapshot hashes match the plan;
6. aggregate suppression and permission-exclusion evidence is present when the execution engine provides it.

The receipt should include a status, exact failures, observed evidence, fresh read-back fingerprint, verification timestamp, and its own canonical hash. A failed receipt must remain visible and must not be phrased as successful publication.
