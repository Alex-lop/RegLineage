"""DuckDB secure execution implementation for the governed fitness slice."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

import duckdb 

from reglineage.analytics.execution_models import (
    CompiledQuery,
    ExecutionResult,
    ExecutionStatus,
    RuntimeAttestation,
    SyntheticSources,
    build_capability_enforcement,
    with_execution_hash,
)
from reglineage.analytics.fixtures import (
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    BIOMETRIC_SUMMARIES_URN,
    COHORT_OUTPUT_URN,
    CUSTOMER_PROFILES_URN,
    SUBSCRIPTION_EVENTS_URN,
    WORKOUT_SESSIONS_URN,
)
from reglineage.analytics.models import (
    AggregateOutput,
    AnalysisPlan,
    Capability,
    InsightFinding,
)
from reglineage.analytics.output_schema import capability_violations
from reglineage.analytics.synthetic_data import source_snapshots
from reglineage.analytics.source_gateway import SourceBatch
from reglineage.analytics.tokenization import IdentityTokenizer
from reglineage.canonical import canonical_sha256

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")


class ExecutionBoundaryError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class _SecureColumn:
    """One governed source column and the secure column it materializes into."""

    sql_name: str
    sql_type: str
    source_key: str
    field_path: str
    tokenize: bool = False


@dataclass(frozen=True, slots=True)
class _SecureRelation:
    relation: str
    asset_urn: str
    rows_attribute: str
    columns: tuple[_SecureColumn, ...]


def _token(field_path: str) -> _SecureColumn:
    return _SecureColumn(
        "identity_token", "VARCHAR NOT NULL", "email", field_path, tokenize=True
    )


# The secure layout is a compiler constant. No caller text reaches these names.
SECURE_LAYOUT: tuple[_SecureRelation, ...] = (
    _SecureRelation(
        "profiles_secure",
        CUSTOMER_PROFILES_URN,
        "customer_profiles",
        (
            _token("email"),
            _SecureColumn("age", "BIGINT NOT NULL", "age", "age"),
            _SecureColumn(
                "analytics_permission",
                "BOOLEAN NOT NULL",
                "analytics_permission",
                "analytics_permission",
            ),
        ),
    ),
    _SecureRelation(
        "workouts_secure",
        WORKOUT_SESSIONS_URN,
        "workout_sessions",
        (
            _token("email"),
            _SecureColumn(
                "week_number", "INTEGER NOT NULL", "week_number", "week_number"
            ),
            _SecureColumn(
                "workout_frequency",
                "INTEGER NOT NULL",
                "workout_frequency",
                "workout_frequency",
            ),
            _SecureColumn(
                "plan_difficulty",
                "VARCHAR NOT NULL",
                "plan_difficulty",
                "plan_difficulty",
            ),
        ),
    ),
    _SecureRelation(
        "subscriptions_secure",
        SUBSCRIPTION_EVENTS_URN,
        "subscription_events",
        (
            _token("email"),
            _SecureColumn(
                "subscription_tier",
                "VARCHAR NOT NULL",
                "subscription_tier",
                "subscription_tier",
            ),
            _SecureColumn(
                "plan_abandoned",
                "BOOLEAN NOT NULL",
                "plan_abandoned",
                "plan_abandoned",
            ),
        ),
    ),
    _SecureRelation(
        "biometrics_secure",
        BIOMETRIC_SUMMARIES_URN,
        "biometric_summaries",
        (
            _token("email"),
            _SecureColumn(
                "baseline_resting_heart_rate",
                "DOUBLE NOT NULL",
                "baseline_resting_heart_rate",
                "baseline_resting_heart_rate",
            ),
            _SecureColumn(
                "resting_heart_rate",
                "DOUBLE NOT NULL",
                "resting_heart_rate",
                "resting_heart_rate",
            ),
            _SecureColumn(
                "sensitive_permission",
                "BOOLEAN NOT NULL",
                "sensitive_permission",
                "sensitive_permission",
            ),
        ),
    ),
)


class DuckDBAnalyticsEngine:
    @property
    def identity(self) -> str:
        return f"duckdb:{duckdb.__version__}"

    def execute(
        self,
        *,
        plan: AnalysisPlan,
        compiled_query: CompiledQuery,
        sources: SyntheticSources | SourceBatch,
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

        if isinstance(sources, SourceBatch):
            raw_sources = sources._consume()
            snapshots = sources.source_snapshots
            input_row_count = sources.input_row_count
            permission_exclusions = sources.permission_exclusion_count
            source_gateway_identity = sources.gateway_identity
        else:
            raw_sources = sources
            snapshots = source_snapshots(sources)
            input_row_count = len(sources.customer_profiles)
            profile_permission = {
                str(row["email"]): bool(row["analytics_permission"])
                for row in sources.customer_profiles
            }
            sensitive_permission = {
                str(row["email"]): bool(row["sensitive_permission"])
                for row in sources.biometric_summaries
            }
            permission_exclusions = len(
                {
                    email
                    for email in profile_permission
                    if not profile_permission[email]
                    or not sensitive_permission.get(email, False)
                }
            )
            source_gateway_identity = "legacy-fixture-source-boundary:v1"

        tokenizer = IdentityTokenizer(tokenization_key)
        connection = duckdb.connect(":memory:")
        try:
            accessed, withheld = self._register_secure_sources(
                connection, raw_sources, tokenizer, plan
            )
            raw_aggregates = connection.execute(compiled_query.sql).fetchall()
        finally:
            connection.close()

        outputs, suppressed_count = self._suppress(
            raw_aggregates, plan.minimum_cohort_size
        )
        output_hash = canonical_sha256(outputs)
        finding = self._generate_finding(
            outputs,
            plan=plan,
            described_columns=compiled_query.output_schema,
            suppressed_count=suppressed_count,
            permission_exclusions=permission_exclusions,
            output_hash=output_hash,
        )
        secure_accessed = tuple(
            sorted(set(compiled_query.accessed_fields).intersection(
                plan.secure_compute_only_inputs
            ))
        )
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
            source_gateway_identity=source_gateway_identity,
            executed_at=executed_at,
            fields_accessed=compiled_query.accessed_fields,
            joins_executed=compiled_query.executed_join_ids,
            transformations_applied=compiled_query.transformations,
            secure_only_fields_accessed=secure_accessed,
            capability_enforcement=build_capability_enforcement(
                plan,
                accessed=accessed,
                withheld=withheld,
                computed=compiled_query.accessed_fields,
                released_columns=compiled_query.output_schema,
            ),
            released_output_schema=compiled_query.output_schema,
            output_hash=output_hash,
            input_row_count=input_row_count,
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
        plan: AnalysisPlan,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Materialize only columns the plan grants ACCESS to.

        A column without an ACCESS grant is never created and never populated,
        so a value the plan does not authorize cannot exist inside the engine
        even if a later stage asks for it.
        """

        registered: list[str] = []
        withheld: list[str] = []
        for relation in SECURE_LAYOUT:
            if not _IDENTIFIER.fullmatch(relation.relation):
                raise ExecutionBoundaryError("Secure relation name is not an identifier")
            permitted: list[_SecureColumn] = []
            for column in relation.columns:
                identity = f"{relation.asset_urn}#{column.field_path}"
                if not _IDENTIFIER.fullmatch(column.sql_name):
                    raise ExecutionBoundaryError(
                        "Secure column name is not an identifier"
                    )
                if plan.permits(identity, Capability.ACCESS):
                    permitted.append(column)
                    registered.append(identity)
                elif identity not in withheld:
                    withheld.append(identity)
            if not permitted:
                continue
            definition = ", ".join(
                f"{column.sql_name} {column.sql_type}" for column in permitted
            )
            connection.execute(
                f"CREATE TEMP TABLE {relation.relation}({definition})"  # noqa: S608
            )
            placeholders = ", ".join("?" for _ in permitted)
            rows = getattr(sources, relation.rows_attribute)
            connection.executemany(
                f"INSERT INTO {relation.relation} VALUES ({placeholders})",  # noqa: S608
                [
                    tuple(
                        tokenizer.tokenize_email(str(row[column.source_key]))
                        if column.tokenize
                        else row[column.source_key]
                        for column in permitted
                    )
                    for row in rows
                ],
            )
        return tuple(sorted(set(registered))), tuple(sorted(set(withheld)))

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
        plan: AnalysisPlan,
        described_columns: tuple[str, ...],
        suppressed_count: int,
        permission_exclusions: int,
        output_hash: str,
    ) -> InsightFinding:
        # DESCRIBE is the permission to let a field shape a narrative about a
        # subject.  A field may be computable and still not describable.
        undescribable = capability_violations(
            plan, Capability.DESCRIBE, described_columns
        )
        if undescribable:
            detail = ", ".join(
                f"{column} exposes {identity}" for column, identity in undescribable
            )
            raise ExecutionBoundaryError(
                f"Narrative would reference fields without DESCRIBE: {detail}"
            )

        visible = [output for output in outputs if not output.suppressed]
        if len(visible) < 2:
            raise ExecutionBoundaryError(
                "At least two publishable cohorts are required for a comparison"
            )
        undersized = [
            output.cohort
            for output in visible
            if output.cohort_size < plan.minimum_cohort_size
        ]
        if undersized:
            raise ExecutionBoundaryError(
                "A described cohort is smaller than the approved minimum: "
                f"{sorted(undersized)}"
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
                "Proposed product decision—requires separate approval: authorize "
                "the design—not rollout—of a randomized plan-experience test. The "
                "observed multifactor cohort contrast motivates the hypothesis but "
                "identifies neither cause nor expected lift."
            ),
            limitations=(
                "Synthetic aggregate data; association does not establish causation.",
                "Visible cohorts differ across plan difficulty, workout frequency, "
                "subscription tier, and recovery trend; no individual driver was "
                "isolated.",
                f"{suppressed_count} small cohort group(s) were withheld.",
                f"{permission_exclusions} row(s) were excluded from biometric-dependent analysis.",
                "Configured permission flags are synthetic demo evidence, not fresh "
                "enterprise consent.",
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
