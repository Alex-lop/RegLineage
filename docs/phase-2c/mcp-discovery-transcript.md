# Captured MCP discovery transcript

```text
STATUS: CAPTURED_LIVE
DATE: 2026-08-03
GMS: http://localhost:8080 (authorized read-only PAT supplied to the recording process)
PACKAGE: mcp-server-datahub@latest
EVIDENCE_RUN: analytics:fitness-retention-2026-07 / idempotency-key phase2c-mcp-evidence-v1
PUBLISHED_DOCUMENT: urn:li:document:reglineage_probe_week_2_abandonment_ccb25d1195731c89
CODEX ENABLED TOOLS: search, get_entities, list_schema_fields, get_lineage,
  get_lineage_paths_between, search_documents, get_dataset_queries
DISABLED BY ALLOWLIST INTENT: save_document and all mutations (SDK owns writes)
```

User-level MCP configuration is intentionally not committed. The seed → approve → publish
cycle below used the existing CLI scripts; MCP was used only afterward for read-only
discovery by a later agent.

This capture predates the hardened recording declaration. The current user-level
declaration pins `mcp-server-datahub==0.6.0`, forwards `DATAHUB_GMS_TOKEN` by name,
allows exactly seven read-only tools (including `grep_documents`), disables save,
user, and mutation tools, and uses a 120-second startup timeout. A full Codex restart
is required after supplying the replacement PAT from macOS Keychain.

```text
STATUS: CAPTURED_AFTER_PUBLISH

> CLI analytics-seed-datahub
< verified_passport_count=16; seeded DATA_USE_POLICY + REGULATORY_IMPACT documents

> CLI analytics-run-live → analytics-approve-result → analytics-publish
< state=PUBLISHED
  document_urn=urn:li:document:reglineage_probe_week_2_abandonment_ccb25d1195731c89
  verified_lineage_edges=5
  receipt_hash=d00b83f2a17dd158…c2b4d2
  result_approval_hash=049f26e51d65a764…b1aa7aa1
  manifest_hash=ccb25d1195731c89…324c59c5
  payload_hash=a886156a7dd8d653…62ccaa60

> search_documents(query="week two abandonment governed analysis")
< total=3 RegLineageGovernedAnalysis documents
  top=urn:li:document:reglineage_probe_week_2_abandonment_ccb25d1195731c89
  subtype=RegLineageGovernedAnalysis
  domain=urn:li:domain:reglineage_probe_fitness_analytics
  tag=urn:li:tag:reglineage_probe_synthetic

> list_schema_fields(urn="urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage_probe_week_2_abandonment_cohorts,PROD)")
< plan_difficulty: VARCHAR
  workout_frequency_band: VARCHAR
  subscription_tier: VARCHAR
  recovery_trend_band: VARCHAR
  cohort_size: BIGINT
  abandonment_count: BIGINT
  week_2_abandonment_rate: DOUBLE
  ASSERT: no email, linkage-token, or raw-biometric field

> get_entities(urns=[document, output dataset])
< dataset name="Approved week-two abandonment cohorts"
  relatedDocuments includes the freshly published Context Document
  OpenAPI documentInfo.customProperties (redacted hashes):
    reglineage_context_kind=GOVERNED_ANALYSIS
    reglineage_approval_status=APPROVED
    publication_status=RESULT_APPROVED
    synthetic_demo=true
    result_approval_hash=049f26e51d65…b1aa7aa1
    manifest_hash=ccb25d119573…324c59c5
    payload_hash=a886156a7dd8…62ccaa60
    attestation_hash=760efb771c87…8d3f6c10

> GraphQL searchAcrossLineage(output dataset, UPSTREAM, count=20)
< total=5
  degree1: dataJob reglineage_probe_week_2_abandonment_analysis
  degree2: biometric_summaries, customer_profiles, subscription_events, workout_sessions
  NOTE: MCP get_lineage returned empty on this Core 1.5.0.6 build; the same
  upstream set is verified by the publisher read-back receipt and by GraphQL.
```

The Context Document and output are synthetic. Hashes above are truncated for the
checked-in transcript; the live document retains full hashes for verification.

## Cycle loop this transcript proves

1. Deterministic scripts write governed graph artifacts (SDK mutations).
2. A later agent discovers them through read-only MCP (`search_documents`, schema, entities).
3. Integrity anchors (`result_approval_hash`, `manifest_hash`, `payload_hash`) travel
   with the Context Document so the next plan can bind approved-context hashes.
4. Aggregate output schema stays free of raw identifiers — the inheritance surface is
   purpose-bound evidence, not raw data.
