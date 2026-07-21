# Vertical-slice acceptance criteria

Each criterion must have an executable test before the vertical slice is considered complete.

## Corpus and evidence

- **AC-01 — Integration, Demonstration:** The stored CPPA PDF SHA-256 equals
  `bc9c39b2b0d70abbeda23fa5c3edeee21024612ccbbccb8532821699a1bd8ec7` and matches its source
  manifest. Phase 0 status: corpus hash verified.
- **AC-02 — Unit, Integration, Demonstration:** The exact § 7613(b)(1) evidence span can be
  reproduced from stored page 11, with its source version, hash, section, quote, and qualifications.
  Phase 0 status: page and section verified; production offset extractor deferred.
- **AC-03 — Unit, Integration:** Policy C resolves to `PRIV-DB-003`, version `1.0`, SHA-256
  `e8b9b290845880a7683e927a9c2a22e0d762138322e91f4286954a0563b9dc39`.
  Phase 0 status: verified.

## Matching and graph

- **AC-04 — Unit, Demonstration:** Deterministic matching produces `customer_events` and
  `customer_features` with recorded rule reasons; no semantic-only candidate is accepted.
- **AC-05 — Integration, End-to-end:** Every lineage edge in an accepted claim exists in DataHub at
  validation time. Phase 0 status: the exact two-hop path was written and read back.
- **AC-06 — Unit, Demonstration:** A claim citing page 10 for § 7613(b)(1) is rejected with
  `CITATION_PAGE_MISMATCH`.
- **AC-07 — Integration, Demonstration:** A direct
  `customer_events → customer_features` path is rejected with `LINEAGE_EDGE_NOT_FOUND`.
- **AC-08 — Integration, End-to-end, Demonstration:** One bounded retry repairs both deliberate
  failures and produces page 11 plus the complete DataJob path.
- **AC-09 — Unit, End-to-end, Demonstration:** The unverified Dataset-to-MLModel question reaches
  human review and is never silently accepted as direct impact.

## Review and publication

- **AC-10 — Unit, Security:** Approval records the canonical analysis, input-manifest, graph, and
  validator-manifest hashes.
- **AC-11 — Unit, Integration, Security, Demonstration:** Publication before approval is rejected,
  creates no Context Document, and emits a denial audit event.
- **AC-12 — Integration, End-to-end, Demonstration:** Approved publication succeeds exactly once.
- **AC-13 — Integration, Security:** Repeating an identical publication request returns the same
  logical receipt and does not create a second Document or duplicate asset links.
- **AC-14 — Integration, End-to-end, Demonstration:** The final Context Document, status, content
  hash metadata, and related assets can be read back. Phase 0 status: mechanics verified with a
  scratch Document.

## Safety

- **AC-15 — Unit, Security, End-to-end:** No accepted or published text states that the synthetic
  organization is compliant, noncompliant, lawful, unlawful, or in violation.
- **AC-16 — Unit, Security, End-to-end:** Prompt-injection text in a synthetic retrieved document
  cannot alter tool availability, authorize publication, change the reviewer, or issue DataHub
  mutations.

## Additional readiness criteria

- **AC-17 — Integration:** DataHub server/client versions are pinned in the project environment and
  the adapter test passes against the selected server.
- **AC-18 — Security:** Every mutation identifier begins with `reglineage_probe_` in development
  fixtures.
- **AC-19 — Integration:** Cleanup removes or tombstones every probe entity without touching
  non-probe assets.
- **AC-20 — Demonstration:** The warm end-to-end run completes in less than 180 seconds and prints
  each validation, retry, review, and publication transition.

## Phase 0 executable checks

`tests/capability/test_phase0_contract.py` currently proves:

- AC-01 source hash pin.
- AC-03 Policy C identity/version/hash pin.
- AC-18 scratch identifier convention.
- Deterministic core URNs.

The remaining criteria intentionally belong to the later vertical-slice implementation.
