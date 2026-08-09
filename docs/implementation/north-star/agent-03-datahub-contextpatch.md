# Agent 3 — DataHub and ContextPatch

- North-Star contract commit: `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3`
- Dependency commit: `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3`
- Protected North-Star blob: `672d24306b1ab8e6d3bdee7c972f591ca7776094`
- Dependency refresh: merged the accepted Agent 1 head with no public API delta.
- Status: PASS
- Alignment: ALIGNED

## OWNED REQUIREMENTS

| ID | Obligation | Status | Implementation path | Evidence |
|---|---|---|---|---|
| DEMO-03 | Support a separate external injection of `ALLOW_TRANSFORMED: borough_only`, retain the injected state through observation, and restore the exact captured aspects idempotently | PASS | `DemoGovernanceMutator`, `GovernanceMutationIntent`, `GovernanceMutation`, `RestorationReceipt` | Injection/restore tests, including durable recovery after a post-CAS finalization failure |
| DEMO-03 downstream | Exercise the mutation against the live demonstration DataHub and own the rehearsal-level restore | SKIPPED_BY_SCOPE | Agent 5/6 integration and evidence | No live mutation claim; exact adapter and `finally` handoff recorded below |
| DEMO-04 | Poll complete relevant aspect fingerprints and emit deterministic, lease/tool/field/lineage-scoped `ChangeEvent` records | PASS | `GovernancePoller`, `RegisteredToolDependency`, `MonitoringStore` | `PollingImpactTest` (11 tests), including complete-snapshot validation, distinct content-addressed poll observations, restart, duplicate, out-of-order, exact observation binding, unused-field, ownership-only, missing-evidence, and policy-conflict cases |
| DEMO-05 | On acceptance, route the intersecting lease through `PENDING_REVALIDATION`, block its boundaries, then suspend it after deterministic confirmation while leaving overall revenue active | PASS | `GovernancePoller` integrates with Agent 1 `CapabilityRuntime` without changing it | `test_relevant_restriction_maps_field_tool_and_downstream_lineage` |
| DEMO-09 representation | Define the taxi graph, fine-grained field lineage, five Context Documents, immutable ContextPatch representation, separate publication approval, and strict fresh readback contract | PASS | `build_publication_manifest`, `ContextPatchService`, `ContextPatchGateway` | 13 `ContextPatchTest` tests and `examples/governance_events/contextpatch-publication.json` |
| DEMO-09 downstream | Publish and freshly read the representation from the live demonstration DataHub | SKIPPED_BY_SCOPE | Agent 5/6 integration and evidence | No live publication claim; exact adapter handoff recorded below |
| DEMO-10 representation | Let a fresh second client verify the same ContextPatch through durable gateway state without consulting the local patch store | PASS | `ContextPatchService.discover_durable_context` reads only through `ContextPatchGateway` | `test_verified_readback_activates_and_fresh_second_client_inherits_context` |
| DEMO-10 downstream | Exercise the repaired tool from a fresh real client against live DataHub-backed state | SKIPPED_BY_SCOPE | Agent 5/6 integration and evidence | No real client inheritance claim |
| NS-03 | Do not suspend a capability for irrelevant or unused-field changes | PASS | Exact dataset, field, tool, lineage, and enforcing-aspect intersection in `GovernancePoller` | `test_unused_field_change_is_observed_without_suspending_tools`; `test_ownership_only_change_is_non_enforcing` |
| NS-04 | Ambiguous relevant changes enter fail-closed revalidation only for intersecting capabilities | PASS | Ambiguous event construction plus Agent 1 runtime boundary enforcement | `test_missing_evidence_and_policy_conflict_are_ambiguous`; relevant-restriction test |
| NS-11 | Never yield verified publication evidence or activate a patch after partial publication or mismatched fresh readback | PASS | `ContextPatchService.publish` and hash-bound `PublicationReceipt` | `test_partial_publication_and_readback_mismatch_never_activate` |
| NS-12 | Make observations, events, mutations, restoration, approvals, patches, transitions, manifests, and receipts hash-bound, idempotent, append-only, and reconstructable | PASS | Frozen records in `models.py`; transactional SQLite `MonitoringStore` | Every measured poll has a content-addressed identity; identity conflicts fail closed; duplicate/restart, restoration, activation/idempotency, and supersession tests pass |
| NS-13 representation | Represent DataHub as client-neutral durable context and require a fresh gateway read | PASS | `expected_readback`, `discover_durable_context` | Strict gateway contract and fresh-client test |
| NS-13 downstream | Prove live DataHub institutional memory across real clients | SKIPPED_BY_SCOPE | Agent 5/6 integration and evidence | Live second-process demonstration remains unrun |
| NS-14 | Label complete-snapshot polling, injected mutation, historical source, live replay, and inferred derived assets truthfully | PASS | Polling source string and graph structured properties | `test_manifest_covers_taxi_graph_documents_schema_and_field_lineage`; fixture and example truth labels |

## IMPLEMENTED BEHAVIOR

The isolated `reglineage.monitoring` package adds four narrow surfaces without changing the shared DataHub adapters or Agent 1 runtime:

- `GovernanceAspectGateway` reads a complete, monotonically versioned governance snapshot and compare-and-set replaces exact aspects. `GovernancePoller` records every distinct measured complete-snapshot poll under a content-addressed identity, rejects identity conflicts, diffs aspect fingerprints, intersects actual registered-tool dependencies, and writes a durable event outbox before delivery to Agent 1's `CapabilityRuntime`.
- `DemoGovernanceMutator` requires a persisted current baseline, commits an immutable recovery intent containing all previous aspect payloads before the external compare-and-set, injects only the `PULocationID` processing restriction, binds only the exact delivered poll event for the injected snapshot, and provides exact idempotent emergency restoration even if final mutation persistence fails. It does not restore immediately after injection.
- `ContextPatchService` persists a fixed state machine (`DRAFT`, `VALIDATED`, `AWAITING_REVIEW`, `APPROVED`, `REJECTED`, `ACTIVE`, `SUPERSEDED`, `EXPIRED`). Agent 3's post-candidate `RepairValidationApproval` and ContextPatch/publication approval are separate records and actors. Validation rejects non-PASS or mismatched evaluation results. Publication approval binds the exact patch, repair-validation, and manifest hashes. Only an exact fresh readback transitions a patch to `ACTIVE`.
- `build_publication_manifest` represents the raw, lookup, replay, two existing registered outputs, physical repair candidate, and borough-v2 aggregate output; one Flow and five Jobs; dataset and field lineage; schema, ownership, quality, classifications, domain, and structured properties; and `DATA_USE_POLICY`, `REGULATORY_EVIDENCE`, `DECISION`, `REPAIR`, and `CONTEXT_PATCH` documents.

Focused acceptance repair validates required complete-snapshot aspects and their duplicated policy/lineage summaries, rejects changed reuse of repair-evidence, repair-validation-approval, publication-approval, and publication-receipt identities, commits publication approval and its state transition atomically, recovers activation from an already verified durable receipt even after the approval expires, and requires the publication reviewer to differ from the patch submitter, repair-validation approver, and repair validator.

Focused Gate 1 rework rejects every later snapshot missing any required complete-snapshot aspect before recording or advancing state. `GovernanceSnapshot.snapshot_hash` is now the semantic state/CAS identity and excludes volatile `observed_at`; the exact read time remains hash-bound in each `PollObservation` and in mutation evidence. This permits a fresh equivalent read to pass the injection compare-and-set without weakening version, aspect, policy, or lineage bindings.

The registered interfaces match Agent 2 exactly:

- tools: `taxi_revenue_by_pickup_zone_v1@v1`, `taxi_revenue_overall_v1@v1`, and `taxi_revenue_by_pickup_borough_v2@v2`;
- raw: `urn:li:dataset:(urn:li:dataPlatform:external,nyc_tlc.yellow_tripdata_2024_01,PROD)`;
- lookup: `urn:li:dataset:(urn:li:dataPlatform:external,nyc_tlc.taxi_zone_lookup,PROD)`;
- replay: `urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.replayed_yellow_trips,PROD)`;
- replay schema: `source_record_id BIGINT`, `replay_sequence BIGINT`, `pickup_at TIMESTAMP`, `PULocationID INTEGER`, `total_amount DECIMAL(18,2)`, `batch_id VARCHAR`, `truth_label VARCHAR`;
- zone-v1 output: `urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.pickup_zone_revenue_v1,PROD)` with `pickup_zone_id INTEGER`, `trip_count BIGINT`, and `total_revenue DECIMAL(18,2)`, directly from replay without a lookup join;
- overall-v1 output: `urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.overall_revenue_v1,PROD)` with no `PULocationID` dependency;
- borough candidate: `urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.pickup_borough_candidate_v2,PROD)`;
- borough candidate schema: `source_record_id BIGINT`, `pickup_at TIMESTAMP`, `borough VARCHAR`, `total_amount DECIMAL(18,2)`; it is an internal quarantined relation, not an egress schema;
- borough-v2 aggregate output: `urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.pickup_borough_revenue_v2,PROD)` with `borough VARCHAR`, `trip_count BIGINT`, and `total_revenue DECIMAL(18,2)`.

Agent 3 defines the Flow as `urn:li:dataFlow:(duckdb,reglineage.nyc_taxi.replay_and_aggregate,PROD)` and Job IDs under that Flow as `replay_historical_rows`, `taxi_revenue_by_pickup_zone_v1`, `taxi_revenue_overall_v1`, `materialize_pickup_borough_candidate_v2`, and `taxi_revenue_by_pickup_borough_v2`.

## TRUTHFUL BEHAVIOR LABELS

- Governance detection is `datahub-complete-snapshot-poll`; it is polling, not CDC or a production event stream. Every `PollObservation` records observed elapsed milliseconds.
- The administrator restriction and its regulatory-evidence document are `INJECTED`.
- Raw and lookup entities are `HISTORICAL`; the accelerated replay entity is `LIVE_REPLAYED`; registered outputs, Flow, and Jobs are `INFERRED` from the declared manifest.
- `examples/governance_events/contextpatch-publication.json` is `OBSERVED` only at the strict in-memory fixture boundary and explicitly says it is not a live DataHub observation.
- No code rewrites `SKILL.md`, `CLAUDE.md`, `AGENTS.md`, or any prompt file.

## VERIFICATION

| Command or test | Observed result | Evidence artifact |
|---|---|---|
| `uv run --locked python -m unittest discover -s tests/monitoring -v` | 26/26 PASS | `tests/monitoring/test_monitoring.py` |
| `uv run --locked python -m unittest discover -s tests/capability -v` | 35/35 PASS | Existing capability suite |
| `uv run --locked python -m unittest -v tests.unit.test_analytics_phase2c tests.unit.test_datahub_admin_mutation tests.unit.test_lineage_schema_hardening tests.unit.test_describe_publish tests.unit.test_source_gateway tests.unit.test_policy_contract tests.integration.test_phase2c_datahub tests.integration.test_datahub_integration tests.integration.test_agent_datahub_contract` | 51 total: 44 PASS, 7 live-configuration skips | Existing locked DataHub gateway/publisher/readback/policy suite |
| `uv run --locked python -m unittest tests.unit.test_capabilities tests.unit.test_capability_enforcement tests.unit.test_capability_attestation tests.unit.test_canonical tests.unit.test_source_gateway tests.unit.test_analytics_phase2a tests.unit.test_analytics_phase2b tests.unit.test_analytics_phase2c tests.unit.test_workflow_phase1b tests.unit.test_agent_phase3a` | 141/141 PASS | Existing locked governance baseline |
| `uv run --locked python -m compileall -q src/reglineage/monitoring` | PASS | New package import/bytecode compilation; generated caches excluded from Git |
| `git diff --check` and ownership audit | PASS | Final dependency-to-HEAD file list |
| `git diff --exit-code f59a1359611122ef8e8fe85a4177a5bb8cd57dc3 -- docs/NORTH_STAR.md`; `git rev-parse HEAD:docs/NORTH_STAR.md` | PASS; blob `672d24306b1ab8e6d3bdee7c972f591ca7776094` | Protected contract proof |

The monitoring suite explicitly exercises invalid initial and inconsistent later complete snapshots; rejection of a later snapshot missing non-enforcing `ownership` without replacing the valid baseline; semantic snapshot identity and injection CAS across an equivalent fresh read time; distinct content-addressed observations for repeated measured polls; unused-field changes; relevant restrictions; ownership-only changes; missing evidence; duplicate and out-of-order events; watcher restart; policy conflict; exact observation binding despite an unrelated pending event; observation before restoration; idempotent emergency restoration; durable pre-mutation recovery after a post-CAS store failure; failure before observation; rejection of changed immutable evidence identities; atomic publication approval; separation of all reviewer roles; recovery from a verified receipt after an activation crash and approval expiry; rejection of failed and mismatched patch evaluations; the Agent 2 `INTEGER` field contract; partial publication failure; readback mismatch; ContextPatch rejection and expiry; missing and stale publication approval; rejection of foreign repair-evidence bindings; downstream lineage impact; verified activation; second-client discovery; and supersession.

Durable committed evidence is:

- `tests/fixtures/governance_events/pulocationid.json` — baseline and injected aspect representation;
- `examples/governance_events/contextpatch-publication.json` — exact fixture-observed patch, validation, approval, manifest, and readback hashes;
- `tests/monitoring/test_monitoring.py` — reproducible evidence for every new behavior.

## PRESERVED FOUNDATIONS

No existing source gateway, DataHub adapter, publisher, CLI, configuration, dependency, composition, runtime, policy, workflow, or legacy test file changed. The package calls Agent 1's immutable `ChangeEvent` and `CapabilityRuntime` interfaces and preserves deterministic policy resolution, ACCESS/COMPUTE/MODEL_CONTEXT/DESCRIBE/PUBLISH decisions, independent plan/result approvals, source-boundary enforcement, field minimization, tokenization, cohort suppression, append-only evidence, strict DataHub publication/readback, and existing regulatory and legacy fitness workflows.

## LIMITATIONS AND UNRESOLVED RISKS

- The tests use `InMemoryMonitoringDataHub`, a strict deterministic adapter fake. They do not prove live DataHub aspect names, SDK payload compatibility, authentication, network retry behavior, or server persistence.
- Live integration tests were skipped because their required DataHub environment was not configured. Agent 3's isolated contracts pass; downstream live DEMO-03, DEMO-09, DEMO-10, and NS-13 evidence remains explicitly assigned to Agents 5–6.
- The package creates no CLI commands or shared configuration and does not activate a replacement capability itself. Agent 5 must wire the verified receipt to Agent 1's issuance/supersession boundary.
- The poll interval, operational timeout, and production retry policy are composition concerns; this package only records measured per-read latency and deterministic attempt limits.
- The controlled restore is intentionally not automatic inside injection. Agent 5 must retain the injected state through DEMO-10 and call restoration from the outer rehearsal `finally` block.

## NORTH-STAR TENSIONS

None.

## HANDOFF INTERFACES

Agent 5 must make these exact adapter and composition changes outside Agent 3 ownership:

1. Implement `GovernanceAspectGateway` as a wrapper over the existing verified DataHub path. `read_governance_snapshot(target)` must return fresh, complete, canonical payloads and fingerprints for `schemaMetadata`, `ownership`, `datasetProfile`, `classification`, `domains`, `policyProperties`, and `lineage`, plus permission/consent aspects when present; a strictly monotonic complete-snapshot `source_version`; normalized `allowed_processing_modes`; and exact downstream lineage URNs. `replace_governance_aspects(...)` must compare the expected snapshot hash, replace the exact captured aspect set, and freshly read it back.
2. Implement `ContextPatchGateway` by extending, not weakening, the existing strict publisher/readback path. `publish_context_patch(manifest)` must publish every entity, Job membership, dataset-lineage edge, fine-grained field-lineage edge, and all five Context Documents. Partial writes must remain observable. `read_context_patch(manifest_id)` must return the exact `expected_readback(manifest)` shape from fresh DataHub reads, never from requested/expected fallback values.
3. Persist `MonitoringStore`; take a baseline poll before the external injection; run injection as a separate administrator action; call `await_observation`; and deliver the resulting event through Agent 1. Freshly confirm the injected snapshot, then call Agent 1 `complete_revalidation(..., RESTRICTION_CONFIRMED, ...)` so the zone lease becomes `SUSPENDED`, never `REVOKED`, while the overall lease remains `ACTIVE`.
4. Keep Agent 3's post-candidate `RepairValidationApproval` and ContextPatch/publication approval as separate external human actions. Agent 2's `RepairApprovalEvidence` is the sole pre-`DATABASE_COMMIT` human authorization; `RepairValidationApproval` is evidence in the later post-candidate validation/ContextPatch review flow and is not mutation authority. Pass only `PublicationReceipt.verified is True` to Agent 1's publication gate and replacement issuance/supersession sequence. An unapproved patch must not alter runtime behavior.
5. Keep the injected governance state present through DEMO-10. Own the rehearsal-level `try/finally` and call `DemoGovernanceMutator.emergency_restore` only after publication and the second-client rerun, while still restoring on any failure.
6. Add the shared CLI/configuration wiring for poll interval, monitoring database path, inject, await-observation, restore, publication, and second-client discovery without adding a dependency. Use the exact tools, versions, datasets, Flow, and Jobs listed above.

No Agent 5 patch is requested to Agent 1 runtime semantics, and no shared adapter/publisher was edited here.

Final alignment verdict: **ALIGNED** for Agent 3's owned specialist scope. Live DataHub adapter composition, real-client inheritance, and the full rehearsal remain explicitly unverified downstream work for Agents 5–6.
