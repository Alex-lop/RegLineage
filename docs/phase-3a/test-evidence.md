# Current automated evidence matrix

| Contract | Evidence |
|---|---|
| Empty/malformed/inactive/expired/wrong-scope policy fails closed | `tests/unit/test_policy_contract.py` and exact application regression |
| Shared workflow cannot omit policy resolution | required `AnalyticsWorkflowService.evaluate(policy_resolution=...)` boundary |
| Live mode requires external DuckDB and has no fixture fallback | `tests/unit/test_source_gateway.py` |
| Exact tables, columns, types, DataHub metadata, and plan fields | source-gateway failure matrix |
| Week-two-only rows/SQL, two permission exclusions, one suppressed cohort | source test plus deterministic rehearsal |
| Metadata drift invalidates before the source gateway boundary | gateway-call regression and session drift tests |
| Failed Execute persists invalidation and backend-derived zero gateway telemetry; refresh returns both | API persistence/no-call regression plus browser source assertion in `tests/unit/test_video_ready_api.py` |
| Newly approved execution crosses the gateway and records nonzero telemetry | positive source-gateway observation regression |
| Insight Brief math and disclosure boundary | exact 78.3%/20.0%/+58.3-point/3.9× assertions, multifactor/noncausal recommendation copy, plus no overall total or suppressed dimensions/size |
| Separate plan/result reviewer enforcement | analytics lifecycle unit tests |
| Actual Flow, Job, Dataset, Document, inlets/outlet, schema, dataset and field lineage | publication/readback tests |
| Receipt verifies the published graph and persisted execution-time source-anchor hash without claiming a current source-table reread | receipt claim/copy regression and failure matrix in `test_agent_phase3a.py` |
| Policy bodies/raw rows/identifiers/biometrics/paths/secrets do not escape | egress, API, publication, and artifact leakage tests |
| Canonical Skill and install mirror cannot drift | recursive byte-equality capability test |
| External-source judge story and committed examples remain deterministic | `scripts/rehearse_phase3a_demo.py` normal comparison mode |
| Container starts on port 8000 and reports system status | default GitHub Actions Docker smoke |

Run the offline acceptance set:

```shell
uv sync --locked
uv run python -m unittest discover -s tests/unit
uv run python -m unittest discover -s tests/capability
uv run python -m unittest discover -s tests/e2e
uv run python scripts/rehearse_phase3a_demo.py
```

Run live evidence only with explicit disposable-probe mutation authority:

```shell
uv run python scripts/rehearse_phase3a_demo.py --mode live
```

The offline rehearsal reports `LOCAL_DETERMINISTIC`. Automated live loopback integration, strict SDK readback, exact aspect restoration, and Docker smoke have passed; those checks are not a recorded browser proof. The real external-mutation browser screenshot and video are **pending**, and no capture artifact is currently committed. A hackathon `GO` still requires those inspected, secret-free artifacts, all acceptance commands passing on the exact clean public submission commit, green remote CI, and verified project/video/repository links. The hosted walkthrough remains explicitly synthetic; it is not live DataHub proof.

## Latest hardening run — 2026-08-06

- Locked sync: pass.
- Unit: 207 passed.
- Capability: 14 passed, including public-copy and receipt regressions.
- End-to-end: 3 passed.
- Deterministic external-DuckDB rehearsal: pass; six byte-exact artifacts.
- Video-readiness API and static-browser contract: 5 passed.
- Frontend JavaScript syntax check: pass.
- Canonical and mirrored DataHub Skill validation: pass.
- Docker build, `/api/system/status`, and packaged-frontend smoke: pass.
- Live loopback DataHub rehearsal and live Phase 2C integration were not rerun in this hardening pass; their prior successful evidence remains historical, not a current browser capture.
- Real application invalidation screenshot/video: pending because no controllable browser session was available; no artifact was fabricated or claimed.
