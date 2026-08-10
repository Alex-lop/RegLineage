# North-Star Integration Status

This matrix is the Agent 5 integration verdict for the accepted Agent 1–4 heads plus their independently accepted owner patches. `PROVEN` means the behavior is exercised by committed code and a reproducible passing command. `NOT_RUN` means the exact claim was not observed; nearby protocol evidence does not upgrade it. No requirement is marked `FAILED`.

## Demo outcomes

| Requirement | Status | Evidence and boundary |
|---|---|---|
| DEMO-01 | NOT_RUN | Step 2 discovers all 21 methods through the in-process compatibility protocol, and step 18 uses a fresh official-SDK STDIO process. Claude Code discovered the project server but remained Pending approval and did not invoke it. |
| DEMO-02 | PROVEN | Rehearsal steps 1–7: checksum-bound 2,964,606-row historical replay, exact durable plan approval, sealed candidate, separate result approval, fresh release fence, and aggregate-only egress. |
| DEMO-03 | PROVEN | Step 8 records an `INJECTED_GOVERNANCE_EVENT`; outer `finally` restoration is hash-bound in the same artifact. |
| DEMO-04 | PROVEN | Step 9 plus `test_repair_hides_zone_and_later_event_targets_borough_dependency` prove polling, deterministic field/tool/lease impact, and dynamic active-dependency monitoring. |
| DEMO-05 | PROVEN | Steps 9–10 and the boundary-race/native-drift regressions prove exact zone restriction, fail-closed affected boundaries, unaffected overall execution, suspension, and eventual supersession. |
| DEMO-06 | PROVEN | Step 11 binds the fixed proposal, event, snapshots, DDL, validation suite, and canonical hashes. |
| DEMO-07 | NOT_RUN | The exact approval is issued through a separate real `taxi-approve` CLI process attached to a stdlib PTY at step 12, and MCP cannot approve it. The confirmation was automated for the recorded rehearsal; no actual or authenticated human participation is claimed. |
| DEMO-08 | PROVEN | Steps 13–14 prove the physical candidate remains `QUARANTINED` until validation, manifest binding, publication, and readback complete. |
| DEMO-09 | PROVEN | Step 16 proves strict durable publication/readback. Separately, all three opt-in `LIVE_DATAHUB` tests passed against local DataHub GMS 1.5.0.6 and freshly compared native aspects, schemas, jobs, graph/fine lineage, relations, and document bodies. Corrupt native document content with unchanged custom hashes was denied and repaired. |
| DEMO-10 | NOT_RUN | Steps 17–22 prove replacement, old-lease `SUPERSEDED`, fresh official-SDK STDIO discovery, fresh plan/result approvals, execution, and release. Codex CLI listed the project-scoped server but did not inherit context or invoke the repaired tool, so the exact Codex-facing claim is not upgraded. |

## Normative outcomes

| Requirement | Status | Evidence and boundary |
|---|---|---|
| NS-01 | PROVEN | Agent 1 immutable lease runtime and selective zone/overall/borough integrated tests. |
| NS-02 | PROVEN | Durable plan and lease records bind manifest, fixed window, watermark, policy/permission, metadata/lineage, approvals, epoch/expiry, and client attribution; exact-retry tests cover canonical identity. |
| NS-03 | PROVEN | Overall-v1 remains active through the zone restriction; inactive borough-v2 is excluded until activation. |
| NS-04 | PROVEN | Fresh native drift and all three result-egress race points fail only the affected boundary. |
| NS-05 | PROVEN | Zone lifecycle is `ACTIVE -> PENDING_REVALIDATION -> SUSPENDED -> SUPERSEDED`; borough denial later targets the active borough lease. |
| NS-06 | PROVEN | Repair creates borough-v2 and a new lease; zone-v1 is hidden and cannot be reacquired or revived. |
| NS-07 | PROVEN | Fresh grants and governance snapshots are checked at source-open, post-execution, release, database, and publication boundaries. |
| NS-08 | PROVEN | Closed registered tools/fixed repair only; the 21-method MCP surface has no arbitrary SQL or generic mutation. |
| NS-09 | PROVEN | MCP only requests/reads pending or approved state; `TaxiSlice` exposes no approval mutation. The separate `taxi-approve` CLI opens the approval store directly, and authoritative persisted plan, result, repair, and publication records are required. |
| NS-10 | PROVEN | Recursive egress denial rejects raw-row containers, direct SSN/phone and taxi source identifiers, secrets, suppressed values, and overrides. |
| NS-11 | PROVEN | `test_database_success_datahub_failure_never_activates_borough` plus live exact readback prove database success alone cannot activate. |
| NS-12 | PROVEN | SQLite evidence is canonical-hash-bound/idempotent; fresh-process retries converge at both approval pauses and after activation-before-supersede, while outer restoration runs on success/failure. |
| NS-13 | NOT_RUN | Fresh official-SDK client processes share durable context and decision hashes, and local GMS is freshly read. Actual approved Claude and Codex tool invocations observing the same hashes were not run. |
| NS-14 | PROVEN | Evidence uses `mode`/`evidence_mode`; the closed truth-label vocabulary is not populated with runtime-mode strings. Historical replay, injection, live GMS, protocol, Codex listing, and Claude pending approval are distinguished. |
| NS-15 | PROVEN | All specialist and legacy suites remain green; the protected `docs/NORTH_STAR.md` blob is unchanged. |

## Reproduction evidence

- Raw deterministic rehearsal: `evidence/north-star/agent-05-rehearsal.json`
  - file SHA-256: `d3511cd1f64681b3105e5ae3b2df31a89884e3fe08246ca9ff7ec4182028acf9`
  - canonical evidence hash: `3d62827677b1736c8101dff9c84a6a4a77e158270423bf7acc5ca3cff126bd69`
  - result: 22/22 `PROVEN`, `network_used=false`, restoration receipt present
- Rehearsal command:

  ```text
  uv run --locked python -m reglineage taxi-rehearse --cache-dir /private/tmp/reglineage-agent-02-fetched-cache --work-dir <fresh-temp>/runtime --evidence evidence/north-star/agent-05-rehearsal.json
  ```

- Combined suites: 342 cases, 330 passed, 12 explicit provider/live skips across unit, capability, replay, monitoring, MCP runtime, integration, and e2e; MCP runtime passed 14/14 and the focused MCP adversarial module passed 4/4.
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
