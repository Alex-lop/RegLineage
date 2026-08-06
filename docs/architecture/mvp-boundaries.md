# RegLineage MVP boundaries

> **Historical Phase 0/MVP boundary:** preserved without deleting project history. The current submission includes the FastAPI review UI, external DuckDB gateway, DataHub policy drift invalidation, and strict verified publication described in the README and Phase 3A architecture.

## Included

- One jurisdiction: California.
- One official stored CPPA regulation.
- One selected provision: 11 CCR § 7613(b)(1), with qualifications preserved.
- One primary synthetic policy: Policy C, `PRIV-DB-003` version `1.0`.
- Policy A and B as optional evaluation controls.
- One synthetic DataHub operational graph.
- Deterministic candidate matching.
- Exact citation and graph-path validators.
- One visible failed citation.
- One visible fabricated lineage shortcut.
- One bounded retry.
- One unresolved MLModel question.
- One CLI human decision.
- One hash-bound publication gate.
- One approved Context Document related to supported assets.
- One blocked unapproved publication attempt.
- Append-only local audit events.

## DataHub responsibilities

- Native operational entities.
- Ownership, Domain, Tags, Glossary Terms, and Structured Properties.
- DataFlow membership.
- Recorded lineage and dashboard input relationship.
- Stable approved Context Document.
- Related-asset links for supported affected assets.

## Local application responsibilities

- Original source files and hashes.
- Page and evidence-span records.
- Instrument and policy versions.
- Normalized candidate obligation.
- Deterministic rule trace.
- Pinned DataHub metadata/path snapshot.
- Draft impacts.
- Validation results and retries.
- Human review decision.
- Canonical hashes and idempotency keys.
- Audit events.
- Unapproved content.

## Synthetic-only

- Northstar organization.
- Dataset, DataFlow, DataJob, MLModel, and Dashboard identifiers.
- Asset classifications and jurisdiction properties.
- Human reviewer.
- Prompt-injection text.
- Deliberately invalid citation and graph edge.
- Reviewer correction.

Every synthetic mutation identifier begins with `reglineage_probe_`.

## Designed but deferred

- PostgreSQL and networked object storage.
- FastAPI.
- LangGraph.
- MCP and Agent Context Kit.
- Semantic retrieval and embeddings.
- Live regulatory polling.
- Change-event invalidation.
- Automatic correction learning.
- Multi-user authorization.
- Optimistic concurrency beyond application hashing and read-back.
- Open-source ingestion connector.

## Out of scope

- Frontend.
- Legal advice.
- Compliance or violation determinations.
- Remediation recommendations.
- Multiple jurisdictions or regulatory domains.
- Customer/confidential documents.
- Generic legal graph entities in DataHub.
- LLM-accessible mutation tools.
- DataHub Assertions as legal validators.
- DataHub Incidents for model ambiguity.
- Unverified Dataset-to-MLModel lineage.

## Mandatory language boundary

Published text may say:

- potential impact;
- possible mismatch in the selected scope;
- recorded downstream review scope;
- unresolved applicability;
- requires qualified human review.

Published text must not say:

- compliant or noncompliant;
- lawful or unlawful;
- violation;
- legally required remediation;
- legal certainty.
