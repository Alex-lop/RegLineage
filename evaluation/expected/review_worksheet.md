# Counsel Review Worksheet

**Scenario:** CA_DELETE_ACT_DROP_2026_V1  
**Current status:** PENDING_COUNSEL_REVIEW

This worksheet must be completed by a qualified reviewer before the expected findings are treated
as ground truth. The reviewer should consult the complete official source, not only the quoted
excerpts.

## Scope confirmation

- [ ] Northstar is appropriately assumed to be a covered data broker for this synthetic scenario.
- [ ] Sections 7612–7614 are an appropriate narrow scope for the first evaluation.
- [ ] August 1, 2026 is the correct operational date for the duties being tested.
- [ ] The official PDF in `../sources/` is authentic and complete.

## Finding review

For each finding in `expected_findings.json`, record one disposition:

- `APPROVED`: expected finding and citation are correct.
- `REVISE`: the issue is valid but wording, severity, citation, or rationale needs revision.
- `REJECTED`: the finding should not be part of the answer key.

| Finding | Disposition | Reviewer notes |
| --- | --- | --- |
| B-01 |  |  |
| B-02 |  |  |
| B-03 |  |  |
| B-04 |  |  |
| B-05 |  |  |
| B-06 |  |  |
| C-01 |  |  |
| C-02 |  |  |
| C-03 |  |  |
| C-04 |  |  |
| C-05 |  |  |
| C-06 |  |  |
| C-07 |  |  |

## False-positive review

- [ ] Policy A has no material gap within the deliberately selected scope.
- [ ] Findings do not assume requirements outside sections 7612–7614.
- [ ] Omission findings are not described as direct conflicts.
- [ ] Recommendations ask for legal review rather than declaring noncompliance.

## Approval

**Reviewer name:**  
**Professional role:**  
**Review date:**  
**Source version reviewed:**  
**Overall disposition:** APPROVED / REVISE / REJECTED

**Signature or approval-record reference:**

After approval, update `review_status` in `expected_findings.json` and preserve this completed
worksheet or a link to the authoritative approval record.
