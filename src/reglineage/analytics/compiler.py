"""Restricted compiler for the single governed fitness cohort analysis."""

from __future__ import annotations

from reglineage.analytics.execution_models import (
    CompiledQuery,
    RestrictedAnalysisSpec,
    with_execution_hash,
)
from reglineage.analytics.fixtures import (
    BIOMETRIC_SUMMARIES_URN,
    CUSTOMER_PROFILES_URN,
    SUBSCRIPTION_EVENTS_URN,
    WORKOUT_SESSIONS_URN,
)
from reglineage.analytics.models import AnalysisPlan, Capability, ProcessingMode

COMPILER_VERSION = "restricted-fitness-sql-2"


class PlanCompilationError(ValueError):
    pass


def _field(asset: str, name: str) -> str:
    return f"{asset}#{name}"


FITNESS_ACCESSED_FIELDS = (
    _field(CUSTOMER_PROFILES_URN, "email"),
    _field(CUSTOMER_PROFILES_URN, "age"),
    _field(CUSTOMER_PROFILES_URN, "analytics_permission"),
    _field(WORKOUT_SESSIONS_URN, "email"),
    _field(WORKOUT_SESSIONS_URN, "week_number"),
    _field(WORKOUT_SESSIONS_URN, "workout_frequency"),
    _field(WORKOUT_SESSIONS_URN, "plan_difficulty"),
    _field(SUBSCRIPTION_EVENTS_URN, "email"),
    _field(SUBSCRIPTION_EVENTS_URN, "subscription_tier"),
    _field(SUBSCRIPTION_EVENTS_URN, "plan_abandoned"),
    _field(BIOMETRIC_SUMMARIES_URN, "email"),
    _field(BIOMETRIC_SUMMARIES_URN, "baseline_resting_heart_rate"),
    _field(BIOMETRIC_SUMMARIES_URN, "resting_heart_rate"),
    _field(BIOMETRIC_SUMMARIES_URN, "resting_heart_rate_trend"),
    _field(BIOMETRIC_SUMMARIES_URN, "sensitive_permission"),
)


def fitness_analysis_spec() -> RestrictedAnalysisSpec:
    return RestrictedAnalysisSpec(
        specification_id="fitness-week-2-abandonment-v2",
        accessed_fields=FITNESS_ACCESSED_FIELDS,
        join_ids=(
            "profiles_to_workouts",
            "profiles_to_subscriptions",
            "profiles_to_biometrics",
        ),
        grouping_dimensions=(
            "plan_difficulty",
            "workout_frequency_band",
            "subscription_tier",
            "recovery_trend_band",
        ),
        aggregate_metrics=(
            "cohort_size",
            "abandonment_count",
            "week_2_abandonment_rate",
        ),
        output_schema=(
            "plan_difficulty",
            "workout_frequency_band",
            "subscription_tier",
            "recovery_trend_band",
            "cohort_size",
            "abandonment_count",
            "week_2_abandonment_rate",
        ),
    )


def compile_plan(
    plan: AnalysisPlan,
    specification: RestrictedAnalysisSpec | None = None,
) -> CompiledQuery:
    """Compile only a typed, plan-authorized cohort query; no arbitrary SQL input."""

    spec = specification or fitness_analysis_spec()
    decisions = {
        f"{decision.asset_urn}#{decision.field_path}": decision
        for decision in plan.field_decisions
    }
    missing_fields = set(spec.accessed_fields) - set(decisions)
    if missing_fields:
        raise PlanCompilationError(
            f"Compiler requested unapproved fields: {sorted(missing_fields)}"
        )
    approved_joins = {decision.join.join_id: decision for decision in plan.join_decisions}
    missing_joins = set(spec.join_ids) - set(approved_joins)
    if missing_joins:
        raise PlanCompilationError(
            f"Compiler requested unapproved joins: {sorted(missing_joins)}"
        )
    if spec.grouping_dimensions != plan.approved_grouping_dimensions:
        raise PlanCompilationError("Grouping dimensions differ from the approved plan")
    if spec.aggregate_metrics != plan.approved_aggregate_metrics:
        raise PlanCompilationError("Aggregate metrics differ from the approved plan")
    if spec.output_schema != plan.approved_output_schema:
        raise PlanCompilationError("Output schema differs from the approved plan")

    # COMPUTE is decided per field and is not implied by ACCESS.  Every column
    # the fixed SQL touches must carry its own COMPUTE grant.
    uncomputable = sorted(
        identity
        for identity in spec.accessed_fields
        if not decisions[identity].permits(Capability.COMPUTE)
    )
    if uncomputable:
        raise PlanCompilationError(
            f"Compiler requested fields without a COMPUTE grant: {uncomputable}"
        )

    secure_names = {
        decision.field_path
        for decision in decisions.values()
        if decision.mode == ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY
    }
    if secure_names.intersection(spec.output_schema):
        raise PlanCompilationError("Secure-compute-only field projected in output")

    # A source column may only appear verbatim in the released schema when the
    # field itself holds PUBLISH.
    unpublishable = sorted(
        decision.identity
        for decision in decisions.values()
        if decision.field_path in spec.output_schema
        and not decision.permits(Capability.PUBLISH)
    )
    if unpublishable:
        raise PlanCompilationError(
            f"Output schema projects fields without a PUBLISH grant: {unpublishable}"
        )

    transformations: set[str] = set()
    for identity in spec.accessed_fields:
        decision = decisions[identity]
        if decision.required_transformation:
            transformations.add(f"{identity}:{decision.required_transformation}")
    for join_id in spec.join_ids:
        decision = approved_joins[join_id]
        if decision.mode != ProcessingMode.ALLOW_TOKENIZED:
            raise PlanCompilationError("Identity-resolution joins must be tokenized")
        required = {
            f"{join_id}:tokenize both join keys before linkage",
            f"{join_id}:do not project join keys",
        }
        if not required.issubset(plan.required_transformations):
            raise PlanCompilationError("Required join-key transformations are missing")
        transformations.update(required)

    # Relation and column names are fixed compiler constants. No user text is interpolated.
    sql = """WITH biometric_derived AS (
    SELECT
        identity_token,
        CASE
            WHEN resting_heart_rate - baseline_resting_heart_rate >= 5 THEN 'ELEVATED'
            WHEN resting_heart_rate - baseline_resting_heart_rate <= -5 THEN 'IMPROVING'
            ELSE 'STABLE'
        END AS recovery_trend_band
    FROM biometrics_secure
    WHERE sensitive_permission = TRUE
), joined AS (
    SELECT
        w.plan_difficulty,
        CASE WHEN w.workout_frequency < 3 THEN 'LOW' ELSE 'ACTIVE' END
            AS workout_frequency_band,
        s.subscription_tier,
        b.recovery_trend_band,
        s.plan_abandoned
    FROM profiles_secure AS p
    INNER JOIN workouts_secure AS w USING (identity_token)
    INNER JOIN subscriptions_secure AS s USING (identity_token)
    INNER JOIN biometric_derived AS b USING (identity_token)
    WHERE p.age >= 18
      AND p.analytics_permission = TRUE
      AND w.week_number = 2
)
SELECT
    plan_difficulty,
    workout_frequency_band,
    subscription_tier,
    recovery_trend_band,
    COUNT(*)::BIGINT AS cohort_size,
    SUM(CASE WHEN plan_abandoned THEN 1 ELSE 0 END)::BIGINT
        AS abandonment_count,
    ROUND(AVG(CASE WHEN plan_abandoned THEN 1.0 ELSE 0.0 END), 4)
        AS week_2_abandonment_rate
FROM joined
GROUP BY ALL
ORDER BY plan_difficulty, workout_frequency_band, subscription_tier,
         recovery_trend_band"""

    return with_execution_hash(
        CompiledQuery,
        compiler_version=COMPILER_VERSION,
        specification_id=spec.specification_id,
        approved_plan_hash=plan.plan_hash,
        sql=sql,
        accessed_assets=tuple(sorted(plan.approved_datasets)),
        accessed_fields=tuple(sorted(spec.accessed_fields)),
        executed_join_ids=spec.join_ids,
        transformations=tuple(sorted(transformations)),
        grouping_dimensions=spec.grouping_dimensions,
        aggregate_metrics=spec.aggregate_metrics,
        output_schema=spec.output_schema,
    )
