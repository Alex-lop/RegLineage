<<<<<<< HEAD
# DataHub-Hackathon
Entry for the DataHub Hackathon
=======
<div align="center">

# RegLineage

### Trace a privacy rule from legal text to every data and AI asset it may touch.

RegLineage is a proposed regulatory-impact system built around DataHub. It turns an approved
regulatory change into an evidence-backed map of potentially affected policies, datasets,
pipelines, models, and downstream systems—then requires a human legal reviewer before anything is
published as governed context.

![Project Status](https://img.shields.io/badge/status-concept%20validation-6f42c1)
![Focus](https://img.shields.io/badge/focus-privacy%20impact%20lineage-0a7ea4)
![License](https://img.shields.io/badge/license-MIT-green)

</div>

---

## The problem

Privacy obligations no longer stop at a policy document.

Customer information is copied into event streams, transformed into features, used to produce
scores and inferences, and surfaced through models, dashboards, and operational workflows. When a
privacy rule changes, legal and governance teams can usually find the new text. What they cannot
quickly answer is:

- Which internal policies discuss the affected concept?
- Which datasets contain the relevant information?
- Where has that information been transformed or copied?
- Which features, models, dashboards, or vendors depend on it?
- Which documents are current, stale, conflicting, or superseded?
- What evidence supports each proposed impact?
- Where does the available context end and human legal judgment begin?

Document search can locate words. A generic RAG chatbot can summarize them. Neither one reliably
traces a regulatory change through the operational data estate.

## The idea

RegLineage uses DataHub as the governed context and lineage layer underneath a regulatory-impact
workflow:

```text
Approved regulatory source
        ↓
Candidate obligation with exact evidence
        ↓
Related internal policy and governed data assets
        ↓
DataHub lineage blast radius
        ↓
Evidence-backed potential impacts
        ↓
Citation, date, jurisdiction, and graph validation
        ↓
Human legal review
        ↓
Approved analysis published back into DataHub
```

The system does not decide whether an organization is compliant. It creates a reviewable record of
what may be affected, why it was selected, how it is connected, and which questions remain open.

## Why DataHub

RegLineage is not intended to use DataHub as a PDF folder or vector database. DataHub provides the
organizational context that legal text alone does not contain:

- **Lineage** connects a directly affected dataset to downstream pipelines, features, models, and
  dashboards.
- **Ownership and domains** identify the teams responsible for reviewing affected assets.
- **Glossary terms** connect regulatory language such as *personal information*, *retention*, and
  *inference* to the vocabulary used inside the organization.
- **Structured metadata** records jurisdiction, effective dates, authority, document version,
  review state, and source integrity.
- **Context Documents** can hold stable, human-readable policies and approved impact analyses.
- **MCP Server and Agent Context Kit** provide governed context to the analysis workflow.
- **Write-back** allows approved findings and corrections to become durable context for future
  reviews.

High-volume chunks, embeddings, intermediate agent state, retries, and unapproved drafts would
remain in application storage. Only stable, reviewed context belongs in DataHub.

## Privacy in the age of AI

Modern privacy work increasingly concerns derived data, not only source records. Customer events
may become behavioral attributes, audience segments, risk scores, embeddings, or model features.
Deleting or restricting a source row does not reveal where those derivatives exist.

This is where metadata lineage becomes useful to privacy teams:

```text
Customer Events Dataset
        ↓
Feature Transformation
        ↓
Customer Profile Features
        ↓
Scoring or Inference Model
        ↓
Risk Dashboard
```

RegLineage would use that path to identify **potential downstream review scope**. A lineage edge is
evidence of technical dependency—not proof of legal applicability—so downstream results remain
clearly labeled for human review.

## Not a legal chatbot

RegLineage is deliberately constrained:

- It does not answer general legal questions.
- It does not provide legal advice or strategy.
- It does not declare conduct compliant or noncompliant.
- It does not convert model confidence into legal certainty.
- It does not publish unreviewed conclusions.
- It does not allow retrieved documents to issue tool instructions.

Outputs use language such as **potential impact**, **possible mismatch**, **missing context**, and
**requires legal review**.

## Current validation scenario

Before designing the backend, this repository establishes a small gold-standard scenario around
the California Delete Act and its DROP regulations.

The corpus contains:

- the official California Privacy Protection Agency regulations;
- one synthetic policy designed to cover the selected requirements;
- one policy missing the DROP workflow;
- one policy containing outdated and conflicting procedures;
- thirteen expected findings with regulation and policy evidence;
- a counsel-review worksheet; and
- integrity checks for every PDF.

The selected scope is intentionally narrow: sections 7612–7614, covering DROP access, request
processing, deletion scope, service-provider handling, and status reporting.

See [`evaluation/README.md`](evaluation/README.md) for the scenario and
[`evaluation/expected/expected_findings.json`](evaluation/expected/expected_findings.json) for the
draft answer key.

> The answer key is marked `PENDING_COUNSEL_REVIEW`. It is an evaluation artifact, not legal advice
> or an approved legal interpretation.

## Planned backend direction

The backend will be designed and implemented incrementally rather than as one large platform.

### Phase 1 — Governed corpus ingestion

- Ingest one authoritative regulatory PDF and three internal policy PDFs.
- Preserve source URI, version, effective date, content hash, and page-level evidence.
- Publish only suitable stable metadata and context into DataHub.

### Phase 2 — Candidate obligation and policy matching

- Extract one structured **candidate obligation**.
- Apply deterministic jurisdiction, date, status, and glossary checks before semantic retrieval.
- Produce cited potential-policy gaps using the existing evaluation corpus.

### Phase 3 — DataHub blast radius

- Seed a small synthetic customer-data lineage graph.
- Connect the selected privacy concept to a directly related dataset.
- Trace potential downstream impact to a pipeline, feature dataset, model, and dashboard.
- Preserve the exact DataHub graph path for every downstream claim.

### Phase 4 — Validation, retry, and review

- Reject one deliberately invalid citation or lineage claim.
- Retry retrieval with narrower evidence.
- Escalate unresolved ambiguity instead of hiding it behind a low confidence score.
- Require an explicit human approval action.

### Phase 5 — Governed write-back

- Publish one approved impact analysis as durable DataHub context.
- Link it to the affected assets.
- Save approved corrections in a reusable, auditable form.

The first backend should be a modular monolith, not a collection of premature microservices.

## Evaluation principles

Narrative quality is secondary to evidence quality. The MVP will prioritize:

- exact citation and quotation accuracy;
- retrieval of the expected policy gaps;
- zero unsupported claims after validation;
- correct jurisdiction and effective-date handling;
- rejection of fabricated graph paths;
- visible retry behavior;
- zero publication without human approval; and
- complete provenance from source file to published analysis.

The benchmark will report raw counts alongside rates so results remain understandable at this
small scale.

## Safety and trust boundaries

The planned backend must enforce—not merely describe—the following controls:

- authoritative-source allowlisting and content hashing;
- document- and asset-level permissions;
- separation of system instructions from untrusted document text;
- prompt-injection and indirect prompt-injection tests;
- exact evidence-span validation;
- source-version, jurisdiction, and effective-date validation;
- deterministic publication gates;
- immutable audit records for retrieval, claims, retries, and review decisions; and
- mandatory human approval before DataHub publication.

A hash proves file consistency, not legal authority. A lineage path proves technical dependency,
not legal applicability. Both distinctions are central to the design.

## Repository contents

```text
.
├── README.md
├── LICENSE
└── evaluation/
    ├── README.md
    ├── SHA256SUMS
    ├── sources/
    │   └── cppa_delete_act_regulations_effective_2026-01-01.pdf
    ├── policies/
    │   ├── policy_a_compliant.pdf
    │   ├── policy_b_missing_drop.pdf
    │   └── policy_c_outdated_process.pdf
    └── expected/
        ├── expected_findings.json
        └── review_worksheet.md
```

The Markdown source for each synthetic policy is included beside its PDF for reproducibility.

## Hackathon fit

RegLineage is aimed at the **Agents That Do Real Work** and **Open / Wildcard** challenges:

- **Meaningful DataHub use:** governed context, ownership, glossary, metadata, lineage traversal,
  and reviewed write-back.
- **Technical execution:** deterministic candidate selection, structured claims, validation,
  retries, human approval, and measurable evaluation.
- **Originality:** regulatory-change propagation through real data and ML lineage rather than
  another document chatbot.
- **Real-world usefulness:** gives privacy, governance, data-platform, and legal teams a shared,
  auditable starting point for impact review.
- **Open-source potential:** a focused regulatory-document ingestion source or reusable
  regulatory-impact validation skill, selected only after capability verification.

## Project status

RegLineage is currently in **concept and evaluation validation**. The corpus exists; the backend
architecture and implementation have intentionally not started.

The next decision is not which framework to install. It is whether the evaluation scenario and
expected findings are strong enough to serve as the product's ground truth.

---

<div align="center">

**RegLineage: from regulatory change to reviewable data and AI impact.**

</div>
>>>>>>> c102424 (Adding some of the concepts and evaluation reports on policies, etc)
