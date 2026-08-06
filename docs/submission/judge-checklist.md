# Judge checklist

> **Current status:** automated live loopback integration passed, but the real external-mutation browser screenshot and video are pending. No capture artifact is currently committed.

## Before recording

- [ ] `uv sync --locked` and all offline acceptance commands pass.
- [ ] Live DataHub URL/token and 32+ byte tokenization key are set only in the process environment.
- [ ] `REGLINEAGE_DATAHUB_MODE=live`, `REGLINEAGE_DUCKDB_PATH`, and explicit live mutation enablement are set; `uv run python scripts/datahub_admin_mutation.py deny` and `restore` are rehearsed outside RegLineage with fresh readback.
- [ ] `bootstrap-demo --replace` succeeds against disposable `reglineage_probe_` entities.
- [ ] Live rehearsal restores policy and email-governance aspect hashes exactly.
- [ ] Browser is on the completed Insight Brief at `http://127.0.0.1:8000/?demo=1`; DataHub contains no secret-bearing tabs.
- [ ] `/api/system/status` reports `"agent_provider":"SCRIPTED"`; the recorded demo does not enable the optional model.
- [ ] The approval surfaces visibly disclose that workflow identities are not authenticated.

## Required proof beats

- [ ] Opening brief shows the synthetic 78.3% (18 of 23) versus 20.0% (5 of 25), +58.3-point and 3.9× descriptive contrast, and states that cohorts differ across difficulty, workout frequency, tier, and recovery trend.
- [ ] A fresh registered analysis explains the authority split: organization-approved policy and human review define allowed use; regulatory evidence may restrict; configured source flags determine eligible demo records; DataHub serves current governing evidence; RegLineage resolves and enforces the registered contract.
- [ ] The contract shows four datasets, permitted fields/joins, tokenized linkage, secure-only biometrics, aggregate-only output, minimum cohort 20, expiry, and allowed workflow reviewer.
- [ ] Plan approval is explicit and labeled as an unauthenticated demo workflow gate.
- [ ] A direct DataHub-admin action outside RegLineage changes the email processing-governance aspect, and the changed aspect is visible in DataHub.
- [ ] Failed Execute immediately refetches persisted `APPROVAL_INVALIDATED` and says: “This analysis was approved. DataHub changed. RegLineage refused to touch the data.”
- [ ] Backend-derived persisted session telemetry—not a frontend inference—shows zero gateway invocations, source-open attempts, and successful source loads after invalidation; refresh preserves the state and telemetry.
- [ ] Restoration requires a new plan and approval before exactly one external execution.
- [ ] The newly approved execution produces the expected nonzero gateway telemetry.
- [ ] The brief shows two permission exclusions and one withheld cohort without an overall input total, suppressed dimensions, or suppressed size.
- [ ] The brief proposes designing—not rolling out—a randomized test that isolates one plan-experience factor; a product decision remains required, and the multifactor contrast identifies neither cause, the best factor, nor expected lift.
- [ ] Result approval and publication authorization are visibly separate.
- [ ] DataHub shows the governed aggregate Dataset, Flow, Job, Context Document, and lineage; strict point-in-time readback passes without claiming current source freshness.
- [ ] Receipt details stay out of the main cut; the publication shot shows only the governed artifact and lineage.

## Before submission

- [ ] Video duration is 2:35–2:45 and contains no secrets or raw data.
- [ ] Screenshot and video files actually exist and were inspected; they show the real application `APPROVAL_INVALIDATED` state caused by an external DataHub-admin mutation.
- [ ] The exact submission commit reproduces from a clean clone; the public Apache-2.0 repository and CI are green, and no absolute developer paths remain.
- [ ] The hosted walkthrough is clearly labeled synthetic and makes no live-DataHub claim.
- [ ] Video, hosted project, homepage, and repository links are added only after each resolves successfully.
