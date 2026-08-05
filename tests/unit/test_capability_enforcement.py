"""Phase 3B: each capability is enforced at its own runtime chokepoint."""

from __future__ import annotations

import unittest
from dataclasses import fields, replace

import duckdb

from reglineage.analytics.compiler import (
    PlanCompilationError,
    compile_plan,
    fitness_analysis_spec,
)
from reglineage.analytics.duckdb_engine import SECURE_LAYOUT, DuckDBAnalyticsEngine
from reglineage.analytics.fixtures import (
    BIOMETRIC_SUMMARIES_URN,
    CUSTOMER_PROFILES_URN,
    FIXTURE_TIME,
    WORKOUT_SESSIONS_URN,
    build_passports,
    build_permission_state,
    build_purpose_contract,
    build_requested_fields,
    build_requested_joins,
)
from reglineage.analytics.models import (
    Capability,
    DataUsePassport,
    with_canonical_hash,
)
from reglineage.analytics.policy import evaluate_policy
from reglineage.analytics.synthetic_data import (
    RAW_BIOMETRIC_SENTINEL,
    RAW_EMAIL_SENTINEL,
    build_synthetic_sources,
)
from reglineage.analytics.tokenization import IdentityTokenizer
from reglineage.datahub.analytics_gateway import InMemoryAnalyticsMetadataGateway

KEY = b"enforcement-test-key-of-32-bytes!"


def gateway_with_ceiling(
    identity: tuple[str, str], grants: tuple[tuple[str, str], ...]
) -> InMemoryAnalyticsMetadataGateway:
    """Rebuild the fixture catalog with one field's capabilities tightened."""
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


def build_plan(metadata=None):
    result = evaluate_policy(
        purpose=build_purpose_contract(),
        permission_state=build_permission_state(),
        requested_fields=build_requested_fields(),
        requested_joins=build_requested_joins(),
        metadata=metadata,
        evaluated_at=FIXTURE_TIME,
    )
    assert result.plan is not None, result.rejections
    return result.plan


class _StubPlan:
    """Minimal plan surface used to exercise the ACCESS chokepoint alone."""

    def __init__(self, denied: set[str]) -> None:
        self._denied = denied

    def permits(self, identity: str, capability: Capability) -> bool:
        if capability != Capability.ACCESS:
            return True
        return identity not in self._denied


def register(plan) -> tuple[duckdb.DuckDBPyConnection, tuple[str, ...], tuple[str, ...]]:
    connection = duckdb.connect(":memory:")
    accessed, withheld = DuckDBAnalyticsEngine._register_secure_sources(
        connection, build_synthetic_sources(), IdentityTokenizer(KEY), plan
    )
    return connection, accessed, withheld


def columns_of(connection: duckdb.DuckDBPyConnection, relation: str) -> set[str]:
    rows = connection.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
        [relation],
    ).fetchall()
    return {str(row[0]) for row in rows}


def relations(connection: duckdb.DuckDBPyConnection) -> set[str]:
    rows = connection.execute(
        "SELECT DISTINCT table_name FROM information_schema.columns"
    ).fetchall()
    return {str(row[0]) for row in rows}


class AccessChokepointTest(unittest.TestCase):
    """A column without ACCESS is never created inside the engine."""

    def test_denied_column_is_never_materialized(self) -> None:
        identity = f"{BIOMETRIC_SUMMARIES_URN}#resting_heart_rate"
        connection, accessed, withheld = register(_StubPlan({identity}))
        try:
            self.assertNotIn(
                "resting_heart_rate", columns_of(connection, "biometrics_secure")
            )
            self.assertIn(
                "baseline_resting_heart_rate",
                columns_of(connection, "biometrics_secure"),
            )
            self.assertEqual(withheld, (identity,))
            self.assertNotIn(identity, accessed)
        finally:
            connection.close()

    def test_denying_every_column_drops_the_whole_relation(self) -> None:
        denied = {
            f"{relation.asset_urn}#{column.field_path}"
            for relation in SECURE_LAYOUT
            if relation.relation == "biometrics_secure"
            for column in relation.columns
        }
        connection, _, withheld = register(_StubPlan(denied))
        try:
            self.assertNotIn("biometrics_secure", relations(connection))
            self.assertIn("workouts_secure", relations(connection))
            self.assertEqual(set(withheld), denied)
        finally:
            connection.close()

    def test_approved_plan_materializes_no_raw_identifier(self) -> None:
        """The email is usable for linkage yet absent from the engine."""
        connection, accessed, withheld = register(build_plan(gateway()))
        try:
            self.assertEqual(withheld, ())
            for relation in SECURE_LAYOUT:
                present = columns_of(connection, relation.relation)
                self.assertNotIn("email", present, msg=relation.relation)
                self.assertIn("identity_token", present, msg=relation.relation)
            tokens = connection.execute(
                "SELECT identity_token FROM profiles_secure"
            ).fetchall()
            flat = {str(row[0]) for row in tokens}
            self.assertNotIn(RAW_EMAIL_SENTINEL, flat)
            self.assertTrue(
                all(value.startswith("hmac-sha256:") for value in flat)
            )
            self.assertFalse(any("@" in value for value in flat))
            self.assertIn(f"{CUSTOMER_PROFILES_URN}#email", accessed)
        finally:
            connection.close()

    def test_secure_biometric_is_present_for_compute(self) -> None:
        """Denying egress must not deny computation."""
        connection, _, _ = register(build_plan(gateway()))
        try:
            rows = connection.execute(
                "SELECT COUNT(*) FROM biometrics_secure WHERE resting_heart_rate = ?",
                [RAW_BIOMETRIC_SENTINEL],
            ).fetchone()
            self.assertEqual(int(rows[0]), 1)
        finally:
            connection.close()


class ComputeChokepointTest(unittest.TestCase):
    """The compiler refuses a column the plan does not let it compute with."""

    def test_revoked_compute_blocks_compilation(self) -> None:
        identity = (WORKOUT_SESSIONS_URN, "plan_difficulty")
        plan = build_plan(gateway_with_ceiling(identity, (("COMPUTE", "DENY"),)))
        with self.assertRaises(PlanCompilationError) as caught:
            compile_plan(plan)
        self.assertIn("COMPUTE", str(caught.exception))
        self.assertIn("plan_difficulty", str(caught.exception))

    def test_compute_is_independent_of_access(self) -> None:
        identity = (WORKOUT_SESSIONS_URN, "plan_difficulty")
        plan = build_plan(gateway_with_ceiling(identity, (("COMPUTE", "DENY"),)))
        decision = plan.field_decision(f"{identity[0]}#{identity[1]}")
        self.assertTrue(decision.permits(Capability.ACCESS))
        self.assertFalse(decision.permits(Capability.COMPUTE))

    def test_approved_plan_compiles(self) -> None:
        query = compile_plan(build_plan(gateway()))
        self.assertIn("identity_token", query.sql)
        self.assertNotIn("email", query.sql)


class PublishProjectionTest(unittest.TestCase):
    """A source column may not be projected verbatim without PUBLISH."""

    def test_secure_field_cannot_be_named_in_the_output_schema(self) -> None:
        plan = build_plan(gateway())
        spec = fitness_analysis_spec()
        leaking = replace(
            spec,
            output_schema=spec.output_schema + ("resting_heart_rate",),
        )
        with self.assertRaises(PlanCompilationError):
            compile_plan(plan, leaking)


def gateway() -> InMemoryAnalyticsMetadataGateway:
    return InMemoryAnalyticsMetadataGateway(build_passports())


if __name__ == "__main__":
    unittest.main()
