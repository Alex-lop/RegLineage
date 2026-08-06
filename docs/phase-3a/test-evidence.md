# Current automated evidence matrix

| Contract | Evidence |
|---|---|
| Empty/malformed/inactive/expired/wrong-scope policy fails closed | `tests/unit/test_policy_contract.py` and exact application regression |
| Shared workflow cannot omit policy resolution | required `AnalyticsWorkflowService.evaluate(policy_resolution=...)` boundary |
| Live mode requires external DuckDB and has no fixture fallback | `tests/unit/test_source_gateway.py` |
| Exact tables, columns, types, DataHub metadata, and plan fields | source-gateway failure matrix |
| Week-two-only rows/SQL, two permission exclusions, one suppressed cohort | source test plus deterministic rehearsal |
| Metadata drift invalidates before source load | rehearsal counting gateway and session drift tests |
| Failed Execute persists invalidation before source access and the browser refetches it | API persistence/no-load regression plus browser source assertion in `tests/unit/test_video_ready_api.py` |
| Insight Brief math and disclosure boundary | exact 78.3%/20.0%/+58.3-point/3.9×/~13 assertions in `tests/unit/test_video_ready_api.py`, plus no overall total or suppressed dimensions/size |
| Separate plan/result reviewer enforcement | analytics lifecycle unit tests |
| Actual Flow, Job, Dataset, Document, inlets/outlet, schema, dataset and field lineage | publication/readback tests |
| Missing entity/aspect and inconsistent policy/integrity anchors produce visible failed receipt | receipt failure matrix in `test_agent_phase3a.py` |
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

The offline rehearsal reports `LOCAL_DETERMINISTIC`. The live loopback rehearsal, strict SDK readback, exact aspect restoration, and Docker smoke have passed. A hackathon `GO` still requires a real browser screenshot showing an external DataHub-admin mutation refetched as `APPROVAL_INVALIDATED` with no source load, all acceptance commands passing on the exact clean public submission commit, green remote CI, and verified project/video/repository links. The hosted walkthrough remains explicitly synthetic; it is not a live DataHub proof.

## Latest local run — 2026-08-05

- Locked sync: pass.
- Unit: 207 passed.
- Capability: 12 passed.
- End-to-end: 3 passed.
- Deterministic external-DuckDB rehearsal: pass; six byte-exact artifacts.
- Live loopback DataHub rehearsal: pass; policy and email-governance aspects restored exactly.
- Live Phase 2C integration: 3 passed.
- Docker build and `/api/system/status` smoke on port 8000: pass.
- Real application invalidation screenshot: blocked because no browser backend was connected in the capture session; no image was fabricated.
