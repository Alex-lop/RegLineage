# Agent 1 — Capability Runtime Contract

- North-Star contract commit: PENDING_ACCEPTANCE
- Dependency commit: `bc1a8bfdfcc5046e1e0429c1a6f260d31cbde877`
- Canonical `docs/NORTH_STAR.md` Git blob hash: `1b82df07b15a7688cf8c7b99677ac73141254ea0`
- Status: PASS
- Alignment: ALIGNED

## OWNED REQUIREMENTS

| ID | Obligation | Status | Implementation path | Evidence |
|---|---|---|---|---|
| DEMO-02 | Provide sealed result candidates plus source, post-execution, release, mutation, and publication fencing | PASS | `src/reglineage/runtime/models.py`; `src/reglineage/runtime/store.py` | `test_event_during_execution_prevents_result_sealing_and_egress`; `test_event_between_computation_and_publication_stales_and_blocks_result` |
| DEMO-04 | Deterministically find intersecting lease, dataset, field, tool, and lineage | PASS | `CapabilityRuntime.assess_event` | `test_selective_pending_then_suspension_keeps_unrelated_capability_active` |
| DEMO-05 | Enter pending on event acceptance, fail closed at affected boundaries, suspend only the zone lease, preserve fallback | PASS | `CapabilityRuntime.assess_event`; `complete_revalidation`; `enforce_boundary` | `test_selective_pending_then_suspension_keeps_unrelated_capability_active`; `test_pending_blocks_only_event_intersecting_boundaries` |
| DEMO-10 | Activate only a separately verified replacement and terminally supersede the old lease | PASS | `issue_lease`; `complete_revalidation`; `supersede_lease` | `test_verified_replacement_supersedes_without_reviving_old_lease`; `test_datahub_outage_cannot_complete_revalidation_or_activate_replacement` |
| NS-01 | Control an immutable lease rather than a client | PASS | `CapabilityLease`; per-lease transition keys | Selective-suspension test keeps the same client attribution and unrelated lease active |
| NS-02 | Bind every required scope/evidence/time/client field | PASS | `LeaseScope`; `CapabilityLease`; canonical `approval_context_hash` | `test_expiry_tampered_hashes_and_stale_approvals_fail_closed` |
| NS-03 | Leave irrelevant changes and unrelated tools active | PASS | exact intersection in `_build_assessment` | `test_selective_pending_then_suspension_keeps_unrelated_capability_active` |
| NS-04 | Put ambiguous exact intersections pending and block only affected boundaries | PASS | `ChangeEvent.affected_boundaries`; `PENDING_REVALIDATION` | `test_pending_blocks_only_event_intersecting_boundaries` |
| NS-05 | Suspend repairable restriction; revoke exact hard denial | PASS | `complete_revalidation`; `ChangeEffect.hard_denial` | selective-suspension and `test_hard_denial_effects_revoke_exact_lease` |
| NS-06 | Never revive an old lease or reuse stale approval | PASS | terminal transition graph; replacement-only issuance; approval membership check | `test_verified_replacement_supersedes_without_reviving_old_lease`; stale-approval test |
| NS-07 | Recheck lease, epoch, and fence at every required boundary and stop both named races | PASS | `Boundary`; `BoundaryGrant`; `enforce_boundary`; `register_result` | both boundary-race tests |
| NS-12 | Preserve hash-bound, idempotent, append-only state across restart and concurrency | PASS | SQLite WAL/transactions/unique fences; transition/audit chains | duplicate/out-of-order, concurrent-transition, restart, and persisted-tamper tests |

## IMPLEMENTED BEHAVIOR

The new `reglineage.runtime` package provides frozen, canonical-hash-validated contracts for capability leases, scopes, governance events, exact impact assessments, state transitions, sealed result candidates, result staleness, and audit evidence. The SQLite runtime issues scoped leases; accepts and deduplicates truth-labeled events; performs deterministic dataset/field/operation/tool/lineage intersections; advances only impacted leases through `PENDING_REVALIDATION`, `SUSPENDED`, `REVOKED`, `SUPERSEDED`, or `EXPIRED`; and reconstructs state from immutable records after restart.

Public interfaces are `CapabilityRuntime.issue_lease`, `lease_status`, `assess_event`, `enforce_boundary`, `complete_revalidation`, `suspend_scope`, `supersede_lease`, `register_result`, `mark_result_stale`, `result_impact`, `transitions`, and `audit_trail`, plus the frozen types exported by `reglineage.runtime`.

Client identity is recorded only as attribution metadata. The runtime does not claim authentication. Event labels are caller-supplied `OBSERVED`, `INFERRED`, `HISTORICAL`, `LIVE_REPLAYED`, `INJECTED`, or `LEGACY_SYNTHETIC` evidence labels; this package does not poll and makes no CDC or current-traffic claim.

## VERIFICATION

| Command or test | Observed result | Evidence artifact |
|---|---|---|
| `uv run --locked python -m unittest tests.unit.test_capabilities tests.unit.test_capability_enforcement tests.unit.test_capability_attestation tests.unit.test_canonical tests.unit.test_source_gateway tests.unit.test_analytics_phase2a tests.unit.test_analytics_phase2b tests.unit.test_analytics_phase2c tests.unit.test_workflow_phase1b tests.unit.test_agent_phase3a` | PASS, 141 tests, pre-work locked baseline | Existing named test modules |
| `uv run --locked python -m unittest tests.capability.test_capability_runtime -v` | PASS, 12 tests | `tests/capability/test_capability_runtime.py` |
| `uv run --locked python -m unittest discover -s tests/capability -v` | PASS, 26 tests | `tests/capability/**` |
| `git diff --cached --check && git diff --check` | PASS, no whitespace errors | Git output reproduced at handoff |
| Ownership audit against `bc1a8bfdfcc5046e1e0429c1a6f260d31cbde877` | PASS, all 15 paths are inside the Agent 1 allowlist | `git diff --name-status` reproduced at handoff |

## PRESERVED FOUNDATIONS

The implementation imports the existing canonical serializer/hash and does not modify the existing governance engine, `ACCESS`/`COMPUTE`/`MODEL_CONTEXT`/`DESCRIBE`/`PUBLISH` decisions, independent plan/result approvals, metadata binding, source gateway, tokenization, cohort suppression, legacy audit stores, DataHub publisher/readback, regulatory workflow, legacy fitness workflow, dependencies, CLI, configuration, composition, or their tests. The relevant 141-test locked baseline passed before implementation.

## LIMITATIONS AND UNRESOLVED RISKS

- The runtime contract is not yet wired into CLI, MCP, existing source execution, or publication composition; those existing shared files are Agent 5-owned.
- `datahub_readback_verified=True` is an integration assertion, not an internal DataHub call. Agent 5 must derive it exclusively from successful existing strict publication and fresh readback. Tests prove false/outage cannot activate a replacement.
- Event assessment scans leases linearly. This is deliberate for the deadline slice; add indexed scope tables only if measured portfolio latency requires them.
- Out-of-order suppression assumes a later epoch in one event stream is a complete governance snapshot covering earlier epochs. Agent 3 must preserve and document that stream contract.
- SQLite provides process-safe transactional fencing for the terminal slice; this is not a claim of distributed consensus.

## NORTH-STAR TENSIONS

None.

## HANDOFF INTERFACES

- **Agent 2:** construct immutable `LeaseScope`, `CapabilityLease`, and `ResultCandidate` records for versioned registered NYC Taxi tools. Supply canonical policy, permission, metadata, lineage, approval, source-watermark, and output hashes; do not place rows in runtime records.
- **Agent 3:** construct `ChangeEvent` with a stable stream ID, strictly monotonic complete-snapshot epoch, exact affected datasets/fields/operations/tools/lineage/boundaries, and truthful label; call `CapabilityRuntime.assess_event` exactly once per accepted observation. Semantic retries are idempotent.
- **Agent 4:** use `complete_revalidation` for deterministic confirmation, and issue a replacement with `replacement_for=<old lease>` only after verified publication/readback. Use `SAFE_REPLACEMENT_VERIFIED` or `supersede_lease` to make the old lease terminal.
- **Agent 5 integration requests:** inject one `CapabilityRuntime` into composition; call `enforce_boundary` before source open, after execution, before result release, before database commit, and before DataHub publication; carry the prior grant's fencing and policy epochs into the next check; call `register_result` only with the current post-execution grant; derive `datahub_readback_verified` from the existing strict fresh-readback receipt; expose no client approval method.
- **Agent 8:** verify the protected North-Star blob hash `1b82df07b15a7688cf8c7b99677ac73141254ea0` and the accepted Agent 1 contract commit supplied by the root before release review.

Final alignment verdict: **ALIGNED** for the Agent 1 contract/runtime scope. Later demo stages remain dependent on Agents 2–6 integration and evidence.
