# Agent 1 — Capability Runtime Contract

- North-Star contract commit: PENDING_ACCEPTANCE
- Dependency commit: `bc1a8bfdfcc5046e1e0429c1a6f260d31cbde877`
- Canonical `docs/NORTH_STAR.md` Git blob hash: `672d24306b1ab8e6d3bdee7c972f591ca7776094`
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
| NS-02 | Bind every required scope/evidence/time/client field and seal results to the approval actually checked | PASS | `LeaseScope`; `CapabilityLease`; `BoundaryGrant.approval_hash`; canonical `approval_context_hash`; relevant-event issuance check | `test_expiry_tampered_hashes_and_stale_approvals_fail_closed`; `test_result_candidate_binds_checked_plan_approval`; `test_lease_issuance_checks_newer_accepted_relevant_events` |
| NS-03 | Leave irrelevant changes and unrelated tools active | PASS | exact intersection in `_build_assessment` | `test_selective_pending_then_suspension_keeps_unrelated_capability_active` |
| NS-04 | Put ambiguous exact intersections pending and block only affected boundaries | PASS | `ChangeEvent.affected_boundaries`; `PENDING_REVALIDATION` | `test_pending_blocks_only_event_intersecting_boundaries` |
| NS-05 | Suspend repairable restriction; revoke exact hard denial | PASS | `complete_revalidation`; `ChangeEffect.hard_denial` | selective-suspension and `test_hard_denial_effects_revoke_exact_lease` |
| NS-06 | Never revive an old lease, reuse stale approval, or seal a result under an unchecked approval | PASS | terminal transition graph and bidirectional audit-hash anchor; exact relevant-event issuance fence; replacement-only issuance; grant/lease/candidate approval equality | `test_verified_replacement_supersedes_without_reviving_old_lease`; terminal transition/audit deletion restart tests; `test_lease_issuance_checks_newer_accepted_relevant_events`; stale-approval and result-approval tests |
| NS-07 | Require lease epoch and fence at every boundary and stop both named races | PASS | issuance check against accepted relevant epochs; required `expected_fencing_epoch`/`expected_policy_epoch`; `BoundaryGrant`; `enforce_boundary`; `register_result` | `test_lease_issuance_checks_newer_accepted_relevant_events`; both boundary-race tests, including omission and current-epoch bypass attempts |
| NS-12 | Preserve exact-idempotent, append-only, fully reconstructed state across restart and concurrency | PASS | serialized shared-connection reads/writes; SQLite WAL/transactions/unique fences; exact result-impact retries; bidirectional terminal transition/audit consistency plus complete chain and storage-row validation | `test_same_instance_read_waits_for_issue_commit`; `test_result_staleness_idempotency_rejects_changed_content`; terminal transition/audit deletion restart tests; transition-idempotency, missing-predecessor, duplicate/out-of-order, concurrency, restart, and tamper tests |
| NS-14 | Accept only the exact protected truth-label vocabulary | PASS | `TruthLabel`; `ChangeEvent.__post_init__` | `test_truth_labels_use_only_the_north_star_vocabulary` |

## IMPLEMENTED BEHAVIOR

The new `reglineage.runtime` package provides frozen, canonical-hash-validated contracts for capability leases, scopes, closed-vocabulary governance events, exact impact assessments, state transitions, approval-bound sealed result candidates, result staleness, and audit evidence. The SQLite runtime issues scoped leases; accepts and deduplicates truth-labeled events; performs deterministic dataset/field/operation/tool/lineage intersections; advances only impacted leases through `PENDING_REVALIDATION`, `SUSPENDED`, `REVOKED`, `SUPERSEDED`, or `EXPIRED`; and reconstructs state only after validating every transition fence, prior state, policy epoch, and hash link.

Focused rework cycle 1 binds the approval checked at `POST_EXECUTION` into `BoundaryGrant`, rejects mismatched result candidates, makes policy/fence inputs mandatory at every enforcement call, makes transition retries exact and audit-idempotent, validates the complete transition chain, closes the truth-label vocabulary, and corrects the Agent 2–4 execution ownership graph.

| Rework blocker | Reproduced on `e54b31329110f6b1e2193e81a3f87a4373fcb5d5` | Fixed evidence |
|---|---|---|
| Wave ownership | Repair roots assigned to Agent 4 and MCP implementation deferred to Agent 5 | Protected index, `AGENT_PLAN.md`, and Agent 2–5 skeleton responsibility/root audit |
| Result approval binding | `register_result` accepted `digest("not-an-approved-plan")` after a valid post-execution grant | `test_result_candidate_binds_checked_plan_approval` |
| Exact idempotency | Changed suspension reason returned the first transition and appended contradictory audit evidence | `test_transition_idempotency_requires_exact_retry_and_single_audit` |
| Required boundary chaining | `POST_EXECUTION` succeeded with both prior epochs omitted | `test_event_during_execution_prevents_result_sealing_and_egress` |
| Transition reconstruction | Deleting fencing epoch 0 still returned `PENDING_REVALIDATION` after restart | `test_restart_rejects_missing_transition_predecessor` |
| Truth vocabulary | Canonically hashed `CURRENT_TRAFFIC` event constructed successfully | `test_truth_labels_use_only_the_north_star_vocabulary` |

Focused rework cycle 2 serializes every public operation on the runtime's shared SQLite connection, fences lease issuance against already accepted newer exact-scope events, and makes result-staleness retries exact and immutable.

| Rework blocker | Reproduced on `0d1bd29d4f212a6a539d3602d3860de39ab8fa93` | Fixed evidence |
|---|---|---|
| Same-instance partial reads | A read between lease insertion and its initial transition raised `Lease has no initial transition` | `test_same_instance_read_waits_for_issue_commit` |
| Stale issuance behind an accepted event | A matching epoch-1 lease became `ACTIVE` after an epoch-2 event was accepted | `test_lease_issuance_checks_newer_accepted_relevant_events` |
| Result-impact idempotency | A contradictory reason with a new key silently returned the earlier impact | `test_result_staleness_idempotency_rejects_changed_content` |

Focused rework cycle 3 anchors every terminal transition to the existing append-only lease audit chain, validates transition storage columns against their canonical payloads, and records expiry in the same terminal-evidence path. A committed terminal row can no longer disappear or change and silently reconstruct an earlier active state.

| Rework blocker | Reproduced on `69737275382cdf0352958d208c94636dcb53a634` | Fixed evidence |
|---|---|---|
| Deleted terminal transition revived a lease | After deleting the committed `fencing_epoch=1` suspension row and restarting, `lease_status` returned `ACTIVE` | `test_restart_rejects_deleted_terminal_transition` now raises `RuntimeContractError` from the surviving terminal audit hash |

Focused rework cycle 4 makes the same terminal transition/audit check bidirectional. A terminal audit can no longer disappear while its transition remains trusted.

| Rework blocker | Reproduced on `cb4edee342086496a1537a900b2f6d9aa88e2f9a` | Fixed evidence |
|---|---|---|
| Deleted terminal audit was silently accepted | After deleting only the `LEASE_SUSPENDED` audit row and restarting, `lease_status` returned `SUSPENDED` | `test_restart_rejects_deleted_terminal_audit` now raises `RuntimeContractError` from the surviving terminal transition hash |

Public interfaces are `CapabilityRuntime.issue_lease`, `lease_status`, `assess_event`, `enforce_boundary`, `complete_revalidation`, `suspend_scope`, `supersede_lease`, `register_result`, `mark_result_stale`, `result_impact`, `transitions`, and `audit_trail`, plus the frozen types exported by `reglineage.runtime`.

Client identity is recorded only as attribution metadata. The runtime does not claim authentication. Event labels are caller-supplied `OBSERVED`, `INFERRED`, `HISTORICAL`, `LIVE_REPLAYED`, `INJECTED`, or `LEGACY_SYNTHETIC` evidence labels; this package does not poll and makes no CDC or current-traffic claim.

## VERIFICATION

| Command or test | Observed result | Evidence artifact |
|---|---|---|
| `uv run --locked python -m unittest tests.unit.test_capabilities tests.unit.test_capability_enforcement tests.unit.test_capability_attestation tests.unit.test_canonical tests.unit.test_source_gateway tests.unit.test_analytics_phase2a tests.unit.test_analytics_phase2b tests.unit.test_analytics_phase2c tests.unit.test_workflow_phase1b tests.unit.test_agent_phase3a` | PASS, 141 tests, cycle-4 locked-baseline rerun | Existing named test modules |
| `uv run --locked python -m unittest tests.capability.test_capability_runtime -v` | PASS, 21 tests | `tests/capability/test_capability_runtime.py` |
| `uv run --locked python -m unittest discover -s tests/capability -v` | PASS, 35 tests | `tests/capability/**` |
| `git diff --cached --check && git diff --check` | PASS, no whitespace errors | Git output reproduced at handoff |
| Ownership audit against `bc1a8bfdfcc5046e1e0429c1a6f260d31cbde877` | PASS, all 15 paths are inside the Agent 1 allowlist | `git diff --name-status` reproduced at handoff |

## PRESERVED FOUNDATIONS

The implementation imports the existing canonical serializer/hash and does not modify the existing governance engine, `ACCESS`/`COMPUTE`/`MODEL_CONTEXT`/`DESCRIBE`/`PUBLISH` decisions, independent plan/result approvals, metadata binding, source gateway, tokenization, cohort suppression, legacy audit stores, DataHub publisher/readback, regulatory workflow, legacy fitness workflow, dependencies, CLI, configuration, composition, or their tests. The relevant 141-test locked baseline passed before implementation.

## LIMITATIONS AND UNRESOLVED RISKS

- The runtime contract is not yet wired into shared CLI/composition, existing source execution, or publication. Agent 4 owns the isolated MCP protocol package; Agent 5 owns only its shared integration patches.
- `datahub_readback_verified=True` is an integration assertion, not an internal DataHub call. Agent 5 must derive it exclusively from successful existing strict publication and fresh readback. Tests prove false/outage cannot activate a replacement.
- Event assessment scans leases linearly. This is deliberate for the deadline slice; add indexed scope tables only if measured portfolio latency requires them.
- Out-of-order suppression assumes a later epoch in one event stream is a complete governance snapshot covering earlier epochs. Agent 3 must preserve and document that stream contract.
- SQLite provides process-safe transactional fencing for the terminal slice. Operations on one runtime instance's shared connection are intentionally serialized; this is not a claim of distributed consensus.

## NORTH-STAR TENSIONS

None.

## HANDOFF INTERFACES

- **Agent 2:** construct immutable `LeaseScope`, `CapabilityLease`, and `ResultCandidate` records for versioned registered NYC Taxi tools; own the fixed deterministic borough repair recipe and inactive physical candidate within `src/reglineage/replay/**`. Supply canonical policy, permission, metadata, lineage, approval, source-watermark, and output hashes at the latest accepted relevant policy epoch; do not place rows in runtime records.
- **Agent 3:** construct `ChangeEvent` with a stable stream ID, strictly monotonic complete-snapshot epoch, exact affected datasets/fields/operations/tools/lineage/boundaries, and `TruthLabel`; own polling, demo mutation, ContextPatch, and publication/readback representation within `src/reglineage/monitoring/**`. Semantic retries are idempotent.
- **Agent 4:** implement the isolated client-neutral MCP server/protocol in `src/reglineage/mcp_runtime/**` and the portable `skills/reglineage-runtime/**` package/examples. Consume runtime status/request interfaces without adding approval authority or implementing repair/publication internals.
- **Agent 5 integration requests:** inject one `CapabilityRuntime` into shared composition; wire Agent 2 replay/repair, Agent 3 DataHub/ContextPatch, and Agent 4 MCP interfaces; call `enforce_boundary` with required epochs before source open, after execution, before result release, before database commit, and before DataHub publication; carry the prior grant's epochs; call `register_result` only with the current post-execution grant; derive `datahub_readback_verified` from strict fresh readback; expose no client approval method.
- **Agent 8:** verify the protected North-Star blob hash `672d24306b1ab8e6d3bdee7c972f591ca7776094` and the accepted Agent 1 contract commit supplied by the root before release review.

Final alignment verdict: **ALIGNED** for the Agent 1 contract/runtime scope. Later demo stages remain dependent on Agents 2–6 integration and evidence.
