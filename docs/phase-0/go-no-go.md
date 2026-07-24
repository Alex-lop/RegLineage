# Phase 0 go/no-go

## Decision

`GO_WITH_FALLBACKS`

The narrow RegLineage demonstration is implementable against the current local DataHub quickstart.
The core DataHub requirements were exercised successfully in a disposable
`reglineage_probe_` namespace.

## Verified implementation path

Use:

- checked-in official PDF and Policy C;
- local SHA-256-addressed evidence;
- typed Python functions;
- SQLite;
- direct DataHub SDK reads;
- pre-seeded Dataset → DataJob → Dataset lineage;
- verified dashboard input relationship;
- MLModel classified as context-only;
- CLI human review;
- hash-bound deterministic publication gate;
- native Context Document with related assets;
- application idempotency plus read-after-write verification.

Defer FastAPI, PostgreSQL, SQLAlchemy, Alembic, S3 storage, LangGraph, MCP, Analytics Agent, live
retrieval, and connector work.

## Confirmed DataHub capabilities

- Entity create/upsert/read for Dataset, DataFlow, DataJob, Dashboard, MLModel, and Document.
- Ownership, Domain, Tag, Glossary Term, and Structured Property assignment/read-back.
- DataFlow membership.
- Dataset → DataJob → Dataset lineage write and two-hop retrieval.
- Dashboard input-Dataset relationship.
- Context Document create, update, status, content, related assets, and read-back.
- Identical repeat writes without duplicate graph paths.
- Scratch cleanup; no `reglineage_probe_` entities remain searchable after cleanup.

## Unresolved or failed probes

- Authorization is unavailable because local metadata-service authentication is disabled.
- Cursor's `user-datahub` MCP authentication timed out.
- MCP read/mutation tool inventory is unresolved; MCP is not required.
- Dataset-to-MLModel relationship semantics are unresolved.
- High-level SDK mutation receipts and compare-and-set behavior are unresolved.
- Client 1.6.0.6 is newer than server 1.5.0.6.
- The high-level SDK reports experimental status.
- DataHub warns that the available Python 3.13 runtime is not actively tested.
- Initial lineage indexing was eventually consistent.

These do not block a synthetic local MVP when the documented fallbacks are enforced. They do block
claims of production authorization, concurrency safety, or confidential-document readiness.

## Corpus readiness

The source and policies are sufficient for a technical Policy C vertical slice. The corpus is not
sufficient for:

- historical amendment comparison;
- the asserted August 1, 2026 date without another authority;
- legally approved ground truth;
- prompt-injection testing until a clearly synthetic fixture is added.

## Conditions before implementation

1. Create an isolated Python environment, preferably Python 3.11.
2. Pin the DataHub client and document the intentional server/client compatibility choice.
3. Add a minimal `.gitignore` before any local runtime files or environment files.
4. Keep all DataHub implementation fixtures under `reglineage_probe_`.
5. Do not ingest confidential material into this unauthenticated quickstart.
6. Keep MLModel context-only.
7. Use no MCP or LLM mutation tools.
8. Remove the unsupported August 1 date from the vertical-slice contract.
9. Label answer-key expectations as `PENDING_COUNSEL_REVIEW`.
10. Keep connector and LangGraph work after the plain-function end-to-end test.

## Stop condition

Phase 0 is complete. Do not begin the full application until the user authorizes the vertical-slice
implementation.
