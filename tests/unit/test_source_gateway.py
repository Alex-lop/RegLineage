from __future__ import annotations

import hashlib
import pickle
import tempfile
import unittest
from dataclasses import fields
from pathlib import Path

import duckdb

from reglineage.agent.models import ScriptedAgentModel
from reglineage.agent.service import GuidedAgentService
from reglineage.analytics.compiler import compile_plan
from reglineage.analytics.duckdb_engine import DuckDBAnalyticsEngine
from reglineage.analytics.fixtures import (
    CUSTOMER_PROFILES_URN,
    FIXTURE_TIME,
    build_metadata_gateway,
    build_passports,
    build_policy_resolution,
    build_purpose_contract,
    build_requested_fields,
    build_requested_joins,
)
from reglineage.analytics.models import AnalysisPlan, DataUsePassport, with_canonical_hash
from reglineage.analytics.policy import evaluate_policy
from reglineage.analytics.source_gateway import (
    DuckDBSourceGateway,
    FixtureSourceGateway,
    SourceBoundaryError,
    bootstrap_duckdb,
)
from reglineage.analytics.store import AnalyticsStore
from reglineage.config import Settings
from reglineage.datahub.analytics_gateway import InMemoryAnalyticsMetadataGateway
from reglineage.datahub.analytics_publisher import InMemoryAnalyticsPublisher
from reglineage.datahub.context_fixtures import build_approved_context_documents
from reglineage.datahub.discovery import InMemoryCatalogDiscoveryGateway

KEY = hashlib.sha256(b"external-source-test-key").digest()
RECOMMENDATION = (
    "Proposed product decision—requires separate approval: authorize the design—not "
    "rollout—of a randomized plan-experience test. The observed multifactor cohort "
    "contrast motivates the hypothesis but identifies neither cause nor expected lift."
)


def _plan():
    gateway = FixtureSourceGateway()
    result = evaluate_policy(
        purpose=build_purpose_contract(),
        permission_state=gateway.permission_state(observed_at=FIXTURE_TIME),
        requested_fields=build_requested_fields(),
        requested_joins=build_requested_joins(),
        metadata=build_metadata_gateway(),
        policy_evidence=build_policy_resolution(now=FIXTURE_TIME).evidence,
        evaluated_at=FIXTURE_TIME,
    )
    assert result.plan is not None
    return result.plan


def _without_field(plan: AnalysisPlan, identity: str) -> AnalysisPlan:
    decisions = tuple(item for item in plan.field_decisions if item.identity != identity)
    hashes = {item.passport_snapshot_hash for item in decisions}
    hashes.update(
        value
        for item in plan.join_decisions
        for value in (item.left_passport_hash, item.right_passport_hash)
    )
    values = {
        item.name: getattr(plan, item.name)
        for item in fields(plan)
        if item.name != "plan_hash"
    }
    values.update(
        field_decisions=decisions,
        metadata_snapshot_hashes=tuple(sorted(hashes)),
    )
    return with_canonical_hash(AnalysisPlan, **values)


class SourceGatewayTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "source.duckdb"
        bootstrap_duckdb(self.path)
        self.plan = _plan()
        self.metadata = build_metadata_gateway()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_live_mode_requires_an_existing_external_path_without_fixture_fallback(self):
        with self.assertRaisesRegex(SourceBoundaryError, "does not exist"):
            DuckDBSourceGateway(Path(self.tmp.name) / "missing.duckdb")

        store = AnalyticsStore(Path(self.tmp.name) / "agent.db")
        with self.assertRaisesRegex(ValueError, "REGLINEAGE_DUCKDB_PATH"):
            GuidedAgentService(
                store=store,
                model=ScriptedAgentModel(),
                catalog=InMemoryCatalogDiscoveryGateway(
                    build_passports(), build_approved_context_documents()
                ),
                metadata=self.metadata,
                publisher=InMemoryAnalyticsPublisher(),
                tokenization_key=KEY,
                settings=Settings(datahub_mode="live"),
            )
        store.close()

    def test_exact_table_and_column_allowlists_are_enforced(self):
        connection = duckdb.connect(str(self.path))
        connection.execute("CREATE TABLE unexpected_table(value INTEGER)")
        connection.close()
        with self.assertRaisesRegex(SourceBoundaryError, "table set"):
            DuckDBSourceGateway(self.path).load(
                plan=self.plan, metadata=self.metadata, tokenization_key=KEY
            )

        bootstrap_duckdb(self.path, replace=True)
        connection = duckdb.connect(str(self.path))
        connection.execute("ALTER TABLE customer_profiles ADD COLUMN extra VARCHAR")
        connection.close()
        with self.assertRaisesRegex(SourceBoundaryError, "schema mismatch"):
            DuckDBSourceGateway(self.path).load(
                plan=self.plan, metadata=self.metadata, tokenization_key=KEY
            )

    def test_fresh_datahub_schema_and_plan_field_approval_are_required(self):
        passports = list(build_passports())
        current = next(
            item
            for item in passports
            if item.asset_urn == CUSTOMER_PROFILES_URN and item.field_path == "age"
        )
        current_index = passports.index(current)
        values = {
            item.name: getattr(current, item.name)
            for item in fields(DataUsePassport)
            if item.name != "metadata_snapshot_hash"
        }
        values["schema_field_type"] = "VARCHAR"
        passports[current_index] = with_canonical_hash(
            DataUsePassport, **values
        )
        with self.assertRaisesRegex(SourceBoundaryError, "DataHub schema mismatch"):
            DuckDBSourceGateway(self.path).load(
                plan=self.plan,
                metadata=InMemoryAnalyticsMetadataGateway(tuple(passports)),
                tokenization_key=KEY,
            )

        values["schema_field_type"] = current.schema_field_type
        values["quality_score"] = current.quality_score - 0.01
        passports[current_index] = with_canonical_hash(
            DataUsePassport, **values
        )
        with self.assertRaisesRegex(SourceBoundaryError, "governance changed"):
            DuckDBSourceGateway(self.path).load(
                plan=self.plan,
                metadata=InMemoryAnalyticsMetadataGateway(tuple(passports)),
                tokenization_key=KEY,
            )

        plan = _without_field(self.plan, f"{CUSTOMER_PROFILES_URN}#age")
        with self.assertRaisesRegex(SourceBoundaryError, "unapproved fields"):
            DuckDBSourceGateway(self.path).load(
                plan=plan, metadata=self.metadata, tokenization_key=KEY
            )

    def test_keyed_snapshots_are_deterministic_and_change_with_source_or_key(self):
        gateway = DuckDBSourceGateway(self.path)
        first = gateway.load(
            plan=self.plan, metadata=self.metadata, tokenization_key=KEY
        )
        repeated = gateway.load(
            plan=self.plan, metadata=self.metadata, tokenization_key=KEY
        )
        other_key = gateway.load(
            plan=self.plan, metadata=self.metadata, tokenization_key=b"y" * 32
        )
        self.assertEqual(first.source_snapshots, repeated.source_snapshots)
        self.assertNotEqual(first.source_snapshots, other_key.source_snapshots)

        connection = duckdb.connect(str(self.path))
        connection.execute(
            "UPDATE workout_sessions SET workout_frequency = 2 WHERE email = "
            "'synthetic.user.030@example.test'"
        )
        connection.close()
        changed = gateway.load(
            plan=self.plan, metadata=self.metadata, tokenization_key=KEY
        )
        self.assertNotEqual(first.source_snapshots, changed.source_snapshots)

    def test_unregistered_cohort_values_fail_at_the_source_boundary(self):
        for column, statement, value in (
            (
                "plan_difficulty",
                "UPDATE workout_sessions SET plan_difficulty = ?",
                "customer-123",
            ),
            (
                "subscription_tier",
                "UPDATE subscription_events SET subscription_tier = ?",
                "550e8400-e29b-41d4-a716-446655440000",
            ),
        ):
            with self.subTest(column=column):
                bootstrap_duckdb(self.path, replace=True)
                connection = duckdb.connect(str(self.path))
                connection.execute(statement, [value])
                connection.close()
                with self.assertRaisesRegex(
                    SourceBoundaryError, "outside the registered domain"
                ):
                    DuckDBSourceGateway(self.path).load(
                        plan=self.plan, metadata=self.metadata, tokenization_key=KEY
                    )

    def test_unused_physical_columns_do_not_enter_execution_or_source_hashes(self):
        gateway = DuckDBSourceGateway(self.path)
        first = gateway.load(
            plan=self.plan, metadata=self.metadata, tokenization_key=KEY
        )
        connection = duckdb.connect(str(self.path))
        connection.execute(
            "UPDATE customer_profiles SET device_type = 'unused-change', "
            "time_zone = 'unused-zone'"
        )
        connection.close()
        repeated = gateway.load(
            plan=self.plan, metadata=self.metadata, tokenization_key=KEY
        )
        self.assertEqual(first.source_snapshots, repeated.source_snapshots)

        passports = list(build_passports())
        current = next(
            item
            for item in passports
            if item.asset_urn == CUSTOMER_PROFILES_URN
            and item.field_path == "device_type"
        )
        values = {
            item.name: getattr(current, item.name)
            for item in fields(DataUsePassport)
            if item.name != "metadata_snapshot_hash"
        }
        values["quality_score"] = current.quality_score - 0.01
        passports[passports.index(current)] = with_canonical_hash(
            DataUsePassport, **values
        )
        observed = gateway.load(
            plan=self.plan,
            metadata=InMemoryAnalyticsMetadataGateway(tuple(passports)),
            tokenization_key=KEY,
        )
        self.assertEqual(first.source_snapshots, observed.source_snapshots)

    def test_source_batch_is_opaque_and_external_execution_is_aggregate_only(self):
        gateway = DuckDBSourceGateway(self.path)
        batch = gateway.load(
            plan=self.plan, metadata=self.metadata, tokenization_key=KEY
        )
        self.assertEqual(repr(batch), "<SourceBatch raw rows withheld>")
        self.assertNotIn(str(self.path), repr(batch))
        with self.assertRaises(TypeError):
            pickle.dumps(batch)
        self.assertEqual(batch.input_row_count, 55)
        self.assertEqual(batch.permission_exclusion_count, 2)

        result = DuckDBAnalyticsEngine().execute(
            plan=self.plan,
            compiled_query=compile_plan(self.plan),
            sources=batch,
            tokenization_key=KEY,
            run_id="external-source-test",
            executed_at=FIXTURE_TIME,
        )
        self.assertEqual(result.attestation.permission_exclusion_count, 2)
        self.assertEqual(result.attestation.suppressed_group_count, 1)
        self.assertEqual(result.attestation.emitted_cohort_count, 2)
        self.assertEqual(result.finding.recommendation, RECOMMENDATION)
        released = repr(result.aggregate_outputs) + repr(result.finding)
        self.assertNotIn("@example.test", released)
        self.assertNotIn("123.456", released)

    def test_bootstrap_rows_and_compiler_are_week_two_only(self):
        connection = duckdb.connect(str(self.path), read_only=True)
        weeks = connection.execute(
            "SELECT DISTINCT week_number FROM workout_sessions"
        ).fetchall()
        connection.close()
        self.assertEqual(weeks, [(2,)])
        sql = compile_plan(self.plan).sql
        self.assertIn("w.week_number = 2", sql)
        self.assertNotIn("w.week_number = 1", sql)


if __name__ == "__main__":
    unittest.main()
