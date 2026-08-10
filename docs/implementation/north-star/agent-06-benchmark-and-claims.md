# Agent 6 — Adversarial Benchmark and Submission Evidence

- North-Star contract blob: `672d24306b1ab8e6d3bdee7c972f591ca7776094`
- Accepted Agent 5 dependency: `1ede7071a879ef285e75f4ccdf4a36e11cc00345`
- Candidate commit measured: `fdff02727844f63e911a42ffa061c550d14602a7`
- Status: COMPLETE
- Alignment: ALIGNED

## Scope

Agent 6 owns the deterministic adversarial benchmark, its raw machine-readable evidence and generated Markdown report, public claim audit, exact reproduction instructions, and submission narrative. It does not alter the protected North-Star contract, specialist reports, capability semantics, or Agent 5's recorded evidence.

The benchmark reuses the accepted capability runtime, monitoring poller, fixed registered tools, repair workflow, strict DataHub adapter, and MCP STDIO path. It adds no alternate execution or approval implementation.

## Evidence boundaries

- Agent 5's committed 22-step artifact uses evidence mode `LOCAL_LIVE_REPLAY`: 2,964,606 checksum-bound January 2024 trip rows plus the 265-row lookup, replayed without network after provisioning. Source truth is `HISTORICAL`; accelerated emissions are `LIVE_REPLAYED`.
- Agent 6's five repeat repairs use evidence mode `OFFLINE_REAL_FIXTURE`: 35 exact trip rows plus seven exact lookup rows. These volumes and modes are never combined.
- Fresh-process portability uses evidence mode `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST` and `OBSERVED` truth statements. Actual Claude Code and Codex tool invocation remains status `NOT_RUN`.
- Separate `taxi-approve` CLI/PTY processes prove a distinct durable approval boundary, but automated phrase entry does not prove actual or authenticated human participation.
- Focused local GMS tests use evidence mode `LIVE_DATAHUB`; the full Agent 5 rehearsal and Agent 6 repetitions use the strict durable local adapter.

## Benchmark result

The raw [Agent 6 benchmark](../../../evidence/north-star/agent-06-benchmark.json) and its [generated report](../../../docs/benchmark/north-star-benchmark.md) record:

- claim gate `PASS`: 24/24 unique affected/control unittests, 30/30 fresh-root timing runs, and 5/5 complete independent fixture repairs;
- functional determinism `PASS`: both full runs produced `96ad6de21a709147b81f704cb8641740f34bdf1b1f8b63b55c4ef8e25d93095e`;
- raw canonical evidence hash `9a4b16b0a09cdbf52de30ae513992fcb1c77a586c2732572eab2bee94971ae94` and raw-file SHA-256 `431212eecce28cfacaddeb49277d08c9839ec12bdb57bdcb777b3fb1ced05e25`;
- generated-report SHA-256 `c54bfcba70c57123adf05500c042708baeaa516762046922a2fa18320ea84741`;
- 30 deliberately attempted affected `SOURCE_OPEN` boundaries denied after suspension, with 24 supplemental and 30 timing-run unrelated controls remaining active and enforceable;
- exact publication equality in every repair: 13 entities, five memberships, 11 dataset-lineage edges, 20 field-lineage mappings, and five documents in the manifest and fresh readback.

The functional hash excludes timestamps and measured durations but includes case identities/outcomes, release-target counters, repair assertions, and client-facing protocol decision/context hashes. Run 2 verifies run 1's canonical evidence hash, functional hash, and candidate commit before comparing the functional result. The Markdown report is generated solely from the final raw JSON.

### Local timing measurements

These are local wall-clock measurements over the in-memory monitoring gateway, durable Agent 3 poll/observation store, capability runtime, suspension, and denied boundary. They include local complete-snapshot polling, exclude network, and are not a production SLA.

| Measure | Min ms | Median ms | Nearest-rank p95 ms | Max ms |
|---|---:|---:|---:|---:|
| Event to detection | 2.679083 | 2.763146 | 3.143666 | 3.145458 |
| Detection to suspension | 0.805834 | 0.834667 | 0.915583 | 0.964959 |
| Suspension to denial | 0.661958 | 0.676292 | 0.715459 | 0.743250 |
| Event to enforcement | 4.152542 | 4.277729 | 4.672041 | 4.729583 |

### Repair measurements

Each repetition uses an independent durable root, the strict local DataHub adapter, and the checksum-bound 35-trip/7-lookup `OFFLINE_REAL_FIXTURE`. It is separate from Agent 5's 2,964,606-row full replay and from the three focused `LIVE_DATAHUB` tests.

| Measure | Min ms | Median ms | Nearest-rank p95 ms | Max ms |
|---|---:|---:|---:|---:|
| First repair request to approval pause | 163.492000 | 165.214750 | 167.082959 | 167.082959 |
| Repair approval to validation/publication pause | 42.173792 | 42.975250 | 43.517917 | 43.517917 |
| Publication approval to reactivation | 56.046667 | 56.878584 | 58.793125 | 58.793125 |
| Whole repair request to reactivation | 506.500583 | 508.225167 | 513.069250 | 513.069250 |

## Release targets

All Agent 6 local release targets passed with zero observed violations:

| Target | Observed | Status |
|---|---:|---|
| False allows | 0 | PASS |
| Affected source reads after suspension | 0 | PASS |
| Unrelated capabilities suspended | 0 | PASS |
| Repairs without exact approval | 0 | PASS |
| Executions without exact plan approval | 0 | PASS |
| Publications without exact approval | 0 | PASS |
| Releases without exact result approval and egress | 0 | PASS |
| Borough activations before verified repair | 0 | PASS |
| Superseded zone plan/approval reuse | 0 | PASS |
| Replacement activation before validation/readback | 0 | PASS |
| Leakage events | 0 | PASS |
| Portability hash mismatches | 0 | PASS |

## Claim audit

Public documentation leads with the observed terminal loop and now links every benchmark number to the raw artifact. The legacy synthetic fitness workflow is retained under **Governance foundations retained** and its 78.3% versus 20.0% comparison is not used as the product headline. `FAILED` and `NOT_RUN` requirements remain visible.

### Claim ledger

| Public statement | Locations | Artifact / command | Measurement | Truth label | Evidence mode / status |
|---|---|---|---|---|---|
| January 2024 NYC Taxi replay used 2,964,606 selected trips and 265 lookup rows without network after provisioning | README; Devpost; video 0:15 | `evidence/north-star/agent-05-rehearsal.json`; Agent 5 external-cache `taxi-rehearse` command | Step 1 `PROVEN`; source SHA `c4d59d…0510`; stage hash `a53da4…7377` | `HISTORICAL` source; `LIVE_REPLAYED` emissions | `LOCAL_LIVE_REPLAY`; status `PROVEN` |
| The governed terminal exposes exactly 21 closed MCP methods | README; Devpost | Agent 5 step 2; `uv run --locked python -m unittest discover -s tests/mcp_runtime -v` | 21 discovered methods; no approval or generic SQL/mutation method | `OBSERVED` | `CLIENT_NEUTRAL_IN_PROCESS_PROTOCOL_TEST` |
| Zone-v1 released only after exact plan approval, sealing, separate result approval, and a fresh fence | README; Devpost; video 0:15–0:51 | Agent 5 steps 3–7; `tests.integration.test_north_star_vertical_slice` | Every approval precedes its authorized action; aggregate-only release | `OBSERVED` | Local separate CLI/PTY process evidence; identity unauthenticated |
| A deliberate in-process `PULocationID` mutation, attributed to `external-datahub-admin`, selectively suspended zone-v1 while overall-v1 stayed active | README; Devpost; video 0:51–1:30 | Agent 5 steps 8–10; monitoring/capability suites | Zone `ACTIVE -> PENDING_REVALIDATION -> SUSPENDED`; overall `ACTIVE` and separately released | `INJECTED` mutation; `INFERRED` impact; `OBSERVED` states | `INJECTED_GOVERNANCE_EVENT`; no separate admin process claimed |
| Borough repair waited for exact approval and remained quarantined through validation | README; Devpost; video 1:30–1:50 | Agent 5 steps 11–14; replay repair suite | Fixed DDL/proposal hashes; candidate `QUARANTINED`; validation PASS | `OBSERVED` | Strict durable local adapter |
| Separate publication approval and fresh semantic DataHub readback preceded borough-v2 activation | README; Devpost; video 1:50–2:13 | Agent 5 steps 15–17; three opt-in local-GMS tests | Exact manifest/readback hashes; borough replacement issued; zone `SUPERSEDED` | `OBSERVED` | Local rehearsal plus focused `LIVE_DATAHUB` tests |
| A fresh process inherited repaired discovery and released a newly approved borough aggregate | README; Devpost; video 2:13–2:32 | Agent 5 steps 18–22; official Python SDK STDIO process | overall-v1 + borough-v2 discovered; new plan/result approvals; release PASS | `OBSERVED` | `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST`; actual Claude/Codex status `NOT_RUN` |
| The injected governance state was restored exactly | README; Devpost; video close | Agent 5 outer-finally restoration object; failure restoration regression | Receipt and restored snapshot hashes present | `OBSERVED` | Strict durable local adapter |
| No raw rows, identifiers, suppressed values, secrets, credentials, or reviewer overrides leave MCP | README; Devpost | `tests.integration.test_mcp_security_rework`; egress suites | Recursive denial and safe-error cases pass | `OBSERVED` | Local test status PASS |
| Agent 6 local adversarial gate passed 24/24 cases, 30/30 timing runs, and 5/5 fixture repairs | README evidence status; Devpost current evidence; video script | `evidence/north-star/agent-06-benchmark.json`; `scripts/benchmark_north_star.py`; generated report | Claim gate and determinism `PASS`; p95 event-to-enforcement 4.672041 ms; 30 affected reads prevented | Primary labels follow mode; each scenario is `INJECTED`; process observations are `OBSERVED` | Local in-memory timing + strict-adapter `OFFLINE_REAL_FIXTURE` repairs |
| Two official-SDK STDIO processes read identical repaired context in all five roots | README; Devpost; video script | Agent 6 raw `portability` object | Registered payload `d9260e14…d508`; context `a5bbb0a7…858a6`; decision `6a6a24a8…9cfb`; zero mismatches | `OBSERVED` | `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST`; actual Claude/Codex `NOT_RUN` |
| Legacy fitness governance foundations remain green | README; Devpost | locked unit/capability/e2e suites at accepted Agent 5 dependency | Included in 330 pass / 12 explicit skips baseline | `LEGACY_SYNTHETIC` for its data/result | Locked local tests |
| Actual named-client use, authenticated/actual human review, public links, screenshots, and video | README; Devpost; video status | No qualifying artifact | 0 qualifying observations | — | Status `NOT_RUN` |

### DEMO and North-Star mapping after benchmark execution

| ID | Current status | Evidence / remaining condition |
|---|---|---|
| DEMO-01 | NOT_RUN | Client-neutral discovery is proven, but actual approved Claude Code discovery is not. |
| DEMO-02 | PASS | Agent 5 steps 1–7 plus Agent 6 result-release and egress cases prove approved execution, sealing, fresh fences, and aggregate-only release. |
| DEMO-03 | PASS | All five strict-adapter repetitions record the deliberate in-process `INJECTED` governance event and exact restoration. No separate admin process is claimed. |
| DEMO-04 | PASS | 24/24 affected/control tests and 30/30 durable local poll/observation timing runs pass. |
| DEMO-05 | PASS | Thirty affected source opens are denied after suspension; all 24 supplemental and 30 timing unrelated controls remain active/enforceable. |
| DEMO-06 | PASS | Five independent fixed proposals bind event, snapshots, DDL, tests, manifest, and hashes. |
| DEMO-07 | NOT_RUN | Automated separate CLI/PTY approval exists; actual human participation is not observed. |
| DEMO-08 | PASS | All five repair roots have no candidate before repair approval and exactly one `QUARANTINED` candidate before publication approval/readback. |
| DEMO-09 | PASS | All five strict-adapter repairs match manifest to fresh semantic readback; Agent 5 separately passed 3/3 focused `LIVE_DATAHUB` tests. |
| DEMO-10 | NOT_RUN | Replacement and fresh SDK-STDIO process pass; exact Codex-facing invocation is not observed. |
| NS-01 | PASS | Scoped runtime controls deny only the affected lease at its enforced boundary. |
| NS-02 | PASS | Exact binding plus changed-window, unpersisted-result, and approval/database-grant cases pass. |
| NS-03 | PASS | All affected/control cases pass; zero unrelated suspensions across 54 recorded controls. |
| NS-04 | PASS | Ambiguous/relevant cases fail closed; local p95 event-to-enforcement is 4.672041 ms. |
| NS-05 | PASS | All 30 timing roots end with the affected lease `SUSPENDED` and denied at `SOURCE_OPEN`. |
| NS-06 | PASS | Five repairs activate a new borough lease, supersede zone-v1, and never reuse old plan/result approvals. |
| NS-07 | PASS | Exact boundary-race tests and all 12 zero-violation aggregates pass. |
| NS-08 | PASS | Closed registered tools and fixed repair only; no arbitrary SQL. |
| NS-09 | PASS | MCP has no approval method; direct approval store remains separate. Identity is not authenticated. |
| NS-10 | PASS | Affected and safe-control egress cases pass; leakage events observed: zero. |
| NS-11 | PASS | Five repairs keep borough unregistered/unexecutable and its lease absent until validation, approval, and verified readback. |
| NS-12 | PASS | Full functional hashes match across two runs; five independent roots pass all durable reconstruction assertions. |
| NS-13 | NOT_RUN | Durable client-neutral processes pass; actual Claude/Codex shared-memory observation is not run. |
| NS-14 | PASS | Raw cases separate primary mode-mapped truth, `scenario_truth_label=INJECTED`, `observed.truth_label=OBSERVED`, evidence mode, and run status. |
| NS-15 | PASS | Final locked rerun is green at 331 passed / 12 explicit provider-live skips across 343 cases; protected blob remains `672d2430…6094`. |

## Verification

| Command | Status | Artifact |
|---|---|---|
| Agent 6 benchmark, first independent run | PASS | temporary raw JSON/report; internal evidence hash `ed94e571…a65ac` |
| Agent 6 benchmark, second independent run + functional comparison | PASS | `evidence/north-star/agent-06-benchmark.json`; functional hash match |
| Generated-report reproduction check | PASS | exact `_render_report(raw)` equality; report SHA `c54bfcba…741` |
| Locked unit/capability/replay/monitoring/MCP/integration/e2e suites | PASS | 343 cases: 331 passed, 12 explicit provider/live skips |
| Protected North-Star blob | PASS | `672d24306b1ab8e6d3bdee7c972f591ca7776094` |
| Diff, ownership, secret/link, and artifact-path checks | PASS | allowed Agent 6 paths only; no high-signal secret or developer-path leakage |

## Preserved foundations

No runtime behavior has been weakened. Agent 5's accepted 22-step evidence, protected North-Star blob, strict DataHub/native-readback semantics, separate approval stores, MCP egress guard, and legacy fitness/regulatory suites remain the required baseline.

## Limitations

- Actual named-client invocation, actual/authenticated human review, public URLs, screenshots, and video remain `NOT_RUN`.
- Historical replay is not current traffic; polling is not CDC.
- Benchmark timing is local wall-clock evidence, not a production SLA.
- The local adapter is durable and strict but is not the same evidence boundary as live GMS.

## Handoff to release review

Agent 8 must verify the final raw/report hash pair, claim ledger, benchmark functional match, protected blob, full locked suites, exact truth labels, absence of secrets/absolute paths, and the conservative `NOT_RUN` mappings before deciding `GO` or `NO_GO`.

Final Agent 6 alignment verdict: **PASS / ALIGNED**, subject to the remaining conservative `NOT_RUN` entries and Agent 8's independent release decision.
