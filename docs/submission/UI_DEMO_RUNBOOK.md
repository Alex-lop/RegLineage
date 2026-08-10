# RegLineage UI demo runbook

This is the single canonical demo-day source for the terminal-first NYC Taxi recording. Run it from the repository root on the exact candidate you intend to record.

## 1. What this demo proves

- RegLineage replays 2,964,606 checksum-bound historical January 2024 NYC Taxi trips through registered tools.
- A deliberate `PULocationID` restriction affects `zone-v1` while `overall-v1` remains available.
- Exact repair approval precedes a physical candidate, which stays `QUARANTINED` through validation.
- Separate publication approval and fresh semantic readback precede `borough-v2 ACTIVE` and `zone-v1 SUPERSEDED`.
- A fresh client-neutral STDIO process inherits the verified correction with new approvals.

## 2. What it does not claim

This is not current traffic, production CDC, legal compliance or advice, authenticated identity, a production latency SLA, or autonomous self-healing. The canonical run uses a strict durable local semantic adapter, not live local DataHub GMS. Automated separate CLI/PTY approval entry proves a process boundary; it does not prove actual human participation. The fresh process is client-neutral protocol evidence, not an actual Claude Code or Codex invocation.

## 3. Prerequisites

- Python `>=3.11,<3.12`; the verified environment used Python 3.11.15.
- [`uv`](https://docs.astral.sh/uv/) and a clean locked install: `uv sync --locked`.
- About 125 MB of free disk for the pinned source plus derived verified cache, plus temporary runtime space.
- Network access only for the first cache preparation. Repeats use `--offline`.
- Loopback port 8000 free. The unauthenticated console must never bind to a non-loopback host.
- A desktop browser for `http://127.0.0.1:8000/?demo=1`. Local DataHub is optional and is not used by this canonical run.

Use a clean shell. The strict-local run needs no token. Do not export or print a PAT, `.env`, shell history, or environment dump in the recorded windows.

## 4. First-time preparation

Copy this whole block from the repository root:

```shell
uv sync --locked
DEMO_CACHE="$(pwd)/var/demo-cache"
DEMO_PREP="$(mktemp -d "${TMPDIR:-/tmp}/reglineage-prep.XXXXXX")"
uv run --locked python -m reglineage demo \
  --cache-dir "$DEMO_CACHE" \
  --work-dir "$DEMO_PREP" \
  --evidence "$DEMO_PREP/rehearsal.json" \
  --prepare-only \
  --no-color
```

The first run downloads two pinned public NYC TLC artifacts, then prints `Cache NETWORK_FETCHED_AND_VERIFIED`, exact byte/SHA verification, and `2,964,606 HISTORICAL rows`. Duration depends on the network and local DuckDB build. A later preparation prints `LOCAL_CACHE_VERIFIED`. Preparation does not create a demo runtime or launch the browser.

## 5. Repeat demo

Every demo uses a fresh empty work directory. Copy this block into Surface A:

```shell
DEMO_CACHE="$(pwd)/var/demo-cache"
DEMO_RUN="$(mktemp -d "${TMPDIR:-/tmp}/reglineage-demo.XXXXXX")"
uv run --locked python -m reglineage demo \
  --cache-dir "$DEMO_CACHE" \
  --work-dir "$DEMO_RUN" \
  --evidence "$DEMO_RUN/rehearsal.json" \
  --host 127.0.0.1 \
  --port 8000 \
  --offline \
  --no-color
```

Wait for all 22 real steps and this prompt:

```text
Console: http://127.0.0.1:8000/?demo=1
Console ready for capture · press Enter to restore and exit:
```

Open `http://127.0.0.1:8000/?demo=1`, capture Session → Change → Repair → Evidence, then return to Surface A and press Enter. A successful exit prints a restoration receipt and returns status `0`.

There is intentionally no serve-only command for a completed run. On exit, exact restoration returns the current governance to `ALLOW_RAW`; reopening that restored runtime is not a truthful substitute for the pre-restoration `borough-v2` capture.

## 6. Preflight doctor

Run before recording:

```shell
uv run --locked python -c 'import sys; assert sys.version_info[:2] == (3, 11); print(sys.version.split()[0])'
DEMO_CACHE="$(pwd)/var/demo-cache"
DEMO_PREFLIGHT="$(mktemp -d "${TMPDIR:-/tmp}/reglineage-preflight.XXXXXX")"
uv run --locked python -m reglineage demo \
  --cache-dir "$DEMO_CACHE" \
  --work-dir "$DEMO_PREFLIGHT" \
  --evidence "$DEMO_PREFLIGHT/rehearsal.json" \
  --prepare-only \
  --offline \
  --no-color
uv run --locked python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 8000)); s.close(); print("loopback port 8000 available")'
```

Expected: Python `3.11.x`; `Cache OFFLINE_VERIFIED`; `2,964,606 HISTORICAL rows`; and `loopback port 8000 available`, all with exit `0`. This is the dedicated readiness path. `taxi-watcher watch --max-polls 1` is not a doctor: its deliberate bounded timeout exits `3`.

## 7. Capture lifecycle

The command runs the canonical rehearsal without weakening any gate. Each presenter line is rendered only after its real step completes. After step 22, but before outer restoration, the demo-only callback serves the Evidence Console from the exact open `TaxiSlice` and clock identity.

During the pause, the restriction remains current, `zone-v1` is `SUPERSEDED`, `borough-v2` is discoverable and `ACTIVE`, and the console projects the same durable run. The server is stopped before restoration. Enter causes normal restoration; Ctrl-C at the prompt stops the server, restores governance, persists all 22 steps plus the restoration receipt and interruption marker, then exits `130`.

The JSON evidence is written only after restoration at `$DEMO_RUN/rehearsal.json`. The browser is a secondary read-only evidence and exact-decision surface; the canonical 22-step run's approvals already occurred through automated separate CLI/PTY processes before the capture pause.

## 8. Three-window layout

| Surface | Layout | Use |
|---|---|---|
| A — primary terminal | 110–130 columns, 30–36 rows, large font, prompt path hidden | Run the repeat-demo block. Keep the 22-step presenter and final restoration receipt on camera. |
| B — operator/reference terminal | Narrow companion window; no environment dump | Keep this runbook and the Ctrl-C recovery rule visible. In the canonical one-process rehearsal, describe watcher/injection lines as presenter history—not as a second live watcher or operator. |
| C — browser | 1280×720 or 1440×900 at `?demo=1` | Capture Session, Change, Repair, Evidence. Use arrow keys or `1`–`4`; full values stay in the Evidence drawer. |

Do not show a DataHub web UI beside the strict-local rehearsal. A separate watcher/operator terminal or DataHub clip is valid only after a distinct workflow was actually run and directly captured.

## 9. Recording script

Target 2:38–2:40; hard-stop the edit at 2:45. The narration is 224 words: about 1:52 at 120 words per minute, leaving 46–48 seconds for the specified holds, actions, and cuts.

| Time | Screen and action | Exact narration | Transition cue | Truth-safe fallback |
|---|---|---|---|---|
| 0:00–0:10 | Title over Surface A header. | “AI agents keep working with yesterday's permissions. RegLineage turns DataHub governance and lineage into revocable, scoped capabilities.” | Cut when replay verification appears. | If the header is missed, use a plain title card; do not fabricate terminal output. |
| 0:10–0:26 | Steps 1–2: source verification and tool count. | “This registered analysis replays 2.96 million checksum-bound January 2024 taxi trips. Its MCP surface exposes twenty-one versioned tools only—no arbitrary SQL.” | Cut on `21 registered tools`. | Say “historical trips,” never current traffic. |
| 0:26–0:42 | Session or steps 3–7. | “The zone analysis receives an exact plan approval, runs behind a scoped lease, seals its result, and passes a separate result approval before aggregate-only release.” | Move when the result is released. | Say “separate automated CLI process” if the process boundary is discussed. |
| 0:42–0:59 | Step 8 and step 9 chronology. | “A deliberate governance change now restricts PULocationID to borough use. Bounded complete-snapshot polling observes and durably binds the injected event.” | Cut on the shortened event ID. | Do not imply a separately captured operator or natural incident. |
| 0:59–1:17 | Change view; hold the red/green comparison. | “Event acceptance puts only zone-v1 into revalidation. Exact repair confirmation suspends it, while overall-v1 remains active. Claude or Codex is not globally shut down.” | Hold two seconds, then select Repair. | If the browser is unavailable, use actual steps 9–10; do not create a mock screen. |
| 1:17–1:35 | Repair view and proposal hashes. | “The fixed borough repair binds the exact event, snapshots, reviewed DDL, tests, and hashes. It cannot mutate anything before separate repair approval.” | Move on the repair-approval gate. | Do not click the dialog and imply it advanced this completed run. |
| 1:35–1:52 | Candidate and publication gate. | “After approval, the physical candidate validates but stays quarantined. Database success is not enough: a different approval must authorize publication.” | Cut on `QUARANTINED`, then select Evidence. | If browser capture fails, use real steps 12–15. |
| 1:52–2:12 | Evidence view and verified counts. | “This run constructs, persists, and freshly verifies the exact DataHub-native graph, field lineage, ContextPatch, and decisions in its strict local semantic adapter. A mismatch keeps the replacement inactive.” | Cut when readback shows `VERIFIED`. | Never call this live local DataHub or imply it populated a DataHub web UI. |
| 2:12–2:32 | Steps 17–22 and final browser state. | “Only after verified readback does borough-v2 activate and zone-v1 become superseded. A fresh client-neutral STDIO process inherits the correction with new approvals—none are transferred.” | Cut on the replacement state. | Do not substitute Claude or Codex unless an actual named client was captured. |
| 2:32–2:40 | Press Enter; show restoration receipt and wordmark. | “Fix it once; every agent inherits the verified resolution. This is historical replay with polling—not current traffic, CDC, legal advice, or authenticated identity.” | End by 2:40. | If restoration runs long, cut only after its real receipt appears. |

## 10. Manual boundaries

In the canonical command, the only live operator action is at Surface A:

- Prompt: `Console ready for capture · press Enter to restore and exit:`
- Normal action: press Enter after all four browser views are captured.
- Expected output: `Console stopped · restoring exact governance...`, followed by `Governance restored · evidence saved · receipt ...` and exit `0`.
- Abort: press Ctrl-C once at that prompt. Do not kill the process from another terminal. The demo stops/reaps the server, restores, writes completed evidence, and exits `130`.

The plan, result, repair, and publication approvals in this canonical rehearsal are exact but automatically typed through separate CLI/PTY processes. The injected mutation carries submitted external-admin attribution but is orchestrated inside the rehearsal. Actual manual approval, a separately captured injection, browser participation in the canonical run, actual Claude Code, and actual Codex are `NOT_RUN`.

The browser dialog records only an unauthenticated local decision against the displayed exact request. It does not resume repair, mutate DuckDB, publish, or activate a lease. Do not use it during this post-step-22 capture and claim otherwise.

## 11. If something fails

| Symptom | Meaning and safe response |
|---|---|
| Offline cache unavailable | Run the first-time preparation block with network access. Do not replace the full source with a fixture. |
| Work directory refused | It is nonempty, a symlink, not a directory, or overlaps the cache. Leave it untouched and create a new `DEMO_RUN` with `mktemp -d`. |
| Port 8000 occupied | Stop the known local process or rerun with another loopback port such as `--port 8001`, then open the printed URL. Do not bind publicly. |
| Watcher timeout | Exit `3` means no new relevant observed/delivered/bound event arrived within the bound. It is not readiness or success; inspect the emitted recovery command. |
| Console `UNCONFIGURED` | Use the exact preparation diagnostics shown by the page. Required stage, integration, runtime, monitoring, replay, and DataHub stores must belong to one coherent run. |
| Clock or run mismatch | Do not reopen a completed runtime with ordinary `serve`. Start a new canonical demo so the browser receives the exact live rehearsal service. |
| Local DataHub unavailable | It is optional for this strict-local path. Keep the narration “strict local semantic adapter” and omit a DataHub web-UI clip. |
| Browser looks stale | Keep the page visible and close dialogs. It polls local backend state; on a transient failure it retains the last good state and shows a warning. Refresh only if the warning persists. |
| Approval appears pending | Do not fabricate it or bypass a gate. The one-command run should complete all automated PTY boundaries before serving; stop and retain the error/evidence. |
| Interrupted mutation/capture | Wait for the verified restoration receipt. If no receipt appears, do not reuse the work directory and do not claim cleanup succeeded. |

## 12. Recovery and cleanup

- Normal cleanup is Enter at the capture prompt. Ctrl-C is the tested recovery path and must be issued at the same prompt.
- Confirm the process exited before closing Surface A. A normal run exits `0`; an intentional Ctrl-C capture exits `130` only after restoration and evidence persistence.
- Inspect evidence without changing it:

  ```shell
  uv run --locked python -m json.tool "$DEMO_RUN/rehearsal.json" >/dev/null && echo "evidence JSON valid"
  uv run --locked python -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["status"]=="PASS" and len(d["steps"])==22 and d["restoration"]["receipt_hash"]; print("22/22 PASS with restoration")' "$DEMO_RUN/rehearsal.json"
  ```

- Do not recursively delete cache, runtime, repository, home, or temporary roots as a recovery step. Old temporary runs may be left for later inspection. The ignored `var/demo-cache` is reusable.
- The one-command runner performs exact restoration itself; there is no separate `taxi-restore` command needed for this orchestrated path.

## 13. Capture safety

Before recording, hide the shell's personal path and close history/search panes. Never show tokens, `.env`, credentials, private keys, raw taxi rows, source identifiers, direct identifiers, suppressed values, reviewer overrides, internal exceptions, or personal absolute paths. Keep full IDs and hashes in the Evidence drawer or off camera; main-stage shortened values are display-only and must never be used as command inputs.

Capture only aggregate outputs. Do not show the legacy synthetic fitness result in the main cut. Use text labels with color, and ensure the restoration receipt is visible before ending the recording.

## 14. Truth matrix

| Beat | Status | Evidence |
|---|---|---|
| Full pinned cache preparation | `OBSERVED` | Fresh preparation printed `NETWORK_FETCHED_AND_VERIFIED` and 2,964,606 `HISTORICAL` rows. The repeat path re-verifies `$DEMO_CACHE`. |
| One-command offline demo | `OBSERVED` | Fresh root run exited `0`; `$DEMO_RUN/rehearsal.json` records `PASS`, 22/22 `PROVEN`, and restoration. |
| Terminal presenter | `OBSERVED` | Real steps 1–22 rendered from the observer; presenter/runner focused tests passed 16/16. |
| Watcher machine and presenter paths | `OBSERVED` | Default JSONL and opt-in presentation focused tests passed 12/12. |
| HTTP console | `OBSERVED` | `GET /`, `/api/system/status`, and `/api/north-star/console` returned 200 during the pause. |
| Console state | `OBSERVED` | `READY`; strict local semantic adapter; `zone-v1 SUSPENDED` historically and `SUPERSEDED` currently; `overall-v1 ACTIVE`; `borough-v2 ACTIVE`; readback `VERIFIED`. |
| Server shutdown and restoration | `OBSERVED` | Normal exit `0`; server stopped; restoration receipt and evidence persisted. |
| UI/API focused behavior | `OBSERVED` | 25/25 focused UI/API tests passed on the integrated candidate. |
| Locked seven-suite candidate | `OBSERVED` | 420 cases: 408 passed and 12 explicit live/provider skips. |
| Actual rendered 1280×720 and 1440×900 interaction | `BLOCKED` | In-app browser tooling was unavailable; screenshots, clipping, keyboard, dialog, and reduced-motion behavior were not directly rendered. Static and API tests are not substituted. |
| Actual Claude Code invocation | `NOT_RUN` | No actual named-client capture. Existing evidence is client-neutral STDIO protocol only. |
| Fresh actual Codex invocation | `NOT_RUN` | No actual named-client capture. Existing evidence is client-neutral STDIO protocol only. |
| Actual human approvals or separate manual injection | `NOT_RUN` | Canonical approvals are automated separate CLI/PTY processes; mutation is orchestrated in-process. |
| Live local DataHub GMS/browser clip | `NOT_RUN` | Canonical full-row rehearsal uses the strict durable local semantic adapter. |
| Public video, hosted URL, or public release update | `NOT_RUN` | No inspected upload or deployment; this branch is local until Alex authorizes publication. |

## 15. Final ten-minute checklist

- [ ] Record the exact candidate SHA and confirm the working tree contains no accidental captures.
- [ ] Run the preflight doctor; require all three commands to exit `0`.
- [ ] Set Surface A to 110–130 columns and 30–36 rows; hide personal path and shell history.
- [ ] Set Surface C to 1280×720 or 1440×900; test Session → Change → Repair → Evidence and the Evidence drawer.
- [ ] Confirm the page says local console polling, strict local semantic adapter, `zone-v1` stopped, and `overall-v1 ACTIVE`.
- [ ] Confirm no token, raw row, identifier, suppressed value, private path, or reviewer override is visible.
- [ ] Record short clean clips; do not imply a second watcher, human approval, named client, or live DataHub.
- [ ] Press Enter and capture the real restoration receipt before ending.
- [ ] Edit to 2:38–2:40; never exceed 2:45. Check audio, font size, captions, and truth labels.
- [ ] If uploaded, verify the public video logged out/incognito and pin the final link only after it resolves.

Fix the incident once. Every agent inherits the verified resolution.
