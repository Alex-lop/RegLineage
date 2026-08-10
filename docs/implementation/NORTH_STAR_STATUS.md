# North-Star Integration Status

> Historical audit: this matrix records a pre-release candidate and is not the current release status. Use the repository README and live CI badge for the current public build.

This matrix combines the accepted Agent 5 integration verdict, the Agent 6 adversarial benchmark measured at `fdff02727844f63e911a42ffa061c550d14602a7`, the optional Agent 7 console, and Agent 8 reproduction of release candidate `ea2edf0618dd83f26a90a9171c7c2bed87702ed8`. `PROVEN` means the behavior is exercised by committed code and a reproducible passing command. `NOT_RUN` means the exact claim was not observed; nearby protocol evidence does not upgrade it. No demo or invariant is marked `FAILED`, but required exact observations remain `NOT_RUN` and the release gates below fail.

## Agent 6 benchmark addendum

The canonical raw artifact `evidence/north-star/agent-06-benchmark.json` records claim gate `PASS`: 24/24 unique affected/control cases, 30/30 local timing roots, 5/5 complete strict-adapter fixture repairs, and all 12 release targets at zero observed violations. Both full runs produced functional hash `96ad6de21a709147b81f704cb8641740f34bdf1b1f8b63b55c4ef8e25d93095e`. The final raw canonical evidence hash is `9a4b16b0a09cdbf52de30ae513992fcb1c77a586c2732572eab2bee94971ae94`.

The 30 timings use an in-memory governance gateway plus durable poll/observation and capability stores, include local complete-snapshot polling, exclude network, and are not a production SLA. Event-to-enforcement median is 4.277729 ms and nearest-rank p95 is 4.672041 ms. The five repairs use the 35-trip/7-lookup `OFFLINE_REAL_FIXTURE` with the strict local adapter. They are distinct from Agent 5's 2,964,606-row `LOCAL_LIVE_REPLAY` and its three focused `LIVE_DATAHUB` local-GMS tests.

## Demo outcomes

| Requirement | Status | Evidence and boundary |
|---|---|---|
| DEMO-01 | NOT_RUN | Step 2 discovers all 21 methods through the in-process compatibility protocol, and step 18 uses a fresh official-SDK STDIO process. Claude Code discovered the project server but remained Pending approval and did not invoke it. |
| DEMO-02 | PROVEN | Rehearsal steps 1–7 prove checksum-bound 2,964,606-row historical replay, exact durable plan approval, sealing, separate result approval, fresh release fence, and aggregate-only egress; Agent 6 result-release/egress cases and the zero-release-violation target also pass. |
| DEMO-03 | PROVEN | Step 8 and all five Agent 6 repairs record a deliberate in-process `INJECTED_GOVERNANCE_EVENT` with `external-datahub-admin` actor attribution; outer `finally` restoration is hash-bound. A separate administrator process is not claimed. |
| DEMO-04 | PROVEN | Step 9 plus 24/24 Agent 6 affected/control tests and 30/30 durable local poll/observation timing roots prove deterministic impact. |
| DEMO-05 | PROVEN | Steps 9–10 plus Agent 6's 30 denied affected source opens and zero unrelated suspensions across 24 supplemental and 30 timing controls prove selective fail-closed enforcement. |
| DEMO-06 | PROVEN | Step 11 and five independent repairs bind the fixed proposal, event, snapshots, DDL, validation suite, manifest, and canonical hashes. |
| DEMO-07 | NOT_RUN | The exact approval is issued through a separate real `taxi-approve` CLI process attached to a stdlib PTY at step 12, and MCP cannot approve it. The confirmation was automated for the recorded rehearsal; no actual or authenticated human participation is claimed. |
| DEMO-08 | PROVEN | Steps 13–14 and all five Agent 6 roots prove no candidate before repair approval and exactly one `QUARANTINED` candidate before publication approval/readback. |
| DEMO-09 | PROVEN | All five strict-adapter repairs freshly match 13 entities, five memberships, 11 dataset-lineage edges, 20 field-lineage mappings, and five documents. Separately, all three opt-in `LIVE_DATAHUB` tests passed against local DataHub GMS 1.5.0.6. |
| DEMO-10 | NOT_RUN | Steps 17–22 prove replacement, old-lease `SUPERSEDED`, fresh official-SDK STDIO discovery, fresh plan/result approvals, execution, and release. Codex CLI listed the project-scoped server but did not inherit context or invoke the repaired tool, so the exact Codex-facing claim is not upgraded. |

## Normative outcomes

| Requirement | Status | Evidence and boundary |
|---|---|---|
| NS-01 | PROVEN | Agent 1 immutable lease tests plus Agent 6's 24 supplemental scope controls enforce the affected lease without suspending the unrelated lease. |
| NS-02 | PROVEN | Durable binding plus Agent 6 changed-window, unpersisted-result, and exact approval/database-grant cases pass. |
| NS-03 | PROVEN | Overall-v1 remains active through the zone restriction; Agent 6 records zero unrelated suspensions across 54 controls. |
| NS-04 | PROVEN | Fresh native drift and result-egress races fail only the affected boundary; 30/30 local timing roots deny the affected source open after observation/suspension. |
| NS-05 | PROVEN | Zone lifecycle is `ACTIVE -> PENDING_REVALIDATION -> SUSPENDED -> SUPERSEDED`; all 30 timing roots observe the affected lease suspended and the unrelated lease active. |
| NS-06 | PROVEN | Five repairs create a new borough lease, supersede zone-v1, and never reuse the old plan or result approval. |
| NS-07 | PROVEN | Fresh grants and governance snapshots are checked at every boundary; all 12 Agent 6 zero-violation release targets pass. |
| NS-08 | PROVEN | Closed registered tools/fixed repair only; the 21-method MCP surface has no arbitrary SQL or generic mutation. |
| NS-09 | PROVEN | MCP only requests/reads pending or approved state; `TaxiSlice` exposes no approval mutation. The separate `taxi-approve` CLI opens the approval store directly, and authoritative persisted plan, result, repair, and publication records are required. |
| NS-10 | PROVEN | Recursive egress denial rejects forbidden classes; Agent 6 affected/safe-control egress cases pass with zero leakage events. |
| NS-11 | PROVEN | All five repairs keep borough unregistered/unexecutable and its replacement lease absent until validation, publication approval, and verified fresh readback. |
| NS-12 | PROVEN | SQLite evidence remains canonical/idempotent; five independent roots pass reconstruction assertions and two full Agent 6 runs match the exact functional hash. |
| NS-13 | NOT_RUN | Two official-SDK STDIO processes share identical registered/context/decision hashes in each of five repaired roots. Actual approved Claude and Codex tool invocations observing those hashes were not run. |
| NS-14 | PROVEN | Agent 6 raw cases separate primary mode-mapped `truth_label`, `scenario_truth_label=INJECTED`, `observed.truth_label=OBSERVED`, evidence mode, and status. Only the closed truth vocabulary appears in truth-label fields. |
| NS-15 | PROVEN | Agent 6's final locked rerun passed 331 tests with 12 explicit provider/live skips across 343 cases; `docs/NORTH_STAR.md` remains blob `672d24306b1ab8e6d3bdee7c972f591ca7776094`. |

## Reproduction evidence

- Raw deterministic rehearsal: `evidence/north-star/agent-05-rehearsal.json`
  - file SHA-256: `d3511cd1f64681b3105e5ae3b2df31a89884e3fe08246ca9ff7ec4182028acf9`
  - canonical evidence hash: `3d62827677b1736c8101dff9c84a6a4a77e158270423bf7acc5ca3cff126bd69`
  - result: 22/22 `PROVEN`, `network_used=false`, restoration receipt present
- Raw adversarial benchmark: `evidence/north-star/agent-06-benchmark.json`
  - raw file SHA-256: `431212eecce28cfacaddeb49277d08c9839ec12bdb57bdcb777b3fb1ced05e25`
  - canonical evidence hash: `9a4b16b0a09cdbf52de30ae513992fcb1c77a586c2732572eab2bee94971ae94`
  - generated report SHA-256: `c54bfcba70c57123adf05500c042708baeaa516762046922a2fa18320ea84741`
  - result: claim gate/determinism `PASS`, 24/24 cases, 30/30 timings, 5/5 repairs, all release targets zero
- Rehearsal command:

  ```text
  uv run --locked python -m reglineage taxi-rehearse --cache-dir /absolute/path/to/taxi-cache --work-dir /absolute/path/to/taxi-runtime --evidence /absolute/path/to/rehearsal.json
  ```

- Accepted Agent 5 baseline suites: 342 cases, 330 passed, 12 explicit provider/live skips across unit, capability, replay, monitoring, MCP runtime, integration, and e2e; MCP runtime passed 14/14 and the focused MCP adversarial module passed 4/4.
- Agent 6 candidate locked rerun: 343 cases, 331 passed, 12 explicit provider/live skips; the added integration case is the deterministic benchmark smoke.
- Native-live command: the following passed 3/3 against local SDK/GMS. This is the `LIVE_DATAHUB` evidence for DEMO-09; the 22-step external-cache rehearsal itself uses the durable strict local adapter.

  ```text
  RUN_TAXI_DATAHUB_INTEGRATION=1 uv run --locked python -m unittest tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_settings_live_mode_composes_sdk_gateway tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_live_native_aspect_drift_is_visible_and_cas_conflicts tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_live_datahub_manifest_is_freshly_verified_before_activation -v
  ```
- Client checks:
  - `CODEX_CONFIG_LISTING_ONLY`: Codex CLI 0.147.0 listed/get the ephemeral project-scoped `reglineage` STDIO definition; attempted invocation did not load the tool.
  - `CLAUDE_CONFIG_DISCOVERED_PENDING_APPROVAL`: Claude Code 2.1.205 wrote only a temporary-project `.mcp.json`, discovered the server, and awaited approval.
  - `CLIENT_NEUTRAL_IN_PROCESS_PROTOCOL_TEST`: step 2 exercised compatibility discovery in process; it is not fresh-client evidence.
  - `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST`: the official Python MCP SDK 2.0.0 exercised the production STDIO wrapper and fresh second-client steps 18–22.

## Known limitations

- The native DataHub adapter uses compare-read-write-fresh-read optimistic conflict detection. DataHub does not provide one atomic CAS transaction spanning seven aspects, graph edges, documents, and the capability database.
- Demo reviewer identity is local self-reported attribution at a separate `taxi-approve` CLI/PTY process boundary, not authenticated human identity; the rehearsal types the confirmation phrase automatically.
- No fixture fallback is used by live mode. No production CDC, current traffic, or actual Claude/Codex context inheritance is claimed.

Overall Agent 5 vertical-slice verdict: **PASS**, with DEMO-01, DEMO-07, DEMO-10, and NS-13 conservatively `NOT_RUN` for their exact external human/named-client observations.

Agent 6 benchmark and final locked-verification verdict: **PASS / ALIGNED**. DEMO-01, DEMO-07, DEMO-10, and NS-13 remain `NOT_RUN` for the exact named-client/actual-human observations; public URLs, screenshots, and video also remain `NOT_RUN` outside this matrix.

## Agent 7 and Agent 8 release status

- Agent 7 optional console: **PASS / ALIGNED** at candidate `ea2edf0618dd83f26a90a9171c7c2bed87702ed8`; focused console/API/static gate 37/37 and full locked candidate 353 cases: 341 passed, 12 explicit provider/live skips.
- Agent 8 clean-clone reproduction: locked install, fresh 2,964,606-row provision and offline verification, fresh 22/22 rehearsal with `network_used=false`, live-local GMS 3/3, benchmark twice with matching candidate functional hash `c6921e7e238c16eee45c910eef6ddc916527bb11671516ef83e87217ea25682b`, Agent 7 gates, targeted race/restart/approval/partial-failure reruns, container smoke, evidence regeneration, protected-blob, link, license, attribution, and secret checks all passed within their stated boundaries.
- Agent 8 strict release verdict: **NO_GO**. DEMO-01, DEMO-07, DEMO-10, and NS-13 remain `NOT_RUN`; the exact candidate is absent from the public repository; homepage, hosted demo, screenshots, public video URL, and inspected under-three-minute video are absent; and unresolved documentation truth/path defects remain. See [Agent 8 release verdict](north-star/agent-08-release-verdict.md).
