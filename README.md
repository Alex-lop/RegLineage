<p align="center">
  <img src="docs/images/MainImage.png" alt="RegLineage — purpose-bound data activation" width="480"/>
</p>

<p align="center">
  <strong>Not less data. Better-governed data.</strong><br/>
  <strong>Not weaker AI insights. Insights with an auditable right to exist.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue.svg" alt="License"/></a>
  <img src="https://img.shields.io/badge/status-Phase%202C%20implemented-brightgreen" alt="Project status"/>
  <img src="https://img.shields.io/badge/platform-DataHub-0066FF" alt="Built on DataHub"/>
</p>

---

## What is RegLineage?

RegLineage is a **purpose-bound data activation layer** built on [DataHub](https://datahub.com/). It deterministically authorizes protected analytics and publishes approved, searchable context that later agents can discover.

Privacy is a hard constraint — not the product goal. The goal is to let companies safely use *more* data than they otherwise would, because every use is traceable, purpose-bound, and governed.

> **Maximize** insight quality and business value  
> **Subject to** user permissions, disclosed purposes, legal restrictions, and security requirements

<p align="center">
  <img src="docs/images/App_icon.png" alt="RegLineage app icon" width="120"/>
</p>

---

## How it works

Every analysis follows the same path: a structured request in, a governed result out.

```text
Business question → Purpose Contract → live DataHub field governance
        → deterministic policy gate → plan approval → protected DuckDB execution
        → runtime attestation → result approval → verified DataHub publication
```

Three ideas hold it together:

**Purpose Contract** — Every analysis declares its question, purpose, data categories, prohibited outputs, and review level. This stops scope creep (e.g. product analytics silently becoming ad targeting).

**Policy Gate** — A deterministic layer an LLM cannot override. For each field it decides how data may be used: raw exposure, tokenized identity resolution, secure compute only, derived features, or deny. Using data does not always mean showing it to the model.

**Data Use Passport** — Before planning or execution, RegLineage normalizes live field schema, classifications, ownership, domain, purposes, processing rules, retention, and synthetic quality/freshness observations into a stable metadata snapshot. Missing or ambiguous governance fails closed.

---

## Why DataHub

DataHub provides the lineage, ownership, glossary, schema, and metadata layer that legal text and raw tables alone cannot. RegLineage reads field governance to plan analyses, then writes an aggregate output Dataset, DataFlow, DataJob, lineage, and globally searchable approved Context Document. The Context Document anchors the approved hashes; it is integrity evidence, not proof of reviewer identity or non-repudiation.

---

## Current status

This repo is the DataHub Hackathon entry. Implementation is incremental:

| Phase | Focus | Status |
|---|---|---|
| 1A–1B | Regulatory corpus, deterministic matching, citation validation, human review, publication gate | Complete |
| 2A | Analytics contracts, field/join policy gate, synthetic metadata | Complete |
| 2B | Restricted compilation, HMAC linkage, DuckDB execution, runtime attestation, suppression | Complete |
| 2C | Live field governance, verified aggregate publication, searchable Context Document | Implemented and verified against local Core; Cursor MCP check remains environment-gated |
| 3–4 | Data Steward / Insight / Evidence agents | Planned |

The current validation scenario uses the **California Delete Act** (DROP regulations, §§ 7612–7614) with three synthetic policies and thirteen expected findings. See [`evaluation/README.md`](evaluation/README.md) for details. The analytics slice is deterministic code, not an LLM or agent.

## Phase 2C quickstart

Prerequisites: Python 3.11, `uv`, local DataHub Core 1.5.0.6, a PAT in `DATAHUB_GMS_TOKEN`, and `DATAHUB_GMS_URL` (default `http://localhost:8080`). The DataHub MCP server remains read-only; SDK code owns all mutations.

```shell
export DATAHUB_GMS_URL="http://localhost:8080"
export DATAHUB_GMS_TOKEN="<local-datahub-pat>"
export REGLINEAGE_TOKENIZATION_KEY="replace-with-a-secure-demo-key-of-32-bytes"

uv run python -m reglineage analytics-seed-datahub
uv run python -m reglineage analytics-run-live
uv run python -m reglineage analytics-approve-result \
  analytics:fitness-retention-2026-07 \
  --reviewer urn:li:corpuser:reglineage_probe_privacy_owner \
  --rationale "Reviewed the final aggregate result and limitations."
uv run python -m reglineage analytics-publish \
  analytics:fitness-retention-2026-07 \
  --requested-by urn:li:corpuser:reglineage_probe_privacy_owner \
  --idempotency-key phase2c-demo-v1
uv run python -m reglineage analytics-show-publication \
  analytics:fitness-retention-2026-07
```

`analytics-run-live` stops at `RESULT_AWAITING_REVIEW`. `analytics-approve-result` requires an explicit reviewer and rationale. `analytics-publish` refuses stale metadata, permissions, manifests, or approvals and verifies every write before returning `PUBLISHED`.

```text
Live DataHub schema + field governance
                ↓
Data Use Passports + metadata hashes
                ↓
policy plan → human plan approval → governed DuckDB execution
                ↓
manifest + runtime attestation → human result approval
                ↓
pre-publication drift/leakage checks
                ↓
DataFlow + DataJob + aggregate Dataset + five lineage edges
                ↓
searchable approved Context Document → read-back receipt
                ↓
read-only MCP discovery by a later agent
```

Run the governed analytics demonstration with an injected 32+ byte tokenization key:

```shell
REGLINEAGE_TOKENIZATION_KEY="replace-with-a-secure-demo-key-of-32-bytes" \
  uv run python -m reglineage --db var/phase2b-demo.db analytics-demo
```

The demo stops at `RESULT_AWAITING_REVIEW`; it does not approve or publish the result.

## Verification

```shell
uv run python -m unittest discover -s tests/unit -v
uv run python -m unittest discover -s tests/capability -v
uv run python -m unittest discover -s tests/e2e -v
uv run python -m unittest discover -s tests/integration -v
```

Unit, capability, and e2e suites run without DataHub. The [live verification record](docs/phase-2c/live-verification.md) covers the local DataHub Core integration suite, which skips when GMS is unavailable. MCP discovery is a separate read-only Cursor step documented in [`docs/phase-2c/mcp-discovery-transcript.md`](docs/phase-2c/mcp-discovery-transcript.md); no PAT or local MCP configuration belongs in this repository.

## Known limitations

- The four input datasets, permissions, quality scores, and freshness timestamps are synthetic. Quality and freshness are DataHub properties, not warehouse-native observations.
- Core 1.5 field structured-property read-back varies by deployment. Phase 2C prefers it and otherwise uses only the namespaced `SchemaField.jsonProps.reglineage` compatibility object; partial metadata fails closed.
- There is no LLM, agent framework, frontend, arbitrary SQL, production consent service, or digital-signature infrastructure.
- The Context Document externally anchors content and approval hashes, but does not establish reviewer non-repudiation.
- The Devpost gallery comparison must be rerun when the official gallery is available; this repository makes no submission-by-submission claims.
---

## Boundaries

RegLineage does not provide legal advice, declare compliance, or publish unreviewed conclusions. Outputs use language like **potential impact** and **requires legal review**. A lineage path proves technical dependency — not legal applicability.

---

<p align="center">
  <img src="docs/images/Stand_alone.png" alt="RegLineage icon" width="80"/>
</p>

<p align="center">
  <strong>RegLineage — from business question to governed, auditable data activation.</strong>
</p>
