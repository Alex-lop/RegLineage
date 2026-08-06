# Three-minute Phase 2C demo

> **Historical Phase 2 record:** preserved as development evidence. The current external-source, policy-contract, and receipt boundaries are documented in the README and Phase 3A material; status and commands below may be superseded.

## 0:00–0:35 — Live governance is the control plane

Run `analytics-seed-datahub`, show the governed `email` field, and capture its passport hash. Change only its allowed processing mode to `DENY`, rerun policy evaluation, and show that the passport hash changes and the previous plan approval becomes invalid. Restore the idempotent seed before continuing.

## 0:35–1:20 — Governed execution

Run `analytics-run-live`. Point out that the restricted compiler accepts no arbitrary SQL, email linkage is keyed HMAC inside the execution boundary, biometric values remain secure-compute-only, one permission-ineligible row is excluded, and a small cohort is suppressed. The command must stop at `RESULT_AWAITING_REVIEW`.

## 1:20–1:50 — Second human boundary

Run `analytics-approve-result` with the reviewer and rationale visible in the command. Show that the approval binds the final manifest hash. A post-approval manifest or metadata edit prevents publication.

## 1:50–2:30 — Verified publication

Run `analytics-publish` with an idempotency key. Show the receipt: DataFlow, DataJob, aggregate output Dataset, five lineage edges, globally searchable Context Document, content hash, read-back fingerprint, and `PUBLISHED` state. Show that the output schema contains seven aggregate columns and no email or raw biometric column.

## 2:30–3:00 — Read-only MCP discovery

In authenticated Cursor, search for “week two abandonment governed analysis,” retrieve the Context Document, inspect the output schema, and trace upstream lineage through the secure job to all four source Datasets. Close by stating the boundary: deterministic SDK code authorizes and writes; MCP only discovers approved context, and the document is an integrity anchor rather than reviewer non-repudiation.
