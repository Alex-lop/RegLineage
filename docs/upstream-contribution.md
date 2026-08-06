# Upstream contribution note: purpose-bound DataHub analysis Skill

This repository contains a portable first-party Skill at [`skills/datahub-purpose-bound-analysis`](../skills/datahub-purpose-bound-analysis/). It is not published upstream by this submission.

This separate Skill contribution is not part of the recorded RegLineage runtime or current submission evidence; its MCP metadata and verifier contract are documented here only for maintainers.

The package teaches an agent to build a reviewable aggregate plan from registered DataHub evidence and to independently verify a published result with read-only tools. Evidence completeness is bounded to the declared task and registered corpus. Its safety boundary is deliberate: it cannot approve, execute, publish, mutate DataHub, run arbitrary SQL, extract raw rows, or turn regulatory prose into authorization.

Portable contents:

- concise triggering and workflow instructions;
- an explicit seven-tool read-only MCP allowlist;
- canonical policy, immutable evidence, source-boundary, and receipt rules;
- deterministic passing/failing verification examples;
- DataHub MCP dependency metadata.

The application test suite verifies the same contract at runtime: zero-policy failure, exact policy-resolution reasons, external source validation, approval invalidation before source access, strict schema and lineage readback, policy/integrity anchors, leakage boundaries, and visible failed receipts. Receipt readback is point-in-time verification of the published graph and persisted execution anchors; it does not reread current source tables. A capability test recursively compares the canonical package with `.agents/skills/...` byte-for-byte so the install mirror cannot drift.

Before proposing upstream, maintainers should review naming and MCP-tool compatibility against the target DataHub release, run the Skill validator, forward-test with a disposable catalog, and attach only redacted verification artifacts. No live credentials or organization-specific URNs should enter an upstream example.
