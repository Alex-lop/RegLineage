<p align="center">
  <img src="docs/images/MainImage.png" alt="RegLineage — purpose-bound data activation" width="480"/>
</p>

<p align="center">
  <strong>Not less data. Better-governed data.</strong><br/>
  <strong>Not weaker AI insights. Insights with an auditable right to exist.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License"/></a>
  <img src="https://img.shields.io/badge/status-Phase%202B%20complete-brightgreen" alt="Project status"/>
  <img src="https://img.shields.io/badge/platform-DataHub-0066FF" alt="Built on DataHub"/>
</p>

---

## What is RegLineage?

RegLineage is a **purpose-bound data activation layer** built on [DataHub](https://datahubproject.io/). It lets AI agents use rich customer data while preserving provenance, permissions, and regulatory evidence.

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
Business question → Purpose Contract → Data Steward Agent
        → Deterministic Policy Gate → Secure Analytics → Insight Agent
        → Policy Evidence Agent → Human Review → DataHub write-back
```

Three ideas hold it together:

**Purpose Contract** — Every analysis declares its question, purpose, data categories, prohibited outputs, and review level. This stops scope creep (e.g. product analytics silently becoming ad targeting).

**Policy Gate** — A deterministic layer an LLM cannot override. For each field it decides how data may be used: raw exposure, tokenized identity resolution, secure compute only, derived features, or deny. Using data does not always mean showing it to the model.

**Data Use Passport** — After execution, RegLineage records what was used, why, what was excluded, and who approved it — written back to DataHub as durable, searchable governance context.

---

## Why DataHub

DataHub provides the lineage, ownership, glossary, and metadata layer that legal text and raw tables alone cannot. RegLineage reads that context to plan analyses and writes approved findings back — tags, structured properties, and analysis documents at the column level.

---

## Current status

This repo is the DataHub Hackathon entry. Implementation is incremental:

| Phase | Focus | Status |
|---|---|---|
| 1A–1B | Regulatory corpus, deterministic matching, citation validation, human review, publication gate | Complete |
| 2A | Analytics contracts, field/join policy gate, synthetic metadata | Complete |
| 2B | Restricted compilation, HMAC linkage, DuckDB execution, runtime attestation, suppression | Complete |
| 2C | Governed DataHub analytics publication and agent-facing discovery | Planned |
| 3–4 | Data Steward / Insight / Evidence agents | Planned |

The current validation scenario uses the **California Delete Act** (DROP regulations, §§ 7612–7614) with three synthetic policies and thirteen expected findings. See [`evaluation/README.md`](evaluation/README.md) for details.

Run the governed analytics demonstration with an injected 32+ byte tokenization key:

```shell
REGLINEAGE_TOKENIZATION_KEY="replace-with-a-secure-demo-key-of-32-bytes" \
  uv run python -m reglineage --db var/phase2b-demo.db analytics-demo
```

The demo stops at `RESULT_AWAITING_REVIEW`; it does not approve or publish the result.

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
