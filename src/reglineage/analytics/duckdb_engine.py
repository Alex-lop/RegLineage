"""DuckDB secure execution implementation for the governed fitness slice."""

from __future__ import annotations

from datetime import datetime

import duckdb

from reglineage.analytics.execution_models import (
    CompiledQuery,
    ExecutionResult,
    ExecutionStatus,
    RuntimeAttestation,
    SyntheticSources,
    with_execution_hash,
)
from reglineage.analytics.fixtures import (
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    COHORT_OUTPUT_URN,
)
from reglineage.analytics.models import (
    AggregateOutput,
    AnalysisPlan,
    InsightFinding,
)
from reglineage.analytics.synthetic_data import source_snapshots
from reglineage.analytics.tokenization import IdentityTokenizer
from reglineage.canonical import canonical_sha256


class ExecutionBoundaryError(RuntimeError):
    pass


class DuckDBAnalyticsEngine:
    @property
    def identity(self) -> str:
        return f"duckdb:{duckdb.__version__}"

    def execute(
        self,
        *,
        plan: AnalysisPlan,
        compiled_query: CompiledQuery,
        sources: SyntheticSources,
        tokenization_key: bytes,
        run_id: str,
        executed_at: datetime,
    ) -> ExecutionResult:
        if compiled_query.approved_plan_hash != plan.plan_hash:
            raise ExecutionBoundaryError("Compiled query is not bound to this plan")
        if compiled_query.output_schema != plan.approved_output_schema:
            raise ExecutionBoundaryError("Compiled output schema is not plan-approved")
        if executed_at >= plan.expires_at:
            raise ExecutionBoundaryError("Approved plan has expired")

        tokenizer = IdentityTokenizer(tokenization_key)
        connection = duckdb.connect(":memory:")
        try:
            self._register_secure_sources(connection, sources, tokenizer)
            raw_aggregates = connection.execute(compiled_query.sql).fetchall()
        finally:
            connection.close()

        outputs, suppressed_count = self._suppress(
            raw_aggregates, plan.minimum_cohort_size
        )
        output_hash = canonical_sha256(outputs)
        permission_exclusions = sum(
            1
            for row in sources.biometric_summaries
            if not bool(row["sensitive_permission"])
        )
        finding = self._generate_finding(
            outputs,
            suppressed_count=suppressed_count,
            permission_exclusions=permission_exclusions,
            output_hash=output_hash,
        )
        secure_accessed = tuple(
            sorted(set(compiled_query.accessed_fields).intersection(
                plan.secure_compute_only_inputs
            ))
        )
        snapshots = source_snapshots(sources)
        attestation = with_execution_hash(
            RuntimeAttestation,
            run_id=run_id,
            approved_plan_hash=plan.plan_hash,
            purpose_hash=plan.purpose_contract.purpose_hash,
            permission_snapshot_hash=plan.permission_snapshot_hash,
            metadata_snapshot_hashes=plan.metadata_snapshot_hashes,
            compiled_query_hash=compiled_query.query_hash,
            source_snapshots=snapshots,
            execution_engine="duckdb",
            execution_engine_version=duckdb.__version__,
            executed_at=executed_at,
            fields_accessed=compiled_query.accessed_fields,
            joins_executed=compiled_query.executed_join_ids,
            transformations_applied=compiled_query.transformations,
            secure_only_fields_accessed=secure_accessed,
            released_output_schema=compiled_query.output_schema,
            output_hash=output_hash,
            input_row_count=len(sources.customer_profiles),
            permission_exclusion_count=permission_exclusions,
            emitted_cohort_count=sum(not output.suppressed for output in outputs),
            suppressed_group_count=suppressed_count,
            suppression_rule=(
                f"emit only cohorts with size >= {plan.minimum_cohort_size}; "
                "omit suppressed dimensions and do not emit overall totals"
            ),
            expected_dataflow_urn=ANALYTICS_FLOW_URN,
            expected_datajob_urn=ANALYTICS_JOB_URN,
            output_asset_urn=COHORT_OUTPUT_URN,
            status=ExecutionStatus.SUCCEEDED,
        )
        return ExecutionResult(compiled_query, attestation, outputs, finding)

    @staticmethod
    def _register_secure_sources(
        connection: duckdb.DuckDBPyConnection,
        sources: SyntheticSources,
        tokenizer: IdentityTokenizer,
    ) -> None:
        connection.execute(
            "CREATE TEMP TABLE profiles_secure(identity_token VARCHAR NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO profiles_secure VALUES (?)",
            [
                (tokenizer.tokenize_email(str(row["email"])),)
                for row in sources.customer_profiles
            ],
        )
        connection.execute(
            """CREATE TEMP TABLE workouts_secure(
                identity_token VARCHAR NOT NULL,
                week_number INTEGER NOT NULL,
                workout_frequency INTEGER NOT NULL,
                plan_difficulty VARCHAR NOT NULL
            )"""
        )
        connection.executemany(
            "INSERT INTO workouts_secure VALUES (?, ?, ?, ?)",
            [
                (
                    tokenizer.tokenize_email(str(row["email"])),
                    row["week_number"],
                    row["workout_frequency"],
                    row["plan_difficulty"],
                )
                for row in sources.workout_sessions
            ],
        )
        connection.execute(
            """CREATE TEMP TABLE subscriptions_secure(
                identity_token VARCHAR NOT NULL,
                subscription_tier VARCHAR NOT NULL,
                plan_abandoned BOOLEAN NOT NULL
            )"""
        )
        connection.executemany(
            "INSERT INTO subscriptions_secure VALUES (?, ?, ?)",
            [
                (
                    tokenizer.tokenize_email(str(row["email"])),
                    row["subscription_tier"],
                    row["plan_abandoned"],
                )
                for row in sources.subscription_events
            ],
        )
        connection.execute(
            """CREATE TEMP TABLE biometrics_secure(
                identity_token VARCHAR NOT NULL,
                baseline_resting_heart_rate DOUBLE NOT NULL,
                resting_heart_rate DOUBLE NOT NULL,
                sensitive_permission BOOLEAN NOT NULL
            )"""
        )
        connection.executemany(
            "INSERT INTO biometrics_secure VALUES (?, ?, ?, ?)",
            [
                (
                    tokenizer.tokenize_email(str(row["email"])),
                    row["baseline_resting_heart_rate"],
                    row["resting_heart_rate"],
                    row["sensitive_permission"],
                )
                for row in sources.biometric_summaries
            ],
        )

    @staticmethod
    def _suppress(
        rows: list[tuple[object, ...]], minimum_cohort_size: int
    ) -> tuple[tuple[AggregateOutput, ...], int]:
        visible: list[AggregateOutput] = []
        suppressed_count = 0
        for row in rows:
            difficulty, frequency, tier, trend, size, abandoned, rate = row
            if int(size) < minimum_cohort_size:
                suppressed_count += 1
                continue
            cohort = f"{difficulty}/{frequency}/{tier}/{trend}"
            visible.append(
                AggregateOutput(
                    output_id=f"cohort:{canonical_sha256(cohort)[:16]}",
                    cohort=cohort,
                    cohort_size=int(size),
                    metrics=(
                        ("abandonment_count", str(int(abandoned))),
                        ("week_2_abandonment_rate", f"{float(rate):.4f}"),
                    ),
                    suppressed=False,
                )
            )
        if suppressed_count:
            visible.append(
                AggregateOutput(
                    output_id="suppressed-groups",
                    cohort="SUPPRESSED",
                    cohort_size=0,
                    metrics=(),
                    suppressed=True,
                )
            )
        return tuple(visible), suppressed_count

    @staticmethod
    def _generate_finding(
        outputs: tuple[AggregateOutput, ...],
        *,
        suppressed_count: int,
        permission_exclusions: int,
        output_hash: str,
    ) -> InsightFinding:
        visible = [output for output in outputs if not output.suppressed]
        if len(visible) < 2:
            raise ExecutionBoundaryError(
                "At least two publishable cohorts are required for a comparison"
            )

        def rate(output: AggregateOutput) -> float:
            return float(dict(output.metrics)["week_2_abandonment_rate"])

        highest = max(visible, key=rate)
        comparison = min(visible, key=rate)
        evidence = (
            f"{highest.cohort} abandonment rate {rate(highest):.1%} "
            f"(n={highest.cohort_size}) versus {comparison.cohort} "
            f"{rate(comparison):.1%} (n={comparison.cohort_size})"
        )
        return InsightFinding(
            finding_id="finding:fitness-week-2-abandonment-v1",
            cohort=highest.cohort,
            metric_name="week_2_abandonment_rate_comparison",
            metric_value=evidence,
            recommendation=(
                "Test an adaptive plan-difficulty check during the first week "
                "for product cohorts showing low workout completion."
            ),
            limitations=(
                "Synthetic aggregate data; association does not establish causation.",
                f"{suppressed_count} small cohort group(s) were withheld.",
                f"{permission_exclusions} row(s) were excluded from biometric-dependent analysis.",
                "No overall total is emitted, reducing secondary small-cell disclosure.",
            ),
            prohibited_interpretations=(
                "medical diagnosis",
                "individual health conclusion",
                "named-user ranking",
                "individual intervention target",
                "advertising audience",
                "insurance recommendation",
                "employment recommendation",
            ),
            evidence_quality="deterministic synthetic cohort aggregate",
            provenance_references=(output_hash,),
        )
