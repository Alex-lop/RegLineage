"""Phase 3B: the five capabilities are decided independently per field."""

from __future__ import annotations

import unittest
from dataclasses import fields, replace

from reglineage.analytics.fixtures import (
    BIOMETRIC_SUMMARIES_URN,
    CUSTOMER_PROFILES_URN,
    FIXTURE_TIME,
    SUBSCRIPTION_EVENTS_URN,
    WORKOUT_SESSIONS_URN,
    build_metadata_gateway,
    build_passports,
    build_permission_state,
    build_purpose_contract,
    build_requested_fields,
    build_requested_joins,
)
from reglineage.analytics.models import (
    CAPABILITY_ORDER,
    Capability,
    CapabilityDecision,
    DataUsePassport,
    FieldCapabilityGrant,
    ReasonCode,
    with_canonical_hash,
)
from reglineage.analytics.policy import evaluate_policy
from reglineage.datahub.analytics_gateway import InMemoryAnalyticsMetadataGateway

ALLOW = CapabilityDecision.ALLOW
XFORM = CapabilityDecision.ALLOW_TRANSFORMED
DENY = CapabilityDecision.DENY


def gate(**overrides):
    values = {
        "purpose": build_purpose_contract(),
        "permission_state": build_permission_state(),
        "requested_fields": build_requested_fields(),
        "requested_joins": build_requested_joins(),
        "metadata": build_metadata_gateway(),
        "evaluated_at": FIXTURE_TIME,
    }
    values.update(overrides)
    return evaluate_policy(**values)


def matrix(result) -> dict[str, tuple[CapabilityDecision, ...]]:
    return {
        decision.identity: tuple(
            decision.grant(capability).decision for capability in CAPABILITY_ORDER
        )
        for decision in result.field_decisions
    }


class CapabilityDerivationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.result = gate()
        self.matrix = matrix(self.result)

    def test_every_field_decides_all_five_capabilities_in_order(self) -> None:
        self.assertTrue(self.result.field_decisions)
        for decision in self.result.field_decisions:
            self.assertEqual(
                tuple(grant.capability for grant in decision.capabilities),
                CAPABILITY_ORDER,
            )

    def test_direct_identifier_links_but_never_escapes(self) -> None:
        """An email may resolve identity and must never reach the model."""
        for asset in (
            CUSTOMER_PROFILES_URN,
            WORKOUT_SESSIONS_URN,
            SUBSCRIPTION_EVENTS_URN,
            BIOMETRIC_SUMMARIES_URN,
        ):
            self.assertEqual(
                self.matrix[f"{asset}#email"],
                (XFORM, XFORM, DENY, DENY, DENY),
                msg=asset,
            )

    def test_direct_identifier_access_requires_tokenization(self) -> None:
        decision = self.result.field_decisions[0]
        self.assertEqual(decision.field_path, "email")
        for capability in (Capability.ACCESS, Capability.COMPUTE):
            grant = decision.grant(capability)
            self.assertEqual(grant.required_transformation, "tokenize")
            self.assertIn(
                ReasonCode.DIRECT_IDENTIFIER_TOKENIZATION_REQUIRED,
                grant.reason_codes,
            )
        self.assertIn(
            ReasonCode.MODEL_CONTEXT_DENIED_DIRECT_IDENTIFIER,
            decision.grant(Capability.MODEL_CONTEXT).reason_codes,
        )

    def test_raw_biometric_computes_but_is_never_exposed(self) -> None:
        """Secure-compute-only biometrics participate in the join, nothing else."""
        for field_path in ("resting_heart_rate", "baseline_resting_heart_rate"):
            self.assertEqual(
                self.matrix[f"{BIOMETRIC_SUMMARIES_URN}#{field_path}"],
                (ALLOW, ALLOW, DENY, DENY, DENY),
                msg=field_path,
            )

    def test_derived_biometric_trend_may_be_exposed_as_a_cohort(self) -> None:
        """The approved trend is the only biometric signal that leaves."""
        identity = f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate_trend"
        self.assertEqual(self.matrix[identity], (ALLOW, ALLOW, XFORM, XFORM, XFORM))
        decision = self.result.field_decisions[-2]
        self.assertEqual(decision.field_path, "resting_heart_rate_trend")
        for capability in (
            Capability.MODEL_CONTEXT,
            Capability.DESCRIBE,
            Capability.PUBLISH,
        ):
            grant = decision.grant(capability)
            self.assertEqual(
                grant.required_transformation,
                "aggregate to cohorts of at least 20 before release",
            )
            self.assertIn(
                ReasonCode.DESCRIBE_REQUIRES_COHORT_AGGREGATION, grant.reason_codes
            )

    def test_permission_signal_never_leaves_the_boundary(self) -> None:
        identity = f"{BIOMETRIC_SUMMARIES_URN}#sensitive_permission"
        self.assertEqual(self.matrix[identity], (ALLOW, ALLOW, DENY, DENY, DENY))
        decision = self.result.field_decisions[-1]
        self.assertEqual(decision.field_path, "sensitive_permission")
        self.assertIn(
            ReasonCode.PUBLISH_DENIED_PERMISSION_SIGNAL,
            decision.grant(Capability.PUBLISH).reason_codes,
        )

    def test_requested_demographic_is_usable_as_a_band(self) -> None:
        """Age is a requested category, so it is permitted at cohort grain."""
        self.assertEqual(
            self.matrix[f"{CUSTOMER_PROFILES_URN}#age"],
            (ALLOW, ALLOW, XFORM, XFORM, XFORM),
        )

    def test_behavioral_dimensions_are_publishable_as_aggregates(self) -> None:
        for identity in (
            f"{WORKOUT_SESSIONS_URN}#plan_difficulty",
            f"{WORKOUT_SESSIONS_URN}#workout_frequency",
            f"{SUBSCRIPTION_EVENTS_URN}#subscription_tier",
            f"{SUBSCRIPTION_EVENTS_URN}#plan_abandoned",
        ):
            self.assertEqual(
                self.matrix[identity], (ALLOW, ALLOW, XFORM, XFORM, XFORM), msg=identity
            )

    def test_plan_exposes_capability_partitions(self) -> None:
        plan = self.result.plan
        assert plan is not None
        denied = plan.fields_denying(Capability.MODEL_CONTEXT)
        self.assertIn(f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate", denied)
        self.assertIn(f"{CUSTOMER_PROFILES_URN}#email", denied)
        permitted = plan.fields_permitting(Capability.PUBLISH)
        self.assertIn(f"{WORKOUT_SESSIONS_URN}#plan_difficulty", permitted)
        self.assertNotIn(f"{CUSTOMER_PROFILES_URN}#email", permitted)
        self.assertTrue(plan.permits(f"{WORKOUT_SESSIONS_URN}#email", Capability.ACCESS))
        self.assertFalse(plan.permits("urn:li:dataset:(x,y,PROD)#z", Capability.ACCESS))

    def test_blocked_field_denies_every_capability(self) -> None:
        """A revoked sensitive permission collapses the whole row, not just one cell."""
        result = gate(permission_state=build_permission_state(biometric_allowed=False))
        self.assertFalse(result.approved)
        blocked = {
            decision.identity: decision
            for decision in result.field_decisions
            if decision.field_path == "resting_heart_rate"
        }
        decision = blocked[f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate"]
        for capability in CAPABILITY_ORDER:
            grant = decision.grant(capability)
            self.assertEqual(grant.decision, CapabilityDecision.REQUIRE_CONSENT)
            self.assertIn(ReasonCode.CONSENT_MISSING, grant.reason_codes)


class CatalogCeilingTest(unittest.TestCase):
    """DataHub may tighten a derived capability. It may never widen one."""

    @staticmethod
    def _with_grants(
        identity: tuple[str, str], grants: tuple[tuple[str, str], ...]
    ) -> InMemoryAnalyticsMetadataGateway:
        updated = []
        for passport in build_passports():
            if (passport.asset_urn, passport.field_path) == identity:
                values = {
                    item.name: getattr(passport, item.name)
                    for item in fields(passport)
                    if item.name != "metadata_snapshot_hash"
                }
                values["capability_grants"] = grants
                passport = with_canonical_hash(DataUsePassport, **values)
            updated.append(passport)
        return InMemoryAnalyticsMetadataGateway(tuple(updated))

    def test_catalog_can_revoke_model_context(self) -> None:
        identity = (WORKOUT_SESSIONS_URN, "plan_difficulty")
        result = gate(
            metadata=self._with_grants(identity, (("MODEL_CONTEXT", "DENY"),))
        )
        self.assertTrue(result.approved)
        decision = next(
            item
            for item in result.field_decisions
            if (item.asset_urn, item.field_path) == identity
        )
        grant = decision.grant(Capability.MODEL_CONTEXT)
        self.assertEqual(grant.decision, DENY)
        self.assertIsNone(grant.required_transformation)
        self.assertIn(ReasonCode.CAPABILITY_NOT_GRANTED_BY_CATALOG, grant.reason_codes)
        # Sibling capabilities are untouched.
        self.assertEqual(decision.grant(Capability.PUBLISH).decision, XFORM)

    def test_catalog_cannot_widen_a_denied_capability(self) -> None:
        identity = (CUSTOMER_PROFILES_URN, "email")
        result = gate(
            metadata=self._with_grants(
                identity,
                (("MODEL_CONTEXT", "ALLOW"), ("PUBLISH", "ALLOW")),
            )
        )
        decision = next(
            item
            for item in result.field_decisions
            if (item.asset_urn, item.field_path) == identity
        )
        self.assertEqual(decision.grant(Capability.MODEL_CONTEXT).decision, DENY)
        self.assertEqual(decision.grant(Capability.PUBLISH).decision, DENY)

    def test_unknown_catalog_capability_is_rejected(self) -> None:
        passport = build_passports()[0]
        values = {
            item.name: getattr(passport, item.name)
            for item in fields(passport)
            if item.name != "metadata_snapshot_hash"
        }
        values["capability_grants"] = (("TELEPORT", "ALLOW"),)
        with self.assertRaises(ValueError):
            with_canonical_hash(DataUsePassport, **values)

    def test_unparseable_catalog_decision_fails_closed(self) -> None:
        passport = build_passports()[0]
        values = {
            item.name: getattr(passport, item.name)
            for item in fields(passport)
            if item.name != "metadata_snapshot_hash"
        }
        values["capability_grants"] = (("PUBLISH", "MAYBE"),)
        with self.assertRaises(ValueError):
            with_canonical_hash(DataUsePassport, **values)


class GrantIntegrityTest(unittest.TestCase):
    def test_grant_hash_binds_content(self) -> None:
        grant = with_canonical_hash(
            FieldCapabilityGrant,
            capability=Capability.PUBLISH,
            decision=ALLOW,
            reason_codes=(ReasonCode.PURPOSE_ALLOWED,),
            required_transformation=None,
        )
        with self.assertRaises(ValueError):
            replace(grant, decision=DENY)

    def test_transformed_grant_requires_a_transformation(self) -> None:
        with self.assertRaises(ValueError):
            with_canonical_hash(
                FieldCapabilityGrant,
                capability=Capability.PUBLISH,
                decision=XFORM,
                reason_codes=(ReasonCode.PURPOSE_ALLOWED,),
                required_transformation=None,
            )

    def test_plain_allow_cannot_carry_a_transformation(self) -> None:
        with self.assertRaises(ValueError):
            with_canonical_hash(
                FieldCapabilityGrant,
                capability=Capability.PUBLISH,
                decision=ALLOW,
                reason_codes=(ReasonCode.PURPOSE_ALLOWED,),
                required_transformation="tokenize",
            )

    def test_decision_must_cover_every_capability(self) -> None:
        result = gate()
        decision = result.field_decisions[0]
        with self.assertRaises(ValueError):
            replace(decision, capabilities=decision.capabilities[:-1])


if __name__ == "__main__":
    unittest.main()
