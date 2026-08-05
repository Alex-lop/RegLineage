<p align="center">
  <img src="docs/images/Horizontal_profile_baby_blue_transparent.png" alt="RegLineage — purpose-bound data activation" width="480"/>
</p>

<p align="center">
  <strong>Not less data. Better-governed data.</strong><br/>
  <strong>Not weaker AI insights. Insights with an auditable right to exist.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-blue.svg" alt="License"/></a>
  <img src="https://img.shields.io/badge/status-Phase%203A%20implemented-brightgreen" alt="Project status"/>
  <img src="https://img.shields.io/badge/platform-DataHub-0066FF" alt="Built on DataHub"/>
  <img src="https://img.shields.io/badge/hackathon-Open%20%2F%20Wildcard-orange.svg" alt="Hackathon category"/>
</p>

---

## Hackathon entry

**Category:** Open / Wildcard (regulatory automation), with an **Agents That Do Real Work** write-back beat.

RegLineage is a **DataHub Skill backed by a governed execution runtime**. It complements DataHub's Analytics Agent rather than rebuilding text-to-SQL: the skill handles discovery and explanation while deterministic application code owns authorization, execution, approval, and publication.

```text
question → governed discovery → policy gate → dual human approvals
        → aggregate-only DuckDB → DataHub write-back → fresh trust receipt
        → read-only MCP discovery by the next agent
```

**Offline rehearsal (no live GMS required):**

```shell
export REGLINEAGE_TOKENIZATION_KEY="replace-with-a-secure-demo-key-of-32-bytes!!"
uv run python scripts/rehearse_phase3a_demo.py   # golden path + drift + unsupported dims
uv run python -m reglineage serve                # open http://127.0.0.1:8000
```

The final judged recording uses authenticated DataHub Core plus the pinned read-only MCP server; the offline rehearsal is a deterministic fallback, not integration evidence.

Judged path: [`docs/phase-3a/demo-runbook.md`](docs/phase-3a/demo-runbook.md) · Video shot list: [`docs/phase-3a/video-shot-list.md`](docs/phase-3a/video-shot-list.md) · Fit thesis: [`docs/phase-3a/hackathon-fit.md`](docs/phase-3a/hackathon-fit.md)

**Sample artifacts for judges**

| Artifact | Where |
|---|---|
| Authenticated MCP contract evidence (30/30) | [`docs/phase-3a/mcp-contract-evidence.json`](docs/phase-3a/mcp-contract-evidence.json) |
| Native DataHub profile evidence | [`docs/phase-2c/metadata-profile-evidence.json`](docs/phase-2c/metadata-profile-evidence.json) |
| Captured MCP discovery (post-publish inheritance) | [`docs/phase-2c/mcp-discovery-transcript.md`](docs/phase-2c/mcp-discovery-transcript.md) |
| Example approved Context Document body | [`docs/phase-2c/example-approved-context.md`](docs/phase-2c/example-approved-context.md) |
| Reusable OSS skill | [`skills/datahub-purpose-bound-analysis/`](skills/datahub-purpose-bound-analysis/) |
| Hosted deploy templates | [`Dockerfile`](Dockerfile), [`render.yaml`](render.yaml) |

Wildcard moment: after plan approval, **Challenge: change policy** → `APPROVAL_INVALIDATED`. DataHub is load-bearing control-plane state, not decorative RAG.

---

## What is RegLineage?

RegLineage is a **purpose-bound data activation layer** built on [DataHub](https://datahub.com/). It deterministically authorizes protected analytics and publishes approved, searchable context that later agents can discover.

Privacy is a hard constraint — not the product goal. The goal is to let companies safely use *more* data than they otherwise would, because every use is traceable, purpose-bound, and governed.

> **Maximize** insight quality and business value  
> **Subject to** user permissions, disclosed purposes, legal restrictions, and security requirements

<p align="center">
  <img src="docs/images/App_icon_baby_blue_transparent.png" alt="RegLineage app icon" width="120"/>
</p>

---

## How it works

Every analysis follows the same path: a structured request in, a governed result out.

```text
Business question → Purpose Contract → live DataHub field governance
        + approved DataHub context → deterministic policy gate → plan approval
        → protected DuckDB execution → runtime attestation → result approval
        → DataHub publication → fresh trust receipt
```

Three ideas hold it together:

**Purpose Contract** — Every analysis declares its question, purpose, data categories, prohibited outputs, and review level. This stops scope creep (e.g. product analytics silently becoming ad targeting).

**Policy Gate** — A deterministic layer an LLM cannot override. For each field it decides how data may be used: raw exposure, tokenized identity resolution, secure compute only, derived features, or deny. Using data does not always mean showing it to the model.

**Data Use Passport** — Before planning or execution, RegLineage normalizes live field schema, classifications, ownership, domain, purposes, processing rules, retention, and native `datasetProfile` health into a stable metadata snapshot. Missing, stale, or ambiguous evidence fails closed.

---

## Why DataHub

DataHub provides the lineage, ownership, glossary, schema, and metadata layer that legal text and raw tables alone cannot. RegLineage reads field governance to plan analyses, then writes an aggregate output Dataset, DataFlow, DataJob, lineage, and globally searchable approved Context Document. The Context Document anchors the approved hashes; it is integrity evidence, not proof of reviewer identity or non-repudiation.

RegLineage deliberately follows DataHub's [metadata-serving architecture](https://docs.datahub.com/docs/architecture/metadata-serving): search is discovery only, exact aspect reads are governance authority, the graph supplies lineage, and the time-series `datasetProfile` aspect supplies health. Each passport records separate fingerprints for schema, ownership, domain, classification, policy properties, and profile evidence, so a stale approval reports what changed instead of a generic mismatch.

---

## Current status

This repo is the DataHub Hackathon entry. Implementation is incremental:

| Phase | Focus | Status |
|---|---|---|
| 1A–1B | Regulatory corpus, deterministic matching, citation validation, human review, publication gate | Complete |
| 2A | Analytics contracts, field/join policy gate, synthetic metadata | Complete |
| 2B | Restricted compilation, HMAC linkage, DuckDB execution, runtime attestation, suppression | Complete |
| 2C | Live field governance, verified aggregate publication, searchable Context Document | Implemented; authenticated MCP contract and post-publish discovery captured |
| 3A | Guided analyst copilot, approved-context binding, explicit gates, drift challenge, fresh trust receipt | Implemented |
| 3B–4 | More vetted templates and production hardening | Planned |

The current validation scenario uses the **California Delete Act** (DROP regulations, §§ 7612–7614) with three synthetic policies and thirteen expected findings. See [`evaluation/README.md`](evaluation/README.md) for details. The optional model guides catalog navigation only; deterministic code still owns policy, SQL compilation, execution, approvals, and publication.

## Quickstart

### 1. Synthetic frontend

This path needs no DataHub or OpenAI credentials. It uses the scripted navigation provider, synthetic catalog/data, and an in-memory publisher:

```shell
REGLINEAGE_AGENT_DB=/tmp/reglineage-ui-review.db \
REGLINEAGE_TOKENIZATION_KEY="$(openssl rand -hex 32)" \
uv run python -m reglineage serve --port 8766
```

Open `http://127.0.0.1:8766/?demo=1` in a private window.

### 2. Live DataHub frontend

Store the dedicated read-only PAT in macOS Keychain, then load it only into the backend process:

```zsh
read -s "REGLINEAGE_PAT?DataHub read-only PAT: "
echo
security add-generic-password \
  -a "$USER" \
  -s reglineage-datahub-readonly \
  -w "$REGLINEAGE_PAT" \
  -U
unset REGLINEAGE_PAT

export DATAHUB_GMS_TOKEN="$(
  security find-generic-password \
    -a "$USER" \
    -s reglineage-datahub-readonly \
    -w
)"
export DATAHUB_GMS_URL="http://localhost:8080"
export REGLINEAGE_DATAHUB_MODE=live

REGLINEAGE_AGENT_DB=/tmp/reglineage-live-ui.db \
REGLINEAGE_TOKENIZATION_KEY="$(openssl rand -hex 32)" \
uv run python -m reglineage serve --port 8766
```

Optionally set `OPENAI_API_KEY` and `REGLINEAGE_AGENT_MODEL` before launch to use OpenAI for strict navigation directives. Without both, the scripted provider runs the same deterministic workflow. The PAT remains server-side; browser responses contain only status labels, URNs, aggregate evidence, and hashes.

### 3. External MCP verification

The existing `datahub-readonly` Codex server is a separate post-publication verifier. Its current configuration pins `mcp-server-datahub==0.6.0`, forwards the PAT only by environment-variable name, exposes exactly seven tools, and disables document, mutation, and user tools:

```toml
[mcp_servers.datahub-readonly]
command = "uvx"
args = ["mcp-server-datahub==0.6.0"]
env_vars = ["DATAHUB_GMS_TOKEN"]
enabled_tools = ["search", "get_entities", "list_schema_fields", "get_lineage", "get_lineage_paths_between", "search_documents", "grep_documents"]

[mcp_servers.datahub-readonly.env]
DATAHUB_GMS_URL = "http://localhost:8080"
SAVE_DOCUMENT_TOOL_ENABLED = "false"
TOOLS_IS_MUTATION_ENABLED = "false"
TOOLS_IS_USER_ENABLED = "false"
```

With the Keychain-backed token exported, validate the SDK and configuration without printing the PAT:

```zsh
.venv/bin/python scripts/mcp_preflight.py
npx skills add ./skills/datahub-purpose-bound-analysis -a codex -y --copy
```

Restart Codex after installing the skill or changing MCP configuration. Then use `/mcp` and run one read-only `search` call; configuration status alone does not prove authentication. `Auth: Unsupported` in `codex mcp list` is expected for this local STDIO server because authentication is supplied through the explicitly forwarded environment variable, not MCP OAuth. Do not re-register `datahub-readonly` unless it disappears. See the official [Codex MCP configuration model](https://learn.chatgpt.com/docs/extend/mcp).

### Connections and authority

| Credential | Backend use | Never exposed to |
|---|---|---|
| `DATAHUB_GMS_TOKEN` | Live SDK reads/writes and read-only MCP authentication | Browser, API responses, SQLite, repository |
| `REGLINEAGE_TOKENIZATION_KEY` | HMAC tokenization of join identifiers | DataHub, MCP, OpenAI |
| `OPENAI_API_KEY` | Optional strict navigation directives | Frontend, DataHub |
| `REGLINEAGE_AGENT_MODEL` | Optional model selection; not secret | N/A |

The browser calls FastAPI; FastAPI uses SDK gateways. MCP never connects to the frontend and remains externally configured and browser-uninspectable. The installed skill contributes instructions and the seven-tool read-only allowlist, not credentials or execution authority. RegLineage's deterministic service owns policy, fixed SQL, approvals, execution, and publication. DataHub Analytics Agent is complementary and is not a runtime dependency.

The synthetic app seeds two approved DataHub Context Documents (`DATA_USE_POLICY` authorizes; `REGULATORY_IMPACT` informs), interprets the request into a hash-bound `AnalysisIntent`, and binds their snapshot hashes into the plan. After publication, **Verify fresh DataHub state** issues a separate trust receipt from a new graph read. The **Challenge: change policy** control demonstrates that post-approval governance drift invalidates approval and blocks execution or publication.

The only executable template is `fitness_week_2_abandonment`. Age-band and coarse-region grouping requests return `EXECUTION_TEMPLATE_UNSUPPORTED`; governance eligibility is not misrepresented as an available compiler. The optional OpenAI adapter selects typed navigation directives and interprets intent; a deterministic provider remains available for offline demos and provider failure.

Container and Render deployment templates are included in [`Dockerfile`](Dockerfile) and [`render.yaml`](render.yaml). The reusable upstream-oriented skill is in [`skills/datahub-purpose-bound-analysis/`](skills/datahub-purpose-bound-analysis/) — package the same purpose-bound pattern for other DataHub agents. See the [Phase 3A demo runbook](docs/phase-3a/demo-runbook.md) for the judged path and [`docs/phase-3a/video-shot-list.md`](docs/phase-3a/video-shot-list.md) for the ≤3-minute Devpost recording order.

The RegLineage skill permits only `search`, `get_entities`, `list_schema_fields`, `get_lineage`, `get_lineage_paths_between`, `search_documents`, and `grep_documents`. It cannot save documents, mutate catalog metadata, fetch dataset queries, execute SQL, approve, or publish.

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
Live DataHub schema + field governance + datasetProfile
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

Unit, capability, and e2e suites run without DataHub. The [live verification record](docs/phase-2c/live-verification.md) covers the local DataHub Core integration suite, which skips when GMS is unavailable. MCP discovery is a separate read-only Codex step documented in [`docs/phase-2c/mcp-discovery-transcript.md`](docs/phase-2c/mcp-discovery-transcript.md); no PAT or local MCP configuration belongs in this repository.

The Phase 3A authenticated agent contract is opt-in and fails when explicitly run
without a PAT:

```shell
RUN_DATAHUB_INTEGRATION=1 DATAHUB_GMS_TOKEN="<local-datahub-pat>" \
  uv run python -m unittest tests.integration.test_agent_datahub_contract -v
```

See the [Phase 3A test evidence matrix](docs/phase-3a/test-evidence.md) for the
DataHub scenarios adapted to RegLineage.

The read-only MCP contract uses `mcp-server-datahub==0.6.0` and the official healthcare sample pinned at `a6479c691dd2a40dd89563396d9c8b2b28bee83c`. After ingesting that sample, run:

```shell
DATAHUB_GMS_URL="http://localhost:8080" \
DATAHUB_GMS_TOKEN="<local-datahub-pat>" \
DATAHUB_SAMPLE_ROOT="/path/to/static-assets/datasets/healthcare" \
uv run python scripts/probes/datahub_mcp_contract_probe.py
```

The probe fails—not skips—when the sample pin, credentials, authentication, tool exposure, MCP behavior, SDK agreement, or leakage checks fail. Its redacted observed result is [`docs/phase-3a/mcp-contract-evidence.json`](docs/phase-3a/mcp-contract-evidence.json).

## Known limitations

- The four input datasets and permission snapshots are synthetic. Their quality and freshness evidence is emitted and read through native DataHub `datasetProfile` time-series aspects, but it is derived from the repository's deterministic fixture sources rather than an external warehouse profiler.
- Core 1.5 field structured-property read-back varies by deployment. Phase 2C prefers it and otherwise uses only the namespaced `SchemaField.jsonProps.reglineage` compatibility object; partial metadata fails closed.
- There is no arbitrary SQL, general analytics engine, production authentication/consent service, background worker, or digital-signature infrastructure.
- The Context Document externally anchors content and approval hashes, but does not establish reviewer non-repudiation.
- The Devpost gallery comparison must be rerun when the official gallery is available; this repository makes no submission-by-submission claims. Position against criteria in [`docs/phase-3a/hackathon-fit.md`](docs/phase-3a/hackathon-fit.md).
---

## Boundaries

RegLineage does not provide legal advice, declare compliance, or publish unreviewed conclusions. Outputs use language like **potential impact** and **requires legal review**. A lineage path proves technical dependency — not legal applicability.

---

<p align="center">
  <img src="docs/images/App_icon_baby_blue_transparent.png" alt="RegLineage icon" width="80"/>
</p>

<p align="center">
  <strong>RegLineage — from business question to governed, auditable data activation.</strong>
</p>
