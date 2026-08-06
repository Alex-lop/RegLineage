# Five-agent synthesis

> **Historical research input:** this provisional five-persona synthesis informed Phase 0 and is not the current product or submission architecture. Current runtime/model boundaries are documented in the README and Phase 3A architecture.

## Narrow recommendation

RegLineage should be a backend-only regulatory-impact workflow for one California Privacy
Protection Agency source, one obligation from 11 CCR § 7613(b)(1), three synthetic policies, and a
small synthetic DataHub graph. It must produce evidence-backed potential impacts, visibly reject an
invalid citation and graph edge, retry, require human review, and publish only the approved result.

The smallest architecture is one Python modular monolith. DataHub remains the governed metadata,
ownership, terminology, lineage, and approved-context layer. Source bytes, evidence spans,
obligations, runs, drafts, validation attempts, approvals, and audit records remain external.

## Findings retained for Phase 0

- DataHub capabilities must be tested against the selected deployment and version.
- Native operational entities and lineage should remain native DataHub metadata.
- Legal instruments, obligations, evidence, applicability assessments, and run state are
  application-level concepts.
- Context Documents are the preferred approved-publication representation, with an external
  immutable artifact link as fallback.
- Structured Properties are suitable for small typed values, not evidence bodies or execution logs.
- The analysis agent must not receive DataHub mutation tools.
- DataHub Assertions are not legal-claim validators and Incidents are not ambiguity records.
- Analytics Agent provides reusable architectural patterns, not legal-impact functionality.
- Applicability is multi-dimensional and may remain `UNKNOWN` or `DISPUTED`.
- `MACHINE_VALIDATED` means technical validation only.
- Approval must bind the exact analysis, evidence, graph, and validator manifest hashes.
- A recorded lineage path proves technical dependency, not legal applicability.

## Evaluation narrowing

The safest primary case is the stored CPPA regulation at § 7613(b)(1) and synthetic Policy C:

- The regulation span includes deletion of consumer personal information, including described
  inferences, with qualifications that must remain attached.
- Policy C expressly excludes derived audience segments, scores, and modeled attributes.
- The expected comparison is a potential review issue, not a compliance determination.
- A feature dataset can be a supported downstream candidate.
- An ML model remains context-only unless a verified relationship and asset facts support more.

The existing answer key is marked `PENDING_COUNSEL_REVIEW`; it is not approved legal ground truth.

## Research disagreements resolved

- Current DataHub MCP documentation includes optional mutation tools, but RegLineage should use no
  agent-accessible mutation tools. A dedicated deterministic publisher is safer.
- Context Documents were documented but environment-sensitive; Phase 0 must verify create, update,
  read-back, and related-asset behavior.
- An earlier evaluation proposal used an Assertion URN for publication. That is rejected; use a
  Context Document or the documented external-artifact fallback.
- The corpus does not contain a prior official regulation version. The demo is ingestion of a newly
  effective instrument, not textual amendment detection.
- The stored source supports January 1, 2026. The corpus's August 1, 2026 operational-date claim
  requires another authoritative source and is excluded from the initial vertical slice.

## Research reports

The original reports remain available in the completed research conversation:

- DataHub capability verifier
- Regulatory model reviewer
- Backend architect
- Evaluation designer
- Security reviewer

Phase 0 independently verifies repository and deployment facts rather than assuming those reports
match the current environment.
