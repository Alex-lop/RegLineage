<p align="center">
  <img src="docs/images/Horizontal_profile_baby_blue_transparent.png" alt="RegLineage — purpose-bound data activation" width="480"/>
</p>


RegLineage turns one registered sensitive-data analysis into the strongest decision-ready insight DataHub currently permits—and refuses stale authorization before source access.

**The strongest decision-ready insight you are still authorized to use.**

For the registered California week-two retention analysis, DataHub determines the exact use contract. RegLineage enforces it at a read-only DuckDB boundary and returns an aggregate Insight Brief for deciding what to test next.

RegLineage is not general analytics, text-to-SQL, continuous monitoring, a compliance or causality determination, authenticated approval, or an autonomous agent.

## The decision and refusal judges can see

1. Open the completed Insight Brief: week-two abandonment is 78.3% (18 of 23) in one approved cohort versus 20.0% (5 of 25) in another—a 58.3-point, 3.9× descriptive gap supporting a bounded experiment proposal.
2. Start a fresh registered analysis, review the DataHub-controlled use contract, and pass the explicit demo plan gate. The submitted reviewer principal is not authenticated.
3. Outside RegLineage, use a direct DataHub-admin action to change `reglineage_probe_customer_profiles#email` processing governance.
4. Click Execute. The browser refetches persisted `APPROVAL_INVALIDATED`: **DataHub changed. Source gateway not called. Prior approval revoked. Fresh plan required.** The source-load count does not change.
5. Restore governance, then create and approve a new plan before executing the fixed template. Two permission-ineligible records are excluded; one small cohort is withheld without its dimensions or size.
6. Review and separately approve the bounded Insight Brief, then explicitly publish one governed result to DataHub. Strict readback and the scoped receipt are supporting evidence.

Exercise the deterministic source-boundary contract locally with:

```shell
uv sync --locked
uv run python scripts/rehearse_phase3a_demo.py
```

The rehearsal uses a temporary external DuckDB file, a deterministic in-memory DataHub adapter, fixed time/IDs, and byte-compares six redacted artifacts in [examples/reglineage](examples/reglineage/). It labels this evidence `LOCAL_DETERMINISTIC`; it does not claim live DataHub verification.

## Six-step governed flow

1. **Resolve policy.** Read the complete relevant Context Document set. Exactly one published, human-approved, active, effective, hash-consistent policy must authorize the purpose, datasets, fields, dimensions, aggregate output, cohort threshold, and reviewers. Regulatory documents can restrict, never grant.
2. **Build the plan.** Read fresh DataHub schema and field governance. Data passports may tighten policy grants. Bind the plan to purpose, permission, policy-set, regulatory, and metadata snapshots.
3. **Approve and recheck.** Check the submitted reviewer principal against the policy's allowed principals; the demo does not authenticate that identity. Re-resolve policy and reread metadata; detected drift invalidates before source access.
4. **Execute externally.** In live mode, open the configured existing DuckDB read-only, validate the exact four-table schema against DataHub, filter adults and permissions, HMAC-fingerprint tables, tokenize email before joins, and execute only the fixed week-two compiler.
5. **Review the Insight Brief.** Expose the approved comparison, effect size, scenario ceiling, two permission exclusions, one withheld cohort, limitations, and a bounded randomized-test proposal. Enforce a separate result workflow gate; identity remains unauthenticated.
6. **Publish and verify.** After explicit authorization, publish the Dataset, Flow, Job, dataset/column lineage, and governed Context Document. Freshly reread the actual graph and anchors; missing evidence yields a visible failed receipt. Publication and the receipt support the product claim rather than define it.

## Why DataHub is indispensable

| Boundary                  | DataHub evidence                                                                                             | What fails without it                                            |
| ------------------------- | ------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------- |
| Before analysis           | Context Documents, policy contract, exact assets, schema, classifications, ownership, quality                | No authorizing policy or incomplete governance → no plan         |
| During approval/execution | Fresh policy-set and field-metadata fingerprints                                                             | Drift detected on action → `APPROVAL_INVALIDATED` before source query |
| After execution           | Flow, Job, output Dataset, schema, inlets/outlet, dataset and fine-grained lineage, Context Document anchors | Missing or inconsistent readback → failed receipt                |
| Independent check         | Read-only DataHub MCP document/schema/lineage reads                                                          | `INDEPENDENT_MCP_VERIFIED`, `FAILED`, or non-claiming `SKIPPED`  |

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

That automated mutation is acceptance infrastructure, not the judge path. The recorded proof changes the field-governance aspect through a direct DataHub-admin action outside RegLineage.

Optionally append `--mcp` to require independent read-only MCP verification. A skipped MCP check never becomes a verification claim.

## Current evidence status

- The locked offline suites, deterministic external-source rehearsal, artifact comparison, and container health smoke are CI requirements.
- The zero-policy regression, external DuckDB execution, permission filtering, cohort suppression, strict publication/readback, and receipt failure matrix are automated.
- Committed examples are secret-free local evidence, not proof of a live DataHub run.
- The live loopback DataHub rehearsal passed with exact aspect restoration. A final hackathon `GO` still requires a clean public submission commit with green CI, a real browser screenshot proving external drift is refetched into the invalidated state with zero source access, and verified public links.

## Receipt scope and limitations

A `VERIFIED` receipt proves that recorded policy, metadata, source, approval, schema, and lineage snapshots match fresh observed DataHub state. It does **not** prove legal compliance or provide legal advice; authenticate a reviewer or provide non-repudiation; or prove source-data correctness/completeness.

Other deliberate limits: one registered analysis/template, deterministic aggregate SQL only, no raw-row extraction, no arbitrary SQL, no autonomous approval/publication, no fresh enterprise-consent verification, and no production identity/authentication system.

## Submission and engineering references

- [Judge runbook](docs/phase-3a/demo-runbook.md)
- [Architecture and trust boundaries](docs/phase-3a/architecture.md)
- [Automated evidence matrix](docs/phase-3a/test-evidence.md)
- [Devpost draft and judge assets](docs/submission/devpost.md)
- [Portable first-party DataHub Skill](skills/datahub-purpose-bound-analysis/SKILL.md)
- [Upstream contribution note](docs/upstream-contribution.md)

**Useful descriptive insight when authorized; zero stale source access when DataHub changes.**
