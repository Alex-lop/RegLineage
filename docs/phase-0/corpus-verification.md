# Corpus verification

## Official source

- Path:
  `evaluation/sources/cppa_delete_act_regulations_effective_2026-01-01.pdf`
- Type: PDF 1.7.
- Page count: 16.
- SHA-256:
  `bc9c39b2b0d70abbeda23fa5c3edeee21024612ccbbccb8532821699a1bd8ec7`.
- Manifest entry: `evaluation/SHA256SUMS`.
- Recorded official URI:
  `https://cppa.ca.gov/regulations/pdf/data_broker_drop_reg.pdf`.
- The URI is recorded in `evaluation/README.md` and
  `evaluation/expected/expected_findings.json`.

All four PDF hashes in `evaluation/SHA256SUMS` match their stored files.

The PDF contains an extractable text layer; OCR is not required. The local shell does not currently
include `pdftotext` or a PDF Python library, so Phase 0 verified extraction through the available PDF
reader and independently verified page metadata through macOS metadata.

## Selected evidence

Stored PDF page 11 is the correct page for 11 CCR § 7613(b)(1).

The page includes the clause beginning:

> Delete all consumer personal information, including inferences based in whole or in part...

Subparagraphs (A) through (C) continue on the same stored page and must remain attached as
qualifications or surrounding context. The vertical slice must not extract only the short phrase
“including inferences” and discard the qualifications.

The stored source supports an effective date of January 1, 2026. It does not, by itself, establish
the corpus's asserted August 1, 2026 operational date. The initial demo therefore uses January 1,
2026 and does not claim an August 1 legal deadline.

No prior official version is present. The corpus can test ingestion of a newly effective instrument
and source-to-policy comparison, but not amendment-diff detection.

## Synthetic policies

- Policy A Markdown: `evaluation/policies/policy_a_compliant.md`
- Policy A PDF: `evaluation/policies/policy_a_compliant.pdf`
- Policy B Markdown: `evaluation/policies/policy_b_missing_drop.md`
- Policy B PDF: `evaluation/policies/policy_b_missing_drop.pdf`
- Policy C Markdown: `evaluation/policies/policy_c_outdated_process.md`
- Policy C PDF: `evaluation/policies/policy_c_outdated_process.pdf`

Policy distinctions verified from the stored text:

- Policy A contains the selected DROP workflow elements and serves as a negative control.
- Policy B describes direct website deletion requests but omits the DROP workflow.
- Policy C uses quarterly retrieval, fixes SHA-256, and excludes derived segments, scores, modeled
  attributes, archives, and backups.

Primary demo policy:

- ID: `PRIV-DB-003`.
- Version: `1.0`.
- Effective date: January 1, 2025.
- Markdown SHA-256:
  `e8b9b290845880a7683e927a9c2a22e0d762138322e91f4286954a0563b9dc39`.

The Policy C Markdown hash is not yet in `evaluation/SHA256SUMS`; the demo contract pins it
separately.

## Annotations and review status

- Draft answer key: `evaluation/expected/expected_findings.json`.
- Review worksheet: `evaluation/expected/review_worksheet.md`.
- Scenario: `CA_DELETE_ACT_DROP_2026_V1`.
- Findings: B-01 through B-06 and C-01 through C-07.
- Policy A expects no selected material finding.

`PENDING_COUNSEL_REVIEW` appears in:

- `evaluation/README.md`
- `evaluation/expected/expected_findings.json`
- `evaluation/expected/review_worksheet.md`

All worksheet dispositions and approval fields are blank. The expected findings are technical
evaluation hypotheses, not approved legal ground truth.

## Missing artifacts

- Completed counsel review: required before calling findings legally approved ground truth; not a
  blocker to a clearly labeled synthetic technical demo.
- Prior official regulation version: optional for MVP; required only for amendment-diff claims.
- Prompt-injection fixture: safe synthetic fixture to add during vertical-slice implementation.
- DataHub lineage fixture: safe synthetic fixture; Phase 0 has verified the target relationship
  mechanics in a scratch namespace.
- Full manifest coverage for Markdown and annotation files: recommended reproducibility work, but
  not a core DataHub blocker.
- OCR derivative: deferred and unnecessary for the stored source.

## Reproduction

```shell
cd evaluation
shasum -a 256 -c SHA256SUMS
```

```shell
file evaluation/sources/cppa_delete_act_regulations_effective_2026-01-01.pdf
mdls -name kMDItemContentType -name kMDItemNumberOfPages \
  /absolute/path/to/evaluation/sources/cppa_delete_act_regulations_effective_2026-01-01.pdf
```

```shell
shasum -a 256 evaluation/policies/policy_c_outdated_process.md
```
