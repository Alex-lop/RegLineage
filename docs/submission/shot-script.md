# Sub-three-minute shot script

Target: 2:55. Record only secret-free browser and DataHub views.

| Time | Screen | Script |
|---|---|---|
| 0:00–0:20 | Completed Insight Brief | “Week-two abandonment is 78.3% in one approved cohort versus 20.0% in another—a 58.3-point, 3.9× descriptive gap. That supports a randomized plan-experience test, not individual targeting or a causal claim.” |
| 0:20–0:45 | Start registered analysis; show use contract | “DataHub determines the four sources, permitted fields and joins, tokenized linkage, secure-only biometrics, aggregate-only output, minimum cohort of 20, expiry, and required workflow reviewers.” |
| 0:45–0:58 | Plan gate | “A person must explicitly approve this exact contract. This demo checks the submitted reviewer principal but does not authenticate identity.” |
| 0:58–1:20 | DataHub admin surface outside RegLineage | “Now an administrator changes the email processing-governance aspect directly in DataHub. RegLineage did not make this change.” |
| 1:20–1:42 | Execute; persisted red state | “DataHub changed. Source gateway not called. Prior approval revoked. Fresh plan required. The source-load count did not change.” |
| 1:42–2:10 | Restore DataHub; new plan, approval, execute | “Restoration does not revive stale approval. A new plan and approval are required before the fixed read-only analysis can execute.” |
| 2:10–2:32 | Insight Brief and result gate | “Two permission-ineligible records were excluded, and one small cohort is withheld without its dimensions or size. About 13 fewer abandonments per 23 is only a scenario ceiling. Causal confidence and generalizability are low.” |
| 2:32–2:48 | Publish; open one DataHub artifact | “After separate result and publication authorization, RegLineage writes one governed aggregate result with lineage and verifies the recorded snapshot through fresh readback.” |
| 2:48–2:55 | Scope footer | “Useful descriptive insight when authorized; zero stale source access when DataHub changes. Snapshot integrity—not compliance, causality, or identity proof.” |

Use the separate DataHub-admin utility for the recorded mutation and restoration:

```shell
uv run python scripts/datahub_admin_mutation.py deny
uv run python scripts/datahub_admin_mutation.py restore
```

It is independent of the RegLineage web/session APIs and is guarded to live loopback DataHub with explicit mutation enablement.

Do not show an in-app drift control, inactive-policy prelude, receipt tour, MCP walkthrough, token, `.env`, DuckDB path, raw email, identifier, permission row, biometric value, overall input total, or suppressed dimensions/size. The governance mutation must be a direct DataHub-admin action outside RegLineage.
