# Capability runtime contract

`reglineage.runtime` is a client-neutral deterministic control layer. It does not converse, choose analyses, author SQL, approve work, poll DataHub, or execute repairs. Callers provide immutable approved records and use its boundary checks around registered tools.

## Public types

| Type | Contract |
|---|---|
| `LeaseScope` | Hash-bound datasets, fields, operations, transformations, row constraints, cohort constraints, output class, and lineage URNs. |
| `CapabilityLease` | Immutable tool/version and purpose authority plus jurisdiction, `LeaseScope`, policy/permission/metadata/lineage hashes, source watermark, approval hashes, approval-context hash, policy epoch, issue/expiry time, client attribution, and optional predecessor. Client attribution is metadata, not authenticated identity. |
| `LeaseState` | `ACTIVE`, `PENDING_REVALIDATION`, `SUSPENDED`, `SUPERSEDED`, `REVOKED`, or `EXPIRED`. Terminal leases never return to `ACTIVE`. |
| `ChangeEvent` | Hash-bound source/stream, governance kind/effect, monotonic epoch, affected scope, affected enforcement boundaries, observation time, and closed-vocabulary `TruthLabel`. |
| `ImpactAssessment` | Deterministic exact intersections for dataset, field, operation, tool, and lineage, plus relevance, out-of-order status, blocked boundaries, and reason. |
| `CapabilityTransition` | Append-only, idempotent, hash-chained state/fencing record. |
| `LeaseStatus` | Reconstructed current lease, state, policy epoch, fencing epoch, blocked boundaries, and last transition hash. |
| `BoundaryGrant` | Point-in-time evidence of the exact successful lease hash, approval hash, policy epoch, and fence check at one boundary. It is not an approval and must be rechecked at the next boundary. |
| `ResultCandidate` | Immutable sealed output hash and the plan-approval hash under which execution occurred, bound to one lease. It contains no raw rows; result approval happens later and remains separate. |
| `ResultImpact` | Append-only staleness/non-publishability evidence without changing the historical result candidate. |
| `AuditEvidence` | Append-only canonical hash-chain evidence for issue, event, boundary, revalidation, result, suspension, and supersession actions. |
| `Boundary` | `SOURCE_OPEN`, `POST_EXECUTION`, `EGRESS`, `RESULT_RELEASE`, `DATABASE_COMMIT`, and `DATAHUB_PUBLICATION`. |
| `ChangeKind` | `POLICY`, `PERMISSION`, `CONSENT`, `SCHEMA`, `LINEAGE`, or `QUALITY`. |
| `TruthLabel` | Exactly `OBSERVED`, `INFERRED`, `HISTORICAL`, `LIVE_REPLAYED`, `INJECTED`, or `LEGACY_SYNTHETIC`. |
| `ChangeEffect` | Ambiguous, repairable, or one of the explicit hard-denial effects. |
| `RevalidationOutcome` | Confirmed restriction, confirmed hard denial, or a verified safe replacement. |

All record dataclasses are `frozen=True` and `slots=True`. `hashed(Type, **fields)` constructs a record whose final hash field is `canonical_sha256(fields)`. Record constructors revalidate that hash when SQLite payloads are loaded.

## Public runtime interfaces

```python
CapabilityRuntime(db_path)

issue_lease(lease, *, actor, idempotency_key, publication_verified=False) -> LeaseStatus
lease_status(lease_id) -> LeaseStatus
assess_event(event, *, actor="change-monitor") -> tuple[ImpactAssessment, ...]
complete_revalidation(
    lease_id, event_id, outcome, *, actor, idempotency_key,
    expected_fencing_epoch, datahub_readback_verified,
    replacement_lease_id=None, now=None,
) -> CapabilityTransition
suspend_scope(
    lease_id, *, reason, actor, idempotency_key,
    expected_fencing_epoch, now=None,
) -> CapabilityTransition
supersede_lease(
    lease_id, replacement_lease_id, *, actor, idempotency_key,
    expected_fencing_epoch, datahub_readback_verified, now=None,
) -> CapabilityTransition
enforce_boundary(
    lease_id, boundary, *, expected_lease_hash, approval_hash,
    expected_fencing_epoch, expected_policy_epoch, now=None,
) -> BoundaryGrant
register_result(result, post_execution_grant) -> None
mark_result_stale(result_id, event_id, *, reason, idempotency_key, now=None) -> ResultImpact
result_impact(result_id) -> ResultImpact | None
transitions(lease_id) -> tuple[CapabilityTransition, ...]
audit_trail(subject_id) -> tuple[AuditEvidence, ...]
close() -> None
```

`BoundaryDenied` is a fail-closed authorization error. `ConcurrencyConflict` means another transaction advanced the lease. `IdempotencyConflict` means an identity or idempotency key was reused with changed content. `RuntimeContractError` reports an invalid state-machine or evidence request.

## Invariants and semantics

1. A client is never suspended. Only the exact immutable lease changes state.
2. Issuance validates the canonical lease hash and the approval-context hash covering tool/version, purpose, jurisdiction, scope, policy, permission, metadata, lineage, watermark, and policy epoch. It also rejects a new or replacement lease when any already accepted, exactly intersecting event has a newer policy epoch; newer events for unrelated scopes do not block issuance.
3. An event is relevant only when the dataset and tool intersect and every non-empty field, operation, and lineage selector also intersects. Irrelevant events append an assessment and do not transition the lease.
4. An accepted relevant event transitions only matching `ACTIVE` leases to `PENDING_REVALIDATION`, increments their fencing epoch, advances their policy epoch monotonically, and marks their existing results stale/non-publishable. Already-pending matching leases receive another append-only fencing transition with the union of blocked boundaries.
5. Pending leases fail closed only at the event's affected boundaries. Other boundaries remain available only for that same scoped lease; unrelated leases remain `ACTIVE`.
6. Deterministic confirmation sends repairable restrictions to `SUSPENDED`. Explicit prohibition, consent withdrawal, permission expiry, critical breach, or a confirmed hard denial sends the exact lease to `REVOKED`.
7. A lease never returns to `ACTIVE`. Safe revalidation or repair requires a separately issued replacement lease. The predecessor becomes `SUPERSEDED` only after the replacement is verified and active.
8. A replacement lease cannot be issued without the caller attesting successful DataHub publication and fresh readback. This flag is an integration boundary; Agent 5 must supply it only from the existing strict verified-readback path. An outage or failed readback leaves the old lease pending/suspended and creates no replacement.
9. Boundary enforcement requires and checks the persisted canonical lease, bound approval hash, current state, expiry, expected policy epoch, and expected fencing epoch at every call. Source-open uses the issued status epochs; every later boundary carries the prior check's epochs. Omitting either input is a call error. Any intervening relevant event changes state/fence and stops affected egress even if a caller tries to substitute current epochs.
10. A `ResultCandidate` can be stored only with a matching current `POST_EXECUTION` grant and its `plan_approval_hash` must equal the exact lease-bound approval recorded in that grant. Historical candidate rows never change; `ResultImpact` records staleness separately. An exact result-impact retry may return the immutable prior record, including under a new key; a changed reason or key reuse for another result/event fails.
11. All transitions, result impacts, and audit evidence append. Exact transition retries return the existing record without duplicate audit evidence; changed lease, event, outcome, target, reason, replacement, boundaries, or policy content under one key fails. State is reconstructed only after validating the complete ordered transition fence, state, policy-epoch, and hash-link chain after restart.
12. Out-of-order events at or below a stream's accepted monotonic epoch are stored and labeled `OUT_OF_ORDER_ALREADY_COVERED_BY_STREAM_WATERMARK`; they do not regress state. This assumes each source stream's later epoch is a complete snapshot of earlier governance state. Agent 3 must preserve that source contract.

## SQLite storage semantics

- SQLite runs in WAL mode with foreign keys, a 30-second busy timeout, and `BEGIN IMMEDIATE` write transactions.
- The runtime's re-entrant lock serializes every operation on its shared SQLite connection, including public reads and close, so a same-instance reader observes either pre-transaction or committed state, never a writer's partial transaction. Separate runtime instances retain SQLite's transaction/fence behavior.
- `(lease_id, fencing_epoch)` is unique, so concurrent writers cannot both win the same state transition.
- Transition and result-impact idempotency keys are unique. Exact transition and semantic result-impact retries return the existing immutable record without another row or audit entry; changed material reuse fails.
- Event IDs, event hashes, and semantic event keys are unique. Exact or semantically duplicate delivery returns the already committed assessments without another transition.
- Lease, event, assessment, result, transition, impact, and audit payloads are canonical JSON. Loading rebuilds typed records and revalidates their hashes.
- `CapabilityTransition.previous_transition_hash` and `AuditEvidence.previous_audit_hash` form per-subject chains. Status and read APIs validate every transition's canonical hash, contiguous fence, prior state, monotonic policy epoch, and predecessor hash before trusting the latest state.
- No destructive rollback of evidence exists. Partial external work remains visible to the integrating workflow.

## Required call sequence

```text
registered plan + separate human plan approval + fresh governed snapshots
  -> build immutable CapabilityLease
  -> issue_lease
  -> lease_status; enforce_boundary(SOURCE_OPEN, issued fence/epoch)
  -> execute only the registered tool
  -> enforce_boundary(POST_EXECUTION, expected source fence/epoch)
  -> register_result(sealed candidate, post-execution grant)
  -> separate human result approval
  -> existing approval service validates that exact result approval
  -> enforce_boundary(RESULT_RELEASE, lease-bound plan approval, expected latest fence/epoch)
  -> release approved aggregate only
```

Event path:

```text
poller constructs truth-labeled ChangeEvent
  -> assess_event
  -> exact impacted lease becomes PENDING_REVALIDATION and fence advances
  -> affected boundaries fail closed; unrelated lease remains ACTIVE
  -> deterministic revalidation
       repairable restriction -> complete_revalidation -> SUSPENDED
       hard denial            -> complete_revalidation -> REVOKED
       verified repair        -> issue replacement after fresh DataHub readback
                              -> complete_revalidation/supersede_lease -> old SUPERSEDED
```

The integration must perform another `enforce_boundary` before `DATABASE_COMMIT` and `DATAHUB_PUBLICATION`; database validation alone does not authorize replacement activation.

## Truth and security limits

- The runtime records caller-provided client attribution; it does not authenticate that client or reviewer.
- `datahub_readback_verified=True` is not self-proving. Agent 5 must derive it from the existing fail-closed publisher/readback result, never from client prose.
- `ChangeEvent.truth_label` preserves `OBSERVED`, `INFERRED`, `HISTORICAL`, `LIVE_REPLAYED`, `INJECTED`, or `LEGACY_SYNTHETIC` semantics. This package itself performs no polling and makes no CDC claim.
- This contract is deterministic authorization infrastructure, not a legal or compliance determination.
