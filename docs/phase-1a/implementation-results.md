# Phase 1A implementation results

## Decision

`PHASE_1A_COMPLETE_WITH_FALLBACKS`

The deterministic spine is executable and tested. Human review, retry orchestration, persistence,
and publication remain intentionally absent.

## Source and evidence

- Source SHA-256:
  `bc9c39b2b0d70abbeda23fa5c3edeee21024612ccbbccb8532821699a1bd8ec7`
- Page count: 16.
- Effective date: January 1, 2026.
- Evidence ID: `cppa_7613_b_1_page_11`.
- Stored page: 11.
- Section: `11 CCR § 7613(b)(1)`.
- Extraction method: `pypdf.extract_text.normalized_lines/1`.
- Extractor: `pypdf/6.14.2`.
- Page-relative normalized offsets: 379 through 2224.
- Quote SHA-256:
  `4d8e02bdcb559c083cc24fb18e89ea602c1b1b99bd0b010124adecfada50cc20`.

The span includes paragraph (1), qualifications (A) and (B), the deletion definition in (C), and
the archive/backup qualification in (C)(i). No August 1, 2026 date is represented.

## Fixed obligation

- ID: `cppa_7613_b_1_deletion_scope`.
- Jurisdiction: `US-CA`.
- Effective date: January 1, 2026.
- Modality: `must`.
- Evidence: `cppa_7613_b_1_page_11`.
- Three qualification references are mandatory.

No model or generalized legal parser creates this record.

## Seeded DataHub graph

Assets:

- `reglineage_probe_customer_events` Dataset.
- `reglineage_probe_retention` DataFlow.
- `reglineage_probe_delete_customer_records` DataJob.
- `reglineage_probe_customer_features` Dataset.
- `reglineage_probe_customer_retention` Dashboard.
- `reglineage_probe_inference_model` MLModel as context only.

Verified relationships:

```text
customer_events
→ delete_customer_records
→ customer_features
→ customer_retention_dashboard
```

The DataJob's DataFlow membership is also read back. No Dataset-to-MLModel edge is created.

## Live candidate matching

- `customer_events`: `MATCHED_DIRECT`.
- `delete_customer_records`: `MATCHED_DIRECT`.
- `customer_features`: `MATCHED_DOWNSTREAM`.
- `customer_retention_dashboard`: `UNKNOWN_REQUIRES_REVIEW` because data possession is unknown.
- `northstar_inference_model`: `CONTEXT_ONLY`; no lineage is asserted.

Each result carries deterministic rule hits. Unknown values are preserved as unresolved dimensions,
not converted to false.

## Validation results

- Exact citation: pass.
- Wrong page 10: fail with `PAGE_MISMATCH`.
- Modified quote: fail with `QUOTE_MISMATCH` and `OFFSET_TEXT_MISMATCH`.
- Exact two-hop DataHub path: pass with `VERIFIED` coverage.
- Direct Dataset shortcut: fail with `EDGE_NOT_FOUND` and `SHORTCUT_INFERRED`.
- Fabricated customer-events → MLModel shortcut: fail with `UNKNOWN_COVERAGE`.

## Tests

- Unit: 21 passed.
- Phase 0 contract: 4 passed.
- Live DataHub integration: 3 passed.
- Total: 28 passed.
- IDE lints: none.

Commands:

```shell
uv sync --locked
uv run python -m unittest discover -s tests/unit -v
uv run python -m unittest discover -s tests/capability -v
REGLINEAGE_TEST_CLEANUP=0 \
  uv run python -m unittest discover -s tests/integration -v
```

Seed and inspect:

```shell
uv run python scripts/seed_demo_graph.py seed
uv run python scripts/inspect_demo_context.py
```

Optional reversible cleanup:

```shell
uv run python scripts/seed_demo_graph.py cleanup
```

## Remaining fallbacks and blockers

- DataHub metadata-service authentication is disabled in the local quickstart.
- High-level `datahub.sdk` APIs are experimental but isolated behind `DataHubGateway`.
- The demo uses a checked-in PDF rather than live retrieval.
- MLModel remains context-only.
- Dashboard remains review scope rather than a direct data impact.
- No production concurrency, approval, or publication behavior exists yet.

These do not block a synthetic Phase 1B focused on deterministic retry and review preparation.
