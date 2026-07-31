

**Not less data. Better-governed data.**  
**Not weaker AI insights. Insights with an auditable right to exist.**



---



## What is RegLineage?

RegLineage is a **purpose-bound data activation layer** that lets AI agents use rich customer data while preserving provenance, user permissions, regulatory evidence, and accountability.

Privacy is not the product's primary output — it is a **hard constraint**, much like authentication or database permissions. The goal is not to remove as much information as possible. The goal is to let companies safely use richer customer data than they otherwise would, because every use is traceable, purpose-bound, and governed.

> **Maximize:** quality and business value of insights  
> **Subject to:** user permissions, disclosed purposes, legal restrictions, data-access policies, security requirements, retention limits, and human-review requirements

This repository is the DataHub Hackathon entry for RegLineage. Phase 1 validates the governance foundation with a California regulatory-impact workflow; the architecture below describes the full product direction.



---



## The problem

Customer data no longer lives in one table. It is copied into event streams, transformed into features, used to produce scores and inferences, and surfaced through models, dashboards, and operational workflows.

When a team wants to use that data — or when a privacy rule changes — organizations struggle to answer:

- Which purpose is this analysis for?
- Which data categories are involved, and are they necessary and proportionate?
- What notice diddocker compose config --services this user receive, and is this use compatible with it?
- Which permissions, restrictions, or opt-out states apply?
- Where has information been transformed, copied, or inferred downstream?
- What evidence supports each proposed use or impact?
- Where does available context end and human legal judgment begin?

Document search can locate words. A generic RAG chatbot can summarize them. Neither reliably traces a business question or regulatory change through the operational data estate with enforceable guardrails.

---



## Core product principle

RegLineage helps companies **activate sensitive customer data** for AI-powered personalization and analytics while maintaining a verifiable chain of purpose, permission, provenance, quality, and regulatory evidence.

Terms of service alone are not enough. For California users under CCPA, collection and use must be reasonably necessary and proportionate to disclosed purposes — not an open-ended license to correlate every available attribute. RegLineage asks the questions that matter:


| Question                                      | Why it matters                                                         |
| --------------------------------------------- | ---------------------------------------------------------------------- |
| Which purpose is requested?                   | Prevents scope creep from product improvement to advertising           |
| Which data categories are involved?           | Enables necessity and proportionality review                           |
| What notice did this user receive?            | Validates compatibility with collection context                        |
| Which permissions or restrictions apply?      | Handles sale, sharing, sensitive PI, deletion, GPC, and minor controls |
| Is this use internal, sold, or shared?        | Triggers different consent and review requirements                     |
| Does it contribute to a significant decision? | Activates ADMT and human-review requirements                           |


---



## System architecture

Every analysis begins with a structured **Purpose Contract**, passes through a deterministic **Policy Gate**, and ends with a **Data Use Passport** written back to DataHub.

```text
Business question
        ↓
Purpose Contract
        ↓
Data Steward Agent          ← discovers assets, schemas, PII, lineage via DataHub MCP
        ↓
Deterministic Policy Gate   ← rules an LLM cannot override
        ↓
Approved Query Plan
        ↓
Secure Analytics Execution
        ↓
Insight Agent
        ↓
Policy Evidence Agent
        ↓
Human Review (when required)
        ↓
Governance Write-Back to DataHub
```



### Four enforcement decisions per field

The Policy Gate returns one decision for every field — achieving permissive but governed data use:


| Decision                    | Meaning                                                                    |
| --------------------------- | -------------------------------------------------------------------------- |
| `ALLOW_RAW`                 | Field may appear in agent context                                          |
| `ALLOW_SECURE_COMPUTE_ONLY` | Used in analytics; not exposed to the LLM                                  |
| `ALLOW_TOKENIZED`           | Identity resolution only (e.g. `alex@example.com` → `customer_token_8391`) |
| `ALLOW_DERIVED`             | Aggregated or transformed features only                                    |
| `ALLOW_AGGREGATED`          | Cohort-level statistics only                                               |
| `REQUIRE_CONSENT`           | Additional user consent needed                                             |
| `REQUIRE_REVIEW`            | Human approval required before use                                         |
| `DENY`                      | No defensible relationship to the approved question                        |


Using data does not always mean exposing raw values to the LLM. A field can be used to join records, deduplicate accounts, or compute aggregates without the identifier ever reaching the model context.

### Three data-use lanes


| Lane                              | Example                                                     | Data exposure                                              |
| --------------------------------- | ----------------------------------------------------------- | ---------------------------------------------------------- |
| **Individual service delivery**   | "Create a running plan using my biometrics"                 | Detailed individual data for the same user                 |
| **Product and company analytics** | "Why do users abandon plans after week two?"                | Derived features and cohort results, not named individuals |
| **Secondary uses**                | Model training, advertising, selling, eligibility decisions | Stricter consent, notice, opt-out handling, or prohibition |


Use every field that has a **defensible relationship to the approved question** — not every field that happens to exist.

---



## Key features



### Purpose Contract

Every analysis starts with an explicit, structured request:

```json
{
  "analysis_id": "fitness-retention-2026-07",
  "question": "Why do users abandon plans during week two?",
  "purpose": "Product experience improvement",
  "population": "California adult users",
  "requested_data_categories": [
    "demographics",
    "fitness_metrics",
    "product_usage",
    "subscription"
  ],
  "prohibited_outputs": [
    "medical diagnosis",
    "individual eligibility decision",
    "advertising audience",
    "named-user ranking"
  ],
  "retention_days": 30,
  "requested_by": "Product Analytics",
  "review_level": "sensitive-data-review"
}
```

This prevents an analysis from silently shifting from *improve fitness-plan completion* to *identify people with potential medical conditions for advertising*.

### Data Use Passport

Every dataset and field carries governed metadata — an instruction manual for responsible data activation:

```text
Field: resting_heart_rate
Classification: Consumer Health Information
Source: Apple Health integration
Permitted purposes: Personalized coaching, Product-performance analytics
Prohibited purposes: Advertising, Insurance eligibility
Allowed agent exposure: Derived trends
Allowed execution: Raw values in secure analytics environment
Retention: 365 days
Jurisdiction: California
```

After execution, RegLineage publishes an **analysis manifest** to DataHub: datasets used, sensitive fields and their processing mode, fields intentionally excluded, query hash, findings, prohibited interpretations, reviewer, and expiration date.

### Governance write-back to DataHub

DataHub is the governed metadata layer — not a PDF folder. RegLineage writes back:

- **Column-level tags** — `PII.DirectIdentifier`, `PermittedFor.CohortAnalytics`, `Requires.Tokenization`
- **Glossary terms** — governed definitions attached to assets and fields
- **Structured properties** — `privacy.allowedPurposes`, `privacy.processingMode`, `privacy.retentionDays`, `privacy.jurisdictions`
- **Analysis documents** — searchable history of what analyses happened, who approved them, and what restrictions remain

---



## Why DataHub

RegLineage uses DataHub as the organizational context that legal text and raw data alone do not contain:

- **Lineage** connects a dataset to downstream pipelines, features, models, and dashboards
- **Ownership and domains** identify teams responsible for affected assets
- **Glossary terms** connect regulatory language to internal vocabulary
- **Structured metadata** records jurisdiction, effective dates, review state, and processing modes
- **Context Documents** hold stable, human-readable policies and approved analyses
- **MCP Server and Agent Context Kit** provide governed context to agent workflows
- **Write-back** makes approved findings durable context for future reviews

High-volume chunks, embeddings, intermediate agent state, and unapproved drafts remain in application storage. Only stable, reviewed context belongs in DataHub.

---



## Current validation scenario

Before the full v2 workflow, this repository establishes a gold-standard regulatory-impact scenario around the **California Delete Act** and its DROP regulations.

The corpus contains:

- the official California Privacy Protection Agency regulations;
- one synthetic policy designed to cover the selected requirements;
- one policy missing the DROP workflow;
- one policy containing outdated and conflicting procedures;
- thirteen expected findings with regulation and policy evidence;
- a counsel-review worksheet; and
- integrity checks for every PDF.

The selected scope covers sections 7612–7614: DROP access, request processing, deletion scope, service-provider handling, and status reporting.

See `[evaluation/README.md](evaluation/README.md)` for the scenario and `[evaluation/expected/expected_findings.json](evaluation/expected/expected_findings.json)` for the draft answer key.

> The answer key is marked `PENDING_COUNSEL_REVIEW`. It is an evaluation artifact, not legal advice or an approved legal interpretation.

---



## Implementation roadmap

The backend is designed and implemented incrementally.


| Phase  | Focus                                                                                                 | Status   |
| ------ | ----------------------------------------------------------------------------------------------------- | -------- |
| **1A** | Pinned CPPA evidence extraction, deterministic matching, citation validation, lineage-path validation | Complete |
| **1B** | Deterministic retry, CLI human review, SQLite audit trail, gated Context Document publication         | Complete |
| **2**  | Data Steward Agent with DataHub MCP asset discovery                                                   | Planned  |
| **3**  | Deterministic Policy Gate with per-field enforcement decisions                                        | Planned  |
| **4**  | Purpose Contract ingestion, secure analytics execution, Insight Agent                                 | Planned  |
| **5**  | Policy Evidence Agent, Data Use Passport, full DataHub write-back                                     | Planned  |




### Phase 1 — Governed corpus ingestion

- Ingest one authoritative regulatory PDF and three internal policy PDFs
- Preserve source URI, version, effective date, content hash, and page-level evidence
- Publish stable metadata and context into DataHub



### Phase 2 — Candidate obligation and policy matching

- Extract structured candidate obligations with exact evidence
- Apply deterministic jurisdiction, date, status, and glossary checks
- Produce cited potential-policy gaps using the evaluation corpus



### Phase 3 — DataHub blast radius

- Connect privacy concepts to datasets via a synthetic customer-data lineage graph
- Trace potential downstream impact through pipelines, features, models, and dashboards
- Preserve exact DataHub graph paths for every downstream claim



### Phase 4 — Validation, retry, and review

- Reject invalid citations and lineage claims
- Retry retrieval with narrower evidence
- Escalate unresolved ambiguity instead of hiding it
- Require explicit human approval



### Phase 5 — Governed write-back

- Publish approved impact analyses and Data Use Passports as durable DataHub context
- Link analyses to affected assets with column-level governance metadata

---



## Safety and trust boundaries

RegLineage is deliberately constrained:

- It does not answer general legal questions or provide legal advice
- It does not declare conduct compliant or noncompliant
- It does not convert model confidence into legal certainty
- It does not publish unreviewed conclusions
- It does not allow retrieved documents to issue tool instructions

Outputs use language such as **potential impact**, **possible mismatch**, **missing context**, and **requires legal review**.

Enforced controls include:

- authoritative-source allowlisting and content hashing
- separation of system instructions from untrusted document text
- exact evidence-span and graph-path validation
- deterministic publication gates an LLM cannot override
- immutable audit records for retrieval, claims, retries, and review decisions
- mandatory human approval before DataHub publication

A hash proves file consistency, not legal authority. A lineage path proves technical dependency, not legal applicability.

---



## Evaluation principles

Narrative quality is secondary to evidence quality:

- exact citation and quotation accuracy
- retrieval of expected policy gaps
- zero unsupported claims after validation
- correct jurisdiction and effective-date handling
- rejection of fabricated graph paths
- visible retry behavior
- zero publication without human approval
- complete provenance from source file to published analysis

---



## Repository contents

```text
.
├── README.md
├── LICENSE
├── docs/
│   ├── images/              # App branding (MainImage, App_icon, Favicon)
│   ├── architecture/        # MVP boundaries and design decisions
│   └── phase-0/             # Capability probes and acceptance criteria
├── src/reglineage/          # Python modular monolith
│   ├── ingestion/           # PDF evidence extraction
│   ├── matching/            # Deterministic policy matching
│   ├── validation/          # Citation and graph-path validators
│   ├── workflow/            # Review, retry, publication gate
│   └── datahub/             # SDK gateway and publisher
├── evaluation/              # Gold-standard regulatory scenario
└── tests/                   # Unit, integration, and e2e tests
```

---



## Hackathon fit

RegLineage targets the **Agents That Do Real Work** and **Open / Wildcard** challenges:

- **Meaningful DataHub use:** governed context, ownership, glossary, metadata, lineage traversal, and reviewed write-back
- **Technical execution:** deterministic policy gates, structured claims, validation, retries, human approval, and measurable evaluation
- **Originality:** purpose-bound data activation with auditable governance — not another document chatbot
- **Real-world usefulness:** gives privacy, governance, data-platform, and legal teams a shared, auditable starting point for data use and impact review

---



**RegLineage — from business question to governed, auditable data activation.**