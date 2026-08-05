# Phase 3A architecture

RegLineage's agent is a constrained guide around a deterministic governed-analytics state machine. The model may interpret intent and choose one typed navigation directive. It cannot approve, compile SQL, execute, publish, mutate DataHub, or see raw rows.

```text
question
  → AnalysisIntent (typed + hashed)
  → read-only asset and approved-context discovery
  → registered-template selection
  → deterministic field/join policy gate
  → plan + purpose + permission + metadata + context hashes
  → human plan approval
  → live context/metadata recheck
  → restricted compiler + protected DuckDB execution
  → runtime attestation + aggregate-only result
  → human result approval
  → live context/metadata recheck
  → DataHub DataFlow, DataJob, output Dataset, lineage, Context Document
  → fresh independent graph read
  → TrustReceipt
```

## DataHub responsibilities

DataHub supplies exact asset URNs, versioned schema/classification/ownership/domain/policy aspects, time-series `datasetProfile` health, lineage, and approved Context Documents. Search is discovery only; exact aspect reads remain policy authority. A `DATA_USE_POLICY` may authorize the requested purpose; a `REGULATORY_IMPACT` document informs controls but is not authorization. Both are reduced to safe metadata snapshots with approval, jurisdiction, effective window, related assets, content/source hashes, and a canonical snapshot hash.

The plan includes those context hashes plus per-field fingerprints for schema, ownership, domain, classification, policy properties, and profile evidence. Execution and publication re-fetch them. A missing, expired, stale, unapproved, or modified input invalidates prior approval with an exact drift reason.

## Agent boundary

The OpenAI Responses adapter uses strict JSON Schema for both intent and directives. DataHub text is untrusted. Factual findings come only from the deterministic manifest. Provider failure switches to deterministic navigation; malformed structured output fails closed.

## Trust receipt

Publication-time read-back remains part of the write transaction. The visible trust receipt is deliberately separate: it performs a fresh read after publication and verifies exact output schema, five governed lineage edges, document integrity anchors including the metadata-evidence hash, current input metadata/profile evidence, zero raw sensitive fields, permission exclusions, suppression count, approved-context hashes, and the prior read-back fingerprint.

The receipt is evidence-backed and hash-bound. It is not a digital signature, proof of reviewer identity, legal advice, or a compliance determination.

## Wild-card challenge

Synthetic mode can change the email field from tokenized processing to `DENY` after plan approval. RegLineage immediately moves the run to `APPROVAL_INVALIDATED`. Reset restores the synthetic DataHub metadata but does not revive stale approval; the operator must create and review a fresh plan.
