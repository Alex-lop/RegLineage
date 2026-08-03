# Phase 2C architecture

Phase 2C makes live DataHub governance authoritative for the synthetic analytics slice and makes only a result-approved aggregate discoverable. Deterministic SDK code owns reads and mutations. MCP remains read-only and is evidence for later-agent discovery, never policy authority.

```text
DataHub Dataset schema + field tags/terms + owner/domain
        + reglineage field properties
                         │
                         ▼
               Data Use Passports
                         │ stable hashes
                         ▼
Purpose + permissions → deterministic policy gate
                         │
                         ▼
plan approval → restricted compiler → DuckDB secure boundary
                         │
                         ▼
runtime attestation + manifest → result approval
                         │
                         ▼
metadata/permission/expiry/manifest/leakage revalidation
                         │
                         ▼
DataFlow + DataJob + aggregate Dataset + process lineage + field lineage + Document
                         │
                         ▼
schema/edge/document/hash read-back → immutable receipt → PUBLISHED
```

The output schema is fixed to four grouping dimensions and three aggregate metrics. Email, linkage tokens, tokenization keys, customer rows, raw biometric values, and suppressed-cell dimensions never enter the publication payload. A partial write is not destructively rolled back; the run becomes `PUBLICATION_FAILED` and retains its idempotent request for diagnosis or resumption.

## Process lineage vs field lineage

**Process lineage** (verified as exactly five edges): each of the four source Datasets → DataJob → aggregate output Dataset. DataJob `inlets` are the explicit `source_dataset_urns` from the publication payload (never a slice of `related_asset_urns`).

**Field lineage** (column-level): published separately as dataset→dataset column lineage because the DataHub SDK only accepts `column_lineage` on dataset→dataset edges. Process edges remain Job-mediated; field mappings explain which output columns derive from which governed inputs (for example `recovery_trend_band` ← biometric `resting_heart_rate_trend`). Transformation SQL published with field lineage is redacted (`identity_token` → `linkage_key`) so publication surfaces stay leakage-clean.

Output Dataset fields carry aggregate-only descriptions and `reglineage_output_class=AGGREGATE_ONLY`. Fresh trust receipts re-check schema names **and** types plus `context_snapshot_hashes` on the Context Document.

## Core 1.5 compatibility

Field-level structured properties are preferred. If the pinned SDK cannot expose them reliably, the seed writes exactly one namespaced `reglineage` object in `SchemaField.jsonProps`. The gateway reports `live-datahub-jsonprops-compat`. It does not merge partial structured properties with JSON, and missing, malformed, duplicated, or ambiguous values return no passport.

Quality and freshness are explicitly synthetic DataHub values. They are included in authorization and drift hashes, but are not represented as warehouse-native measurements.

## Tamper evidence boundary

The published Context Document contains the purpose, plan, policy-engine, query, permission, metadata, attestation, manifest, review-package, result-approval, request, and payload hashes. Read-back binds those properties to document content, related URNs, aggregate schema, and lineage. This is an external integrity anchor, not a digital signature, proof of reviewer identity, or non-repudiation mechanism.
