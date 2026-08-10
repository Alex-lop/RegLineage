# RegLineage UI + Demo Sprint — Ultra Head Execution Prompt

> Paste this entire file into one fresh Ultra head agent at the root of `Alex-lop/RegLineage`.
>
> This is an implementation order, not a request for another plan or another market-research pass. The head agent must inspect the current repository, spawn the workers below, implement the smallest safe frontend and presentation changes, run the required checks, and leave Alex with copy-paste commands plus a timed recording script.

---

## 0. Hard deadline and operating mode

You have **120 minutes total**.

Work continuously until one of these states is true:

- `DEMO_READY`: the terminal presentation, browser Evidence Console, one-command preparation/launch path, focused tests, and operator runbook all work on the same checked-out SHA;
- `DEMO_READY_WITH_TRUTHFUL_LIMITS`: the reliable local/client-neutral demo works, but an optional actual Claude/Codex or live-DataHub capture is still `NOT_RUN` and is labeled that way;
- `BLOCKED`: an external permission, unavailable dependency, real-client approval, or Alex-only action prevents the next mandatory step.

Do not spend the two hours writing another architectural proposal. Do not perform broad research. Inspect, implement, render, run, repair, document, and hand off.

Use the current repository as the source of truth. If `origin/main` has advanced, preserve Alex's changes and re-anchor to the actual head. Never reset, clean, discard, overwrite, or force-push unrelated work.

Local branches, worktrees, focused commits, and integration commits are authorized for this implementation sprint. Do not push, open a PR, merge, tag, or alter the public release without Alex's explicit authorization at the final handoff.

---

## 1. Mission

Make RegLineage feel like a coherent product in a judge-facing recording while preserving its deterministic safety behavior.

The product remains **terminal first**. The browser remains a **secondary Evidence Console and human review surface**. The frontend must clarify and amplify real backend state; it must never simulate a governance event, approve on behalf of a person, invent a result, or become a second policy engine.

The memorable loop is:

```text
live/injected governance change
→ DataHub context + lineage
→ deterministic impact
→ affected capability suspended
→ unrelated capability remains active
→ fixed repair proposed
→ exact human approval
→ quarantined database candidate
→ separate publication approval
→ verified DataHub writeback/readback
→ fresh client inherits borough-v2
```

The one-line product ending is:

> Fix the incident once. Every agent inherits the verified resolution.

The enforcement unit is the scoped capability lease, not the whole Claude/Codex process. In the taxi story, `zone-v1` is affected, `overall-v1` stays available, and the repaired `borough-v2` becomes available only after verified publication/readback. The repairable restriction produces `SUSPENDED` and later `SUPERSEDED`, not `REVOKED`.

---

## 2. Current repository truth to verify before editing

At the time this prompt was written, public `main` was:

```text
9324bb10a7b4f9ee407ff5057e9ca028bc7b18a2
```

That merge includes PR #4, **Expose durable taxi event-bound repair**. Verify this rather than assuming it remains current.

A fresh read-only audit of that SHA reported 391 discovered cases: 379 passed and 12 expected live/provider skips. Treat that only as a baseline expectation and rerun it on the final candidate. Public README/status totals are older. PR #4's body also retained a historical `NO_GO` warning and unresolved review concerns around watcher bind failures, timestamp ordering, and subprocess cleanup even though the branch was merged. Do not reopen a broad runtime campaign, but directly reproduce every concern that can break the recording and apply only the smallest demo-reliability fix.

Read these files completely before assigning write ownership:

```text
README.md
docs/NORTH_STAR.md
RegLineage_Agent_Prompts_North_Star.md
docs/implementation/NORTH_STAR_STATUS.md
docs/implementation/north-star/agent-07-approval-console.md
docs/implementation/north-star/agent-08-release-verdict.md
docs/submission/shot-script.md
docs/submission/judge-checklist.md
docs/submission/devpost.md
docs/phase-3a/demo-runbook.md
docs/phase-3a/video-shot-list.md
docs/phase-2c/demo-runbook.md
src/reglineage/cli.py
src/reglineage/rehearsal.py
src/reglineage/north_star_console.py
src/reglineage/agent/web.py
src/reglineage/agent/static/index.html
src/reglineage/agent/static/app.js
src/reglineage/agent/static/app.css
src/reglineage/agent/static/constellation.js
tests/integration/test_taxi_cli.py
tests/integration/test_north_star_console.py
tests/unit/test_video_ready_api.py
```

`SouthStart.md` existed on the `agent/south-start-rework` branch when this prompt was written, even though it was not present at the root of public `main`. Read it without changing branches if necessary:

```shell
git show origin/agent/south-start-rework:SouthStart.md
```

If that ref no longer exists, inspect PR #4 and its accepted commits instead. Do not stop the UI sprint merely because the planning file is absent from the working tree.

### Existing implementation that must be reused

Do not incorrectly report that there is no frontend. The current repository already has:

- a FastAPI server in `src/reglineage/agent/web.py`;
- a backend-derived `NorthStarConsole` in `src/reglineage/north_star_console.py`;
- four static views—Session, Change, Repair, Evidence—in `src/reglineage/agent/static/`;
- an off-white/blue visual system, local Space Grotesk and DM Sans fonts, responsive rules, reduced-motion handling, presenter mode, dialogs, an evidence drawer, and a subtle constellation canvas;
- a separate unauthenticated local browser approval boundary that records an exact decision but does not run repair or publication;
- a 22-step deterministic taxi rehearsal;
- exactly 21 closed MCP tools;
- `taxi-watcher watch`, `taxi-inject`, event-bound `taxi-repair`, `taxi-approve`, and `taxi-restore` commands;
- durable `OBSERVED_DELIVERED_BOUND` watcher evidence;
- checksum-verified replay of 2,964,606 January 2024 NYC Taxi trips.

The main presentation gaps are:

1. the browser fetches `/api/north-star/console` only once, so terminal changes are not reflected until a reload;
2. the console opens as `UNCONFIGURED` unless a staged TaxiSlice and exact environment paths already exist;
3. the terminal's strongest proof is printed as dense JSON/JSONL intended for machines;
4. setup, rehearsal, serving, and recording instructions are spread across multiple old and partially contradictory documents;
5. the current shot script predates the separate watcher/injector work and contains stale release/test statements elsewhere in the docs;
6. there is no single copy-paste demo command that prepares or reuses the deterministic runtime and opens the correct presenter URL.
7. the approval dialog is hard-coded as “repair” even when the pending boundary is publication approval;
8. `?demo=1` is described as truncating hashes, but full hashes still occupy the main presenter scene;
9. the Evidence scene is much too tall for a clean 16:9 shot;
10. a completed rehearsal restores governance before a later server is opened, which can make the Change projection look like `ALLOW_RAW → ALLOW_RAW`, hide the repaired tool from current discovery, and blur historical activation versus restored-current authorization;
11. console readiness omits `datahub.sqlite` and does not prove that every required store belongs to the same run identity;
12. the Session “Client” field can resolve to the repair orchestrator rather than the durable analysis client;
13. the canonical 22-step rehearsal always uses the strict local DataHub adapter; it does not populate the actual DataHub web UI merely because live-mode environment variables are set.
14. the rehearsal binds replay identity to a different fixed clock than ordinary `serve`/MCP/CLI reopening currently uses; the README's post-rehearsal “expose the same runtime” path can raise a replay-identity clock mismatch.

This sprint fixes those presentation and playability gaps. It does not rewrite the runtime.

### New authorization relative to SouthStart

The earlier SouthStart sprint deliberately forbade a frontend redesign because it was closing a runtime lifecycle gap. Alex's newer instruction explicitly authorizes this focused UI/demo sprint. That authorization covers presentation-only hooks, static frontend work, a safe demo runner, terminal formatting, frontend tests, and demo documentation. It does **not** authorize changing lease semantics, approval authority, DataHub truth, repair recipes, tool count, or safety boundaries.

---

## 3. Definition of done

The head agent may return `DEMO_READY` only when all P0 rows below are directly observed on one final SHA.

| ID | Required outcome |
|---|---|
| P0-01 | A clean, copy-paste command prepares or safely reuses the deterministic taxi demo and launches the Evidence Console at a printed URL. |
| P0-02 | The 22-step rehearsal has an explicit human-readable presentation mode that emits each real step as it completes, while existing JSON/evidence contracts remain byte-compatible when presentation mode is off. |
| P0-03 | `taxi-watcher watch` keeps its default JSONL contract and exit codes, while an opt-in presentation mode makes baseline, observation, delivery, affected state, and timeout readable on camera. |
| P0-04 | The browser updates from backend state without a manual page reload, never overlaps requests, pauses or behaves safely around dialogs, and labels its refresh as local console polling—not DataHub CDC. |
| P0-05 | The red-stop moment is immediately understandable: `zone-v1 SUSPENDED`, `overall-v1 ACTIVE`, exact affected field/boundaries, and no whole-agent shutdown implication. |
| P0-06 | The repair sequence is immediately understandable: exact approval → quarantined physical candidate → separate publication approval → verified readback → `borough-v2 ACTIVE` / `zone-v1 SUPERSEDED`. |
| P0-07 | Presenter mode works at 16:9 without important content being cut off at 1280×720 and 1440×900; keyboard navigation, focus, reduced motion, and color contrast remain usable. |
| P0-08 | No new frontend framework, CDN, analytics beacon, arbitrary SQL UI, chat UI, fake auth, fake state, or secret-bearing configuration is introduced. |
| P0-09 | Focused UI/CLI/demo tests pass; the existing watcher JSONL tests, North-Star console tests, 21-tool surface, and deterministic rehearsal still pass. |
| P0-10 | `docs/submission/UI_DEMO_RUNBOOK.md` contains exact setup, commands, terminal layout, recovery steps, shot changes, word-for-word narration, and truth-safe fallback wording. |
| P0-11 | README has one short current “Run the judge demo” path and does not advertise stale Python requirements, stale test totals, or outdated in-process injection wording as current truth. |
| P0-12 | A read-only verifier reproduces the final launch and recording path from a clean worktree or clean clone of the final SHA. |
| P0-13 | In explicit demo mode only, the rehearsal can pause after step 22 but before outer restoration, launch the real console against the still-restricted durable state, and always continue through verified restoration when Alex exits or interrupts. Default rehearsal behavior never pauses. |
| P0-14 | The console shows server-derived evidence mode and DataHub mode, differentiating the strict local semantic adapter from live local GMS; JavaScript never guesses the mode. |
| P0-15 | `READY` requires the stage plus integration, runtime, monitoring, replay, and DataHub stores from one coherent run; missing or mismatched state fails closed with exact diagnostics. |
| P0-16 | Repair and publication approval copy is derived from `approval_kind`; browser decisions still record only the decision and never advance the lifecycle. |
| P0-17 | Historical injected state, still-current restricted state, and restored-current state are labeled separately; the UI never presents restored `ALLOW_RAW` as the injected after-state. |

Anything not needed for those rows is secondary.

---

## 4. Non-negotiable boundaries

### Narrow demo-reliability seam that is authorized

The root may make small, directly tested corrections in `cli.py` or `rehearsal.py` when they are necessary to keep the presentation truthful and recoverable:

- convert a watcher observation-binding exception into one final structured failure record and a distinct nonzero exit instead of an unframed traceback;
- ensure every rehearsal/browser child process is terminated and joined on timeout, error, or interruption;
- guarantee repair timestamps are later than the bound event and observation timestamps;
- add read-only step and before-restoration callbacks that do not change the canonical default path;
- add an explicit readiness/preflight command instead of abusing `taxi-watcher watch --max-polls 1`, which intentionally reports a bounded timeout and exits `3` even after emitting a ready baseline.

Do not use this seam for a runtime redesign. Reproduce the failure first, add the smallest closing test, then change it.

### Preserve

- `docs/NORTH_STAR.md` and its protected product contract;
- exactly 21 MCP tools;
- default JSON/JSONL output consumed by tests and subprocesses;
- watcher exit codes, including success `0`, bounded timeout `3`, and interruption `130`;
- plan, result, repair, and publication approvals as distinct exact boundaries;
- no MCP approval or mutation authority;
- event-bound repair with no implicit “latest event” selection;
- `ACTIVE → PENDING_REVALIDATION → SUSPENDED → SUPERSEDED` for the fixed restriction;
- source, egress, release, mutation, and publication fences;
- deterministic evidence and canonical hashes;
- truth labels and the difference between real historical data, accelerated replay, deliberate injection, local polling, live local DataHub, and client-neutral protocol proof;
- existing legacy paths and tests even though they are not the video headline.

### Do not build

- a generic chat application;
- a generic analytics dashboard;
- a SQL editor or arbitrary text-to-SQL path;
- an autonomous agent loop inside RegLineage;
- a second policy engine in JavaScript;
- a new approval route through MCP;
- authentication infrastructure;
- Kafka, Debezium, CDC, a daemon, or another event store;
- another dataset or another repair recipe;
- a React/Vue/Svelte rewrite;
- a hosted deployment merely for appearance;
- decorative fake metrics, fake DataHub graphs, fake terminal logs, or fake state transitions;
- dependency upgrades or broad formatting/refactor passes.

Use the current static HTML/CSS/JavaScript and standard library where possible. A new dependency requires written proof that the same result cannot safely be achieved with what is already locked. Under this deadline, the expected answer is no new dependency.

---

## 5. Visual and interaction direction

The visual target is **calm control room**, not “cyberpunk compliance dashboard.”

Preserve and refine the current off-white, black, baby-blue/royal-blue system. Use status color sparingly and consistently:

| Meaning | Visual treatment |
|---|---|
| Active / verified / read back | green |
| Awaiting approval / pending / quarantined | amber |
| Suspended / fail closed / invalid | red |
| New replacement / durable context / navigation | blue |
| Superseded / historical / unavailable | neutral gray |

Required qualities:

- professional, spacious, and legible in a compressed video;
- short declarative copy instead of paragraphs of architecture;
- one dominant fact per view;
- full hashes available in Evidence, shortened hashes on the main stage;
- no important meaning conveyed only by color;
- no tiny text required to understand the story;
- no layout shift while backend state refreshes;
- no constant motion competing with narration;
- no animation that implies an event happened when the backend did not report it;
- the constellation remains subtle or is reduced further if it hurts capture clarity.

The four existing views remain the information architecture. Do not add a fifth generic dashboard.

### Session view

Make these facts visible in one screen:

- the natural-language question;
- real historical, checksum-bound replay;
- registered tool and version;
- zone capability versus overall fallback;
- the durable analysis/MCP client attribution, with repair-orchestrator attribution shown separately rather than mislabeled as the client;
- exact truth/evidence labels;
- server-derived `datahub_mode` and `evidence_mode`;
- the fact that the terminal/MCP path is the product workflow.

### Change view — the centerpiece

This is the most important frame in the recording.

The viewer must understand within two seconds:

```text
PULocationID restriction observed
zone-v1 → SUSPENDED
overall-v1 → ACTIVE
```

Show the exact affected field, tool, lease state, and governed boundaries. Say “one affected capability stopped,” never “Claude was revoked” or “the agent shut down.”

Add a compact, backend-derived chronology when the fields exist:

```text
OBSERVED → DELIVERED → BOUND
```

Include event ID, source, effect, truth label, observation ID/time, and binding state without making the scene dense. Show the injected before/after snapshots separately from a later restoration status.

### Repair view

Show a compact gated sequence:

```text
fixed proposal
→ exact repair approval
→ QUARANTINED candidate
→ exact publication approval
→ verified DataHub readback
→ borough-v2 ACTIVE
```

The browser can record a decision. It cannot silently resume repair, mutate the database, publish, or activate the replacement.

All dialog labels, rationale defaults, approve/reject button text, and summaries must be derived from the server-reported `approval_kind`. A publication request must never say “Approve repair.” After a decision, show the exact terminal resume command supplied by the backend and make it copyable; do not construct authorization inputs in JavaScript.

### Evidence view

Prioritize:

- publication/readback status;
- entity, membership, dataset-lineage, field-lineage, and Context Document counts;
- ContextPatch summary;
- approval, event, proposal, manifest, and readback hashes;
- append-only audit events;
- clear separation of current configured state from committed historical artifacts.

Do not dump an unbounded JSON wall on the main stage. The Evidence tab must fit the core proof at 16:9; the drawer may expose the full ContextPatch, audit trail, and hashes.

### Presenter mode

`?demo=1` must be the canonical recording route.

Required behavior:

- 16:9-safe desktop layout;
- large primary status and short supporting copy;
- arrow-key and `1`–`4` view navigation;
- optional `R` refresh shortcut if implemented, without interfering with form fields;
- visible but quiet “local state updated” timestamp or heartbeat;
- full evidence remains accessible;
- approval dialog remains honest about unauthenticated attribution;
- no automatic tab advancement unless it is based on a newly observed backend state and can be disabled. Manual navigation is safer and preferred.

---

## 6. Terminal presentation contract

The current CLI's machine output is part of the product contract. Do not replace it.

Add an **explicit opt-in** presentation path. Preferred interface:

```shell
uv run --locked python -m reglineage taxi-rehearse \
  --cache-dir "$DEMO_CACHE" \
  --work-dir "$DEMO_RUN" \
  --evidence "$DEMO_RUN/rehearsal.json" \
  --present
```

and:

```shell
uv run --locked python -m reglineage taxi-watcher watch \
  --interval 0.5 \
  --max-polls 120 \
  --present
```

If repository conventions make `--format present` safer than `--present`, use it consistently and document it. The default must remain machine JSON/JSONL.

### Rehearsal presentation

The best implementation is a presentation-only observer callback around the existing 22 real `steps.append(...)` events. It may observe a copy of a completed step. It must not:

- alter execution order;
- alter timestamps or IDs;
- alter canonical evidence;
- catch and hide runtime failures;
- invent a step;
- change the existing output when no presenter is supplied.

Print each step when the backend actually completes it. Use a stable shape similar to:

```text
REG LINEAGE  /  GOVERNED TAXI REHEARSAL
Historical source · accelerated replay · local deterministic proof

[01/22] VERIFIED DATA        2,964,606 checksum-bound January 2024 trips
[02/22] MCP SURFACE          21 registered tools · no arbitrary SQL
[07/22] RESULT RELEASED      zone-v1 aggregate · exact plan + result approvals

[08/22] GOVERNANCE CHANGED   PULocationID → borough-only                  INJECTED
[09/22] REVALIDATION         zone-v1  ACTIVE → PENDING_REVALIDATION      OBSERVED
[10/22] TARGETED STOP        zone-v1 SUSPENDED · overall-v1 ACTIVE

[11/22] FIXED REPAIR         proposal + DDL + event binding verified
[12/22] HUMAN BOUNDARY       exact repair approval recorded
[13/22] PHYSICAL CANDIDATE   QUARANTINED · validation PASS
[15/22] HUMAN BOUNDARY       separate publication approval recorded
[16/22] DATAHUB READBACK     graph + fine lineage + ContextPatch VERIFIED
[17/22] REPLACEMENT          borough-v2 ACTIVE · zone-v1 SUPERSEDED
[22/22] FRESH PROCESS        corrected borough aggregate released

DEMO PROOF COMPLETE
Fix the incident once. Every agent inherits the verified resolution.
```

Those lines are a layout contract, not permission to hard-code success. Every value must come from the actual evidence/step being observed. If a fact is unavailable, print `NOT_AVAILABLE` or omit it. A failed step must produce a concise failure headline and retain a nonzero exit.

Preserve the actual lifecycle timing: polling/event acceptance reaches `PENDING_REVALIDATION`; the first exact event-bound repair attempt confirms and reaches `SUSPENDED`, while invoking the separately approved overall fallback. Do not say that the polling call alone suspended the lease.

### Terminal color and accessibility

- color only when `stdout.isatty()` and presentation mode is explicitly selected;
- honor `NO_COLOR` and an explicit `--no-color` if added;
- do not colorize JSON;
- use text labels as well as color;
- do not clear the terminal or require animation;
- do not add artificial latency claims;
- if optional pacing is added for recording, label it presentation pacing and default it to zero.

### Watcher presentation

The default JSONL records must remain line-delimited and parseable exactly as they are now. Presentation mode should turn those same records into a compact timeline:

```text
[READY]    Baseline accepted · ALLOW_RAW · watcher bounded to 120 polls
[POLL 04]  No relevant change
[OBSERVED] PULocationID restriction · event evt:… · INJECTED
[BOUND]    Event delivered and bound to durable observation
[PENDING]  zone-v1 ACTIVE → PENDING_REVALIDATION · affected boundaries fail closed
[ACTIVE]   overall-v1 remains available
```

The watcher must not print `SUSPENDED`; event acceptance reaches `PENDING_REVALIDATION`. Reserve `SUSPENDED` for the later exact event-bound repair call and the rehearsal's step-10 presentation. On timeout, say exactly what timed out, print the exit code meaning, and show the next recovery command. Do not turn timeout into success.

### Hashes and identifiers

Shorten IDs only for camera display, for example first 10 and last 6 characters. Full values must remain in JSON/evidence and the Evidence drawer. Never use the shortened value as an approval or mutation input.

---

## 7. Browser state-refresh contract

The current browser fetches the console state once. Add a small, robust polling controller in existing vanilla JavaScript.

Required behavior:

1. fetch `/api/north-star/console` immediately;
2. while the page is visible, poll approximately every 750–1500 ms;
3. never issue overlapping requests;
4. abort or ignore stale requests during unload/navigation;
5. pause, defer rendering, or otherwise avoid replacing the exact approval form while a decision dialog is open;
6. render only if the backend state materially changed, using a stable comparison or revision fingerprint;
7. keep the selected tab and URL parameters;
8. show a quiet freshness indicator such as `Local state updated 2s ago`;
9. on a transient fetch failure, retain the last good state, show a non-destructive connection warning, and retry with a bounded interval;
10. on `UNCONFIGURED`, show exact safe preparation guidance rather than a vague dead end;
11. never call this mechanism DataHub CDC, push, streaming, or production real-time monitoring. It is local console polling of backend-derived durable state.
12. render dynamic repair/publication decision copy from `approval_kind`;
13. abbreviate hashes on the presenter stage while preserving the full copy value and the full Evidence-drawer value;
14. surface backend-provided `next_terminal_action`, event chronology, run identity, `evidence_mode`, and `datahub_mode` without deriving them client-side.

No frontend computation may decide whether a capability is active, affected, approved, publishable, or verified. JavaScript formats the server response only.

Before returning `READY`, the backend projection must require and coherently validate at least:

```text
integration.sqlite
runtime.sqlite
monitoring.sqlite
taxi-replay.duckdb
datahub.sqlite
the configured stage file
```

Use an existing run/evidence identity if one already exists. If a single identity cannot be proven without new architecture, at minimum validate all required files, compatible durable records, and the exact stage binding; fail closed on contradiction and state the limitation. Never silently seed a fresh `datahub.sqlite` beside reused runtime records.

---

## 8. One-command demo path

Alex must not need to reconstruct five environment variables from old docs while recording.

Implement the smallest safe interface that gives a fresh user one copy-paste path. Preferred public interface:

```shell
uv run --locked python -m reglineage demo \
  --cache-dir "$DEMO_CACHE" \
  --work-dir "$DEMO_RUN" \
  --evidence "$DEMO_RUN/rehearsal.json" \
  --host 127.0.0.1 \
  --port 8000
```

Expected behavior:

1. print a short prerequisite/doctor result;
2. provision the pinned cache only when missing, visibly distinguishing a network fetch from the later offline rehearsal;
3. verify exact byte lengths, checksums, selected row count, and stage binding through existing code;
4. refuse to destructively reuse a nonempty unknown work directory;
5. either create a fresh run directory or accept an explicitly validated `--reuse` path;
6. run the existing 22-step rehearsal with the presentation observer and unchanged proof semantics;
7. after step 22 succeeds—but **before** the rehearsal's outer `finally` restores the injected governance—invoke an explicit demo-only `before_restore` hook;
8. in that hook, launch the existing FastAPI app with a `NorthStarConsole` that is explicitly bound to the exact still-open `TaxiSlice` service (or an equivalently proven persisted clock identity); do not reopen the rehearsal root through the ordinary default clock and trigger a replay-identity mismatch;
9. print the canonical URL:

   ```text
   http://127.0.0.1:8000/?demo=1
   ```

10. hold at a clear prompt such as `Console ready for capture · press Enter to restore and exit` while Alex records Session → Change → Repair → Evidence;
11. during that pause, keep the injected borough-only governance current so `borough-v2` is genuinely discoverable/active and `zone-v1` genuinely superseded in the captured state;
12. when Alex presses Enter or closes the demo normally, stop and reap the server, return control to the existing outer `finally`, restore the exact original governance, and print the verified restoration receipt;
13. when Alex sends Ctrl-C during the capture pause, catch the interruption at the demo boundary, stop/reap the server, execute exact restoration, persist the completed 22-step evidence plus restoration receipt, and only then exit with conventional status `130`;
14. write/preserve the canonical evidence JSON after restoration and leave it available;
15. print the work directory, evidence path, and a safe replay/inspection command;
16. never print tokens, secret environment values, raw rows, or personal absolute paths in presenter output.

This before-restoration capture hook is the preferred low-risk solution. Default `taxi-rehearse` without explicit demo/presenter capture mode must never pause or launch a server. A callback failure or Ctrl-C must still restore. Because current evidence writing occurs after the outer `finally`, the explicit demo path must retain the completed steps across interruption, attach the restoration receipt, write evidence, and then re-emit exit `130`; restoration without the evidence file is not a complete demo cleanup.

The callback contract should receive the live service or a narrow read-only console projection plus the completed step records. Do not communicate the service through global mutable state. The web approval route must remain exact-decision-only even though the console is bound to that service.

Do **not** promise that reopening the completed runtime after the command exits reproduces current borough-v2 discovery: restoration returns governance to `ALLOW_RAW`, and the repaired tool is only authorized under the injected borough-only context. Capture fresh-client discovery inside steps 18–22 and capture the browser during the pre-restoration pause.

Support a minimal non-destructive split if useful:

```text
--prepare-only
--offline
--no-color
```

Do not add flags merely for completeness. Every flag must close a real recording or recovery need and have a test.

If integrating a `demo` subcommand into `src/reglineage/cli.py` threatens the deadline, a repository-owned Python entry script is an acceptable fallback **only if** the final user experience is still one copy-paste command and the README/runbook use that canonical command consistently. Do not ship two competing paths.

The demo runner may orchestrate existing functions. It may not weaken approvals, bypass fences, silently use fixtures in place of the real pinned taxi cache, or relabel automated PTY approvals as actual human participation. The canonical full rehearsal uses the strict local DataHub adapter; label the web Evidence view `STRICT_LOCAL_SEMANTIC_ADAPTER` (or the repository's exact equivalent), not `LIVE_DATAHUB`, unless a separately guarded live-loopback path is genuinely implemented and run.

### Optional interactive browser-approval path

An actual pause-at-repair / browser-decision / terminal-resume / pause-at-publication flow is valuable, but it is not worth destabilizing the 22-step proof. At minute 15, Agent 3 must decide whether it can be built by composing existing public lifecycle methods without duplicating business logic or refactoring the rehearsal into a new state machine.

- If yes, implement and test it as an explicit optional staged mode.
- If no, keep it `NOT_RUN`, use the safe post-step-22/pre-restoration console capture above, and state that the recorded rehearsal approvals were separate automated CLI/PTY processes.

Never imply that clicking the browser gate participated in the canonical 22-step run unless it actually did.

---

## 9. Team topology and file ownership

The head agent is the root orchestrator and final integrator. Spawn all six roles below. If the runtime allows only three workers concurrently, use the waves in Section 10. Workers may use additional read-only subagents only when the platform permits it and only for bounded inspection; do not create a tree of competing writers.

| Agent | Role | Mutation authority |
|---|---|---|
| Agent 1 | UI + console-projection implementation owner | Static HTML/CSS/JS, `north_star_console.py`, and UI/projection-focused tests only |
| Agent 2 | Terminal presentation owner | New presentation module and its focused tests only |
| Agent 3 | Demo runner/playability owner | New demo-runner module and its focused tests only |
| Agent 4 | Visual, accessibility, and interaction verifier | Read-only; may create untracked screenshots outside repo |
| Agent 5 | Truth, narration, and operator-runbook owner | Documentation only after interfaces freeze |
| Agent 6 | Final clean-run release reviewer | Read-only; verdict outside frozen tree |

The root alone owns shared integration files:

```text
src/reglineage/cli.py
src/reglineage/rehearsal.py
README.md
docs/submission/shot-script.md
```

If an Agent 1 test file and an existing shared test would conflict with root or another writer, Agent 1 creates a new focused test module and returns the smallest suggested patch for the shared test. Do not let concurrent agents edit the same file.

Do not allow Agents 1–3 to modify `docs/NORTH_STAR.md`, runtime lease semantics, DataHub adapters, MCP tool definitions, composition behavior, lockfiles, or dependency metadata.

Every modifying agent must commit only its owned files and return:

```yaml
status: PASS | REWORK | BLOCKED | FAIL
role: agent_N
dependency_sha: ""
result_sha: ""
files_modified: []
commands:
  - command: ""
    exit_code: 0
    observed_result: ""
tests:
  passed: 0
  failed: 0
  skipped: 0
screens_or_artifacts: []
truth_limits: []
risks: []
next_owner: ""
```

No self-declared PASS becomes release evidence until a different agent or the root reproduces it.

---

## 10. Two-hour execution schedule

### Minute 0–10 — root baseline and dispatch

Root:

1. inspect `git status --short --branch`, `HEAD`, `origin/main`, recent commits, and all user changes;
2. verify Python 3.11 and `uv sync --locked` readiness;
3. verify `docs/NORTH_STAR.md` is unchanged from its accepted blob;
4. run the fastest focused baseline covering current UI, watcher, and JavaScript syntax;
5. create isolated worktrees/branches or otherwise guarantee exclusive ownership;
6. dispatch Agents 1, 2, and 3 with their exact prompts.

Do not burn the first ten minutes on the full suite unless the focused baseline reveals a regression.

### Minute 10–50 — three non-overlapping implementation lanes

Run concurrently:

- Agent 1: browser refresh + console projection truth + visual clarity + presenter-mode polish;
- Agent 2: presentation renderer + tests;
- Agent 3: one-command demo runner + tests.

Root meanwhile:

- maps the smallest observer hook needed in `rehearsal.py`;
- plans CLI flags without changing default machine contracts;
- checks every existing test that parses stdout;
- prepares an integration checklist.

At minute 35, request status from each writer. If a writer has broadened scope, cut it back immediately.

### Minute 50–70 — root integration

Root:

1. inspect full diffs, not only summaries;
2. reject new dependencies, fake state, hidden approval, or output-contract breakage;
3. integrate accepted commits;
4. implement the minimal shared `cli.py` and `rehearsal.py` observer/flag wiring;
5. run focused tests after each integration;
6. freeze command names and environment behavior by minute 70.

### Minute 70–90 — independent UI and truth verification

Run Agents 4 and 5 concurrently:

- Agent 4 starts the real app, checks the real browser at 1280×720 and 1440×900, exercises keyboard/dialog/refresh behavior, and reports numbered defects with screenshots if possible;
- Agent 5 reads the frozen interface, checks every visible/narrated claim against code/evidence, and writes the final operator runbook and shot script.

Agent 1 may receive one focused rework cycle for numbered visual defects. Agents 2/3 may receive one focused cycle for interface/test defects. Do not start a redesign.

### Minute 90–110 — final verification

Root:

1. reruns all focused tests;
2. runs JavaScript syntax and Python lint/format checks already used by the repo;
3. runs the deterministic rehearsal in both default machine mode and presentation mode;
4. confirms default watcher JSONL remains parseable;
5. confirms exactly 21 MCP tools;
6. checks browser API/static contracts;
7. runs the existing locked suite if time permits; otherwise run every touched subsystem plus the canonical rehearsal and state exactly what remains `NOT_RUN`;
8. scans for tokens, private paths, raw rows/identifiers, stale claims, and accidental generated artifacts;
9. freezes the candidate SHA.

### Minute 110–120 — clean reproduction and Alex handoff

Agent 6 reproduces from the exact frozen SHA. Root gives Alex:

- one setup command;
- one demo command;
- one browser URL;
- the exact terminal/window layout;
- the exact 2:38–2:40 script, with a hard final-edit stop at 2:45;
- recovery commands;
- directly observed pass/fail/skip totals;
- any remaining manual/named-client limitation.

If the full suite is still running at minute 118, do not fabricate its result. Report the completed focused evidence and the exact pending command.

---

## 11. Agent prompts

### Agent 1 — UI implementation owner

```text
You own only the existing static North-Star Evidence Console, its read-only server projection in `north_star_console.py`, and focused UI/projection tests.

Read docs/NORTH_STAR.md, agent-07-approval-console.md, the static index/app/CSS/constellation files, NorthStarConsole's response shape, web.py endpoints, and current UI tests. Do not change backend state semantics.

Implement:
1. non-overlapping local console polling with last-good-state behavior;
2. safe handling while dialogs are open;
3. a quiet freshness/connection indicator that says local state, not CDC;
4. clear unconfigured preparation guidance;
5. stronger visual hierarchy for the red-stop Change view;
6. a compact gated repair sequence;
7. clearer active/suspended/superseded status treatments with text labels;
8. 16:9 presenter fit, 1–4 and arrow-key navigation, reduced-motion preservation;
9. dynamic repair-versus-publication dialog copy;
10. compact observed → delivered → bound chronology and strict-local/live evidence-mode labels supplied by the backend;
11. abbreviated presenter hashes with full copy/drawer values;
12. exact readiness diagnostics including `datahub.sqlite`, stage identity, and store consistency;
13. injected-before/observed-restriction/restored-current values as separately named facts;
14. durable analysis client attribution separate from repair-orchestrator attribution;
15. backend-provided next terminal action with exact full IDs retained server-side;
16. no fake state, new framework, CDN, or client-side authorization rule.

Use current fonts and palette. Keep full hashes in Evidence and abbreviated values on stage. Add or update focused tests without weakening existing assertions. Run node --check and the UI/console tests.

Return one commit plus the mandatory handoff. Include exact viewport observations and anything visual you could not directly inspect.
```

### Agent 2 — terminal presentation owner

```text
You own a new, dependency-free terminal presentation module and its tests. Do not edit cli.py or rehearsal.py; root owns their integration.

Read the actual 22 rehearsal step shapes, current _print/_print_record behavior, watcher record schema, tests that json.loads stdout, README transcript, and shot script.

Implement pure renderers for:
- rehearsal header;
- each of the 22 observed step mappings;
- rehearsal success/failure footer;
- watcher baseline, unchanged, observed, delivered/bound, affected-state, timeout, and interruption records;
- concise identifier/hash display;
- TTY color controlled by explicit presentation mode, stdout.isatty(), NO_COLOR, and a no-color option.

Render only values present in the record. Do not hard-code success or fabricate missing values. Never emit ANSI into machine JSON. Keep the module presentation-only and deterministic.

Tests must cover all 22 mappings, missing optional values, no-color output, no escape codes in plain mode, timeout wording, truth labels, and absence of raw-row/secret fields.

Return one commit and the smallest integration contract root should add to cli.py/rehearsal.py.
```

### Agent 3 — demo runner/playability owner

```text
You own a new demo-runner module and focused tests. Do not edit cli.py, rehearsal.py, web.py, static files, README, or dependencies.

Design and implement the smallest safe orchestration interface for one command to:
- verify/provision the pinned cache through existing functions;
- distinguish network provisioning from offline rehearsal;
- safely create or validate a work directory without destructive deletion;
- run or reuse the exact canonical rehearsal;
- integrate with a root-owned explicit callback after step 22 but before restoration;
- accept the exact open TaxiSlice/read-only console projection from that callback instead of reopening with an incompatible default clock;
- launch the existing FastAPI Evidence Console against that still-restricted state;
- print the canonical ?demo=1 URL, evidence path, work path, and Ctrl-C behavior;
- wait for Alex to capture the four views, then stop/reap the server and return so the outer finally restores governance;
- support offline and prepare-only behavior only when each is tested and useful.

Do not bypass approvals or fences. Do not silently substitute the small benchmark fixture for the pinned 2,964,606-row replay. Do not print secrets. Do not call historical replay current traffic. Do not add a dependency.

Unit tests must use temporary directories and mocks around network/server launch. They must prove unknown nonempty paths are refused, offline missing-cache fails clearly, the exact live service/clock identity is used, the server exists only inside the explicit demo callback, callback failure returns control to restoration, and Ctrl-C stops/reaps the server, restores governance, writes the completed evidence/restoration receipt, then exits `130`.

Return one commit and the exact root-level CLI integration contract.
```

### Agent 4 — visual/accessibility verifier

```text
You are read-only. Test the integrated candidate, not a writer's branch.

Start the actual prepared demo and inspect the actual browser. At minimum check 1280x720 and 1440x900, ?demo=1, all four tabs, keyboard arrows and 1–4, focus visibility, approval dialog, evidence drawer, local refresh heartbeat, last-good-state behavior, reduced-motion behavior, unconfigured mode, and the red-stop/repair story.

Verify that no important text is clipped, no horizontal scroll appears, no state changes are implied by animation, no color is the only status cue, and the browser updates after a backend state change or mocked API state change without reloading.

Capture untracked screenshots outside the repository if tooling allows. Report only directly observed facts. Return numbered defects ranked P0/P1 and the smallest fix. Do not edit files.
```

### Agent 5 — truth, narration, and runbook owner

```text
You are documentation-only and begin after root freezes commands and visible copy.

Read docs/NORTH_STAR.md, SouthStart, current README, current shot script, judge checklist, Devpost copy, both Phase 3A demo documents, the Phase 2C historical runbook, final command help, terminal presenter output, and browser screens. Write docs/submission/UI_DEMO_RUNBOOK.md and propose minimal current-facing documentation patches to root.

The runbook must contain:
- exact prerequisites and Python range;
- first-run provisioning command;
- canonical one-command demo command;
- reuse/serve-only command if implemented;
- exact 3-window terminal/browser layout;
- environment setup without tokens in recorded history;
- preflight and doctor checks;
- 2:38–2:40 table with time, screen, action, exact narration, transition cue, and fallback wording, with the final edit never exceeding 2:45;
- manual approval/injection/restore boundaries if actually used;
- interruption and restoration steps;
- secret/raw-data capture checklist;
- actual-client versus client-neutral wording;
- live-local DataHub versus strict local adapter wording;
- OBSERVED/NOT_RUN/BLOCKED table;
- final 10-minute recording checklist.

Update stale claims only from fresh root evidence. Never infer actual Claude/Codex or actual-human participation from protocol tests or automated PTY approvals. Never say CDC, current traffic, authenticated reviewer, legal compliance, production SLA, or autonomous self-healing.

Make `docs/submission/UI_DEMO_RUNBOOK.md` the single canonical demo-day source. Patch current-facing claims and totals in `README.md`, `docs/submission/shot-script.md`, `docs/submission/devpost.md`, and `docs/submission/judge-checklist.md` only where fresh evidence requires it. Mark `docs/phase-3a/demo-runbook.md` and `docs/phase-3a/video-shot-list.md` as superseded by the canonical NYC Taxi runbook so their legacy fitness/in-process-injection story cannot be mistaken for the current cut. Keep `docs/phase-2c/demo-runbook.md` explicitly historical; do not rewrite it as the present demo.

Return one documentation commit and a word-count/timing estimate for narration.
```

### Agent 6 — final clean-run reviewer

```text
You are read-only and run last against the exact frozen SHA. Use a clean worktree/clone and write the verdict outside the repository.

Reproduce:
- locked install or locked environment verification on Python 3.11;
- default machine rehearsal output/evidence;
- presentation-mode rehearsal;
- one-command prepare/launch or safe reuse path;
- default watcher JSONL parsing and presentation rendering;
- UI/console focused tests and node syntax;
- exact 21-tool surface;
- browser HTTP/API health;
- 1280x720 presenter fit if browser tooling exists;
- internal links and secret/private-path/raw-data scan;
- documentation commands against actual --help.

Return DEMO_READY only if every mandatory path you mark PASS was directly reproduced on this SHA. Keep actual Claude/Codex, actual-human, live DataHub, public video, and hosted URL as NOT_RUN unless you directly observed them. Include exact commands, exit codes, totals, artifacts, and blockers.
```

---

## 12. Required focused verification

Use the repository's exact test discovery conventions. At minimum, adapt and run the following gates; if module names change, record the actual commands.

```shell
uv run --locked python -m unittest tests.integration.test_taxi_cli -v
uv run --locked python -m unittest tests.integration.test_north_star_console -v
uv run --locked python -m unittest tests.integration.test_repair_event_contract -v
uv run --locked python -m unittest \
  tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_complete_22_step_fixture_rehearsal_and_fresh_process \
  tests.integration.test_north_star_vertical_slice.NorthStarVerticalSliceTest.test_outer_finally_restores_after_failure -v
uv run --locked python -m unittest tests.unit.test_video_ready_api -v
uv run --locked python -m unittest tests.unit.test_demo_presenter -v
uv run --locked python -m unittest tests.unit.test_demo_runner -v
node --check src/reglineage/agent/static/app.js
if command -v ruff >/dev/null 2>&1; then ruff check src tests; else echo "SKIP: ruff is not installed by the locked environment"; fi
git diff --check
```

Ruff is not part of the current locked environment. Its absence is not a release failure. Do not spend the two-hour sprint adding an unlocked tool or changing dependency metadata; run Ruff only when it is already available, unless the repository deliberately adopts it as a locked development dependency in a separately justified change.

Also run:

1. the canonical 22-step rehearsal in default mode;
2. the same rehearsal in presentation mode;
3. proof that the presenter observes the same canonical step objects and is excluded from evidence hashing. Compare one frozen-clock deterministic fixture with presenter on/off, or compare normalized semantic evidence after removing only explicitly enumerated volatile wall-clock fields; do not demand byte equality across unrelated wall-clock runs;
4. watcher success, bounded timeout, prechanged baseline, irrelevant change, undurable delivery, and separate-process injection tests;
5. the exact MCP tool-count/security check;
6. the console approval/rejection/stale/foreign/unconfigured/readback cases;
7. a local HTTP smoke:

   ```text
   GET /
   GET /api/system/status
   GET /api/north-star/console
   ```

8. presenter view at 1280×720 and 1440×900;
9. no-color presentation output;
10. Ctrl-C cleanup, server-child reaping, verified restoration, completed evidence persistence, and final exit `130` from inside the pre-restoration browser pause;
11. proof that default/non-demo rehearsal never pauses or launches a server;
12. proof that the browser callback uses the exact open rehearsal service/clock identity and does not reopen an incompatible root;
13. readiness failure when `datahub.sqlite` is missing or durable state contradicts the stage/run identity;
14. a dedicated demo readiness/preflight result that exits `0`; do not treat the deliberate `--max-polls 1` watcher timeout exit `3` as ready;
15. a fresh evidence-artifact comparison. Regenerate a committed artifact only through the canonical generator and only if the final semantics intentionally require it; otherwise label the older committed artifact historical and point the runbook at the fresh run artifact.

Before final handoff, run the existing full locked suites if time permits:

```text
tests/unit
tests/capability
tests/replay
tests/monitoring
tests/mcp_runtime
tests/integration
tests/e2e
```

Do not publish stale historical totals. Report the exact current total. Skips must remain explicit and justified.

### Regression rejection conditions

Reject the candidate immediately if any of these occurs:

- default watcher stdout is no longer JSONL;
- a subprocess test can no longer parse expected JSON;
- the MCP surface is no longer exactly 21 tools;
- browser JavaScript decides authorization or activation;
- an approval action also runs repair/publication;
- a demo runner deletes or overwrites an unknown directory;
- presentation mode changes evidence hashes;
- the demo browser reopens the rehearsal root with a conflicting clock identity;
- the demo server or fresh-client child survives timeout, error, Ctrl-C, or restoration;
- ANSI escapes appear in JSON or redirected output;
- the UI labels polling CDC or historical data current;
- strict-local adapter evidence is labeled live DataHub or shown as if it populated the DataHub web UI;
- injected “after” state is actually the post-finally restored `ALLOW_RAW` snapshot;
- `overall-v1` appears suspended with `zone-v1`;
- the fixed restriction is labeled `REVOKED`;
- borough-v2 appears active before verified readback;
- actual Claude/Codex or actual-human claims are inferred rather than observed;
- a token, `.env`, raw row, identifier, private path, or reviewer override appears on screen or in a committed capture.

---

## 13. Canonical recording layout

Use three prepared surfaces. Do not improvise window management while recording.

### Surface A — primary terminal

- 110–130 columns;
- 30–36 rows;
- large readable font;
- runs the rehearsal in presentation mode or the actual MCP client;
- no shell prompt containing a personal full path;
- no tokens/environment dumps;
- light or dark terminal theme with WCAG-readable status colors.

### Surface B — watcher/operator terminal

- shows bounded watcher readiness only when a distinct watcher process is actually running and captured;
- in the canonical one-process rehearsal, labels these lines as presenter/history output and never implies a second live watcher or injector process;
- separately shows fixed injection or approval only if those actions are actually being captured, and distinguishes the `INJECT GOVERNANCE ...` mutation confirmation from repair/publication approval;
- uses short presentation output on camera;
- full JSON/evidence remains available off-camera;
- restoration command is ready before mutation.

### Surface C — browser

- `http://127.0.0.1:8000/?demo=1`;
- 1280×720 or 1440×900 capture;
- begins on Session, moves to Change for the red-stop beat, Repair for human/database gates, Evidence for DataHub readback;
- DataHub itself appears for one short graph/readback clip only if live local DataHub is actually configured and safe to show.

Record a short clean clip of each beat and edit them together. Do not attempt a risky single uncut take unless the full sequence has already passed twice.

---

## 14. Target 2:40 video script

Agent 5 must revise command names and exact values from the final implementation, but preserve this story and timing. Rehearse toward **2:38–2:40** and hard-stop the final edit at **2:45** so action holds and transitions do not push the upload near three minutes.

| Time | Screen and action | Word-for-word narration | Transition cue |
|---|---|---|---|
| 0:00–0:10 | Title over primary terminal header. | “AI agents keep working with yesterday’s permissions. RegLineage turns DataHub governance and lineage into revocable, scoped capabilities.” | Cut when the replay verification line appears. |
| 0:10–0:26 | Terminal steps 1–2: checksum/count and 21 tools. | “This registered analysis replays 2.96 million checksum-bound January 2024 taxi trips. Its MCP surface exposes versioned tools only—no arbitrary SQL.” | Cut on `21 registered tools`. |
| 0:26–0:42 | Session browser or terminal steps 3–7. | “The zone analysis receives an exact plan approval, runs behind a scoped lease, seals its result, and passes a separate result approval before aggregate-only release.” | Move to watcher/presenter output when the result appears. |
| 0:42–0:59 | Separate watcher/injector only if actually captured; otherwise rehearsal step 8 with explicit label. | “A deliberate governance change now restricts PULocationID to borough use. Bounded complete-snapshot polling observes and durably binds the injected event.” | Cut when the observer reports the event ID. |
| 0:59–1:17 | Browser Change view—the red-stop centerpiece. | “Event acceptance puts only zone-v1 into revalidation. Exact repair confirmation suspends it, while overall-v1 remains active. Claude or Codex is not globally shut down.” | Hold the red/green comparison for two seconds, then move to Repair. |
| 1:17–1:35 | Repair view and exact proposal hashes. | “The fixed borough repair binds the exact event, snapshots, reviewed DDL, tests, and hashes. It cannot mutate anything before separate repair approval.” | Open the gate only if that decision is genuinely part of this run. |
| 1:35–1:52 | Quarantined candidate and publication gate. | “After approval, the physical candidate validates but stays quarantined. Database success is not enough: a different approval must authorize publication.” | Cut on `QUARANTINED`, then show Evidence. |
| 1:52–2:12 | Evidence view. Add a DataHub web-UI clip only if a separate live-local path was directly run. | “This deterministic run constructs, persists, and freshly verifies the exact DataHub-native graph, field lineage, ContextPatch, and decisions in its strict local semantic adapter. A mismatch keeps the replacement inactive.” | Cut when readback becomes `VERIFIED`. |
| 2:12–2:32 | Terminal steps 17–22 and final browser state. | “Only after verified readback does borough-v2 activate and zone-v1 become superseded. A fresh client-neutral STDIO process inherits the correction with new approvals—none are transferred.” | Cut on `borough-v2 ACTIVE · zone-v1 SUPERSEDED`. |
| 2:32–2:40 | Final wordmark and restoration receipt. | “Fix it once; every agent inherits the verified resolution. This is historical replay with polling—not current traffic, CDC, legal advice, or authenticated identity.” | End by 2:40. |

### Named-client substitution rule

If an actual approved Claude Code process and a genuinely fresh actual Codex process invoke the tools during the recorded run, Agent 5 may replace “client-neutral STDIO process” with the exact observed client names and versions. Otherwise, keep the client-neutral wording. Configuration listing, server discovery pending approval, or a protocol harness is not actual named-client use.

### Human-approval wording rule

Use “approved” only for plan, result, repair, or publication decisions. Typing `INJECT GOVERNANCE ...` confirms a deliberate governance mutation; it is not an approval. If Alex manually types an exact approval confirmation during the recorded run, say “Alex manually approved this exact binding.” If Alex types the injection confirmation, say “Alex manually confirmed the fixed injection.” Otherwise say “a separate process recorded the exact binding/confirmed the fixed mutation,” as applicable. Automated PTY entry proves process separation, not actual human participation or authenticated identity.

### DataHub wording rule

If the shot uses local DataHub GMS and direct fresh readback, say “live local DataHub.” If it uses the strict durable local adapter, say exactly that. Never collapse the two modes into one claim.

The canonical 22-step/full-row rehearsal is strict-local even when live-mode environment variables happen to exist. Do not show the DataHub web UI alongside that run and imply the rehearsal populated it. A live-DataHub clip needs its own directly observed, safely restored execution identity.

---

## 15. Operator runbook requirements

Create `docs/submission/UI_DEMO_RUNBOOK.md`. It must be executable by Alex without reading this whole orchestration file.

Required sections:

1. **What this demo proves** — five lines maximum.
2. **What it does not claim** — current traffic, CDC, compliance, auth, production SLA, self-healing.
3. **Prerequisites** — exact Python range `>=3.11,<3.12`, `uv`, disk/network needs, optional local DataHub.
4. **First-time preparation** — one command, expected duration, expected checksum/count output.
5. **Repeat demo** — one command and canonical URL.
6. **Preflight doctor** — exact commands and expected status.
7. **Capture lifecycle** — explain that the console is captured during the explicit post-step-22/pre-restoration pause, and that the post-exit runtime is restored and is not a substitute for current borough-v2 discovery.
8. **Window layout** — Surface A/B/C.
9. **Recording script** — the table above updated to final commands/copy.
10. **Manual boundaries** — exact terminal, prompt, phrase, expected output, abort behavior, restoration.
11. **If something fails** — cache missing, workdir nonempty, port occupied, watcher timeout, console unconfigured, clock/run mismatch, DataHub unavailable, browser stale, approval pending, interrupted mutation.
12. **Recovery and cleanup** — non-destructive commands only; exact governance restore when used.
13. **Capture safety** — secrets, raw identifiers/rows, private paths, suppressed values, reviewer overrides.
14. **Truth matrix** — every beat marked `OBSERVED`, `NOT_RUN`, or `BLOCKED` with evidence path.
15. **Final ten-minute checklist** — video duration, audio, font size, incognito/public URL if uploaded, final SHA.

Do not leave placeholders such as `<path>` in the final runbook without explaining exactly what Alex should replace them with. Prefer safe shell variables:

```shell
DEMO_CACHE="$(pwd)/var/demo-cache"
DEMO_RUN="$(mktemp -d "${TMPDIR:-/tmp}/reglineage-demo.XXXXXX")"
```

Use the repository's ignored `var/` tree for the reusable downloaded cache so a rehearsal does not leave roughly 50 MB of untracked demo artifacts in the source tree.

Do not reuse `$HOME`, `~`, or broad destructive targets. Do not tell Alex to delete a directory recursively as a recovery step.

---

## 16. Final acceptance matrix

Root tracks this matrix and does not silently drop rows.

| ID | Producer | Independent verifier | Final status |
|---|---|---|---|
| UI-01 browser polls local backend without overlap | Agent 1 | Agent 4/6 | `NOT_RUN` |
| UI-02 last-good-state and dialog safety | Agent 1 | Agent 4 | `NOT_RUN` |
| UI-03 red-stop selectivity is clear | Agent 1 | Agent 4/5 | `NOT_RUN` |
| UI-04 repair/readback gates are clear and truthful | Agent 1 | Agent 4/5 | `NOT_RUN` |
| UI-05 1280×720 and 1440×900 presenter fit | Agent 1 | Agent 4/6 | `NOT_RUN` |
| UI-06 keyboard/focus/reduced-motion behavior | Agent 1 | Agent 4 | `NOT_RUN` |
| UI-07 dynamic repair/publication copy and exact next action | Agent 1 | Agent 4/6 | `NOT_RUN` |
| UI-08 observed restriction and restored-current state are distinct | Agent 1 | Agent 4/6 | `NOT_RUN` |
| UI-09 mode/run/readiness projection is server-derived and coherent | Agent 1 | Agent 6 | `NOT_RUN` |
| TERM-01 22 actual steps render as completed | Agent 2/root | Agent 6 | `NOT_RUN` |
| TERM-02 presentation does not change canonical evidence | Agent 2/root | Agent 6 | `NOT_RUN` |
| TERM-03 default JSON/JSONL contracts remain exact | Root | Agent 6 | `NOT_RUN` |
| TERM-04 timeout/interruption exit codes remain exact | Root | Agent 6 | `NOT_RUN` |
| DEMO-01 one-command prepare/launch works | Agent 3/root | Agent 6 | `NOT_RUN` |
| DEMO-02 unsafe workdir reuse is refused | Agent 3 | Agent 6 | `NOT_RUN` |
| DEMO-03 Ctrl-C restores, persists completed evidence, and exits 130 | Agent 3 | Agent 6 | `NOT_RUN` |
| DEMO-04 browser runs before restoration on exact rehearsal identity | Agent 3/root | Agent 6 | `NOT_RUN` |
| DEMO-05 server/children stop before verified outer restoration | Agent 3/root | Agent 6 | `NOT_RUN` |
| REG-01 exact 21-tool surface preserved | Existing/root | Agent 6 | `NOT_RUN` |
| REG-02 22-step rehearsal remains green | Existing/root | Agent 6 | `NOT_RUN` |
| REG-03 focused tests and syntax checks pass | All writers | Root/6 | `NOT_RUN` |
| DOC-01 runbook commands match actual help/output | Agent 5 | Agent 6 | `NOT_RUN` |
| DOC-02 claims match same-SHA evidence | Agent 5 | Agent 6 | `NOT_RUN` |
| SAFE-01 no secrets/raw data/private paths in capture path | Root | Agent 6 | `NOT_RUN` |
| CLT-01 actual Claude invocation | Alex/optional | Agent 6 | `NOT_RUN` |
| CLT-02 fresh actual Codex invocation | Alex/optional | Agent 6 | `NOT_RUN` |
| APR-01 actual manual approval in recorded run | Alex/optional | Agent 6 | `NOT_RUN` |
| DH-01 live local DataHub clip/readback | Alex/optional | Agent 6 | `NOT_RUN` |
| VID-01 final public video under 3:00 | Alex | External/manual | `NOT_RUN` |

`CLT-*`, optional actual-human, live-DataHub, and public-video rows may remain `NOT_RUN` without blocking `DEMO_READY_WITH_TRUTHFUL_LIMITS`, provided the client-neutral/local deterministic path is fully working and labeled correctly. They may not be upgraded from nearby evidence.

---

## 17. Final root handoff to Alex

Return a concise handoff in this exact order:

1. `DEMO_READY`, `DEMO_READY_WITH_TRUTHFUL_LIMITS`, or `BLOCKED`.
2. Final local and public SHA, branch, and whether it is pushed.
3. One-sentence description of what changed.
4. Exact first-run command.
5. Exact repeat-demo command.
6. Exact browser URL.
7. Exact three-window layout.
8. Link/path to `docs/submission/UI_DEMO_RUNBOOK.md`.
9. Exact focused and full test totals, with skips.
10. Exact 22-step/evidence result and hash.
11. Exact 21-tool result.
12. Browser viewport/accessibility result.
13. Remaining `NOT_RUN` or `BLOCKED` truth rows.
14. The next single action Alex should take before recording.

Do not bury the run command in a long architecture explanation. Alex should be able to copy it immediately.

End with:

> Fix the incident once. Every agent inherits the verified resolution.

---

## 18. Final decision rule

Choose reliability and clarity over breadth.

If time becomes tight, cut in this order:

1. optional animation;
2. extra mobile polish beyond preserving current responsive behavior;
3. actual named-client capture attempts;
4. optional live-DataHub browser clip;
5. additional documentation beyond the single operator runbook and the minimum current-facing truth/legacy-label cleanup listed for Agent 5.

Never cut:

- default machine-output compatibility;
- the canonical rehearsal/evidence path;
- the one-command demo path;
- the red-stop selectivity story;
- exact approval/readback truth;
- viewport legibility;
- focused tests;
- recovery instructions;
- honest `NOT_RUN` labels.

The two-hour goal is not a new product. It is a polished, truthful, runnable presentation of the strong product already in the repository.
