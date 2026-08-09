# Agent 2 — Real Data and Registered Tools

- North-Star contract commit: `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3`
- Dependency commit: `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3`
- Dependency refresh: merged accepted Agent 1 commit `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3`; no public API delta.
- Status: PASS
- Alignment: ALIGNED

## OWNED REQUIREMENTS

| ID | Obligation | Status | Implementation path | Evidence |
|---|---|---|---|---|
| DEMO-02 | Checksum-verified historical NYC Taxi replay, accelerated clock, registered tools, sealed result candidate, separate result approval, and a final release check | PASS | `src/reglineage/replay/provision.py`, `replay.py`, `registry.py`, `executor.py` | `tests/replay/test_provision_replay.py`; `tests/replay/test_registered_tools.py`; socket-blocked full replay command below |
| DEMO-05 | Make the PULocationID-independent overall-revenue tool remain usable while the intersecting zone tool fails closed | PASS | `src/reglineage/replay/registry.py`, `executor.py` | `RegisteredToolsTest.test_event_after_computation_blocks_sealing_but_overall_fallback_executes` |
| DEMO-06 | Define the fixed deterministic borough repair bound to the event, snapshots, reviewed DDL, validation spec, candidate manifest, replacement scope, and hashes | PASS | `src/reglineage/replay/repair.py` | `BoroughRepairTest.test_proposal_is_pure_fixed_and_hash_bound`; `test_exact_approval_and_database_grant_are_required` |
| DEMO-08 | Create and validate a physical borough candidate after exact approval without activating it | PASS | `src/reglineage/replay/repair.py` | `BoroughRepairTest.test_physical_candidate_is_validated_and_remains_quarantined`; `test_database_success_cannot_activate_without_readback_and_replacement` |
| NS-08 | Execute only immutable registered tool/version pairs and one fixed reviewed repair recipe; reject arbitrary SQL | PASS | `src/reglineage/replay/registry.py`, `executor.py`, `repair.py` | `RegisteredToolsTest.test_invalid_parameters_and_unregistered_tool_are_denied`; `BoroughRepairTest.test_proposal_is_pure_fixed_and_hash_bound` |
| NS-10 | Keep raw rows and suppressed cohorts inside DuckDB; release only separately approved aggregates | PASS | `src/reglineage/replay/provision.py`, `executor.py` | Projection and result-quarantine/release tests; committed fixture manifest |
| NS-11 | Keep the persisted relation and borough-v2 registration quarantined until verified DataHub readback and an exact active replacement lease | PASS | `src/reglineage/replay/repair.py`, `registry.py` | `BoroughRepairTest.test_database_success_cannot_activate_without_readback_and_replacement` |
| NS-14 | Label source data HISTORICAL and accelerated emissions LIVE_REPLAYED; never claim current traffic or CDC | PASS | `src/reglineage/replay/provision.py`, `replay.py`; `examples/nyc_taxi/rehearse_offline.py` | Full socket-blocked replay produced the exact truth string recorded below |

## IMPLEMENTED BEHAVIOR

The official January 2024 NYC TLC Yellow Taxi Parquet and official taxi-zone lookup are pinned in `src/reglineage/replay/cache_manifest.json`. The manifest records source and terms URLs, retrieval date, byte lengths, SHA-256 values, complete original schemas, cache paths, and transformation history. `python -m reglineage.replay provision` fetches only when permitted, verifies exact bytes, validates the broad source schemas inside DuckDB, and projects only `source_record_id`, `pickup_at`, `PULocationID`, and `total_amount` inside DuckDB. Python never receives a broad source row. Every provision atomically rebuilds the mutable derived stage from the checksum-verified raw inputs, so a changed stage cannot be silently reused.

The demonstrated external cache was `/private/tmp/reglineage-agent-02-fetched-cache` and is intentionally not committed. A clean clone can provision the exact cache with:

```shell
uv run --locked python -m reglineage.replay provision \
  --cache-dir /absolute/external/cache
```

Pinned artifacts:

| Artifact | Official URL | Bytes | SHA-256 |
|---|---|---:|---|
| January 2024 Yellow Taxi Parquet | `https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2024-01.parquet` | 49,961,641 | `c4d59da7bbc8abaeeeb1727947ee93d9891a71acb42854bd80db1571b2030510` |
| Taxi-zone lookup | `https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv` | 12,331 | `1a99e105092230f8620f301edcca7f80d3080642ff404d28ed957d3fa222c8ed` |

The selected month yields 2,964,606 in-window trip rows and 265 lookup rows. The deterministic data-derived stage binding is `a53da4e2c4d153872d697cb8d65aa10b0b3e6fa739f98076f0f4a087afff7377`. Provisioning hashes ordered 10,000-row chunks inside DuckDB; every `TaxiReplay` open recomputes that binding and the exact row counts before trusting the stage. Replay persists stable batch IDs and source watermarks, supports start, interruptible pause, status, resume, reset, and idempotent restart, and binds an existing replay database to the manifest, trip checksum, lookup checksum, stage binding, row count, speed, and clock. A process lock plus a thread lock coordinates DuckDB readers and writers; unbounded replay releases the writer lock between batches so a separate process can pause it.

### Registered tool contracts

| Tool/version/lifecycle | Inputs and required fields | Output Dataset and schema | Manifest / compiler / scope hashes |
|---|---|---|---|
| `taxi_revenue_by_pickup_zone_v1` / `v1` / ACTIVE | replay only: `pickup_at`, `PULocationID`, `total_amount`; no lookup dependency | `urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.pickup_zone_revenue_v1,PROD)` — `pickup_zone_id INTEGER`, `trip_count BIGINT`, `total_revenue DECIMAL(18,2)` | `734ea76f1b96a233ea9a2a5c27e9ab03cd7c3e89d652322cf9eb0273b18a38e0` / `87d64a50cbffeb53f0c3b26e2ff6856f83abf13cbe78151bd937e9be14fd35cf` / `2f47db42cabd6282a26d2c4d1c0407b1be6014dfa05d23c1bc8282633280cdd1` |
| `taxi_revenue_overall_v1` / `v1` / ACTIVE | replay only: `pickup_at`, `total_amount`; deliberately no `PULocationID` | `urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.overall_revenue_v1,PROD)` — `trip_count BIGINT`, `total_revenue DECIMAL(18,2)` | `96de87ba266470f42c23289dac47e71b0f51179d261f260973e8c5e0d72f132c` / `89a4f5870036b8fcd529d63c1fe1a783d2e9037c755913841158fac6c44fee27` / `aa73975965f8d26d2a56a83d6261ecd860129a83531ef71ddc4fa535c9cb769a` |
| `taxi_revenue_by_pickup_borough_v2` / `v2` / CANDIDATE | replay + official lookup + persisted candidate; lookup join is `PULocationID = LocationID` | `urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.pickup_borough_revenue_v2,PROD)` — `borough VARCHAR`, `trip_count BIGINT`, `total_revenue DECIMAL(18,2)` | `5b3837cb2249b8b2e1607c3b21aaba9edab538eccef67761c8e7294412e8984f` / `b308b9fa568654101b0f26fb9587ac5ec4698bdfd45501c55db4b5ebc4d6a0ca` / `f62a513e08877bb607557be9215deda6f15270c31869ab18d5f4885c615349ee` |

All tools accept exactly `start_at` (inclusive) and `end_at` (exclusive), constrained to January 2024 source-local timestamps. They emit only `AGGREGATE_ONLY` output after a minimum cohort of three. Compilation chooses reviewed constants; request parameters cannot supply SQL.

The replay Dataset is `urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.replayed_yellow_trips,PROD)` with physical fields `source_record_id BIGINT`, `replay_sequence BIGINT`, `pickup_at TIMESTAMP`, `PULocationID INTEGER`, `total_amount DECIMAL(18,2)`, `batch_id VARCHAR`, and `truth_label VARCHAR`. The physical repair candidate is the base table `taxi_pickup_borough_candidate_v2`, Dataset `urn:li:dataset:(urn:li:dataPlatform:duckdb,reglineage.nyc_taxi.pickup_borough_candidate_v2,PROD)`, with `source_record_id BIGINT`, `pickup_at TIMESTAMP`, `borough VARCHAR`, and `total_amount DECIMAL(18,2)`. The governed view intentionally omits `source_record_id`. Borough-v2 aggregates that candidate into the separate output Dataset above.

`RegisteredToolExecutor` requires the injected `CapabilityRuntime`. `execute`, `seal`, and `release` accept only grants whose canonical content is present in the runtime audit and whose lease, policy epoch, fence, approval, and current state still match. Execution also requires the exact replay watermark bound to the lease. `seal` rejects a post-execution grant predating execution. `release` rejects a result approval predating the `ResultCandidate`, rejects a release grant predating either artifact, recomputes the canonical hash of stored `output_json`, and rechecks the runtime immediately before returning only the already-suppressed aggregate.

The one repair recipe, `pickup-zone-to-borough-minimum-cohort` / `v1`, accepts only the exact replay Dataset, exact `PULocationID` field, `GROUP` operation, and zone-v1 tool event. Its pure `RepairProposal` binds the source SHA-256, data-derived stage hash, replay watermark, fixed DDL, validation specification, candidate manifest, replacement scope, and canonical hashes. Candidate creation rejects snapshot drift and approvals predating the proposal. It requires a current runtime-audited `DATABASE_COMMIT` grant on the exact repair recipe/version/scope/watermark lease and rechecks it before commit. It creates a physical CTAS table plus a governed view, then validates schema, input/distinct/candidate counts, nulls, lookup cardinality, missing zones, deduplication, metric equality, cohorts, and a data-derived candidate-content hash. Validation remains `QUARANTINED`.

Activation requires `PublicationReadbackEvidence` bound to the proposal, candidate, exact validation hash, and canonical runtime-audited `DATAHUB_PUBLICATION` grant. The publication grant must follow validation, and readback must follow both. Agent 5 must inject `Callable[[PublicationReadbackEvidence], bool]` backed directly by Agent 3's persisted strict publication/readback store; absence, exceptions, false, or mismatched evidence fail closed. Agent 2 does not authenticate DataHub itself. Activation freshly reads all three source snapshots, the replacement status, physical candidate, and governed-view content, then rechecks the publication verifier, runtime grant, and replacement immediately before insertion. It persists a canonical activation envelope. Discovery reconstructs that envelope and repeats the source, candidate, runtime-lease/grant, and injected publication-store checks before wrapping the immutable candidate manifest in a hash-bound ACTIVE registration.

Focused rework cycle 1 closed the independently reproduced acceptance gaps without changing shared files:

| Reproduced gap on `0baefd2fb3a35661c65b561ce707b4e7b034235a` | Rework evidence |
|---|---|
| Mutated staged value replayed while metadata remained unchanged | `test_replay_recomputes_and_rejects_tampered_stage_content` |
| Mutated quarantined JSON released without recomputing its hash | `test_registered_execution_quarantines_suppressed_aggregate_then_seals` |
| Unbounded start held the writer lock until completion | `test_unbounded_start_can_be_paused_between_batches` |
| Forged/pre-execution grants, pre-result approval, stale release after event, and stale replay watermark were accepted | `test_forged_preexecution_and_stale_release_grants_fail_closed`; `test_execution_rejects_a_lease_for_an_old_replay_watermark` |
| Unrelated repair event, arbitrary snapshots, drift, early approval, and unrelated database grant were accepted | `test_proposal_rejects_unrelated_event_and_creation_rejects_snapshot_drift`; `test_exact_approval_and_database_grant_are_required` |
| Pre-validation/unbound readback, fabricated replacement status, and changed candidate content activated | `test_database_success_cannot_activate_without_readback_and_replacement` |

Focused rework cycle 2 closed the final activation-integrity root reproduced on `0b870c2a209d65f6390d4c3dbcf0708213ddaa9a`:

| Reproduced gap | Rework evidence |
|---|---|
| Forged or tampered activation rows exposed borough-v2 | `test_registry_rejects_forged_and_tampered_activation_row` |
| A publication grant predating validation was accepted | `test_activation_requires_publication_grant_after_validation` |
| Source snapshot drift after validation still activated | `test_activation_rechecks_exact_current_replay_snapshot` |
| Caller-fabricated receipt/readback hashes activated without an authoritative lookup | `test_activation_requires_authenticated_publication_readback_evidence` |

Truth labels are exact: cached source records are **HISTORICAL** and accelerated emissions are **LIVE_REPLAYED**. This is a live replay of real historical vendor-submitted rows, not current traffic and not CDC.

## VERIFICATION

| Command or test | Observed result | Evidence artifact |
|---|---|---|
| `PYTHONDONTWRITEBYTECODE=1 uv run --locked python -m unittest discover -s tests/replay -v` | PASS — 25 tests | `tests/replay/**` |
| `uv run --locked python -m unittest discover -s tests/capability -v` | PASS — 35 tests | `tests/capability/**` |
| `uv run --locked python -m unittest tests.unit.test_capabilities tests.unit.test_capability_enforcement tests.unit.test_capability_attestation tests.unit.test_canonical tests.unit.test_source_gateway tests.unit.test_analytics_phase2a tests.unit.test_analytics_phase2b tests.unit.test_analytics_phase2c tests.unit.test_workflow_phase1b tests.unit.test_agent_phase3a` | PASS — 141 tests | Locked source-gateway, analytics, approval, suppression, workflow, and agent regressions |
| Full verified cache copied to a `TemporaryDirectory`; `provision_cache(..., offline=True)` with `urllib.request.urlopen` patched to fail; `TaxiReplay(...).start(batch_size=500_000)` | PASS — network false; 2,964,606 trip rows; 265 zones; stage hash `a53da4e2c4d153872d697cb8d65aa10b0b3e6fa739f98076f0f4a087afff7377`; COMPLETE; 6 batches; final watermark `48606eac90c5fb5725869636ff17089fff70246e83a908aad65b9d45874076ea` | `provision_cache`; `TaxiReplay`; external checksum-verified raw cache |
| `uv run --locked python /Users/alexlopez/.codex/skills/.system/skill-creator/scripts/quick_validate.py skills/reglineage-nyc-taxi` | PASS — `Skill is valid!` | `skills/reglineage-nyc-taxi/**` |
| `uv run --locked ruff check src/reglineage/replay tests/replay examples/nyc_taxi`; format check on changed Python files | PASS | Agent 2-owned Python roots |
| `git diff --check` and ownership audit | PASS | Dependency-to-HEAD paths reported at handoff |
| `git diff --exit-code f59a1359611122ef8e8fe85a4177a5bb8cd57dc3 -- docs/NORTH_STAR.md`; `git rev-parse HEAD:docs/NORTH_STAR.md` | PASS; protected blob `672d24306b1ab8e6d3bdee7c972f591ca7776094` | Protected contract |

Committed fixture evidence is a provenance-preserving projection of 35 exact official source rows and seven exact lookup rows. Fixture SHA-256 values are `519b4dc6f95fb79e6566a8283ad2e16bccf7556397027d7991126d7d8e7427b5` and `7cd699d80990bdc120bb714bf7a8fa65e54e69317029bfb13c022ed47dd2e8e7`; see `tests/fixtures/nyc_taxi/fixture_manifest.json` and `README.md`.

## PRESERVED FOUNDATIONS

The legacy fitness workflow and existing analytics, source-gateway, approval, tokenization, cohort suppression, evidence, DataHub publication/readback, and capability-runtime modules were not edited. The new executor consumes the existing immutable `CapabilityLease`, `BoundaryGrant`, `ResultCandidate`, `LeaseStatus`, and deterministic runtime checks. All 35 capability tests and the locked 141-test regression gate remain green.

## LIMITATIONS AND UNRESOLVED RISKS

- TLC states that trip records are supplied by technology providers; the checksum proves exact bytes, not the factual accuracy of vendor-submitted records.
- Historical replay is not current traffic, and polling elsewhere in the system is not CDC.
- DuckDB database-file bytes are not reproducible across independent builds. The durable binding is the canonical ordered logical-content binding plus pinned raw-file checksums, schemas, transformations, and counts. Mutable stages are rebuilt atomically during provisioning and rehashed before replay.
- File locking uses POSIX `fcntl` and is scoped to a single host. A future multi-host deployment would need a shared lock service; that is outside the terminal slice.
- Reviewer identity is recorded evidence supplied by the human approval workflow; this package does not claim authenticated identity or provide an approval endpoint. Agent 5 must validate plan, result, and repair approvals through the existing approval service before constructing the immutable evidence passed here.
- Agent 2 cannot independently prove that receipt/readback hashes came from DataHub. `PublicationReadbackEvidence` binds the exact validation and authentic runtime publication grant, while the mandatory injected verifier asks Agent 3's persisted strict publication/readback store whether that exact evidence exists and passed. Agent 5 owns that direct adapter; arbitrary client prose or hashes are rejected.
- Agent 2 does not publish to DataHub, poll changes, or compose MCP/CLI services. Those integration steps remain with Agents 3–5. The isolated activation adapter deliberately fails closed without their fresh readback and replacement lease evidence.
- A full cross-process Claude-to-Codex demo remains an integration responsibility; this report proves the Agent 2 substrate only.

## NORTH-STAR TENSIONS

None.

## HANDOFF INTERFACES

Agent 5 must make these exact integration changes outside Agent 2 ownership:

1. Add settings for external taxi cache, stage, replay DuckDB, and runtime-store paths. Do not put the full dataset in the repository.
2. Expose shared CLI forwarding for `python -m reglineage.replay provision` and replay start/pause/status/resume/reset. The isolated package CLI already implements these commands.
3. Implement one narrow `publication_verifier(evidence: PublicationReadbackEvidence) -> bool` adapter that reads Agent 3's persisted strict publication/readback record and returns `True` only for the exact candidate, proposal, validation, publication grant, receipt, fresh-readback hashes, and verification time. It must not trust MCP/client input or merely validate hash shape. Inject that same callable into `ToolRegistry(replay_db, capability_runtime, publication_verifier)`, `RegisteredToolExecutor(replay_db, capability_runtime, publication_verifier)`, and `activate_borough_candidate(..., publication_verifier=publication_verifier)`. Missing or failing injection keeps borough-v2 quarantined.
4. Use this exact execution sequence: `SOURCE_OPEN` runtime grant → `execute` → `POST_EXECUTION` runtime grant → `seal` → runtime result registration → separate human `ResultApprovalEvidence` → later `RESULT_RELEASE` runtime grant → `release`. Never return `quarantined_results.output_json` directly.
5. Use this exact repair sequence: exact accepted zone-v1 event and proposal snapshot `(source_sha256, stage_content_hash, source_watermark)` → separate human `RepairApprovalEvidence` → issue the exact repair recipe/version/scope/watermark lease bound to that approval → later runtime `DATABASE_COMMIT` grant → `create_borough_candidate(..., runtime, repair_lease)` and quarantine validation → later runtime `DATAHUB_PUBLICATION` grant on that repair lease → Agent 3 strict publication and fresh readback persisted for the verifier → construct `PublicationReadbackEvidence` with exact `validation_hash` and `canonical_sha256(publication_grant)` → issue the exact borough replacement lease with publication verified → `activate_borough_candidate(..., publication_lease, publication_grant, runtime, publication_verifier=publication_verifier)` → supersede the old zone lease through the runtime. Database validation alone is not activation, and the receipt/readback hashes must never come from the MCP client.
6. Reconcile DataHub publication to the canonical schemas and URNs in this report. In particular, do not silently replace `pickup_at` with `replay_time`, publish the zone key as VARCHAR, claim a lookup dependency for zone-v1, or describe the row-level physical candidate as the borough aggregate.
7. Use Agent 3's agreed Flow `urn:li:dataFlow:(duckdb,reglineage.nyc_taxi.replay_and_aggregate,PROD)` and Job suffixes `replay_historical_rows`, `taxi_revenue_by_pickup_zone_v1`, and `taxi_revenue_by_pickup_borough_v2`, while preserving the distinct candidate and aggregate Dataset identities above.
8. No dependency patch is required. DuckDB is already locked and all other additions use the standard library.

Public package interfaces are exported from `reglineage.replay`: provisioning and replay types; tool constants, manifests, registry, compiler, and executor; result-approval/release evidence; repair proposal/approval/validation/readback types; and candidate creation/activation functions. The portable read-only client guidance is `skills/reglineage-nyc-taxi/SKILL.md`.

Final alignment verdict: **ALIGNED**.
