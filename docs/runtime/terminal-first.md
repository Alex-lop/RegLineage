# Terminal-first governed MCP runtime

RegLineage adds a control plane around the existing registered
`fitness_week_2_abandonment` analysis. It does not replace the analytics or
regulatory workflows. Their policy resolver, five field-capability decisions,
independent plan/result approvals, fixed compiler, source gateway, aggregate
egress, and strict DataHub publisher remain the enforcement path.

## Runtime contract

An independently approved plan can issue one immutable capability bundle. The
bundle contains the five existing operations in their canonical order:
`ACCESS`, `COMPUTE`, `MODEL_CONTEXT`, `DESCRIBE`, and `PUBLISH`. Each scope binds
the exact permitted field identities and their existing field-grant hashes. The
bundle also binds the plan, plan approval, current policy set, field metadata,
keyed source snapshots, client label, expiry, and any predecessor capability.
Client and reviewer labels are explicitly unauthenticated.

Checks are action-triggered; there is no watcher. Policy-set drift and a change
in field-property representation mode affect all five operations. Ordinary
field-evidence drift affects only scopes that contain that field;
source drift affects `ACCESS`, `COMPUTE`, and their downstream `PUBLISH`
boundary. A result-bound capability also suspends `PUBLISH` when changed field
evidence contributed to that result.
An unrelated change is not recorded as relevant. A relevant change produces an
immutable change set followed by a separate append-only suspension record; it
does not rewrite the capability or force the legacy analytics run into a new
global state.

The only repair is the registered `customer_profiles#email` control restoration
from the known demo `DENY` state to the registered `ALLOW_TOKENIZED` state. The
proposal accepts no target, value, policy text, SQL, or mutation body from a
model. It binds the observed change, exact before hash, exact registered
postcondition hash, and affected operations. A separate human terminal approval
binds that proposal and rationale. Application performs a compare-before-write,
changes only that field control, and requires a fresh read proving the exact
postcondition and unchanged field-property representation mode. Any mismatch
leaves the operation suspended.

After the normal independent result gate and base analytics publication, a
separate terminal action writes one correction Context Document related to the
existing four source Datasets, Flow, Job, and aggregate output Dataset. It does
not create another Dataset. Success requires fresh readback of the Document
anchors, exact aggregate schema and types, four Job inlets, one outlet, five
process-lineage edges, and fine-grained lineage. The terminal then builds an
immutable handoff. Another agent can inherit only after another fresh readback;
the successor contains only `MODEL_CONTEXT` and `DESCRIBE` access and cannot be
broader than its predecessor.

All runtime records and audit events are append-only and canonically hash-bound.
Restoring a control never edits or revives an old capability.

## MCP surface

`python -m reglineage --db <path> mcp` serves newline-delimited JSON-RPC
over stdio. It implements the MCP 2026-07-28 stateless discovery shape and
legacy initialization handshakes; protocol-shape tests pass, while an actual
Claude Code/Codex capture is still pending. The complete tool allowlist is:

| Tool | Authority |
|---|---|
| `list_registered_analyses` | Read the fixed registry. |
| `get_capability` | Read an already issued capability by hash. |
| `issue_capability` | Issue a bundle only from a current independently approved plan. |
| `check_capability` | Run trusted evidence checks and record derived suspensions. |
| `execute_registered` | Execute only the fixed registered compiler under a current bundle. |
| `get_repair_proposal` | Read or deterministically derive the sole registered no-SQL proposal. |
| `get_correction_handoff` | Freshly verify the published correction handoff. |
| `inherit_correction` | Freshly verify a handoff and issue a no-broader successor for a submitted agent label. |

There is no MCP tool for plan/result/repair approval, repair application, SQL,
shell access, source or database-control mutation, policy authoring, DataHub
publication, or editing `SKILL.md`, `CLAUDE.md`, or `AGENTS.md`.

## Flat terminal interfaces

Set one stable 32-byte-or-longer `REGLINEAGE_TOKENIZATION_KEY` for every process
that shares a runtime database. The principal commands are:

```text
agent-start QUESTION
agent-status SESSION
agent-approve-plan SESSION --expected-plan-hash HASH --reviewer LABEL --rationale TEXT
runtime-list
runtime-get CAPABILITY_HASH
runtime-issue SESSION --client-label LABEL
runtime-check CAPABILITY_HASH
runtime-execute CAPABILITY_HASH
runtime-propose CHANGE_HASH
runtime-approve-repair PROPOSAL_HASH --reviewer LABEL --rationale TEXT
runtime-apply-repair APPROVAL_HASH --applied-by LABEL
agent-approve-plan REPLACEMENT_SESSION --expected-plan-hash HASH --reviewer LABEL --rationale TEXT
runtime-issue REPLACEMENT_SESSION --client-label LABEL
runtime-execute REPLACEMENT_CAPABILITY_HASH
agent-approve-result REPLACEMENT_SESSION --expected-manifest-hash HASH --reviewer LABEL --rationale TEXT
agent-publish REPLACEMENT_SESSION --expected-result-approval-hash HASH --requester LABEL --idempotency-key KEY
agent-verify REPLACEMENT_SESSION
runtime-issue REPLACEMENT_SESSION --client-label LABEL
runtime-publish-correction APPLICATION_HASH RESULT_BOUND_CAPABILITY_HASH --idempotency-key KEY
runtime-build-handoff RECEIPT_HASH
runtime-get-handoff HANDOFF_HASH
runtime-inherit HANDOFF_HASH --client-label LABEL
runtime-audit ANALYSIS_ID
```

In the flat CLI path, plan approval, result approval, repair approval, repair
application, base publication, correction publication, and handoff construction
require an interactive terminal confirmation bound to the exact plan, manifest,
proposal, approval, application-and-capability hashes, correction idempotency key,
or receipt hash. MCP has none of those authorities. Submitted labels are not authenticated
identities.

The preserved legacy browser fitness routes still provide plan review, result
review, and base publication. They expose neither the new repair-control nor
correction transitions; MCP exposes neither privileged transition either.

CLI repair application and correction publication are limited to an explicitly
enabled loopback DataHub.
Fixture-backed tests and demonstrations are labeled `SYNTHETIC` or
`LOCAL_DETERMINISTIC`, never real or live. Synthetic correction publication is
an in-process test boundary; cross-process institutional inheritance requires
the SDK-backed DataHub path.

## Non-claims

RegLineage does not make a legal or compliance determination, authenticate agents
or reviewers, continuously monitor systems, accept arbitrary or model-authored
SQL, expose raw rows or direct identifiers, let a model choose a control mutation,
or autonomously approve, apply, or publish anything. A verified correction receipt
proves the observed DataHub graph and bound point-in-time evidence; it does not
prove current source contents, source correctness, causality, or legal compliance.
