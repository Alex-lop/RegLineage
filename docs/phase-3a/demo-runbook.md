# Superseded Phase 3A fitness demo runbook

> **Superseded legacy fitness demo:** this document is retained as historical development evidence. Do not use its commands or claims for the current recording. The canonical NYC Taxi operator path is [`../submission/UI_DEMO_RUNBOOK.md`](../submission/UI_DEMO_RUNBOOK.md).

The material below describes the earlier synthetic fitness workflow.

## Deterministic rehearsal

```shell
uv sync --locked
uv run python scripts/rehearse_phase3a_demo.py
```

This creates a temporary external DuckDB source and in-memory DataHub adapter, freezes time/IDs, runs the missing-policy and metadata-drift failures, completes publication/readback, leakage-scans outputs, and byte-compares committed artifacts. Regenerate examples only after intentional contract changes:

```shell
uv run python scripts/rehearse_phase3a_demo.py --update-artifacts
```

## Live acceptance rehearsal

Set DataHub URL/token, a 32+ byte tokenization key, live mode, an exact DuckDB path, an agent DB path, and explicit mutation enablement. Use only disposable `reglineage_probe_` entities.

Set these outside the recorded window; replace placeholders without writing secrets to the repository:

```shell
export DATAHUB_GMS_URL=http://localhost:8080
export DATAHUB_GMS_TOKEN='<DataHub application PAT>'
export REGLINEAGE_DATAHUB_MODE=live
export REGLINEAGE_DUCKDB_PATH=/tmp/reglineage-live-source.duckdb
export REGLINEAGE_AGENT_DB=/tmp/reglineage-live-capture.db
export REGLINEAGE_TOKENIZATION_KEY='<secret with at least 32 bytes>'
export REGLINEAGE_LIVE_DEMO_MUTATIONS_ENABLED=true
unset OPENAI_API_KEY REGLINEAGE_AGENT_MODEL
```

```shell
uv run python -m reglineage bootstrap-demo --replace
uv run python scripts/rehearse_phase3a_demo.py --mode live
```

The live rehearsal performs and asserts:

1. Bootstrap external DuckDB and seed DataHub.
2. Deactivate the policy and prove the registered analysis has no reviewable plan.
3. Restore policy and approve a plan.
4. Change `customer_profiles#email` governance and prove execution invalidates without a DuckDB load.
5. Restore metadata and create a fresh approved plan.
6. Execute externally; verify two permission exclusions, two visible cohorts, and one withheld cohort without displaying a reconstructive overall total.
7. Approve the result separately.
8. Publish Dataset, Flow, Job, dataset/column lineage, and Context Document.
9. Strictly reread the published DataHub graph and persisted execution anchors, then issue the point-in-time receipt without claiming current source freshness.
10. Restore captured policy and field-governance aspects in `finally` and compare their hashes.

Technical optional tooling only: `--mcp` invokes a separately configured read-only verifier. Its current submission status is non-claiming `SKIPPED`; it is not submission evidence or part of the recorded demo.

This automated rehearsal is acceptance infrastructure, not the recorded judge mutation. Receipt details stay out of the main cut.

## Recorded browser judge sequence

```shell
uv run python -m reglineage serve --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/?demo=1`. Presenter mode truncates hashes but does not automate either approval. The submitted plan and result reviewer principals are workflow inputs; the demo does not authenticate identity.
Before recording, confirm `/api/system/status` reports `"agent_provider":"SCRIPTED"`.

Follow [`../submission/shot-script.md`](../submission/shot-script.md):

1. Open on the completed synthetic Insight Brief: 78.3% (18 of 23) versus 20.0% (5 of 25), +58.3 points and 3.9×. State that the cohorts differ across difficulty, workout frequency, tier, and recovery trend.
2. Start a fresh registered analysis and show the authority split: organization-approved policy and human review define allowed use; regulatory evidence may restrict; configured source flags determine eligible demo records; DataHub serves current governing evidence; RegLineage resolves and enforces the contract. Pass the explicit plan gate.
3. In a separate terminal, invoke the direct DataHub-admin utility outside RegLineage:

   ```shell
   uv run python scripts/datahub_admin_mutation.py deny
   ```

4. Refresh DataHub and show `reglineage_probe_customer_profiles#email` change from `ALLOW_TOKENIZED` to `DENY`.
5. Click Execute in RegLineage. Confirm the browser refetches persisted `APPROVAL_INVALIDATED`, backend telemetry shows zero gateway invocations, source-open attempts, and successful loads, and the presenter says: **This analysis was approved. DataHub changed. RegLineage refused to touch the data.** Refresh RegLineage and confirm the invalidation and telemetry remain.
6. Restore the seeded processing governance and verify fresh DataHub readback from the separate terminal:

   ```shell
   uv run python scripts/datahub_admin_mutation.py restore
   ```

7. Create and approve a new plan, execute once, and show the Insight Brief. State: **Propose designing—not rolling out—a randomized test that isolates one plan-experience factor. A product decision is still required; the multifactor contrast identifies neither cause, the best factor, nor expected lift.** Do not display an overall input total or the withheld cohort's dimensions or size.
8. Pass the separate result and publication gates, then open one governed DataHub Context Document or output Dataset with lineage. Describe readback as point-in-time verification of the recorded graph and persisted execution-time source-anchor hash, not current source contents.

The admin utility is hard-scoped to the loopback live demo field and requires `REGLINEAGE_LIVE_DEMO_MUTATIONS_ENABLED=true`. Always run `restore` if recording is interrupted; restoration does not revive the stale approval.

In the main cut, do not narrate the restoration/replay mechanics; edit from the persisted refusal to the newly approved run. Never claim continuous monitoring, causality, forecasted lift, compliance/lawfulness, authenticated identity, fresh enterprise consent, or source truth.

## Pending manual capture checklist

No browser screenshot or recording is currently committed. Before changing that status, Alex must capture and inspect these intended artifacts; this checklist names targets only and does not claim that the files exist:

1. `docs/submission/captures/01-datahub-email-denied.png` — the DataHub field view showing `reglineage_probe_customer_profiles#email` set to `DENY` by the external admin action.
2. `docs/submission/captures/02-reglineage-invalidation-zero-gateway.png` — failed Execute with persisted `APPROVAL_INVALIDATED` and backend-derived zero gateway telemetry.
3. `docs/submission/captures/03-reglineage-invalidation-after-refresh.png` — the same invalidation and telemetry after a RegLineage page refresh.
4. `docs/submission/captures/04-fresh-insight-brief.png` — a newly approved synthetic aggregate Insight Brief with the multifactor descriptive contrast and cautious experiment-design proposal.
5. `docs/submission/captures/05-datahub-published-lineage.png` — one published DataHub output artifact with lineage.
6. `docs/submission/captures/reglineage-demo-2m40s.mp4` — a single secret-free 2:35–2:45 edit containing the canonical proof beats; if repository size is a concern, host the inspected video externally and record only its verified link in the submission.

Inspect every artifact for tokens, credentials, raw customer values, identifiers, permission rows, biometric values, local source paths, and suppressed cohort dimensions or size before documenting it as captured.
