<p align="center">
  <img src="docs/images/Horizontal_profile_baby_blue_transparent.png" alt="RegLineage — decision-ready governed insights" width="480"/>
</p>


RegLineage is a terminal-first governed MCP runtime for Claude Code, Codex, and other agents. It issues hash-bound capabilities for registered analyses, explicitly checks current DataHub and keyed source evidence, suspends only affected operations, proposes a deterministic safe repair, and lets a later agent inherit the approved correction without inheriting approval authority.

The included vertical slice still turns one registered California retention question into a decision-ready Insight Brief under a current governed use contract—and refuses stale approval before source access. The original regulatory workflow and fitness workflow remain available and independently tested.

**A decision-ready Insight Brief with a use contract that can be revoked.**

Organization-approved policy and explicit human workflow gates define the allowed use; regulatory evidence may only restrict it; configured source permission flags determine eligible demo records. DataHub stores and serves that governing evidence with schema, field governance, ownership, quality, lineage, and drift state. RegLineage owns the registered template, resolves and enforces the current contract, executes the fixed analysis, and frames the cautious experiment proposal. Neither DataHub nor RegLineage determines legal compliance or lawfulness.

RegLineage is not general analytics, text-to-SQL, continuous monitoring, a compliance or causality determination, authenticated approval, or an autonomous approver/publisher. Client and reviewer names are submitted labels, not authenticated identities.

The recorded demo uses deterministic guidance. When separately configured, an optional model may interpret bounded intent and return typed navigation directives; the service validates every directive. The model cannot authorize, author policy or SQL, access source rows, approve, execute, publish, mutate DataHub, or directly set or bypass workflow state.

## The decision and refusal judges can see

1. Open the completed synthetic Insight Brief: week-two abandonment is 78.3% (18 of 23) in one eligible cohort versus 20.0% (5 of 25) in another—a 58.3-point, 3.9× descriptive gap. The cohorts differ across plan difficulty, workout frequency, subscription tier, and recovery trend, so the observation identifies neither cause nor expected lift.
2. Start a fresh registered analysis, review its plain-language contract resolved from organization-approved policy and current evidence stored in DataHub, and pass the explicit demo plan gate. The submitted reviewer principal is not authenticated.
3. Outside RegLineage, use a direct DataHub-admin action to change `reglineage_probe_customer_profiles#email` processing governance.
4. Click Execute. The browser refetches persisted `APPROVAL_INVALIDATED`: **This analysis was approved. DataHub changed. RegLineage refused to touch the data.** Backend telemetry shows **0 gateway invocations, 0 source opens, and 0 successful loads**; refreshing the page preserves the invalidation and evidence.
5. Restore governance, then create and approve a new plan before executing the fixed template. Two permission-ineligible records are excluded; one small cohort is withheld without its dimensions or size.
6. Review the cautious proposal to design—not roll out—a randomized test that isolates one factor, then separately approve and publish one governed result to DataHub. A product decision remains required; strict graph readback and the scoped receipt are supporting evidence.

Exercise the deterministic source-boundary contract locally with:

```shell
uv sync --locked
uv run python scripts/rehearse_phase3a_demo.py
```

The rehearsal uses a temporary external DuckDB file, a deterministic in-memory DataHub adapter, fixed time/IDs, and byte-compares six redacted artifacts in [examples/reglineage](examples/reglineage/). It labels this evidence `LOCAL_DETERMINISTIC`; it does not claim live DataHub verification.

## Terminal-first runtime

The additive runtime wraps the same deterministic plan, source, execution, approval, and publication boundaries. MCP exposes exactly eight allowlisted tools: `list_registered_analyses`, `get_capability`, `issue_capability`, `check_capability`, `execute_registered`, `get_repair_proposal`, `get_correction_handoff`, and `inherit_correction`. It exposes no plan/result/repair approval, repair application, DataHub publication, SQL, policy authoring, or caller-selected mutation.

```shell
export REGLINEAGE_DATAHUB_MODE=synthetic
export REGLINEAGE_TOKENIZATION_KEY=local-runtime-key-at-least-32-bytes

codex mcp add reglineage \
  -- uv run python -m reglineage --db /absolute/path/reglineage-runtime.db mcp

claude mcp add --transport stdio reglineage \
  -- uv run python -m reglineage --db /absolute/path/reglineage-runtime.db mcp
```

Replace absolute paths and example keys locally; keep real secrets out of shell history, configuration, and version control. See [the terminal runtime contract](docs/runtime/terminal-first.md) for the flat CLI and complete safety contract. Change detection is explicit and action-triggered, not a watcher. The only registered repair restores `customer_profiles#email` from the observed demo `DENY` control to the fixed `ALLOW_TOKENIZED` control after a hash-bound human approval, compare-before-write, and fresh post-read. It never changes source rows. It opens a replacement analysis whose plan and result require independent approvals; old approvals never transfer. CLI control repair and correction publication require live loopback DataHub and explicit demo-mutation enablement; the synthetic graph is an in-process test boundary, not a cross-process publication store.

The existing browser plan review, result review, and publication routes remain the legacy fitness workflow. “Terminal-only” applies to the new repair-control and correction-publication transitions; it does not remove or weaken those legacy routes.

## Six-step governed flow

1. **Resolve policy.** Read every Context Document registered as applicable in the bounded demo corpus. Exactly one published, human-approved, active, effective, hash-consistent policy must authorize the purpose, datasets, fields, dimensions, aggregate output, cohort threshold, and reviewers. This does not claim completeness across an enterprise or legal universe; regulatory documents can restrict, never grant.
2. **Build the plan.** Read fresh DataHub schema and field governance. Data passports may tighten policy grants. Bind the plan to purpose, permission, policy-set, regulatory, and metadata snapshots.
3. **Approve and recheck.** Check the submitted reviewer principal against the policy's allowed principals; the demo does not authenticate that identity. Re-resolve policy and reread metadata; detected drift invalidates before source access.
4. **Execute externally.** In live mode, open the configured existing DuckDB read-only, validate the exact four-table schema against DataHub, filter adults and permissions, HMAC-fingerprint tables, tokenize email before joins, and execute only the fixed week-two compiler.
5. **Review the Insight Brief.** Expose the approved multifactor comparison, two permission exclusions, one withheld cohort, and limitations. The brief proposes designing—not rolling out—a randomized test that isolates one plan-experience factor. A product decision remains required; the observed contrast identifies neither cause, the best factor, nor expected lift. Enforce a separate result workflow gate; identity remains unauthenticated.
6. **Publish and verify.** After explicit authorization, publish the Dataset, Flow, Job, dataset/column lineage, and governed Context Document. Fresh DataHub readback verifies the published graph and persistence of the execution-time source-anchor hash; it does not reread current source tables. Missing evidence yields a visible failed receipt.

## Why DataHub is indispensable

| Boundary                  | DataHub evidence                                                                                             | What fails without it                                            |
| ------------------------- | ------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------- |
| Before analysis           | Registered applicable Context Documents, policy context, exact assets, schema, classifications, ownership, quality | Missing organization-approved policy or registered evidence → no plan |
| During approval/execution | Fresh policy-set and field-metadata fingerprints                                                             | Drift detected on action → `APPROVAL_INVALIDATED` before source query |
| After execution           | Flow, Job, output Dataset, schema, inlets/outlet, dataset and fine-grained lineage, Context Document anchors | Missing or inconsistent readback → failed receipt                |

Revalidation is action-triggered: RegLineage rereads DataHub when the user takes a lifecycle action. It does not continuously monitor validity or automatically rerun, reapprove, or republish an analysis.

## Synthetic quickstart

Requires Python 3.11 and [uv](https://docs.astral.sh/uv/).

```shell
uv sync --locked
REGLINEAGE_DATAHUB_MODE=synthetic \
REGLINEAGE_AGENT_DB=/tmp/reglineage-demo.db \
REGLINEAGE_TOKENIZATION_KEY=local-demo-tokenization-key-at-least-32-bytes \
uv run python -m reglineage serve --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000/?demo=1](http://127.0.0.1:8000/?demo=1). Synthetic application mode is the only mode that selects `FixtureSourceGateway`; application startup never seeds files or DataHub.

## Live/local integration

“Live” means SDK reads/writes against DataHub. A loopback GMS is local integration, not synthetic mode. Live execution has no fixture fallback and requires an existing external DuckDB path.

```shell
export DATAHUB_GMS_URL=http://localhost:8080
export DATAHUB_GMS_TOKEN='<application PAT with required read/write permissions>'
export REGLINEAGE_DATAHUB_MODE=live
export REGLINEAGE_DUCKDB_PATH=/tmp/reglineage-live-source.duckdb
export REGLINEAGE_TOKENIZATION_KEY=replace-with-a-secret-of-at-least-32-bytes
export REGLINEAGE_LIVE_DEMO_MUTATIONS_ENABLED=true

uv run python -m reglineage bootstrap-demo --replace
uv run python scripts/rehearse_phase3a_demo.py --mode live
uv run python -m reglineage serve --host 127.0.0.1 --port 8000
```

`bootstrap-demo --replace` exclusively creates/replaces the configured DuckDB file and seeds the four DataHub datasets, field governance, policy, and regulatory reference, then exits. The live rehearsal mutates only exact `reglineage_probe_` evidence and restores the captured policy and field-governance aspects in `finally`.

That automated mutation is acceptance infrastructure, not the judge path. The judge path changes the field-governance aspect through a direct DataHub-admin action outside RegLineage.

The MCP runtime is a local stdio control surface. Its synthetic mode is not live DataHub evidence; only an actually configured SDK read/write/readback run may be labeled live.

## Current evidence status

- The locked offline suites, deterministic external-source rehearsal, artifact comparison, and container health smoke are CI requirements.
- The zero-policy regression, external DuckDB execution, permission filtering, cohort suppression, strict publication/readback, and receipt failure matrix are automated.
- Committed examples are secret-free local evidence, not proof of a live DataHub run.
- Historical Phase 3A live loopback analytics integration passed with exact aspect restoration; the new runtime correction round-trip has not yet been run live and is not a recorded proof.
- The real external-mutation browser screenshot and video are **pending**; no capture artifact is currently committed.
- The hosted walkthrough uses synthetic application mode and is not evidence of live DataHub behavior.
- A final hackathon `GO` still requires the clean public submission commit to pass CI plus inspected, secret-free capture artifacts and verified public links.

## Receipt scope and limitations

A `VERIFIED` receipt proves that fresh DataHub readback observed the published entities, schema and lineage, persisted approved Context Document, graph-integrity anchors, and the persisted hash of the execution-time source anchor. It does **not** reread current source tables or prove that their current contents match the execution-time snapshot. It also does not prove legal compliance or advice, reviewer identity or non-repudiation, or source-data correctness/completeness.

Other deliberate limits: one registered analysis/template, deterministic aggregate SQL only, no raw-row extraction, no arbitrary SQL, no autonomous approval/publication, no fresh enterprise-consent verification, and no production identity/authentication system.

## Submission and engineering references

- [Judge runbook](docs/phase-3a/demo-runbook.md)
- [Architecture and trust boundaries](docs/phase-3a/architecture.md)
- [Automated evidence matrix](docs/phase-3a/test-evidence.md)
- [Devpost draft and judge assets](docs/submission/devpost.md)
- [Portable first-party DataHub Skill](skills/datahub-purpose-bound-analysis/SKILL.md)
- [Upstream contribution note](docs/upstream-contribution.md)

**Useful descriptive insight under a current governed contract; zero stale source access when drift is detected.**
