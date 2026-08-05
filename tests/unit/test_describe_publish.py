"""Phase 3B: DESCRIBE gates the narrative and PUBLISH gates the released schema."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from reglineage.analytics.compiler import compile_plan
from reglineage.analytics.duckdb_engine import (
    DuckDBAnalyticsEngine,
    ExecutionBoundaryError,
)
from reglineage.analytics.fixtures import (
    BIOMETRIC_SUMMARIES_URN,
    CUSTOMER_PROFILES_URN,
    SUBSCRIPTION_EVENTS_URN,
    WORKOUT_SESSIONS_URN,
)
from reglineage.analytics.models import Capability
from reglineage.analytics.output_schema import (
    OUTPUT_SCHEMA_NAMES,
    build_field_lineage,
    capability_violations,
    value_contributors,
)
from reglineage.analytics.synthetic_data import build_synthetic_sources

from tests.unit.test_capability_enforcement import (
    build_plan,
    gateway,
    gateway_with_ceiling,
)

KEY = hashlib.sha256(b"describe-publish-test-key").digest()


class FieldLineageContributorTest(unittest.TestCase):
    """Linkage and value contributions are different kinds of use."""

    def setUp(self) -> None:
        self.contributors = value_contributors(build_field_lineage())

    def test_join_key_is_a_linkage_contribution_only(self) -> None:
        """cohort_size counts linked rows without exposing the join key."""
        self.assertEqual(self.contributors["cohort_size"], ())
        for mapping in build_field_lineage():
            self.assertIn("email", mapping.linkage_only_upstreams)
            self.assertEqual(mapping.value_upstreams("cohort_size"), ())

    def test_value_columns_name_their_source_field(self) -> None:
        self.assertEqual(
            self.contributors["recovery_trend_band"],
            (f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate_trend",),
        )
        self.assertEqual(
            self.contributors["plan_difficulty"],
            (f"{WORKOUT_SESSIONS_URN}#plan_difficulty",),
        )
        self.assertEqual(
            self.contributors["week_2_abandonment_rate"],
            (f"{SUBSCRIPTION_EVENTS_URN}#plan_abandoned",),
        )

    def test_no_output_column_exposes_a_raw_biometric(self) -> None:
        exposed = {identity for values in self.contributors.values() for identity in values}
        self.assertNotIn(f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate", exposed)
        self.assertNotIn(f"{CUSTOMER_PROFILES_URN}#email", exposed)


class DescribeChokepointTest(unittest.TestCase):
    """The finding builder refuses to narrate a field without DESCRIBE."""

    def _execute(self, plan):
        return DuckDBAnalyticsEngine().execute(
            plan=plan,
            compiled_query=compile_plan(plan),
            sources=build_synthetic_sources(),
            tokenization_key=KEY,
            run_id="run:describe-test",
            executed_at=plan.created_at,
        )

    def test_approved_plan_produces_a_finding(self) -> None:
        result = self._execute(build_plan(gateway()))
        self.assertIn("abandonment rate", result.finding.metric_value)
        self.assertTrue(result.aggregate_outputs)

    def test_revoked_describe_blocks_the_narrative(self) -> None:
        """Revoking DESCRIBE on the trend stops the story, not the computation."""
        identity = (BIOMETRIC_SUMMARIES_URN, "resting_heart_rate_trend")
        plan = build_plan(gateway_with_ceiling(identity, (("DESCRIBE", "DENY"),)))
        self.assertTrue(plan.permits(f"{identity[0]}#{identity[1]}", Capability.COMPUTE))
        with self.assertRaises(ExecutionBoundaryError) as caught:
            self._execute(plan)
        self.assertIn("DESCRIBE", str(caught.exception))
        self.assertIn("recovery_trend_band", str(caught.exception))

    def test_describe_violation_names_the_upstream_field(self) -> None:
        identity = (WORKOUT_SESSIONS_URN, "plan_difficulty")
        plan = build_plan(gateway_with_ceiling(identity, (("DESCRIBE", "DENY"),)))
        violations = capability_violations(
            plan, Capability.DESCRIBE, OUTPUT_SCHEMA_NAMES
        )
        self.assertEqual(
            violations,
            (("plan_difficulty", f"{WORKOUT_SESSIONS_URN}#plan_difficulty"),),
        )


class PublishChokepointTest(unittest.TestCase):
    """The publication gate refuses a column without PUBLISH upstream."""

    def test_approved_plan_has_no_publish_violation(self) -> None:
        plan = build_plan(gateway())
        self.assertEqual(
            capability_violations(plan, Capability.PUBLISH, OUTPUT_SCHEMA_NAMES), ()
        )

    def test_revoked_publish_blocks_the_released_column(self) -> None:
        identity = (SUBSCRIPTION_EVENTS_URN, "plan_abandoned")
        plan = build_plan(gateway_with_ceiling(identity, (("PUBLISH", "DENY"),)))
        violations = capability_violations(plan, Capability.PUBLISH, OUTPUT_SCHEMA_NAMES)
        self.assertEqual(
            {column for column, _ in violations},
            {"abandonment_count", "week_2_abandonment_rate"},
        )

    def test_publish_is_independent_of_describe(self) -> None:
        identity = (SUBSCRIPTION_EVENTS_URN, "plan_abandoned")
        plan = build_plan(gateway_with_ceiling(identity, (("PUBLISH", "DENY"),)))
        target = f"{identity[0]}#{identity[1]}"
        self.assertTrue(plan.permits(target, Capability.DESCRIBE))
        self.assertFalse(plan.permits(target, Capability.PUBLISH))
        self.assertEqual(
            capability_violations(plan, Capability.DESCRIBE, OUTPUT_SCHEMA_NAMES), ()
        )


class PublicationGateTest(unittest.TestCase):
    """End to end: a revoked PUBLISH grant stops publication."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "publish.db"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_revoked_publish_prevents_publication(self) -> None:
        from reglineage.analytics.publication import AnalyticsPublicationError

        identity = (SUBSCRIPTION_EVENTS_URN, "plan_abandoned")
        metadata = gateway_with_ceiling(identity, (("PUBLISH", "DENY"),))
        service = _service(self.path, metadata)
        try:
            session = service.start(_QUESTION)
            session_id = str(session["session_id"])
            service.approve_plan(session_id, _REVIEWER, "Reviewed")
            service.execute(session_id)
            service.approve_result(session_id, _REVIEWER, "Reviewed result")
            with self.assertRaises(AnalyticsPublicationError) as caught:
                service.publish(session_id, "analyst", "publish-key-1")
            self.assertIn("PUBLISH", str(caught.exception))
        finally:
            service.close()

    def test_approved_plan_publishes(self) -> None:
        service = _service(self.path, gateway())
        try:
            session = service.start(_QUESTION)
            session_id = str(session["session_id"])
            service.approve_plan(session_id, _REVIEWER, "Reviewed")
            service.execute(session_id)
            service.approve_result(session_id, _REVIEWER, "Reviewed result")
            published = service.publish(session_id, "analyst", "publish-key-2")
            self.assertEqual(published["state"], "PUBLISHED")
        finally:
            service.close()


_QUESTION = (
    "Why are California fitness customers abandoning their plans in week two, "
    "and may we segment results by plan difficulty, workout frequency, "
    "subscription tier, and recovery trend?"
)
_REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"


def _service(path: Path, metadata):
    from reglineage.agent.models import ScriptedAgentModel
    from reglineage.agent.service import GuidedAgentService
    from reglineage.analytics.fixtures import build_passports
    from reglineage.analytics.store import AnalyticsStore
    from reglineage.datahub.analytics_publisher import InMemoryAnalyticsPublisher
    from reglineage.datahub.context_fixtures import build_approved_context_documents
    from reglineage.datahub.discovery import InMemoryCatalogDiscoveryGateway

    documents = build_approved_context_documents()
    return GuidedAgentService(
        store=AnalyticsStore(path),
        model=ScriptedAgentModel(),
        catalog=InMemoryCatalogDiscoveryGateway(build_passports(), documents),
        metadata=metadata,
        publisher=InMemoryAnalyticsPublisher(),
        tokenization_key=KEY,
    )


if __name__ == "__main__":
    unittest.main()
