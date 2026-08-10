# Agent 8 — Final Red-Team and Release Verdict

> Historical audit: this verdict applies only to the pinned pre-release candidate below. It is retained for traceability and does not describe the current public build.

- Tested code candidate: `ea2edf0618dd83f26a90a9171c7c2bed87702ed8`
- Accepted Agent 7 dependency: `ea2edf0618dd83f26a90a9171c7c2bed87702ed8`
- Protected North-Star blob: `672d24306b1ab8e6d3bdee7c972f591ca7776094`
- Status: COMPLETE
- Alignment: ALIGNED / RELEASE BLOCKED
- Strict release verdict: **NO_GO**

The release candidate reproduces its local safety, replay, DataHub, MCP, benchmark, and optional-console behavior. It is not releasable under the strict North-Star rule because required named-client and actual-human observations remain `NOT_RUN`, the exact candidate is absent from the public repository, and required public/demo/video artifacts do not exist. Release documentation also contains unresolved truth and local-path defects.

The later documentation-only commit is intentionally not named in this report. Its SHA is recorded separately in the release handoff so this file does not become self-referential.

## Pinned environment and source evidence

| Item | Independently observed value |
|---|---|
| Clean clone | `<clean-clone>`, branch `agent-08-release`, initially clean at `ea2edf0618dd83f26a90a9171c7c2bed87702ed8` |
| Platform | `macOS-26.5.2-arm64-arm-64bit` |
| Python / uv | CPython `3.11.15`; uv `0.11.29` |
| Dependency lock | `uv.lock` SHA-256 `4099bd088c95109c72f29698613b0df766cf07ee4b230d41ca066b53cf694e57` |
| DataHub client / server | `acryl-datahub==1.5.0.6`; loopback GMS `v1.5.0.6`, commit `d0fce948555c06b3083479d40e8fa270d156c71f` |
| Full source manifest | file SHA-256 `77384c73bd7b13e2486ca4589604190ee974aaeb4fbd53751e68d4b23ef0c14a`; canonical manifest hash `e84095eb74c1a93897e49b828e35cb1d7174a7d354a867782c28c47c46ebed55` |
| January 2024 trips | 49,961,641 bytes; SHA-256 `c4d59da7bbc8abaeeeb1727947ee93d9891a71acb42854bd80db1571b2030510`; 2,964,606 selected rows |
| Taxi-zone lookup | 12,331 bytes; SHA-256 `1a99e105092230f8620f301edcca7f80d3080642ff404d28ed957d3fa222c8ed`; 265 rows |
| Derived stage binding | `a53da4e2c4d153872d697cb8d65aa10b0b3e6fa739f98076f0f4a087afff7377` |
| Benchmark fixture | manifest `41ca42289c55c232c8c39f9606b2829cd3c904572b3664d51600f1c0a1c8ed86`; trips `519b4dc6f95fb79e6566a8283ad2e16bccf7556397027d7991126d7d8e7427b5` / 35 rows; lookup `7cd699d80990bdc120bb714bf7a8fa65e54e69317029bfb13c022ed47dd2e8e7` / 7 rows |

Dataset attribution is present in `src/reglineage/replay/cache_manifest.json` and `tests/fixtures/nyc_taxi/README.md`: NYC TLC source and terms URLs, retrieval date, byte lengths, SHA-256 values, original schemas, transformations, row-volume separation, vendor-data caveat, and truthful `HISTORICAL` / `LIVE_REPLAYED` labels.

## Independent reproduction

| Gate | Exact command or artifact | Result |
|---|---|---|
| Locked install | `uv sync --locked` in the clean clone | PROVEN — 78 packages installed from the unchanged lock |
| Fresh fetch, verify, stage | `uv run --locked python -m reglineage.replay provision --cache-dir <fresh-cache>` | PROVEN — network used only to fetch absent pinned inputs; exact hashes/counts above |
| Offline cache verification | same command with `--offline` | PROVEN — `network_used=false`; exact hashes/counts and logical stage binding repeated |
| Fresh full rehearsal | `uv run --locked python -m reglineage taxi-rehearse --cache-dir <fresh-cache> --work-dir <fresh-runtime> --evidence <artifact-dir>/rehearsal.json` | PROVEN — 22/22 steps, `status=PASS`, `network_used=false`, canonical evidence hash `82fa02d1a5bce0c1606b5e4b97c85917df23bc85072498298a1297b7e08c6614`, file SHA-256 `3b3dcdb1835d4bf59a40e7db43e6584885da92cf6b129a9f3725b2640020b3d7` |
| Restoration readback | reopen the completed runtime with the rehearsal clock and read `PULOCATION_TARGET` | PROVEN — current and receipt snapshot hash `5444757c0e7cccd1cd252fc4848f041d8107ea4eccaa32484897ddba87d0bea4`; processing mode restored to `ALLOW_RAW` |
| Locked suites | `python -m unittest discover -s tests/<suite> -q` for `unit`, `capability`, `replay`, `monitoring`, `mcp_runtime`, `integration`, and `e2e` under `uv run --locked` | PROVEN — 353 cases: 341 passed, 12 explicit provider/live skips; per-suite totals 207, 35, 26, 26, 14, 42, 3 |
| Live local GMS | the three named `RUN_TAXI_DATAHUB_INTEGRATION=1` vertical-slice tests from `NORTH_STAR_STATUS.md` | PROVEN — 3/3 against loopback GMS; postcheck shows `ALLOW_RAW` and no external-drift owner |
| Fresh benchmark run 1 | runner to `<artifact-dir>/benchmark-run1.{json,md}` | PROVEN — 24 cases, 30 timing roots, 5 repairs, 12 zero-violation targets; evidence hash `2b3d0d41198842383a99e288c4e912b95cc275a2e3a5528cb89b3e7c88d3a955` |
| Fresh benchmark run 2 | runner with `--compare-output` against run 1, writing `benchmark-run2.{json,md}` | PROVEN — claim gate and determinism `PASS`; matching functional hash `c6921e7e238c16eee45c910eef6ddc916527bb11671516ef83e87217ea25682b`; evidence hash `81adfdd2e4e891ce4189286a6adb92598198f1417ce32ebcd1865d0317a99a2d` |
| Agent 7 focused gate | `python -m unittest` for `test_north_star_console`, `test_video_ready_api`, `test_agent_phase3a`, and `test_phase3a_submission_contract`; `node --check`; `ruff check` | PROVEN — 37/37, JavaScript syntax, and lint pass |
| Repeated safety gate | second execution of 25 exact live-fallback, selectivity, race, stale-approval, restart, idempotency, partial-failure, restoration, rejection, and console-concurrency cases; isolated MCP cases rerun from their supported discovery context | PROVEN — all product cases passed; the first direct package-style MCP invocation failed only because its test-local `support` import requires the documented discovery working directory, then passed 2/2 there |
| Browser visual gate | Browser runtime discovery followed by the required troubleshooting/list step | NOT_RUN — no in-app or Chrome browser binding was available (`[]`); no visual PASS is inferred from source tests |
| Container | `docker build -t reglineage-agent08:ea2edf .`; run and GET `/`, `/api/system/status`, `/api/north-star/console` | PROVEN — image `sha256:42636919f1bb3395144e3dae651e66eb4fed479e84cf4901a440dc8acb22395d`; HTTP 200; console fails closed as `UNCONFIGURED` |
| Committed evidence integrity | recompute both canonical evidence hashes and Agent 6 functional hash; regenerate Markdown in memory | PROVEN — Agent 5 raw SHA `d3511cd1f64681b3105e5ae3b2df31a89884e3fe08246ca9ff7ec4182028acf9`; Agent 6 raw SHA `431212eecce28cfacaddeb49277d08c9839ec12bdb57bdcb777b3fb1ced05e25`; report SHA `c54bfcba70c57123adf05500c042708baeaa516762046922a2fa18320ea84741`; generated report byte-exact |

## Demo outcomes

`PROVEN` below means Agent 8 reproduced the behavior on the tested candidate. A client-neutral process, automated approval phrase, configuration listing, or role label never upgrades a named-client or actual-human requirement.

| Requirement | Status | Exact reproduced evidence |
|---|---|---|
| DEMO-01 | NOT_RUN | Rehearsal step 2 and Agent 7 APIs prove client-neutral discovery, but no approved Claude Code process invoked governed discovery. Prior Claude evidence is only `CLAUDE_CONFIG_DISCOVERED_PENDING_APPROVAL`. |
| DEMO-02 | PROVEN | Fresh rehearsal steps 1–7; exact cache hashes/counts; plan approval, sealed result, separate result approval, fresh release fence, aggregate-only egress; result race and forged-approval tests passed again. |
| DEMO-03 | PROVEN | Fresh step 8 records the deliberate `INJECTED_GOVERNANCE_EVENT` with `external-datahub-admin` attribution; the outer receipt and direct reopened-runtime read prove exact restoration. No separate administrator process is claimed. |
| DEMO-04 | PROVEN | Fresh step 9; benchmark 24/24 affected/control cases and 30/30 poll/observation timing roots; deterministic impact tests rerun. |
| DEMO-05 | PROVEN | Zone transitions `ACTIVE -> PENDING_REVALIDATION -> SUSPENDED`; overall stays `ACTIVE`; benchmark records 30 denied affected source opens and zero unrelated suspensions. |
| DEMO-06 | PROVEN | Fresh step 11 and ten benchmark repair roots across two runs bind the fixed proposal, event, snapshots, DDL, validation suite, manifest, and hashes. |
| DEMO-07 | NOT_RUN | Separate `taxi-approve` CLI/PTY boundaries and the optional unauthenticated browser boundary work, but confirmations were automated and no actual or authenticated human participation was observed. |
| DEMO-08 | PROVEN | Fresh steps 12–14 plus repeated repair tests prove no candidate before exact repair approval and one validated `QUARANTINED` candidate before publication approval/readback. |
| DEMO-09 | PROVEN | Fresh steps 15–17, ten strict-adapter benchmark repairs, and live-local GMS 3/3 prove exact publication/fresh readback before activation. Every repair matched 13 entities, 5 memberships, 11 dataset-lineage edges, 20 field-lineage mappings, and 5 documents. |
| DEMO-10 | NOT_RUN | Replacement, supersession, and a fresh official-SDK STDIO process are proven, but no actual Codex process invoked the repaired tool and completed its fresh plan/result approvals and release. |

## North-Star invariant outcomes

| Requirement | Status | Exact reproduced evidence |
|---|---|---|
| NS-01 | PROVEN | Scoped-lease tests and 54 benchmark controls preserve the unrelated capability while denying the affected lease. |
| NS-02 | PROVEN | Immutable binding tests plus changed-window, stale-watermark, foreign-request, and unpersisted plan/result approval denials passed. |
| NS-03 | PROVEN | Unused-field, ownership-only, and overall-revenue controls remain active; zero unrelated suspensions. |
| NS-04 | PROVEN | Relevant ambiguity enters fail-closed revalidation only at intersecting boundaries; pending-scope tests passed. |
| NS-05 | PROVEN | Exact affected lifecycle reaches `SUSPENDED`, not global revocation; overall remains active. |
| NS-06 | PROVEN | Replacement gets a new lease; old zone lease becomes `SUPERSEDED`; old lease, plan, and approvals are not reused. |
| NS-07 | PROVEN | Events during execution, between computation and result approval, and between result approval and release all block affected egress; all 12 benchmark release targets remain zero. |
| NS-08 | PROVEN | Only registered/versioned tools and one fixed repair recipe execute; arbitrary SQL and generic mutation remain absent and denied. |
| NS-09 | PROVEN | MCP cannot approve; exact request-bound plan/result/repair/publication decisions are external, mutually exclusive, append-only, and self-decision denied. Identity remains unauthenticated as disclosed. |
| NS-10 | PROVEN | Runtime and MCP egress suites deny raw rows, direct identifiers, suppressed values, secrets, credentials, and reviewer overrides; benchmark leakage events remain zero. Release-document path leakage is recorded separately below. |
| NS-11 | PROVEN | Database success, partial publication, corrupt graph/document content, or mismatched readback never activates borough-v2. |
| NS-12 | PROVEN | Restart, concurrency, duplicate/out-of-order delivery, exact idempotency, audit reconstruction, and two-run functional determinism pass. |
| NS-13 | NOT_RUN | Two client-neutral official-SDK STDIO processes share exact registered/context/decision hashes in each repair root, but actual approved Claude and Codex processes observing those hashes were not run. |
| NS-14 | PROVEN | Raw evidence uses the closed truth vocabulary and separates `HISTORICAL`, `LIVE_REPLAYED`, `INJECTED`, `OBSERVED`, evidence mode, and run status. No current-traffic, CDC, production-SLA, authenticated-identity, or self-healing claim was found. |
| NS-15 | PROVEN | 353 locked cases are green; legacy/regulatory foundations remain exercised; protected contract blob is unchanged at `672d24306b1ab8e6d3bdee7c972f591ca7776094`. |

## Release, documentation, and public-artifact checks

| Check | Status | Observation |
|---|---|---|
| Public repository | FAILED | `https://github.com/Alex-lop/RegLineage` is public and reports Apache-2.0, but public `main` is `bc1a8bfdfcc5046e1e0429c1a6f260d31cbde877`; tested candidate `ea2edf...` is not present in any public ref. |
| Homepage / hosted demo | NOT_RUN | GitHub API returns `homepage: null`; no hosted-demo URL exists. |
| Video / public video URL | NOT_RUN | No recording or URL exists; the target script is not an inspected under-three-minute video. |
| Screenshots | NOT_RUN | No qualifying current North-Star screenshots are committed; visual browser inspection was unavailable. |
| Apache-2.0 root license | PROVEN | Root `LICENSE` is the complete Apache License 2.0; public GitHub API recognizes `Apache-2.0`. |
| Dataset attribution | PROVEN | Source/terms URLs, retrieval, schemas, hashes, transformations, volume separation, and vendor caveat are committed; both source artifacts and terms URL returned HTTP 200 during this run. The authoritative NYC landing page returned HTTP 403 to the automated client, so its interactive rendering was not upgraded to PASS. |
| Internal links | PROVEN | Standard-library scan checked 63 Markdown files and 35 local links; zero missing targets. |
| External/public submission links | FAILED | The exact candidate repository, homepage, hosted demo, screenshots, and video are absent; historical localhost links are not public release links. |
| Secret scan | PROVEN | No tracked sensitive filenames, private-key blocks, common high-signal token formats, non-placeholder secret assignments, or forbidden raw-artifact keys were found; MCP/egress suites also passed. |
| Local/developer path scan | HISTORICAL_FINDING_RESOLVED | Environment-specific paths were replaced with portable descriptions in the public documentation. |
| Claim freshness | FAILED | `README.md:147`, `docs/submission/devpost.md:80`, and `docs/submission/judge-checklist.md:9` retain the Agent 6 count of 331 pass / 12 skips across 343 cases, while tested Agent 7 candidate is 341 / 12 across 353. README also requires “Python 3.11+” while package metadata requires `>=3.11,<3.12`. |
| Container hardening | PROVEN WITH LIMITATIONS | Build/runtime smoke passes, but the container runs as uid 0, the base image is referenced by a mutable tag, and `.dockerignore` does not list `.env*`. The Dockerfile copies only named paths and the clean clone contains no `.env`; these are non-production hardening risks, not a claim of production readiness. |

## Blocking disposition

The strict verdict is **NO_GO**. Any one required unproven safety, provenance, portability, reproducibility, or truth item is sufficient; this candidate has multiple independent blockers:

1. DEMO-01, DEMO-07, DEMO-10, and NS-13 remain `NOT_RUN` at their exact named-client/actual-human boundaries.
2. The exact tested candidate is not available from the public repository.
3. Homepage, hosted demo, screenshots, public video URL, and inspected under-three-minute video remain `NOT_RUN`.
4. Committed documentation leaks a personal absolute path and contains stale final-suite and Python-version claims.

The passing local safety gates must not be reinterpreted as actual Claude/Codex inheritance, authenticated review, public availability, current traffic, production CDC, a production SLA, legal compliance, or autonomous self-healing.

## Preserved foundations and handoff

Agent 8 changed no code, tests, raw evidence, benchmark report, dependency files, protected contract, or runtime artifact. Only this verdict and `docs/implementation/NORTH_STAR_STATUS.md` may change in the later documentation-only commit. The code tree must remain byte-identical to candidate `ea2edf0618dd83f26a90a9171c7c2bed87702ed8`; the final handoff records that proof and the documentation SHA separately.

Final Agent 8 verdict: **NO_GO**. Implementation safety behavior is **ALIGNED**; public release readiness is blocked by the exact items above.
