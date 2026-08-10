# Agent 6 — Adversarial Benchmark and Submission Evidence

- North-Star contract blob: `672d24306b1ab8e6d3bdee7c972f591ca7776094`
- Accepted Agent 5 dependency: `1ede7071a879ef285e75f4ccdf4a36e11cc00345`
- Status: IN_PROGRESS
- Alignment: PENDING_BENCHMARK

## Scope

Agent 6 owns the deterministic adversarial benchmark, its raw machine-readable evidence and generated Markdown report, public claim audit, exact reproduction instructions, and submission narrative. It does not alter the protected North-Star contract, specialist reports, capability semantics, or Agent 5's recorded evidence.

The benchmark reuses the accepted capability runtime, monitoring poller, fixed registered tools, repair workflow, strict DataHub adapter, and MCP STDIO path. It adds no alternate execution or approval implementation.

## Evidence boundaries

- Agent 5's committed 22-step artifact uses evidence mode `LOCAL_LIVE_REPLAY`: 2,964,606 checksum-bound January 2024 trip rows plus the 265-row lookup, replayed without network after provisioning. Source truth is `HISTORICAL`; accelerated emissions are `LIVE_REPLAYED`.
- Agent 6's five repeat repairs use evidence mode `OFFLINE_REAL_FIXTURE`: 35 exact trip rows plus seven exact lookup rows. These volumes and modes are never combined.
- Fresh-process portability uses evidence mode `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST` and `OBSERVED` truth statements. Actual Claude Code and Codex tool invocation remains status `NOT_RUN`.
- Separate `taxi-approve` CLI/PTY processes prove a distinct durable approval boundary, but automated phrase entry does not prove actual or authenticated human participation.
- Focused local GMS tests use evidence mode `LIVE_DATAHUB`; the full Agent 5 rehearsal and Agent 6 repetitions use the strict durable local adapter.

## Benchmark contract

The raw artifact must contain at least 24 named deterministic fault cases, 30 fresh-root event-to-enforcement timing runs, five independent complete repairs, and a two-process portability check. Every fault record names its family, injection, exact test or command, affected expectation, paired unaffected control, observed result, truth label, and hash. Wall-clock values are measured rather than invented.

The functional-determinism hash excludes generated/wall-clock values but includes case identities, outcomes, release-target counters, and portability decision/context hashes. The benchmark is run twice; the final artifact records whether those functional hashes match. The generated Markdown report reads only the raw JSON.

## Release targets

Pending execution. The gate remains closed until raw evidence records zero false allows, unsafe post-suspension reads, unrelated suspensions, unapproved repairs/releases, pre-readback registrations/executions/activations, old-plan/approval reuse, replacement-order violations, and egress leakage.

## Claim audit

Public documentation now leads with the observed terminal loop. The legacy synthetic fitness workflow is retained under **Governance foundations retained** and its 78.3% versus 20.0% comparison is not used as the product headline. No benchmark number will be added before the raw artifact exists.

The final claim ledger will map each important README, Devpost, and video statement to a raw artifact, command, measurement, and truth label. `FAILED` and `NOT_RUN` requirements will remain visible.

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
| Agent 6 fault counts, enforcement latency, and five repair repetitions | README evidence status; Devpost current evidence | `evidence/north-star/agent-06-benchmark.json`; generated benchmark report | PENDING raw artifact | — | Status `PENDING` until raw gate |
| Legacy fitness governance foundations remain green | README; Devpost | locked unit/capability/e2e suites at accepted Agent 5 dependency | Included in 330 pass / 12 explicit skips baseline | `LEGACY_SYNTHETIC` for its data/result | Locked local tests |
| Actual named-client use, authenticated/actual human review, public links, screenshots, and video | README; Devpost; video status | No qualifying artifact | 0 qualifying observations | — | Status `NOT_RUN` |

### DEMO and North-Star mapping before benchmark execution

| ID | Current status | Evidence / remaining condition |
|---|---|---|
| DEMO-01 | NOT_RUN | Client-neutral discovery is proven, but actual approved Claude Code discovery is not. |
| DEMO-02 | PENDING_AGENT6 | Agent 5 steps 1–7 pass; Agent 6 must record adversarial result-release cases. |
| DEMO-03 | PENDING_AGENT6 | Agent 5 injected/restored mutation passes; Agent 6 must repeat independent roots. |
| DEMO-04 | PENDING_AGENT6 | Deterministic impact passes; Agent 6 must record the >=24-case matrix. |
| DEMO-05 | PENDING_AGENT6 | Selective restriction/fallback passes; Agent 6 must record all timing/control samples. |
| DEMO-06 | PENDING_AGENT6 | Bound fixed proposal passes; Agent 6 must repeat complete repairs. |
| DEMO-07 | NOT_RUN | Automated separate CLI/PTY approval exists; actual human participation is not observed. |
| DEMO-08 | PENDING_AGENT6 | Quarantined candidate passes; five repetitions remain. |
| DEMO-09 | PENDING_AGENT6 | Strict local and focused live-GMS readback pass; five repetition counts remain. |
| DEMO-10 | NOT_RUN | Replacement and fresh SDK-STDIO process pass; exact Codex-facing invocation is not observed. |
| NS-01 | PENDING_AGENT6 | Immutable lease scope passes; matrix counters pending. |
| NS-02 | PENDING_AGENT6 | Complete binding passes; stale/forged approval cases pending benchmark record. |
| NS-03 | PENDING_AGENT6 | Exact selectivity passes; every fault-family unaffected check pending. |
| NS-04 | PENDING_AGENT6 | Affected ambiguity fails closed; timing matrix pending. |
| NS-05 | PENDING_AGENT6 | Exact suspension/revocation passes; benchmark record pending. |
| NS-06 | PENDING_AGENT6 | Replacement-never-revival passes; five-repair record pending. |
| NS-07 | PENDING_AGENT6 | Fresh boundary races pass; release-target aggregate pending. |
| NS-08 | PASS | Closed registered tools and fixed repair only; no arbitrary SQL. |
| NS-09 | PASS | MCP has no approval method; direct approval store remains separate. Identity is not authenticated. |
| NS-10 | PENDING_AGENT6 | Egress suites pass; benchmark leakage aggregate pending. |
| NS-11 | PENDING_AGENT6 | Verified readback-before-activation passes; five repetitions pending. |
| NS-12 | PENDING_AGENT6 | Restart/idempotency evidence passes; functional double-run pending. |
| NS-13 | NOT_RUN | Durable client-neutral processes pass; actual Claude/Codex shared-memory observation is not run. |
| NS-14 | PENDING_AGENT6 | Closed truth labels are separated from evidence modes/statuses; final raw/report audit remains pending. |
| NS-15 | PENDING_AGENT6 | Accepted baseline is green; final locked rerun and protected-blob check pending. |

## Verification

| Command | Status | Artifact |
|---|---|---|
| Agent 6 benchmark, first independent run | PENDING | temporary raw JSON/report |
| Agent 6 benchmark, second independent run + functional comparison | PENDING | `evidence/north-star/agent-06-benchmark.json` |
| Generated-report reproduction check | PENDING | `docs/benchmark/north-star-benchmark.md` |
| Locked unit/capability/replay/monitoring/MCP/integration/e2e suites | PENDING | terminal output |
| Protected blob, diff, ownership, secret/link, and clean-tree checks | PENDING | terminal output |

## Preserved foundations

No runtime behavior has been weakened. Agent 5's accepted 22-step evidence, protected North-Star blob, strict DataHub/native-readback semantics, separate approval stores, MCP egress guard, and legacy fitness/regulatory suites remain the required baseline.

## Limitations

- Actual named-client invocation, actual/authenticated human review, public URLs, screenshots, and video remain `NOT_RUN`.
- Historical replay is not current traffic; polling is not CDC.
- Benchmark timing is local wall-clock evidence, not a production SLA.
- The local adapter is durable and strict but is not the same evidence boundary as live GMS.

## Handoff to release review

Agent 8 must verify the final raw/report hash pair, claim ledger, benchmark functional match, protected blob, full locked suites, exact truth labels, absence of secrets/absolute paths, and the conservative `NOT_RUN` mappings before deciding `GO` or `NO_GO`.

Final alignment verdict: **PENDING_BENCHMARK**.
