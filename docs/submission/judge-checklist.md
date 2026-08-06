# Judge checklist

## Before recording

- [ ] `uv sync --locked` and all offline acceptance commands pass.
- [ ] Live DataHub URL/token and 32+ byte tokenization key are set only in the process environment.
- [ ] `REGLINEAGE_DATAHUB_MODE=live`, `REGLINEAGE_DUCKDB_PATH`, and explicit live mutation enablement are set; `uv run python scripts/datahub_admin_mutation.py deny` and `restore` are rehearsed outside RegLineage with fresh readback.
- [ ] `bootstrap-demo --replace` succeeds against disposable `reglineage_probe_` entities.
- [ ] Live rehearsal restores policy and email-governance aspect hashes exactly.
- [ ] Browser is on the completed Insight Brief at `http://127.0.0.1:8000/?demo=1`; DataHub contains no secret-bearing tabs.
- [ ] The approval surfaces visibly disclose that workflow identities are not authenticated.

## Required proof beats

- [ ] Opening brief shows 78.3% (18 of 23) versus 20.0% (5 of 25), +58.3 points, 3.9×, and about 13 as a scenario ceiling rather than forecasted lift.
- [ ] A fresh registered analysis shows exact policy, four datasets, permitted fields/joins, tokenized linkage, secure-only biometrics, aggregate-only output, minimum cohort 20, expiry, and allowed workflow reviewer.
- [ ] Plan approval is explicit and labeled as an unauthenticated demo workflow gate.
- [ ] A direct DataHub-admin action outside RegLineage changes the email processing-governance aspect, and the changed aspect is visible in DataHub.
- [ ] Failed Execute immediately refetches persisted `APPROVAL_INVALIDATED` and states that DataHub changed, the source gateway was not called, prior approval was revoked, and a fresh plan is required.
- [ ] The counting source gateway remains unchanged after invalidation.
- [ ] Restoration requires a new plan and approval before exactly one external execution.
- [ ] The brief shows two permission exclusions and one withheld cohort without an overall input total, suppressed dimensions, or suppressed size.
- [ ] The brief labels the result descriptive, causal confidence and generalizability low, and the action a randomized-test proposal without individual or biometric assignment.
- [ ] Result approval and publication authorization are visibly separate.
- [ ] DataHub shows the governed aggregate Dataset, Flow, Job, Context Document, and lineage; strict readback passes.
- [ ] Receipt and MCP evidence stay out of the main cut. MCP is claimed only if a current run returns `INDEPENDENT_MCP_VERIFIED`.

## Before submission

- [ ] Video duration is under 3:00 and contains no secrets or raw data.
- [ ] Screenshot is the real application `APPROVAL_INVALIDATED` state caused by an external DataHub-admin mutation.
- [ ] The exact submission commit reproduces from a clean clone; the public Apache-2.0 repository and CI are green, and no absolute developer paths remain.
- [ ] The hosted walkthrough is clearly labeled synthetic and makes no live-DataHub claim.
- [ ] Video, hosted project, homepage, and repository links are added only after each resolves successfully.
