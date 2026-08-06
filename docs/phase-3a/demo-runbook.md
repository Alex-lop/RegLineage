# Current judge demo runbook

Use [`../submission/shot-script.md`](../submission/shot-script.md) for the 2:55 edit. This runbook is the operator sequence.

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
9. Strictly reread all published state and issue the receipt.
10. Restore captured policy and field-governance aspects in `finally` and compare their hashes.

Append `--mcp` only when a separate read-only MCP verifier is configured; the command then requires `INDEPENDENT_MCP_VERIFIED`.

This automated rehearsal is acceptance infrastructure, not the recorded judge mutation. Receipt and MCP evidence support the product proof and stay out of the main cut.

## Recorded browser judge sequence

```shell
uv run python -m reglineage serve --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/?demo=1`. Presenter mode truncates hashes but does not automate either approval. The submitted plan and result reviewer principals are workflow inputs; the demo does not authenticate identity.

Follow [`../submission/shot-script.md`](../submission/shot-script.md):

1. Open on the completed Insight Brief: 78.3% (18 of 23) versus 20.0% (5 of 25), +58.3 points and 3.9×, with the randomized-test boundary and low causal confidence.
2. Start a fresh registered analysis, show the exact DataHub-controlled use contract, and pass the explicit plan gate.
3. In a separate terminal, invoke the direct DataHub-admin utility outside RegLineage:

   ```shell
   uv run python scripts/datahub_admin_mutation.py deny
   ```

4. Refresh DataHub and show the changed `customer_profiles#email` processing-governance aspect.
5. Click Execute in RegLineage. Confirm the browser refetches persisted `APPROVAL_INVALIDATED` and says: **DataHub changed. Source gateway not called. Prior approval revoked. Fresh plan required.** Confirm the counting source gateway did not change.
6. Restore the seeded processing governance and verify fresh DataHub readback from the separate terminal:

   ```shell
   uv run python scripts/datahub_admin_mutation.py restore
   ```

7. Create and approve a new plan, execute once, and show the Insight Brief. Do not display an overall input total or the withheld cohort's dimensions or size.
8. Pass the separate result and publication gates, then open one governed DataHub Context Document or output Dataset with lineage.

The admin utility is hard-scoped to the loopback live demo field and requires `REGLINEAGE_LIVE_DEMO_MUTATIONS_ENABLED=true`. Always run `restore` if recording is interrupted; restoration does not revive the stale approval.

Say “action-triggered revalidation,” “bounded descriptive insight,” and “snapshot integrity.” Never claim continuous monitoring, causality, forecasted lift, compliance/lawfulness, authenticated identity, fresh enterprise consent, or source truth.
