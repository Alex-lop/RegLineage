# RegLineage Evaluation

**Trace a new privacy rule to every policy, dataset, and AI system it may affect.**

RegLineage is not a legal chatbot. It creates an evidence-backed impact map for a human reviewer:

1. Read an authoritative regulation and internal policies.
2. Connect each possible obligation to DataHub's data and AI lineage.
3. Validate every citation and graph path; retry failed checks.
4. Publish only human-approved findings back to DataHub.

The governed impact graph is a **directed acyclic graph (DAG)**. Agent retries are temporary
workflow state, so they cannot create circular evidence or lineage.

▶ [Open the interactive Three.js workflow](workflow.html)

## Current test

The fictional **Northstar Data Insights** is treated as a California data broker. This corpus tests
three policies against the California DROP regulations:

- **Scope:** 11 CCR §§ 7612–7614
- **Rule effective:** January 1, 2026
- **DROP duties begin:** August 1, 2026
- **Official source:** [California Privacy Protection Agency](https://cppa.ca.gov/regulations/pdf/data_broker_drop_reg.pdf)
- **Local source:** [`sources/cppa_delete_act_regulations_effective_2026-01-01.pdf`](sources/cppa_delete_act_regulations_effective_2026-01-01.pdf)

## Test files

- `policy_a_compliant.pdf` — covers the selected requirements
- `policy_b_missing_drop.pdf` — omits the DROP workflow
- `policy_c_outdated_process.pdf` — contains conflicting procedures
- [`expected/expected_findings.json`](expected/expected_findings.json) — machine-readable answer key
- [`expected/review_worksheet.md`](expected/review_worksheet.md) — counsel approval record

## A passing result

The agent must find the expected gaps, invent none, quote both sides accurately, distinguish
omissions from conflicts, and send every conclusion to legal review.

**Status:** `PENDING_COUNSEL_REVIEW` · Synthetic evaluation only · Not legal advice
