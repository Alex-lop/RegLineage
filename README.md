<p align="center">
  <img src="docs/images/Horizontal_profile_baby_blue_transparent.png" alt="RegLineage — purpose-bound data activation" width="480"/>
</p>

RegLineage turns a business question into a purpose-bound aggregate analysis with human approvals, DataHub lineage, and a freshly verified trust receipt.

> **Current data boundary:** Live mode uses real DataHub metadata, governance, publication, and read-back. Analytical rows are currently deterministic synthetic fixtures, not rows from an external warehouse.

## Workflow

![RegLineage workflow showing browser review, deterministic application controls, DataHub reads and writes, and optional read-only MCP verification](docs/images/reglineage-workflow.svg)

The browser is the review surface; RegLineage is the control and execution plane; DataHub is the metadata, governance, and publication system of record.

## How RegLineage works with DataHub

1. RegLineage discovers governed datasets and approved Context Documents, then reads exact schema, field classifications, ownership, policy properties, and profile evidence from DataHub.
2. RegLineage applies the deterministic policy gate. **RegLineage—not an LLM or MCP—owns policy decisions, fixed SQL, approvals, execution, and publication.**
3. Human reviewers approve the hash-bound plan and aggregate result. Changed governance invalidates the approval and fails closed.
4. The fixed DuckDB template runs over synthetic fixture rows and emits aggregate-only evidence plus a runtime attestation.
5. RegLineage publishes the aggregate Dataset, DataFlow, DataJob, lineage, and approved Context Document to DataHub, then performs a fresh read-back before issuing a trust receipt.

An optional LLM may interpret intent and guide navigation; it cannot authorize, execute, approve, or publish. An optional external MCP session may independently read the published evidence after the workflow completes; it is not part of the application runtime.

The application PAT needs suitable DataHub read and write permissions for live publication. Configure external MCP verification with a separate read-only PAT.

## Install and synthetic quickstart

Requires Python 3.11, [`uv`](https://docs.astral.sh/uv/), and OpenSSL.

```zsh
uv sync
```

Start the deterministic synthetic app without DataHub or OpenAI credentials:

```zsh
REGLINEAGE_AGENT_DB=/tmp/reglineage-demo.db \
REGLINEAGE_TOKENIZATION_KEY="$(openssl rand -hex 32)" \
uv run python -m reglineage serve --port 8766
```

Open [http://127.0.0.1:8766/?demo=1](http://127.0.0.1:8766/?demo=1). Synthetic mode uses in-memory DataHub fixtures and the same approval, execution, publication, and read-back flow.

## Live DataHub quickstart

Start DataHub, create an application PAT with the permissions required to seed and publish the demo entities, then set the minimum live-mode environment:

```zsh
export DATAHUB_GMS_URL="http://localhost:8080"
export DATAHUB_GMS_TOKEN="<application-pat-with-required-write-permissions>"
export REGLINEAGE_DATAHUB_MODE=live
export REGLINEAGE_TOKENIZATION_KEY="$(openssl rand -hex 32)"

uv run python -m reglineage analytics-seed-datahub

REGLINEAGE_AGENT_DB=/tmp/reglineage-live.db \
uv run python -m reglineage serve --port 8766
```

Open [http://127.0.0.1:8766/?demo=1](http://127.0.0.1:8766/?demo=1). Keep PATs out of source control, logs, browser input, and transcripts.

## How to verify a result

1. In the app, approve the plan, execute the fixed analysis, approve the aggregate result, and publish it.
2. Select **Verify fresh DataHub state**. RegLineage re-reads the published graph rather than trusting its write response.
3. Confirm the receipt is `VERIFIED` and review the output Dataset, Context Document, schema, lineage edges, and integrity hashes.
4. Optionally copy the MCP handoff into a separately configured read-only MCP session to corroborate the document, schema, lineage, and hashes. MCP must not mutate DataHub or make approval decisions.

The receipt proves agreement with fresh DataHub state and the recorded hashes. It does not provide legal advice, declare compliance, or prove reviewer identity.

## Detailed evidence and documentation

- [Judged workflow and live setup](docs/phase-3a/demo-runbook.md)
- [Architecture and trust boundaries](docs/phase-3a/architecture.md)
- [Automated evidence matrix](docs/phase-3a/test-evidence.md)
- [Live DataHub verification record](docs/phase-2c/live-verification.md)
- [Post-publication MCP discovery transcript](docs/phase-2c/mcp-discovery-transcript.md)
- [Reusable purpose-bound analysis skill](skills/datahub-purpose-bound-analysis/)

<p align="center">
  <img src="docs/images/App_icon_baby_blue_transparent.png" alt="RegLineage icon" width="80"/>
</p>

<p align="center"><strong>From business question to governed, auditable data activation.</strong></p>
