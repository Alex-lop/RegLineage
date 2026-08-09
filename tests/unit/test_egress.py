"""Phase 3B: MODEL_CONTEXT is a runtime boundary, not a prompt instruction."""

from __future__ import annotations

import unittest

from reglineage.agent.egress import (
    DENIED_FIELD_VALUE,
    FORBIDDEN_VALUE,
    IDENTITY_TOKEN,
    RAW_IDENTIFIER,
    EgressBoundary,
    EgressViolation,
    screen,
)
from reglineage.agent.models import AgentContext, OpenAIAgentModel
from reglineage.analytics.fixtures import (
    BIOMETRIC_SUMMARIES_URN,
    FIXTURE_TIME,
    build_metadata_gateway,
    build_permission_state,
    build_purpose_contract,
    build_requested_fields,
    build_requested_joins,
)
from reglineage.analytics.models import Capability
from reglineage.analytics.policy import evaluate_policy
from reglineage.analytics.synthetic_data import (
    RAW_EMAIL_SENTINEL,
    build_synthetic_sources,
)

CLOSED = EgressBoundary.closed(Capability.MODEL_CONTEXT)


def approved_plan():
    result = evaluate_policy(
        purpose=build_purpose_contract(),
        permission_state=build_permission_state(),
        requested_fields=build_requested_fields(),
        requested_joins=build_requested_joins(),
        metadata=build_metadata_gateway(),
        evaluated_at=FIXTURE_TIME,
    )
    assert result.plan is not None
    return result.plan


class ShapeRuleTest(unittest.TestCase):
    """Some shapes are never releasable, whatever the plan says."""

    def test_raw_email_is_blocked_anywhere_in_the_payload(self) -> None:
        payload = {"a": [{"b": {"c": f"contact {RAW_EMAIL_SENTINEL} now"}}]}
        with self.assertRaises(EgressViolation) as caught:
            screen(payload, CLOSED)
        self.assertEqual(caught.exception.reason, RAW_IDENTIFIER)
        self.assertEqual(caught.exception.path, "payload.a[0].b.c")

    def test_identity_token_is_blocked(self) -> None:
        token = "hmac-sha256:" + "ab" * 32
        with self.assertRaises(EgressViolation) as caught:
            screen({"cohort": token}, CLOSED)
        self.assertEqual(caught.exception.reason, IDENTITY_TOKEN)

    def test_direct_identifier_formats_are_blocked(self) -> None:
        for value in ("SSN 123-45-6789", "call +1-202-555-0147"):
            with self.subTest(value=value), self.assertRaises(EgressViolation) as caught:
                screen({"cohort": value}, CLOSED)
            self.assertEqual(caught.exception.reason, RAW_IDENTIFIER)

    def test_governed_aggregate_passes(self) -> None:
        payload = {
            "cohort": "HIGH/LOW/PREMIUM/ELEVATED",
            "cohort_size": 25,
            "week_2_abandonment_rate": "0.7200",
        }
        self.assertIs(screen(payload, CLOSED), payload)

    def test_empty_and_null_values_pass(self) -> None:
        screen({"a": None, "b": "", "c": [], "d": {}, "e": False}, CLOSED)


class PlanBoundaryTest(unittest.TestCase):
    """The boundary is derived from grants, so governance drives the filter."""

    def setUp(self) -> None:
        self.boundary = EgressBoundary.for_plan(
            approved_plan(), Capability.MODEL_CONTEXT
        )

    def test_denied_and_permitted_partitions_come_from_the_plan(self) -> None:
        self.assertIn("resting_heart_rate", self.boundary.denied_field_paths)
        self.assertIn("email", self.boundary.denied_field_paths)
        self.assertIn("sensitive_permission", self.boundary.denied_field_paths)
        self.assertIn("plan_difficulty", self.boundary.permitted_field_paths)
        self.assertIn("resting_heart_rate_trend", self.boundary.permitted_field_paths)

    def test_denied_field_value_is_blocked(self) -> None:
        with self.assertRaises(EgressViolation) as caught:
            screen({"resting_heart_rate": 123.456}, self.boundary)
        self.assertEqual(caught.exception.reason, DENIED_FIELD_VALUE)

    def test_denied_permission_signal_value_is_blocked(self) -> None:
        with self.assertRaises(EgressViolation):
            screen({"rows": [{"sensitive_permission": True}]}, self.boundary)

    def test_permitted_field_value_passes(self) -> None:
        screen({"plan_difficulty": "HIGH"}, self.boundary)
        screen({"resting_heart_rate_trend": "ELEVATED"}, self.boundary)

    def test_governance_evidence_may_name_a_denied_field(self) -> None:
        """Explaining a denial is not the same as leaking a value."""
        screen(
            {
                "field_path": "resting_heart_rate",
                "capability": "MODEL_CONTEXT",
                "decision": "DENY",
                "reason_codes": ["MODEL_CONTEXT_DENIED_BIOMETRIC"],
                "resting_heart_rate": "DENY",
            },
            self.boundary,
        )

    def test_forbidden_source_values_are_blocked(self) -> None:
        sources = build_synthetic_sources()
        boundary = EgressBoundary.for_plan(
            approved_plan(),
            Capability.MODEL_CONTEXT,
            forbidden_values=[
                row["plan_difficulty"] for row in sources.workout_sessions[:1]
            ],
        )
        with self.assertRaises(EgressViolation) as caught:
            screen({"note": "cohort HIGH performed worst"}, boundary)
        self.assertEqual(caught.exception.reason, FORBIDDEN_VALUE)


class ProviderBoundaryTest(unittest.TestCase):
    """The provider screens its own request body before any network call."""

    def test_raw_identifier_cannot_reach_the_provider(self) -> None:
        model = OpenAIAgentModel("test-key", "test-model")
        context = AgentContext(
            question=f"why did {RAW_EMAIL_SENTINEL} abandon week two?",
            state="DISCOVERY",
            discovered_assets=(),
            inspected_asset_urns=(),
            approved_contexts=(),
            selected_template=None,
            policy_reason_codes=(),
            plan_summary=None,
            aggregate_result=None,
        )
        with self.assertRaises(EgressViolation) as caught:
            model.next_directive(context)
        self.assertEqual(caught.exception.reason, RAW_IDENTIFIER)

    def test_biometric_value_cannot_reach_the_provider(self) -> None:
        model = OpenAIAgentModel("test-key", "test-model")
        token = "hmac-sha256:" + "cd" * 32
        context = AgentContext(
            question="week two abandonment",
            state="RESULT",
            discovered_assets=({"urn": BIOMETRIC_SUMMARIES_URN, "token": token},),
            inspected_asset_urns=(),
            approved_contexts=(),
            selected_template=None,
            policy_reason_codes=(),
            plan_summary=None,
            aggregate_result=None,
        )
        with self.assertRaises(EgressViolation) as caught:
            model.next_directive(context)
        self.assertEqual(caught.exception.reason, IDENTITY_TOKEN)

    def test_interpret_intent_screens_the_question(self) -> None:
        model = OpenAIAgentModel("test-key", "test-model")
        with self.assertRaises(EgressViolation):
            model.interpret_intent(f"summarize {RAW_EMAIL_SENTINEL}")


if __name__ == "__main__":
    unittest.main()
