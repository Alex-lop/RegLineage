from __future__ import annotations

import os
import unittest

from reglineage.agent.models import AgentContext, OpenAIAgentModel


@unittest.skipUnless(
    os.getenv("RUN_OPENAI_PROVIDER_SMOKE") == "1",
    "Set RUN_OPENAI_PROVIDER_SMOKE=1 for the opt-in live provider check",
)
class OpenAIProviderSmokeTest(unittest.TestCase):
    def test_provider_returns_a_strict_navigation_directive(self):
        model = OpenAIAgentModel.from_env()
        intent = model.interpret_intent(
            "Why are fitness users abandoning their plans in week two?"
        )
        self.assertEqual(intent.candidate_template, "fitness_week_2_abandonment")
        self.assertEqual(intent.requested_output_class, "AGGREGATE")
        directive = model.next_directive(
            AgentContext(
                question="Find the governed fitness retention assets.",
                state="DRAFT",
                discovered_assets=(),
                inspected_asset_urns=(),
                approved_contexts=(),
                selected_template=None,
                policy_reason_codes=(),
                plan_summary=None,
                aggregate_result=None,
            )
        )
        self.assertEqual(directive.type.value, "SEARCH_CATALOG")


if __name__ == "__main__":
    unittest.main()
