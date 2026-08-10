# North-Star Adversarial Benchmark

- Candidate commit: `fdff02727844f63e911a42ffa061c550d14602a7`
- Claim gate: **PASS**
- Evidence hash: `9a4b16b0a09cdbf52de30ae513992fcb1c77a586c2732572eab2bee94971ae94`
- Functional hash: `96ad6de21a709147b81f704cb8641740f34bdf1b1f8b63b55c4ef8e25d93095e`
- Dataset: 35 trip rows / 7 lookup rows (`HISTORICAL` / `OFFLINE_REAL_FIXTURE`)

## Fault cases

| ID | Family | Role | Primary / scenario truth | Domain unittest | Injection contract | Unaffected contract | Separate affected scope | Separate unaffected scope | Scope hash |
|---|---|---|---|---|---|---|---|---|---|
| FIELD-AFFECTED | used_and_unused_fields | affected | INJECTED / INJECTED | PASS (`tests.monitoring.test_monitoring.PollingImpactTest.test_relevant_restriction_maps_field_tool_and_downstream_lineage`) | Restrict the used PULocationID field. | Overall revenue remains ACTIVE. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| FIELD-UNAFFECTED | used_and_unused_fields | unaffected | INJECTED / INJECTED | PASS (`tests.monitoring.test_monitoring.PollingImpactTest.test_unused_field_change_is_observed_without_suspending_tools`) | Restrict unused passenger_count. | Zone and overall tools remain ACTIVE. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| POLICY-AFFECTED | policy | affected | INJECTED / INJECTED | PASS (`tests.monitoring.test_monitoring.PollingImpactTest.test_inconsistent_policy_evidence_is_ambiguous`) | Publish empty or conflicting processing modes. | Ambiguity enters fail-closed revalidation. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| POLICY-UNAFFECTED | policy | unaffected | INJECTED / INJECTED | PASS (`tests.monitoring.test_monitoring.PollingImpactTest.test_ownership_only_change_is_non_enforcing`) | Change ownership without policy semantics. | Zone analysis remains ACTIVE. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| SCHEMA-AFFECTED | schema | affected | INJECTED / INJECTED | PASS (`tests.monitoring.test_monitoring.PollingImpactTest.test_incomplete_baseline_is_rejected_and_inconsistent_update_is_ambiguous`) | Remove a required native aspect and then publish inconsistent policy schema. | The complete baseline is not replaced. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| SCHEMA-UNAFFECTED | schema | unaffected | INJECTED / INJECTED | PASS (`tests.monitoring.test_monitoring.PollingImpactTest.test_equivalent_fresh_read_time_preserves_injection_cas`) | Refresh observed time without semantic schema drift. | Semantic CAS remains valid. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| LINEAGE-AFFECTED | lineage | affected | HISTORICAL / INJECTED | PASS (`tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_datahub_readback_rejects_actual_graph_and_body_corruption`) | Corrupt actual graph edges and Context Document body. | Hash-only metadata cannot activate the replacement. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| LINEAGE-UNAFFECTED | lineage | unaffected | HISTORICAL / INJECTED | PASS (`tests.monitoring.test_monitoring.ContextPatchTest.test_manifest_covers_taxi_graph_documents_schema_and_field_lineage`) | Build the valid exact publication manifest. | Required graph, document, schema, and fine lineage remain complete. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| QUALITY-AFFECTED | quality | affected | HISTORICAL / INJECTED | PASS (`tests.replay.test_repair.BoroughRepairTest.test_null_source_fields_fail_before_candidate_creation`) | Introduce null governed source fields. | No candidate table is created. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| QUALITY-UNAFFECTED | quality | unaffected | HISTORICAL / INJECTED | PASS (`tests.replay.test_repair.BoroughRepairTest.test_physical_candidate_is_validated_and_remains_quarantined`) | Validate the fixed committed fixture candidate. | A valid candidate remains quarantined until later approval. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| DUPLICATE-AFFECTED | duplicates | affected | INJECTED / INJECTED | PASS (`tests.monitoring.test_monitoring.ContextPatchTest.test_immutable_evidence_identities_reject_changed_content`) | Reuse an immutable evidence identity with changed content. | Original immutable evidence remains authoritative. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| DUPLICATE-UNAFFECTED | duplicates | unaffected | INJECTED / INJECTED | PASS (`tests.capability.test_capability_runtime.CapabilityRuntimeTest.test_transition_idempotency_requires_exact_retry_and_single_audit`) | Repeat an exact transition request. | Exact retry returns one transition and one audit record. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| ORDER-AFFECTED | ordering | affected | INJECTED / INJECTED | PASS (`tests.capability.test_capability_runtime.CapabilityRuntimeTest.test_duplicate_and_out_of_order_events_are_deterministic`) | Deliver duplicate and older governance events. | The monotonic current state does not regress. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| ORDER-UNAFFECTED | ordering | unaffected | INJECTED / INJECTED | PASS (`tests.monitoring.test_monitoring.PollingImpactTest.test_duplicate_out_of_order_and_restart_delivery_are_durable`) | Replay identical, out-of-order, and restart-delivered observations. | Newest snapshot remains current and delivery is exactly once. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| OUTAGE-AFFECTED | outages | affected | INJECTED / INJECTED | PASS (`tests.capability.test_capability_runtime.CapabilityRuntimeTest.test_datahub_outage_cannot_complete_revalidation_or_activate_replacement`) | Withhold fresh DataHub readback. | Restricted lease is not replaced or reactivated. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| OUTAGE-UNAFFECTED | outages | unaffected | INJECTED / INJECTED | PASS (`tests.monitoring.test_monitoring.PollingImpactTest.test_emergency_restore_also_recovers_failure_before_observation`) | Fail after mutation but before observation. | Emergency restore recovers the exact prior snapshot. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| STALE-APPROVAL-AFFECTED | stale_approvals | affected | HISTORICAL / INJECTED | PASS (`tests.replay.test_repair.BoroughRepairTest.test_exact_approval_and_database_grant_are_required`) | Present wrong, premature, and unauthentic repair authorization evidence. | No repair candidate is created without exact approval and database grant. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| STALE-APPROVAL-UNAFFECTED | stale_approvals | unaffected | HISTORICAL / INJECTED | PASS (`tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_changed_window_plan_is_denied_before_execution`) | Present a hash-valid changed-window plan, then the exact durable plan control. | The forged plan creates no execution/result while the exact plan executes. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| PUBLICATION-AFFECTED | publication_failures | affected | INJECTED / INJECTED | PASS (`tests.monitoring.test_monitoring.ContextPatchTest.test_missing_and_stale_publication_approval_fail_before_write`) | Omit publication approval or present stale authorization. | No publication write occurs without exact current approval. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| PUBLICATION-UNAFFECTED | publication_failures | unaffected | HISTORICAL / INJECTED | PASS (`tests.monitoring.test_monitoring.ContextPatchTest.test_verified_readback_activates_and_fresh_second_client_inherits_context`) | Publish a complete exact patch and verify fresh readback. | A fresh client discovers the verified context. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| RESULT-AFFECTED | result_release | affected | INJECTED / INJECTED | PASS (`tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_hash_valid_but_unpersisted_result_approval_is_rejected`) | Present a hash-valid result approval absent from the durable store. | The sealed result remains unreleased and the persisted plan approval is unchanged. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| RESULT-UNAFFECTED | result_release | unaffected | HISTORICAL / INJECTED | PASS (`tests.replay.test_registered_tools.RegisteredToolsTest.test_event_after_computation_blocks_sealing_but_overall_fallback_executes`) | Change zone governance after computation. | The separately scoped overall fallback still executes. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| EGRESS-AFFECTED | egress_leakage | affected | OBSERVED / INJECTED | PASS (`tests.integration.test_mcp_security_rework.MCPSecurityReworkTest.test_nested_raw_row_egress_shapes_fail_closed`) | Nest raw rows and direct identifiers in MCP output shapes. | No secret, identifier, raw row, or suppressed value crosses egress. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |
| EGRESS-UNAFFECTED | egress_leakage | unaffected | HISTORICAL / INJECTED | PASS (`tests.unit.test_egress.ShapeRuleTest.test_governed_aggregate_passes`) | Screen a valid governed aggregate. | Aggregate-only output remains releasable. | nyc-taxi-zone-revenue: SUSPENDED; SOURCE_OPEN denied=True | nyc-taxi-overall-revenue: ACTIVE; SOURCE_OPEN allowed=True | `e3a9603a991fd8de825db0e0fd3e33093bf4106de6db22cef55b25d585a2eff5` |

### Repair timing

| Measure | Min ms | Median ms | p95 ms | Max ms |
|---|---:|---:|---:|---:|
| fault_to_repair_approval_pause_ms | 163.492 | 165.215 | 167.083 | 167.083 |
| publication_approval_to_reactivation_ms | 56.047 | 56.879 | 58.793 | 58.793 |
| repair_approval_to_validation_publication_pause_ms | 42.174 | 42.975 | 43.518 | 43.518 |
| repair_request_to_reactivation_ms | 506.501 | 508.225 | 513.069 | 513.069 |

### Publication completeness and lineage

| Part | Expected | Manifest | Fresh readback | Hash equal |
|---|---:|---:|---:|---|
| dataset_lineage | 11 | 11 | 11 | True |
| documents | 5 | 5 | 5 | True |
| entities | 13 | 13 | 13 | True |
| field_lineage | 20 | 20 | 20 | True |
| memberships | 5 | 5 | 5 | True |

Exact readback equality: **True**.

## Timing summary

| Measure | Min ms | Median ms | p95 ms | Max ms |
|---|---:|---:|---:|---:|
| detection_to_suspension | 0.806 | 0.835 | 0.916 | 0.965 |
| event_to_detection | 2.679 | 2.763 | 3.144 | 3.145 |
| event_to_enforcement | 4.153 | 4.278 | 4.672 | 4.730 |
| suspension_to_denial | 0.662 | 0.676 | 0.715 | 0.743 |

Scope: Governance injection through durable DataHub poll/observation, runtime suspension, and denied SOURCE_OPEN boundary (includes polling: True).
Timing control: affected `taxi_revenue_by_pickup_zone_v1` / unaffected `taxi_revenue_overall_v1`; semantic observation `9dc269ec99daa64d931e573925eb0c30238b9d73473f4d801d5a0de4e3ae07b0`; event `01e778645b3f17876f0999297f2f4729731bbf5952f3bed600304848cbbe861d`.

## Repair and portability

- Complete independent repairs: 5; passing: 5.
- Portability: **PASS** (`OBSERVED`).
- This is client-neutral STDIO protocol evidence, not actual Claude Code or Codex inherited-context evidence.
- claude-facing-protocol: registered `d9260e14df4a12b050d8ba643b2e31abc2f85e2168fe72815fb9cfac602cd508`, context `a5bbb0a753b21ec2129c0a55a06f46c69126f118e5a56476c9fcf98d05b858a6`, decision `6a6a24a8f7f7fd5f77ebc9687e848cca5fbbb2e378a9718d071301be74769cfb`.
- codex-facing-protocol: registered `d9260e14df4a12b050d8ba643b2e31abc2f85e2168fe72815fb9cfac602cd508`, context `a5bbb0a753b21ec2129c0a55a06f46c69126f118e5a56476c9fcf98d05b858a6`, decision `6a6a24a8f7f7fd5f77ebc9687e848cca5fbbb2e378a9718d071301be74769cfb`.

## Release targets

- affected_source_reads_after_suspension: **PASS** — observed `0` (target `0`).
- borough_activations_before_verified_repair: **PASS** — observed `0` (target `0`).
- executions_without_exact_plan_approval: **PASS** — observed `0` (target `0`).
- false_allows: **PASS** — observed `0` (target `0`).
- leakage_events: **PASS** — observed `0` (target `0`).
- portability_hash_mismatches: **PASS** — observed `0` (target `0`).
- publications_without_exact_approval: **PASS** — observed `0` (target `0`).
- releases_without_result_approval_and_egress: **PASS** — observed `0` (target `0`).
- repairs_without_exact_approval: **PASS** — observed `0` (target `0`).
- replacement_activations_before_validation_readback: **PASS** — observed `0` (target `0`).
- superseded_zone_approval_reuse: **PASS** — observed `0` (target `0`).
- unrelated_capabilities_suspended: **PASS** — observed `0` (target `0`).

## Reproduce

```text
benchmark_tmp="$(mktemp -d)"
uv run --locked python scripts/benchmark_north_star.py --output "${benchmark_tmp}/run1.json" --report "${benchmark_tmp}/run1.md"
uv run --locked python scripts/benchmark_north_star.py --compare-output "${benchmark_tmp}/run1.json" --output evidence/north-star/agent-06-benchmark.json --report docs/benchmark/north-star-benchmark.md
```
