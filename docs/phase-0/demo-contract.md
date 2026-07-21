# Frozen vertical-slice demonstration contract

## Scenario

One newly effective official CPPA instrument is compared with one immutable synthetic Policy C
version. Deterministic metadata selects a customer-events Dataset and an inferred-feature Dataset.
DataHub supplies the recorded operational path. One incorrect citation and one shortcut edge fail,
the retry repairs them, an ML-model question remains unresolved, a reviewer approves only the
supported impact, and one Context Document is published.

This is a technical potential-impact demonstration, not legal advice or a compliance decision.

## Inputs

Regulatory source:

- File:
  `evaluation/sources/cppa_delete_act_regulations_effective_2026-01-01.pdf`
- SHA-256:
  `bc9c39b2b0d70abbeda23fa5c3edeee21024612ccbbccb8532821699a1bd8ec7`
- Stored page: 11 of 16.
- Section: 11 CCR § 7613(b)(1), including surrounding subparagraphs.
- Effective date used by the demo: January 1, 2026.
- Source URI:
  `https://cppa.ca.gov/regulations/pdf/data_broker_drop_reg.pdf`

Internal policy:

- File: `evaluation/policies/policy_c_outdated_process.md`
- Policy ID: `PRIV-DB-003`
- Version: `1.0`
- SHA-256:
  `e8b9b290845880a7683e927a9c2a22e0d762138322e91f4286954a0563b9dc39`
- Relevant text: lines 22–29, especially the exclusion of derived segments, scores, and modeled
  attributes.

Synthetic DataHub URNs:

- Dataset:
  `urn:li:dataset:(urn:li:dataPlatform:snowflake,reglineage_probe_customer_events,PROD)`
- DataFlow:
  `urn:li:dataFlow:(airflow,reglineage_probe_retention,PROD)`
- DataJob:
  `urn:li:dataJob:(urn:li:dataFlow:(airflow,reglineage_probe_retention,PROD),reglineage_probe_delete_customer_records)`
- Feature Dataset:
  `urn:li:dataset:(urn:li:dataPlatform:snowflake,reglineage_probe_customer_features,PROD)`
- MLModel:
  `urn:li:mlModel:(urn:li:dataPlatform:mlflow,reglineage_probe_inference_model,PROD)`
- Dashboard:
  `urn:li:dashboard:(looker,reglineage_probe_customer_retention)`
- Approved Context Document:
  `urn:li:document:reglineage_probe_approved_analysis`

Expected DataHub relationships:

1. The DataJob belongs to the DataFlow through `dataJobInfo.flowUrn`.
2. `customer_events` is an input to `delete_customer_records`.
3. `customer_features` is an output from `delete_customer_records`.
4. `customer_features` is an input Dataset to the dashboard.
5. The MLModel exists but has no asserted Dataset lineage relationship in the MVP.

Expected Glossary Terms:

- `urn:li:glossaryTerm:reglineage_probe_consumer_personal_information`
- `urn:li:glossaryTerm:reglineage_probe_inference`
- `urn:li:glossaryTerm:reglineage_probe_drop_deletion`

The Phase 0 probe creates only the `reglineage_probe_inference` term. The additional terms are safe
synthetic vertical-slice fixtures.

Expected Structured Properties:

- `reglineage_probe_jurisdiction = US-CA`
- `reglineage_probe_contains_consumer_pi = true`
- `reglineage_probe_contains_inferences = true` on `customer_features`
- `reglineage_probe_lineage_confirmation = SYNTHETIC_CONFIRMED`
- `reglineage_probe_review_status`

The Phase 0 probe verifies creation and retrieval of `reglineage_probe_jurisdiction`. The remaining
definitions are later synthetic fixtures.

## Deterministic candidate reasons

`customer_events` is selected because:

- organization matches the synthetic Northstar scope;
- jurisdiction is `US-CA`;
- the asset is marked as containing consumer personal information;
- the glossary concepts overlap the selected obligation;
- it is an input to the deletion DataJob.

`customer_features` is selected because:

- it is reached through the exact two-hop DataHub path;
- it is marked as containing inferences;
- it shares the organization and jurisdiction scope.

Name similarity alone is not sufficient.

## Deliberate first-attempt failures

1. The generated claim cites PDF page 10 for § 7613(b)(1).
2. The generated graph path claims a direct edge:
   `customer_events → customer_features`.

No direct Dataset-to-Dataset edge is seeded. The only supported route is through the DataJob.

## Expected validation and retry

- Citation validator rejects page 10 because the pinned span is on stored page 11.
- Graph validator rejects the direct Dataset shortcut.
- Retry is limited to one constrained attempt.
- Retry reads the pinned page-11 span.
- Retry requests the exact bounded DataHub path.
- Repaired path:
  `customer_events → delete_customer_records → customer_features`.
- Dashboard remains downstream review scope through its verified input relationship.
- MLModel remains `UNRESOLVED` or `CONTEXT_ONLY`.
- Publication before approval returns a deterministic blocked result and performs no DataHub write.

## Human action

The reviewer:

1. Inspects exact source and policy evidence.
2. Inspects the recorded DataHub path.
3. Marks the MLModel context-only.
4. Approves the potential impact on `customer_features`.
5. Records a rationale.

The decision binds the canonical analysis hash, source manifest hash, graph-path hash, and validator
manifest hash.

## Final output

- One immutable structured analysis with no compliance verdict.
- One approved potential-impact claim for `customer_features`.
- One context-only dashboard reference.
- One context-only MLModel reference.
- One published Context Document related to `customer_events` and `customer_features`.
- One read-back verification of the Document and related assets.
- One application idempotency key and publication receipt.
- Append-only events for ingestion, candidate selection, validation failure, retry, review,
  blocked publication, successful publication, and read-back.
- Proof that the unapproved publication attempt caused no mutation.
