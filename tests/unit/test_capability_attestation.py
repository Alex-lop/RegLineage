"""Phase 3B: the run attests, per capability, what it used and what it withheld."""

from __future__ import annotations

import hashlib
import unittest

from reglineage.analytics.compiler import compile_plan
from reglineage.analytics.duckdb_engine import DuckDBAnalyticsEngine
from reglineage.analytics.execution_models import CapabilityEnforcementRecord
from reglineage.analytics.fixtures import (
    BIOMETRIC_SUMMARIES_URN,
    CUSTOMER_PROFILES_URN,
    SUBSCRIPTION_EVENTS_URN,
    WORKOUT_SESSIONS_URN,
)
from reglineage.analytics.models import CAPABILITY_ORDER, Capability
from reglineage.analytics.synthetic_data import build_synthetic_sources

from tests.unit.test_capability_enforcement import build_plan, gateway

KEY = hashlib.sha256(b"attestation-test-key").digest()


def run_analysis(plan=None):
    plan = plan or build_plan(gateway())
    return DuckDBAnalyticsEngine().execute(
        plan=plan,
        compiled_query=compile_plan(plan),
        sources=build_synthetic_sources(),
        tokenization_key=KEY,
        run_id="run:attestation-test",
        executed_at=plan.created_at,
    )


class AttestationShapeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.attestation = run_analysis().attestation

    def test_every_capability_is_attested_once(self) -> None:
        self.assertEqual(
            tuple(
                record.capability for record in self.attestation.capability_enforcement
            ),
            CAPABILITY_ORDER,
        )

    def test_each_record_names_a_distinct_chokepoint(self) -> None:
        chokepoints = {
            record.capability: record.chokepoint
            for record in self.attestation.capability_enforcement
        }
        self.assertEqual(len(set(chokepoints.values())), len(CAPABILITY_ORDER))
        self.assertEqual(
            chokepoints[Capability.ACCESS],
            "duckdb_engine._register_secure_sources",
        )
        self.assertEqual(chokepoints[Capability.COMPUTE], "compiler.compile_plan")
        self.assertEqual(
            chokepoints[Capability.MODEL_CONTEXT], "agent.egress.screen"
        )

    def test_a_field_cannot_be_both_exercised_and_blocked(self) -> None:
        with self.assertRaises(ValueError):
            CapabilityEnforcementRecord(
                capability=Capability.ACCESS,
                chokepoint="test",
                fields_exercised=("a#b",),
                fields_blocked=("a#b",),
            )

    def test_a_record_must_name_its_chokepoint(self) -> None:
        with self.assertRaises(ValueError):
            CapabilityEnforcementRecord(
                capability=Capability.ACCESS,
                chokepoint="  ",
                fields_exercised=(),
                fields_blocked=(),
            )


class AttestedEvidenceTest(unittest.TestCase):
    """The records reproduce the thesis, field by field."""

    def setUp(self) -> None:
        self.attestation = run_analysis().attestation

    def test_email_is_accessed_and_computed(self) -> None:
        for capability in (Capability.ACCESS, Capability.COMPUTE):
            exercised = self.attestation.enforcement(capability).fields_exercised
            self.assertIn(f"{CUSTOMER_PROFILES_URN}#email", exercised)

    def test_email_is_blocked_from_every_egress_capability(self) -> None:
        for capability in (
            Capability.MODEL_CONTEXT,
            Capability.DESCRIBE,
            Capability.PUBLISH,
        ):
            record = self.attestation.enforcement(capability)
            self.assertIn(f"{CUSTOMER_PROFILES_URN}#email", record.fields_blocked)
            self.assertNotIn(f"{CUSTOMER_PROFILES_URN}#email", record.fields_exercised)

    def test_raw_biometric_computes_but_is_blocked_from_egress(self) -> None:
        identity = f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate"
        self.assertIn(
            identity, self.attestation.enforcement(Capability.COMPUTE).fields_exercised
        )
        for capability in (Capability.DESCRIBE, Capability.PUBLISH):
            record = self.attestation.enforcement(capability)
            self.assertIn(identity, record.fields_blocked)

    def test_derived_trend_is_the_biometric_signal_that_is_released(self) -> None:
        identity = f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate_trend"
        for capability in (Capability.DESCRIBE, Capability.PUBLISH):
            record = self.attestation.enforcement(capability)
            self.assertIn(identity, record.fields_exercised)

    def test_nothing_reached_a_model_during_execution(self) -> None:
        record = self.attestation.enforcement(Capability.MODEL_CONTEXT)
        self.assertEqual(record.fields_exercised, ())
        self.assertTrue(record.fields_blocked)

    def test_no_field_is_attested_beyond_its_grant(self) -> None:
        plan = build_plan(gateway())
        attestation = run_analysis(plan).attestation
        for capability in CAPABILITY_ORDER:
            for identity in attestation.enforcement(capability).fields_exercised:
                self.assertTrue(
                    plan.permits(identity, capability),
                    msg=f"{capability.value} overreached on {identity}",
                )

    def test_published_columns_are_cleared_for_release(self) -> None:
        record = self.attestation.enforcement(Capability.PUBLISH)
        self.assertEqual(
            set(record.fields_exercised),
            {
                f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate_trend",
                f"{SUBSCRIPTION_EVENTS_URN}#plan_abandoned",
                f"{SUBSCRIPTION_EVENTS_URN}#subscription_tier",
                f"{WORKOUT_SESSIONS_URN}#plan_difficulty",
                f"{WORKOUT_SESSIONS_URN}#workout_frequency",
            },
        )


class AttestationValidationTest(unittest.TestCase):
    """Manifest validation refuses an attestation that claims too much."""

    @staticmethod
    def _overreaching(attestation):
        """Rebuild an attestation whose PUBLISH record claims the email."""
        from dataclasses import fields, replace

        from reglineage.analytics.execution_models import (
            RuntimeAttestation,
            with_execution_hash,
        )

        records = tuple(
            replace(
                record,
                fields_exercised=(f"{CUSTOMER_PROFILES_URN}#email",),
                fields_blocked=(),
            )
            if record.capability == Capability.PUBLISH
            else record
            for record in attestation.capability_enforcement
        )
        values = {
            item.name: getattr(attestation, item.name)
            for item in fields(attestation)
            if item.name != "attestation_hash"
        }
        values["capability_enforcement"] = records
        return with_execution_hash(RuntimeAttestation, **values)

    def test_records_cannot_be_edited_without_breaking_the_hash(self) -> None:
        from dataclasses import replace

        attestation = run_analysis().attestation
        with self.assertRaises(ValueError):
            replace(attestation, capability_enforcement=())

    def test_overreaching_attestation_is_rejected(self) -> None:
        from reglineage.analytics.validation import _capability_failures

        plan = build_plan(gateway())
        tampered = self._overreaching(run_analysis(plan).attestation)
        self.assertIn(
            "CAPABILITY_OVERREACH_PUBLISH", _capability_failures(plan, tampered)
        )

    def test_withheld_field_reaching_compute_is_rejected(self) -> None:
        from dataclasses import fields, replace

        from reglineage.analytics.execution_models import (
            RuntimeAttestation,
            with_execution_hash,
        )
        from reglineage.analytics.validation import _capability_failures

        plan = build_plan(gateway())
        attestation = run_analysis(plan).attestation
        target = attestation.fields_accessed[0]
        records = tuple(
            replace(
                record,
                fields_exercised=tuple(
                    item for item in record.fields_exercised if item != target
                ),
                fields_blocked=(target,),
            )
            if record.capability == Capability.ACCESS
            else record
            for record in attestation.capability_enforcement
        )
        values = {
            item.name: getattr(attestation, item.name)
            for item in fields(attestation)
            if item.name != "attestation_hash"
        }
        values["capability_enforcement"] = records
        rebuilt = with_execution_hash(RuntimeAttestation, **values)
        self.assertIn(
            "WITHHELD_FIELD_REACHED_COMPUTE", _capability_failures(plan, rebuilt)
        )

    def test_honest_attestation_passes(self) -> None:
        from reglineage.analytics.validation import _capability_failures

        plan = build_plan(gateway())
        self.assertEqual(
            _capability_failures(plan, run_analysis(plan).attestation), ()
        )


if __name__ == "__main__":
    unittest.main()
