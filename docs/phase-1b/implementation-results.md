# Phase 1B implementation results

## Decision

`PHASE_1B_COMPLETE`

Phase 1A remains intact. Phase 1B adds deterministic retry, CLI human review, SQLite
workflow persistence, append-only audit events, a publication gate, and gated Context
Document publication. No LLM, LangGraph, Kafka, FastAPI, or PostgreSQL was introduced.

## Workflow

```text
Deliberately flawed draft
→ unified validation fails (PAGE_MISMATCH, EDGE_NOT_FOUND, SHORTCUT_INFERRED)
→ one bounded retry repairs citation page 11 and the two-hop DataHub path
→ machine validation passes
→ review package frozen and hashed
→ CLI human approval bound to analysis hash
→ publication gate
→ Context Document publish + read-back
→ idempotent replay / conflict rejection
```

`MACHINE_VALIDATED` means only that technical checks passed. It is not a legal determination.

## CLI

```shell
uv run python -m reglineage analyze
uv run python -m reglineage show-review <analysis_id>
uv run python -m reglineage approve <analysis_id> --rationale "..."
uv run python -m reglineage reject <analysis_id> --rationale "..."
uv run python -m reglineage request-changes <analysis_id> --rationale "..."
uv run python -m reglineage publish <analysis_id>
uv run python -m reglineage show-analysis <analysis_id>
uv run python -m reglineage show-audit <analysis_id>
```

Synthetic reviewer identity: `reglineage_probe_reviewer`.

SQLite default path: `var/reglineage_workflow.db`.

## Tests

```shell
uv sync --locked
uv run python -m unittest discover -s tests/unit -v
uv run python -m unittest discover -s tests/capability -v
uv run python -m unittest discover -s tests/e2e -v
REGLINEAGE_TEST_CLEANUP=0 \
  uv run python -m unittest discover -s tests/integration -v
```

Verified results:

- Unit: 33 passed
- Capability: 4 passed
- End-to-end: 1 passed
- Live DataHub integration: 4 passed
- Total: 42 passed

## Remaining limitations

- Local DataHub authentication remains disabled.
- High-level `datahub.sdk` Document APIs remain experimental and isolated in
  `sdk_gateway.py`.
- MLModel remains context-only; no Dataset-to-MLModel lineage is asserted.
- The checked-in PDF still replaces live legislative retrieval.
- Evaluation findings remain `PENDING_COUNSEL_REVIEW`.
- No LLM, LangGraph, MCP, or Analytics Agent integration yet.

These limitations do not block the synthetic Phase 1B demonstration. Phase 2 may begin
only after an explicit decision to add orchestration or model-assisted drafting.
