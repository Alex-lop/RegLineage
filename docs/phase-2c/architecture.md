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
DataFlow + DataJob + aggregate Dataset + lineage + Document
                         │
                         ▼
schema/edge/document/hash read-back → immutable receipt → PUBLISHED
```

The output schema is fixed to four grouping dimensions and three aggregate metrics. Email, linkage tokens, tokenization keys, customer rows, raw biometric values, and suppressed-cell dimensions never enter the publication payload. A partial write is not destructively rolled back; the run becomes `PUBLICATION_FAILED` and retains its idempotent request for diagnosis or resumption.

## Core 1.5 compatibility

Field-level structured properties are preferred. If the pinned SDK cannot expose them reliably, the seed writes exactly one namespaced `reglineage` object in `SchemaField.jsonProps`. The gateway reports `live-datahub-jsonprops-compat`. It does not merge partial structured properties with JSON, and missing, malformed, duplicated, or ambiguous values return no passport.

Quality and freshness are explicitly synthetic DataHub values. They are included in authorization and drift hashes, but are not represented as warehouse-native measurements.

## Tamper evidence boundary

The published Context Document contains the purpose, plan, policy-engine, query, permission, metadata, attestation, manifest, review-package, result-approval, request, and payload hashes. Read-back binds those properties to document content, related URNs, aggregate schema, and lineage. This is an external integrity anchor, not a digital signature, proof of reviewer identity, or non-repudiation mechanism.
