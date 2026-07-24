# Phase 0 architecture decisions

## ADR-001: DataHub reads

- Decision: use direct `DataHubClient` reads behind a narrow adapter.
- Verified evidence: entity, search, lineage, Document, and relationship reads worked locally.
- Rejected: MCP as the primary read path.
- Reason: MCP authentication is blocked and adds no required capability.
- Fallback: exact-URN reads through GraphQL/OpenAPI or low-level graph client.
- Revisit: when MCP authentication and tool inventory work in the target deployment.

## ADR-002: DataHub writes

- Decision: use a deterministic, non-LLM SDK publisher with a dedicated interface.
- Verified evidence: scratch upserts, lineage, Documents, and read-back worked.
- Rejected: LLM-accessible MCP mutation tools.
- Reason: publication must be an authorization and state-machine decision, not a model tool choice.
- Fallback: low-level Metadata Change Proposals or documented OpenAPI calls.
- Revisit: if the high-level experimental SDK changes or server/client versions are aligned.

## ADR-003: Approved analysis representation

- Decision: publish one native Context Document.
- Verified evidence: create, update, status, content, read-back, and related assets worked.
- Rejected: DataHub Assertion.
- Reason: Assertions are not regulatory claim records.
- Fallback: immutable local JSON/Markdown plus an approved external URL attached to assets.
- Revisit: if Context Documents are unavailable in the final hackathon environment.

## ADR-004: Related assets

- Decision: use `Document.relatedAssets` for supported affected assets.
- Verified evidence: both Dataset URNs were read from `documentInfo.relatedAssets`.
- Rejected: invented generic legal graph edges in DataHub.
- Reason: related assets have documented semantics and were tested.
- Fallback: affected-URN list in the external analysis record.
- Revisit: if custom relationship publication becomes necessary after the MVP.

## ADR-005: Policy storage

- Decision: retain source Policy C as a checked-in immutable file and optionally publish a stable
  governed summary Document.
- Verified evidence: Policy C has a reproducible Markdown hash and matching PDF.
- Rejected: using DataHub as raw document/object storage.
- Reason: original evidence belongs in local immutable storage.
- Fallback: no policy Document; store its ID/version/hash in the analysis.
- Revisit: after document permissions are testable.

## ADR-006: Evidence spans

- Decision: store exact source-version/page/section/quote/offset/hash records locally.
- Verified evidence: page 11 and § 7613(b)(1) were verified in the stored PDF.
- Rejected: relying only on a citation string in generated prose.
- Reason: deterministic validation requires pinned source coordinates.
- Fallback: page/section/exact-quote hash until a stable character-offset extractor is added.
- Revisit: when the extraction library is selected.

## ADR-007: Initial database

- Decision: use SQLite for the first vertical slice.
- Verified evidence: no concurrent service or production workload exists.
- Rejected: PostgreSQL during the first implementation increment.
- Reason: one CLI process and one reviewer do not need a network database.
- Fallback: append-only JSON files for the earliest pure-function tests.
- Revisit: before FastAPI, concurrent review, or background workers.

## ADR-008: Initial object storage

- Decision: use local immutable files addressed by SHA-256.
- Verified evidence: the corpus already uses checked-in files and a hash manifest.
- Rejected: MinIO/S3 for the three-minute demo.
- Reason: object-service operations add no demo value.
- Fallback: repository fixtures plus a local ignored run directory.
- Revisit: when handling uploads, large traces, or multi-process deployment.

## ADR-009: Human-review interface

- Decision: begin with a deterministic CLI command.
- Verified evidence: the demo has one reviewer and no frontend requirement.
- Rejected: FastAPI as the first review interface.
- Reason: CLI preserves the approval gate with less infrastructure.
- Fallback: signed review JSON fixture for automated end-to-end tests.
- Revisit: when multiple reviewers or remote access are required.

## ADR-010: LangGraph adoption

- Decision: implement typed Python functions and an explicit state enum first.
- Verified evidence: only one linear workflow, one retry, and one pause are required.
- Rejected: installing LangGraph as an immediate project dependency.
- Reason: business invariants must work independently of orchestration.
- Fallback: a small deterministic command runner.
- Revisit: after the full vertical slice passes AC-01 through AC-16.

## ADR-011: MCP usage

- Decision: MCP is not required for the MVP.
- Verified evidence: direct SDK probes succeeded; MCP authentication timed out.
- Rejected: enabling MCP mutations merely to prove availability.
- Reason: no required capability depends on MCP.
- Fallback: none needed.
- Revisit: if governed user-delegated retrieval materially improves the final demo.

## ADR-012: ML-model relationship

- Decision: create or display the MLModel as context-only; do not claim a Dataset→MLModel lineage
  edge.
- Verified evidence: MLModel CRUD worked, but dataset relationship semantics were not verified.
- Rejected: fabricating a generic lineage edge.
- Reason: the selected DataHub client does not expose this relation through generic lineage.
- Fallback: local reviewed relationship marked `UNRESOLVED`.
- Revisit: after verifying a supported ML training/deployment relationship in DataHub.

## ADR-013: Dashboard semantics

- Decision: use the verified feature-Dataset input relationship and classify the dashboard as
  downstream review scope, not a deletion target.
- Verified evidence: `dashboardInfo.datasetEdges` contains the feature Dataset.
- Rejected: claiming the dashboard stores covered information.
- Reason: dependency does not prove data possession or legal applicability.
- Fallback: context-only dashboard.
- Revisit: if asset metadata supplies stronger facts.

## ADR-014: Open-source connector timing

- Decision: defer connector work until the vertical slice passes.
- Verified evidence: the current source is a checked-in official PDF and no live polling is needed.
- Rejected: building a publication-system connector during Phase 0.
- Reason: ingestion framework work would not reduce current core risk.
- Fallback: a deterministic source manifest plus local file ingestion.
- Revisit: after DataHub write-back, retry, review, and evaluation all pass.
