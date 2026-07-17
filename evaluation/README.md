# RegLineage Evaluation

> Can a regulatory change be traced to affected policies and data assets—with exact evidence and
> no unsupported legal conclusions?

This small corpus is the first test for **RegLineage**, a planned DataHub-backed regulatory-impact
system. It evaluates evidence retrieval and policy comparison before the backend expands into
operational data and AI lineage.

## The vision

RegLineage is not a legal chatbot. It builds a reviewable impact map: what may be affected, why it
was selected, and which source and graph path support the finding. A human legal reviewer remains
the final authority.

```mermaid
flowchart LR
    R[New regulation] --> O[Candidate obligation]
    O --> P[Related policy]
    P --> D[DataHub dataset]
    D --> T[Pipeline]
    T --> F[Feature set]
    F --> M[Model]
    M --> A[Downstream application]

    classDef source fill:#e8f1ff,stroke:#2563eb
    classDef governed fill:#ecfdf5,stroke:#059669
    class R,O,P source
    class D,T,F,M,A governed
```

Each node is versioned and each edge has one direction. The graph therefore records an acyclic
chain of evidence and dependency rather than allowing conclusions to cite themselves.

## How a finding is tested

```mermaid
flowchart TD
    I[Ingest trusted source] --> E[Extract candidate obligation]
    E --> C[Compare policy evidence]
    C --> V{Citations, dates, jurisdiction,<br/>and graph path valid?}
    V -- No --> X[Retry with narrower context]
    X --> C
    V -- Yes --> H{Human approval}
    H -- Revise --> X
    H -- Approve --> W[Publish governed context<br/>to DataHub]
```

Retries remain application state. Only approved analyses and corrections should be written to
DataHub.

## Test scenario

The fictional **Northstar Data Insights** is treated as a California data broker. The test compares
three synthetic policies against the California Privacy Protection Agency's Data Broker
Registration and Accessible Deletion Mechanism Regulations.

- **Scope:** sections 7612–7614, PDF pages 8–13
- **Regulations effective:** January 1, 2026
- **DROP processing begins:** August 1, 2026
- **Source:** [`sources/cppa_delete_act_regulations_effective_2026-01-01.pdf`](sources/cppa_delete_act_regulations_effective_2026-01-01.pdf)
- **Official publication:** [California Privacy Protection Agency](https://cppa.ca.gov/regulations/pdf/data_broker_drop_reg.pdf)

The official publication controls if it conflicts with any summary or expected result.

## Evaluation set

- `policy_a_compliant.pdf` covers the selected requirements.
- `policy_b_missing_drop.pdf` omits the DROP workflow.
- `policy_c_outdated_process.pdf` contains outdated or conflicting procedures.
- [`expected/expected_findings.json`](expected/expected_findings.json) is the machine-readable answer key.
- [`expected/review_worksheet.md`](expected/review_worksheet.md) records counsel review.

The policies are fictional and reproducible from the Markdown files beside them. They contain no
confidential information and are not legal advice.

## Passing result

The future agent must:

1. find the expected gaps in Policies B and C without inventing others;
2. report no material gap for Policy A within the selected scope;
3. quote the correct regulation and policy evidence;
4. distinguish an omission from a direct conflict; and
5. label every conclusion as a potential gap requiring legal review.

**Review status:** `PENDING_COUNSEL_REVIEW`
