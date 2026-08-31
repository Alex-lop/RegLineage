<p align="center">
  <img src="docs/images/Horizontal_profile_baby_blue_transparent.png" alt="RegLineage" width="420"/>
</p>

<h1 align="center">RegLineage</h1>

<p align="center">
  <a href="https://github.com/Alex-lop/RegLineage/actions/workflows/tests.yml"><img src="https://github.com/Alex-lop/RegLineage/actions/workflows/tests.yml/badge.svg" alt="unit / capability / e2e test status"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue.svg" alt="Apache-2.0 license"/></a>
</p>

RegLineage puts a governed boundary between your coding agents and your data: a narrow, expiring, hash-bound lease per registered analysis, a value-level screen on every model-bound and browser-bound payload, and — when governance changes — suspension of exactly the capability that intersects the change, while the rest keeps running. No tool it exposes takes arbitrary SQL or a generic mutation, no client can approve its own work, and a screened payload is refused whole — never quietly redacted — when one of its values matches an identifier shape the screen knows (email address, US Social Security number, US phone number, `hmac-sha256:` join token) or when its key or field path is one the MCP screen or the approved plan denies. The agent requests; a human outside the agent authorizes.

## Install and watch it block something

Python 3.11 and [uv](https://docs.astral.sh/uv/).

```shell
git clone https://github.com/Alex-lop/RegLineage && cd RegLineage
uv sync --frozen
uv run --frozen python - <<'PY'
from reglineage.agent.egress import EgressBoundary, EgressViolation, screen
from reglineage.analytics.models import Capability

boundary = EgressBoundary.closed(Capability.MODEL_CONTEXT)
screen({"summary": "412 members churned in week two"}, boundary)
print("released: aggregate summary")
try:
    screen({"summary": "412 churned", "contact": "dana@example.com"}, boundary)
except EgressViolation as violation:
    print(f"blocked:  {violation}")
PY
```

```text
released: aggregate summary
blocked:  RAW_IDENTIFIER_NOT_RELEASABLE at payload.contact: a direct identifier was assembled
```

Observed 2026-08-31 on this branch, macOS, Python 3.11.15. Nothing is redacted: a payload that assembled a value it may not release is refused whole, so the mistake stays visible instead of being quietly cleaned up.

The egress firewall and the MCP response screening in this repository are released standalone as [egresswall](https://github.com/Alex-lop/egresswall) (source release v0.1.0).

## What it does

| Capability | Command or API | Test that proves it |
|---|---|---|
| Refuse a model-bound or browser-bound payload whose value matches an identifier shape (email, US SSN, US phone, `hmac-sha256:` join token) or whose field path the approved plan denies | `reglineage.agent.egress.screen` | [tests/unit/test_egress.py](tests/unit/test_egress.py), [tests/unit/test_egress_api.py](tests/unit/test_egress_api.py) |
| Screen every MCP tool response recursively: 22 forbidden keys, `*_token` and substring rules, email / SSN / phone / join-token patterns, at any nesting depth | `reglineage.mcp_runtime.server` | [tests/mcp_runtime/test_protocol.py](tests/mcp_runtime/test_protocol.py) |
| Serve 21 registered tools over JSON-RPC stdio using the standard library only, across 4 protocol versions; unknown or malformed arguments fail before the backend is reached | `uv run --frozen python -m reglineage mcp` (needs `REGLINEAGE_TAXI_STAGE_PATH` pointing at a provisioned taxi cache stage) | [tests/mcp_runtime/test_stdio.py](tests/mcp_runtime/test_stdio.py) |
| Hold data access in a hash-bound, expiring lease with six states; a governance change moves only the intersecting lease to `SUSPENDED` and leaves unrelated capabilities `ACTIVE` | `reglineage.runtime` | [tests/capability/test_capability_runtime.py](tests/capability/test_capability_runtime.py) |
| Require a separate human approval bound to the exact hash for each plan, result, repair and publication; expired leases, tampered hashes and stale approvals fail closed | `uv run --frozen python -m reglineage approve` / `... publish` | [tests/capability/test_capability_runtime.py](tests/capability/test_capability_runtime.py), [tests/e2e/test_phase1b_workflow.py](tests/e2e/test_phase1b_workflow.py) |
| Poll a governance catalog and compute exact field, tool and downstream-lineage impact; an unused-field or ownership-only change enforces nothing — proven against the in-memory catalog twin, since live GMS polling runs only in the tests that skip offline | `reglineage.monitoring` | [tests/monitoring/test_monitoring.py](tests/monitoring/test_monitoring.py) |
| Rebuild lease state, transition chain and audit chain from SQLite after a restart, and reject rows whose stored payload was tampered with | `reglineage.runtime.store` | [tests/capability/test_capability_runtime.py](tests/capability/test_capability_runtime.py) |
| Re-run the adversarial benchmark and require a matching functional hash across two runs | [scripts/benchmark_north_star.py](scripts/benchmark_north_star.py) | [tests/integration/test_north_star_benchmark.py](tests/integration/test_north_star_benchmark.py) |

## What it does not do

- **No regulatory-text extraction.** [src/reglineage/ingestion/pdf_evidence.py](src/reglineage/ingestion/pdf_evidence.py) is 70 lines that locate one section on one page of one hash-pinned PDF between two literal markers. There is no obligation extractor and no document pipeline.
- **No authentication anywhere.** Client and reviewer names are attribution, not authenticated identity; the server says so in its own instructions.
- **Nothing is deployed and no second user has run it.** CI builds the image and health-checks the container; there is no hosted service.
- **The taxi path replays committed historical files.** It is not current traffic, complete-snapshot polling is not CDC, and the governance change in the rehearsal is deliberately injected.
- **The reviewed draft is a seeded-defect fixture and the compiler emits one fixed query.** [src/reglineage/workflow/draft.py](src/reglineage/workflow/draft.py) builds a deliberately flawed draft for the approval path to catch, and [src/reglineage/analytics/compiler.py](src/reglineage/analytics/compiler.py) returns one hardcoded SQL statement for the single registered fitness analysis. Neither is generated: the draft is deterministic code with the defects written in, and the SQL is a constant.
- **No named client has been driven end to end.** The repaired-client evidence is client-neutral STDIO protocol testing; actual Claude Code and Codex tool invocation is `NOT_RUN`. [examples/mcp_runtime](examples/mcp_runtime/) holds setup examples, not evidence.
- **The egress screen matches shapes and names, not meaning.** It knows four value patterns (email address, US Social Security number, US phone number, `hmac-sha256:` join token), the field paths the approved plan denies, and — at the MCP boundary — 22 literal key names plus `*_token` and four substring rules. A person's name, a postal address, a passport or account number, or a secret under a key it does not list is released. It is wired into MCP tool and resource responses and the web response middleware; CLI output (`show-audit`, `show-analysis`, the taxi commands) prints unscreened.
- **Twelve tests skip offline.** They need a live DataHub GMS or an opt-in provider key.
- **No legal claim.** RegLineage does not claim legal compliance, legal advice, current traffic, production CDC, autonomous approval, or self-healing.
- **The legacy fitness path is a fixture.** It turns one registered California retention question into an Insight Brief under a current governed use contract. RegLineage owns the registered template, its applicable-context check is bounded to the registered demo corpus, and its separately configured optional model returns only typed navigation directives that deterministic code validates — it cannot authorize, access rows, approve, execute, publish, or mutate.

## Where it fits

You already run agents against internal data, and the control you have is a credential plus a prompt. RegLineage replaces that with a lease you can revoke, one approval per action, and one screened boundary that code enforces rather than prose. It is local-first: SQLite holds the durable state, the governance side binds to DataHub, and every external boundary is a `Protocol` with an in-memory twin — which is why the suite runs offline on a laptop apart from the twelve live-integration tests.

## Evidence

Reproduced 2026-08-31 on this branch (macOS, Python 3.11.15, `acryl-datahub` 1.5.0.6). CI runs the `unit`, `capability` and `e2e` suites only; rows marked *local only* are not behind the badge:

| Check | How | Result |
|---|---|---|
| Offline test suites | `uv run --frozen python -m unittest discover -s tests/<suite>` over `unit`, `capability`, `e2e`, `mcp_runtime`, `monitoring`, `replay`, `integration` | 426 tests, 414 pass, 12 skipped (live DataHub / opt-in provider); CI runs 273 of them — `mcp_runtime`, `monitoring`, `replay` and `integration` are *local only* |
| Adversarial benchmark, run twice (*local only*) | [scripts/benchmark_north_star.py](scripts/benchmark_north_star.py) | claim gate **PASS**: 24 fault cases, 30 event-to-enforcement runs, 5/5 complete repairs, 12/12 release targets at 0 violations, functional hash identical across both runs — the digest folds in the commit under test, so it differs at every commit and is not pasted here |
| Publication readback | same benchmark run | 13 entities, 5 memberships, 11 dataset-lineage edges, 20 field-lineage mappings and 5 Context Documents; manifest equals fresh readback |

Raw and detailed: [benchmark JSON](evidence/north-star/agent-06-benchmark.json) and [generated benchmark report](docs/benchmark/north-star-benchmark.md) (both committed from an earlier candidate commit; the counts above were re-run on this branch), [22-step rehearsal evidence](evidence/north-star/agent-05-rehearsal.json), [test evidence](docs/phase-3a/test-evidence.md), [architecture and trust boundaries](docs/phase-3a/architecture.md), [UI demo runbook](docs/submission/UI_DEMO_RUNBOOK.md).

## License

Apache-2.0 — see [LICENSE](LICENSE). Technical review and synthetic analytics only; not legal advice.
