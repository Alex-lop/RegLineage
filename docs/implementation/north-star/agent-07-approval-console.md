# Agent 7 — Minimal Approval and Evidence Console

- North-Star contract blob: `672d24306b1ab8e6d3bdee7c972f591ca7776094`
- Accepted Agent 6 dependency: `4b23328053c56681b1ad9bbe810759020c203931`
- Status: COMPLETE
- Alignment: ALIGNED

## Owned requirements

| ID | Obligation | Status | Implementation path | Evidence |
|---|---|---|---|---|
| SCOPE | Keep the browser optional and secondary to the terminal/MCP proof | PASS | `NorthStarConsole`; four static views | unconfigured state is explicit; no terminal action is duplicated |
| NS-09 | Preserve an exact separate human review boundary | PASS | `IntegrationStore.approve/reject`; `/api/north-star/decision` | subject-level mutual exclusion, self-decision denial, exact retry tests |
| NS-10 | Preserve safe egress, accessibility, responsive layout, and presenter mode | PASS | existing API egress middleware and static shell | focused API/static contracts plus all locked suites |
| NS-11 | Never activate after incomplete publication | PASS | server-derived `REPAIR_INCOMPLETE` | persisted failed receipt yields `replacement=null`; affected lease remains `SUSPENDED` |

## Implemented behavior

The existing visual shell now has four backend-driven views: Session, Change, Repair, and Evidence. `NorthStarConsole` projects the configured `TaxiSlice` runtime, integration records, monitoring event, fixed repair proposal, ContextPatch, publication receipts, capability audit, and current DataHub snapshot. It shows the five required capability labels, exact affected and unrelated lease states, before/after processing modes, deterministic blast radius, fixed borough candidate, validation and rollback plan, exact approval/event/policy hashes, graph counts, ContextPatch, audit events, and readback state.

The browser is labeled **Local demo approval gate** and **unauthenticated**. Its decision request carries the server-issued request ID/hash plus `approve|reject`, reviewer attribution, and rationale; it carries no subject or authorization hash. The server reloads that exact request and rejects stale, foreign, or superseded review bindings. Approval and rejection are append-only, canonical-hash-bound records. They bind the request ID and hash, subject ID and hash, reviewer, client attribution, rationale, channel, and time. A single `BEGIN IMMEDIATE` decision transaction validates the request, checks both subject-level decision identities, and inserts or replays exactly one outcome. Their subject-level identities prevent a new request idempotency key from reversing a decision. CLI approval remains `HUMAN_CLI`; browser decisions use `LOCAL_DEMO_BROWSER_UNAUTHENTICATED`.

A decision POST records only the decision. It never invokes repair, database mutation, DataHub publication, readback, lease issuance, or activation. The terminal/backend must resume the accepted lifecycle. Rejection leaves no approval for `TaxiSlice`, so the fixed repair remains paused and the affected lease remains suspended. A persisted failed or unverified publication receipt with no active borough replacement is projected as `REPAIR_INCOMPLETE`, with `replacement=null`.

When no existing staged runtime is configured, the server returns `UNCONFIGURED` and every live view is `NOT_AVAILABLE`. Agent 5 and Agent 6 artifact paths remain labeled `RECORDED_LOCAL_EVIDENCE`; they are never substituted as current console state.

No chat, SQL editor, analytics dashboard, governance-failure injection, fake authentication, new frontend framework, dependency, or client-side governance rule was added. JavaScript formats server results and chooses presentation controls only; authorization, capability state, repair state, publication validity, and replacement activation come from the backend response.

## Verification

| Command or test | Observed result | Evidence |
|---|---|---|
| `uv run --locked python -m unittest tests.integration.test_north_star_console -q` | PASS, 10/10 | exact approval/rejection, two-store race, stale/foreign POST, alternate request denial, selective suspension, terminal pause, incomplete readback, unconfigured fail-closed state, API/static invariants |
| legacy Agent/UI/submission modules | PASS, 27/27: video API 5, GuidedAgent 16, submission contract 6 | legacy backend behavior plus North-Star UI safety assertions; together with the console module, the focused four-module gate is 37/37 |
| `node --check src/reglineage/agent/static/app.js` | PASS | JavaScript syntax check |
| locked unit/capability/replay/monitoring/MCP/integration/e2e suites | PASS, 353 cases: 341 passed, 12 explicit provider/live skips | per-suite totals 207, 35, 26, 26, 14, 42, 3 |
| `uv run --locked python -m unittest tests.integration.test_north_star_benchmark -v` | PASS, 1/1 in 12.389s | reduced benchmark preserves the full contract and determinism |
| `ruff check` and `git diff --check` | PASS | touched Python files and complete diff |
| protected contract | PASS | blob remains `672d24306b1ab8e6d3bdee7c972f591ca7776094` |
| accepted evidence artifacts | PASS | Agent 5 SHA `d3511cd1…acf9`; Agent 6 raw SHA `431212ee…e25`; generated report SHA `c54bfcba…741` unchanged |

## Preserved foundations

All prior GuidedAgent APIs and deterministic fitness workflow services remain available and green. Existing terminal/MCP contracts, 21-method surface, exact staged repair lifecycle, strict DataHub publication/readback, capability runtime, safe egress middleware, and Agent 5/6 evidence were not weakened. Only obsolete static-copy assertions were changed; backend behavior assertions remain intact.

## Limitations

- The local browser reviewer is attribution only, not authenticated identity. DEMO-07 therefore remains `NOT_RUN` for actual/authenticated human participation.
- The in-app browser binding was unavailable in this environment. Automated visual browser inspection is `NOT_RUN`; runnable accessibility, responsive, reduced-motion, keyboard-tab, dialog-label, and 16:9 presenter contracts passed.
- Actual Claude/Codex use, shared named-client memory, public URLs, screenshots, and video remain conservatively `NOT_RUN` as recorded by Agent 6.
- The console does not run or resume a repair. Operators continue in the governed terminal after recording a decision.

## Handoff to Agent 8

Verify the exact decision channel, atomic mutual decision guards, exact GET/POST request binding, alternate-request denial, unconfigured response, `REPAIR_INCOMPLETE` projection, `replacement=null`, affected/unrelated lease states, absence of decision-side lifecycle calls, four-view keyboard behavior, preserved evidence hashes, full locked suite, and benchmark smoke. Treat visual browser automation as `NOT_RUN`, not PASS.

Final Agent 7 alignment verdict: **PASS / ALIGNED**, with unauthenticated actual-human review and visual browser automation explicitly not claimed.
