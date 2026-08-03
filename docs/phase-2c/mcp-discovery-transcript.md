# Redacted MCP discovery transcript

This is a safe expected transcript template, not a claim that MCP was reachable from the implementation workspace. Replace the status line with dated evidence after running it in authenticated Cursor. MCP mutation tools must remain disabled.

```text
STATUS: MANUAL_CURSOR_VERIFICATION_REQUIRED

> search_documents(query="week two abandonment governed analysis")
< urn:li:document:reglineage_probe_week_2_abandonment_<manifest-prefix>
  status=PUBLISHED, synthetic_demo=true

> grep_documents(query="result_approval_hash", document_urn=<document-urn>)
< result_approval_hash=<sha256-redacted>
  manifest_hash=<sha256-redacted>
  payload_hash=<sha256-redacted>

> list_schema_fields(urn="urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage_probe_week_2_abandonment_cohorts,PROD)")
< plan_difficulty: VARCHAR
  workout_frequency_band: VARCHAR
  subscription_tier: VARCHAR
  recovery_trend_band: VARCHAR
  cohort_size: BIGINT
  abandonment_count: BIGINT
  week_2_abandonment_rate: DOUBLE
  ASSERT: no email, linkage-token, or raw-biometric field

> get_lineage(urn=<output-dataset>, direction="upstream")
< <four reglineage_probe source Datasets>
    -> urn:li:dataJob:(...,reglineage_probe_week_2_abandonment_analysis)
    -> <output-dataset>
```

The Context Document and output are synthetic. Hashes are redacted here; the live document retains full hashes for verification.
