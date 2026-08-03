# Live DataHub verification

Verified on 2026-08-02 against the configured local DataHub Core instance with the pinned `acryl-datahub==1.5.0.6` client.

```text
python -m unittest discover -s tests/integration -v

test_seed_is_idempotent_and_all_assets_read_back ... ok
test_expected_two_hop_path_and_dashboard_path_are_retrievable ... ok
test_live_assets_match_and_path_validates ... ok
test_live_path_repair_publish_readback_idempotency ... ok
test_seed_is_idempotent_and_every_requested_passport_reads_back ... ok
test_live_processing_change_changes_hash_and_policy_decision ... ok
test_full_publication_schema_lineage_document_and_search ... ok

Ran 7 tests
OK
```

The Phase 2C tests verified:

- idempotent source schema and governance seeding;
- complete read-back of all requested field passports through `live-datahub-jsonprops-compat`;
- a processing-mode change changing the passport hash and rejecting the policy plan, followed by seed restoration;
- governed DuckDB execution and final manifest-bound human approval;
- output DataFlow, DataJob, seven-column aggregate Dataset, and all five expected lineage edges;
- published Context Document content, status, related assets, custom hash properties, and read-back fingerprint;
- global DataHub search finding “week two abandonment governed analysis”; and
- absence of email and raw biometric columns from the published output schema.

No token, customer row, raw email, raw biometric value, or local MCP configuration is included in this evidence. Cursor MCP discovery remains a separate manual check because the authenticated Cursor MCP surface is not exposed to this execution session.
