# Submission positioning

> **Historical Phase 2 positioning:** preserved as development history. Use the current README and `docs/submission` package for submission claims.

Target category: **Open / Wildcard**.

The official submission gallery was not available when Phase 2C was planned, so RegLineage makes no submission-by-submission comparison. Repeat that review when the gallery is published.

RegLineage is positioned against the judging criteria and adjacent official DataHub capabilities:

- DataHub's Analytics Agent owns general natural-language analytics. RegLineage does not add another text-to-SQL interface; its contribution is deterministic use authorization, a restricted compiler, protected execution, two human approval boundaries, runtime attestation, and verified publication.
- DataHub MCP provides the read-only discovery surface for a later agent. It is not trusted with policy authority or mutation.
- The published graph separates flow, job, run evidence, input Datasets, and aggregate output Dataset. The Context Document then makes the approved result and integrity anchors globally searchable.
- Policy-engine version, decision hashes, snapshot hashes, suppression counts, and redacted hash-chained audit events support diagnosis without publishing customer-level evidence.

Implemented now: deterministic regulatory workflow, live field-governance gateway, policy plan, restricted DuckDB execution, HMAC linkage, secure biometric derivation, suppression, runtime attestation, plan/result approvals, DataHub graph publication, read-back receipt, CLI, and tests.

Deferred: LLMs, an agent framework, Agent Registry entry, generalized warehouse execution, arbitrary SQL, a frontend, production consent integration, digital signatures, and a discovery/insight agent. A future agent is acceptable only after this phase's proof that it cannot bypass governance.
