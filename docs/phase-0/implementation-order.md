# Dependency-ordered vertical-slice plan

Do not begin connector or LangGraph work until step 12 passes.

## 0. Pin the implementation environment

- Inputs: server `v1.5.0.6`, client probe results, available `uv`.
- Output: minimal isolated Python 3.11 environment and pinned DataHub client.
- Dependencies: none.
- Test: print interpreter/client versions and pass a GMS connection check.
- Complexity: `S`.
- Demo: required.
- Fallback: continue the prototype on Python 3.13 with the verified warning recorded.

## 1. Promote the synthetic graph seed

- Inputs: `scripts/probes/datahub_capability_probe.py` and frozen URNs.
- Output: idempotent seed/read/cleanup command for the exact demo graph.
- Dependencies: step 0 and local DataHub.
- Test: AC-05, AC-14, AC-18, AC-19.
- Complexity: `S`.
- Demo: required.
- Fallback: seed only Dataset, DataJob, output Dataset, dashboard, and Document.

## 2. Immutable source manifest and hashing

- Inputs: official PDF, Policy C Markdown/PDF, recorded source URI.
- Output: canonical local source records with IDs, versions, hashes, media type, dates, and paths.
- Dependencies: step 0.
- Test: AC-01 and AC-03.
- Complexity: `S`.
- Demo: required.
- Fallback: checked-in manifest JSON; no live retrieval.

## 3. Exact evidence-span extraction

- Inputs: stored PDF and Policy C.
- Output: reproducible page-11 regulatory span and Policy C lines 22–29 with quote hashes.
- Dependencies: step 2.
- Test: AC-02.
- Complexity: `M`.
- Demo: required.
- Fallback: deterministic page/section/exact-quote matching without OCR or PDF bounding boxes.

## 4. Typed records

- Inputs: source records and evidence spans.
- Output: standard-library dataclasses or small Pydantic models for obligation, impact, validation,
  analysis snapshot, and review decision.
- Dependencies: steps 2–3.
- Test: canonical serialization and stable hash tests.
- Complexity: `S`.
- Demo: required.
- Fallback: frozen dataclasses and canonical JSON.

## 5. Deterministic candidate matching

- Inputs: one obligation and DataHub metadata snapshot.
- Output: candidates with explicit rule-hit and exclusion reasons.
- Dependencies: steps 1 and 4.
- Test: AC-04.
- Complexity: `M`.
- Demo: required.
- Fallback: configured rule set for the two known Dataset URNs; no embeddings.

## 6. Lineage retrieval and path validation

- Inputs: candidate URNs and DataHub adapter.
- Output: exact ordered paths and edge-validation results.
- Dependencies: steps 1 and 5.
- Test: AC-05 and AC-07.
- Complexity: `M`.
- Demo: required.
- Fallback: none for accepted impact paths; missing lineage must remain unresolved.

## 7. Citation validation

- Inputs: generated citation and pinned evidence span.
- Output: exact quote, source, version, hash, page, and section validation.
- Dependencies: steps 3–4.
- Test: AC-06.
- Complexity: `S`.
- Demo: required.
- Fallback: exact normalized string match on the frozen span.

## 8. Deliberate failure and bounded retry

- Inputs: wrong page, shortcut path, validator results.
- Output: one retry record and repaired citation/path.
- Dependencies: steps 6–7.
- Test: AC-08.
- Complexity: `M`.
- Demo: required.
- Fallback: deterministic retry function keyed by failure reason; no agent loop.

## 9. Human-review CLI

- Inputs: immutable review package and unresolved MLModel question.
- Output: approve, reject, or request-change decision bound to hashes.
- Dependencies: steps 4 and 8.
- Test: AC-09 and AC-10.
- Complexity: `M`.
- Demo: required.
- Fallback: signed or hash-bound review JSON fixture for automated tests.

## 10. Publication gate and local audit

- Inputs: validated snapshot and review decision.
- Output: deterministic allow/deny decision, idempotency key, and append-only audit events.
- Dependencies: step 9.
- Test: AC-11, AC-13, and AC-15.
- Complexity: `M`.
- Demo: required.
- Fallback: SQLite transaction plus immutable publication-attempt record.

## 11. Context Document publication

- Inputs: approved snapshot and affected Dataset URNs.
- Output: one Context Document, related assets, read-back fingerprint, and publication receipt.
- Dependencies: steps 1 and 10.
- Test: AC-12 and AC-14.
- Complexity: `M`.
- Demo: required.
- Fallback: immutable external JSON/Markdown artifact with affected URNs; do not claim DataHub
  publication if this fallback is used.

## 12. End-to-end demonstration test

- Inputs: frozen corpus, seed graph, failure fixture, reviewer action.
- Output: reproducible three-minute run and machine-readable result.
- Dependencies: steps 1–11.
- Test: AC-01 through AC-16 and AC-20.
- Complexity: `L`.
- Demo: required.
- Fallback: omit Policy A/B and execute only the Policy C case.

## 13. Prompt-injection and correction fixtures

- Inputs: synthetic untrusted passage and reviewed MLModel correction.
- Output: security test plus one improved second run.
- Dependencies: step 12.
- Test: AC-16 and correction-use audit assertion.
- Complexity: `M`.
- Demo: prompt injection required; correction reuse optional.
- Fallback: keep correction schema and defer second-run behavior.

## 14. LangGraph orchestration

- Inputs: already passing pure functions and state transitions.
- Output: equivalent graph orchestration with no changed invariants.
- Dependencies: steps 12–13.
- Test: parity with the plain-runner end-to-end result.
- Complexity: `M`.
- Demo: optional.
- Fallback: retain the deterministic Python runner.

## 15. Connector extraction

- Inputs: proven local ingestion and publication adapters.
- Output: one reusable configured CPPA publication ingestion source.
- Dependencies: all core vertical-slice tests.
- Test: idempotent source ingest with synthetic fixture and official-file resolution.
- Complexity: `L`.
- Demo: optional.
- Fallback: documented ingestion script using supported SDK calls.
