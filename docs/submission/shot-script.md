# Sub-three-minute shot script

Target: 2:40. Record only secret-free browser and DataHub views, leaving 20 seconds of submission buffer.

| Time | Screen | Script |
|---|---|---|
| 0:00–0:16 | Product question and completed synthetic Insight Brief | “A product lead asks what to test next. Week-two abandonment is 78.3% in one eligible cohort versus 20.0% in another—a 3.9× descriptive contrast across several differing cohort dimensions.” |
| 0:16–0:35 | Start registered analysis; show plain-language contract | “Organization-approved policy and human review define the allowed use. DataHub serves the current policy and field evidence; RegLineage resolves and enforces this registered contract.” |
| 0:35–0:46 | Plan gate | “The privacy reviewer must approve this exact plan. The demo records the submitted reviewer name but does not authenticate identity.” |
| 0:46–1:03 | DataHub admin surface outside RegLineage | “An administrator now changes email processing governance directly in DataHub. RegLineage did not make this change.” |
| 1:03–1:28 | Execute, then refresh persisted red state | “This analysis was approved. DataHub changed. RegLineage refused to touch the data. Backend evidence shows zero gateway invocations, zero source opens, and zero successful loads; refresh preserves the invalidation.” |
| 1:28–1:36 | Jump cut: restoration and fresh-plan evidence | “Restoration does not revive stale approval. This fresh run has a newly reviewed plan.” |
| 1:36–2:08 | Insight Brief and result gate | “Two permission-ineligible records were excluded and one small cohort was withheld. The brief proposes designing—not rolling out—a randomized test that isolates one plan-experience factor. A product decision is still required; this contrast identifies neither cause, the best factor, nor expected lift.” |
| 2:08–2:29 | Publish; open one DataHub artifact | “After separate result approval, RegLineage publishes one governed aggregate result. Point-in-time readback verifies the recorded graph and persisted execution-time source-anchor hash, not current source contents.” |
| 2:29–2:40 | Close | “Decision-ready descriptive evidence under a revocable contract—not compliance, causality, identity proof, or continuous monitoring.” |

Use the separate DataHub-admin utility for the recorded mutation and restoration:

```shell
uv run python scripts/datahub_admin_mutation.py deny
uv run python scripts/datahub_admin_mutation.py restore
```

It is independent of the RegLineage web/session APIs and is guarded to live loopback DataHub with explicit mutation enablement.

Do not show an in-app drift control, inactive-policy prelude, scenario ceiling, second learning question, full restoration/replay, receipt tour, hashes, token, `.env`, DuckDB path, raw email, identifier, permission row, biometric value, overall input total, or suppressed dimensions/size. The governance mutation must be a direct DataHub-admin action outside RegLineage.
