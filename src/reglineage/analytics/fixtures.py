"""Deterministic California fitness-product metadata fixtures."""

from __future__ import annotations

from datetime import datetime, timezone

from reglineage.analytics.models import (
    DataUsePassport,
    PermissionCategory,
    PermissionGrant,
    ProcessingMode,
    PurposeContract,
    RequestedField,
    RequestedJoin,
    UserPermissionState,
    with_canonical_hash,
)
from reglineage.datahub.analytics_gateway import InMemoryAnalyticsMetadataGateway

FIXTURE_TIME = datetime(2026, 7, 1, tzinfo=timezone.utc)
FIXTURE_EXPIRY = datetime(2027, 7, 1, tzinfo=timezone.utc)
PURPOSE = "product_experience_improvement"
JURISDICTION = "US-CA"
POPULATION = "California adult fitness-app users"


def _dataset(name: str) -> str:
    return (
        "urn:li:dataset:(urn:li:dataPlatform:duckdb,"
        f"reglineage_probe_{name},PROD)"
    )


CUSTOMER_PROFILES_URN = _dataset("customer_profiles")
WORKOUT_SESSIONS_URN = _dataset("workout_sessions")
SUBSCRIPTION_EVENTS_URN = _dataset("subscription_events")
BIOMETRIC_SUMMARIES_URN = _dataset("biometric_summaries")
COHORT_OUTPUT_URN = _dataset("week_2_abandonment_cohorts")
ANALYTICS_FLOW_URN = (
    "urn:li:dataFlow:(duckdb,reglineage_probe_fitness_retention,PROD)"
)
ANALYTICS_JOB_URN = (
    f"urn:li:dataJob:({ANALYTICS_FLOW_URN},"
    "reglineage_probe_week_2_abandonment_analysis)"
)
INPUT_URNS = (
    CUSTOMER_PROFILES_URN,
    WORKOUT_SESSIONS_URN,
    SUBSCRIPTION_EVENTS_URN,
    BIOMETRIC_SUMMARIES_URN,
)


def build_purpose_contract(**overrides: object) -> PurposeContract:
    values: dict[str, object] = {
        "purpose_id": "fitness-retention-2026-07",
        "version": 1,
        "business_question": (
            "Why do users abandon their fitness plans during the second week?"
        ),
        "approved_purpose": PURPOSE,
        "requested_population": POPULATION,
        "jurisdiction": JURISDICTION,
        "requested_data_categories": (
            "demographics",
            "product_usage",
            "subscription",
            "biometric",
        ),
        "prohibited_outputs": (
            "medical diagnosis",
            "individual health conclusion",
            "named-user ranking",
            "individual intervention target",
            "advertising audience",
            "insurance recommendation",
            "employment recommendation",
        ),
        "requested_by": "Product Analytics",
        "required_reviewers": ("urn:li:corpuser:reglineage_probe_privacy_owner",),
        "created_at": FIXTURE_TIME,
        "expires_at": FIXTURE_EXPIRY,
    }
    values.update(overrides)
    return with_canonical_hash(PurposeContract, **values)


def build_permission_state(
    *, biometric_allowed: bool = True, analytics_allowed: bool = True
) -> UserPermissionState:
    grants = (
        PermissionGrant(
            PermissionCategory.ANALYTICS_USE,
            analytics_allowed,
            (PURPOSE,),
            (
                "demographics",
                "product_usage",
                "subscription",
                "identifier",
                "biometric",
            ),
            FIXTURE_TIME,
            FIXTURE_EXPIRY,
            "synthetic-notice-and-preference-snapshot",
        ),
        PermissionGrant(
            PermissionCategory.SENSITIVE_DATA_USE,
            biometric_allowed,
            (PURPOSE,),
            ("biometric",),
            FIXTURE_TIME,
            FIXTURE_EXPIRY,
            "synthetic-sensitive-data-permission",
        ),
        PermissionGrant(
            PermissionCategory.ADULT_POPULATION,
            True,
            (PURPOSE,),
            ("demographics",),
            FIXTURE_TIME,
            FIXTURE_EXPIRY,
            "synthetic-age-scope",
        ),
        PermissionGrant(
            PermissionCategory.ADVERTISING,
            False,
            ("advertising",),
            ("*",),
            FIXTURE_TIME,
            FIXTURE_EXPIRY,
            "synthetic-opt-out-snapshot",
        ),
    )
    return with_canonical_hash(
        UserPermissionState,
        permission_state_id="ca-adult-fitness-cohort-v1",
        population=POPULATION,
        jurisdiction=JURISDICTION,
        grants=grants,
        observed_at=FIXTURE_TIME,
    )


def _passport(
    asset_urn: str,
    field_path: str,
    category: str,
    classifications: tuple[str, ...],
    modes: tuple[ProcessingMode, ...],
    *,
    permissions: tuple[PermissionCategory, ...] = (
        PermissionCategory.ANALYTICS_USE,
    ),
    reviewers: tuple[str, ...] = (),
    join_targets: tuple[str, ...] = (),
    quality: float = 0.95,
) -> DataUsePassport:
    native_types = {
        "age": "BIGINT",
        "analytics_permission": "BOOLEAN",
        "height_cm": "DOUBLE",
        "weight_kg": "DOUBLE",
        "week_number": "BIGINT",
        "workout_frequency": "BIGINT",
        "plan_abandoned": "BOOLEAN",
        "baseline_resting_heart_rate": "DOUBLE",
        "resting_heart_rate": "DOUBLE",
        "sensitive_permission": "BOOLEAN",
    }
    return with_canonical_hash(
        DataUsePassport,
        passport_id=f"{asset_urn}#{field_path}",
        asset_urn=asset_urn,
        field_path=field_path,
        data_category=category,
        source_system="synthetic-fitness-product",
        schema_field_type=native_types.get(field_path, "VARCHAR"),
        provenance=("synthetic-generator-v1", asset_urn),
        owners=("urn:li:corpuser:reglineage_probe_data_owner",),
        domains=("urn:li:domain:reglineage_probe_fitness_analytics",),
        classifications=tuple(sorted(classifications)),
        sensitivity="sensitive" if "biometric" in classifications else "internal",
        permitted_purposes=(PURPOSE,),
        prohibited_purposes=("advertising", "eligibility", "model_training"),
        allowed_processing_modes=modes,
        required_permissions=tuple(sorted(permissions, key=lambda item: item.value)),
        jurisdictions=(JURISDICTION,),
        retention_expires_at=FIXTURE_EXPIRY,
        quality_score=quality,
        freshness_observed_at=FIXTURE_TIME,
        required_reviewers=reviewers,
        allowed_join_targets=tuple(sorted(join_targets)),
        metadata_source="datahub-field-governance:reglineage-v1",
    )


def build_passports() -> tuple[DataUsePassport, ...]:
    privacy = ("urn:li:corpuser:reglineage_probe_privacy_owner",)
    profile_email_targets = tuple(
        f"{urn}#email"
        for urn in (
            WORKOUT_SESSIONS_URN,
            SUBSCRIPTION_EVENTS_URN,
            BIOMETRIC_SUMMARIES_URN,
        )
    )
    sensitive = (
        PermissionCategory.ANALYTICS_USE,
        PermissionCategory.SENSITIVE_DATA_USE,
    )
    return (
        _passport(CUSTOMER_PROFILES_URN, "email", "identifier",
                  ("direct_identifier", "identity_resolution_only"),
                  (ProcessingMode.ALLOW_TOKENIZED,), reviewers=privacy,
                  join_targets=profile_email_targets),
        _passport(CUSTOMER_PROFILES_URN, "customer_id", "identifier",
                  ("pseudonymous_identifier", "join_key"),
                  (ProcessingMode.ALLOW_TOKENIZED,)),
        _passport(CUSTOMER_PROFILES_URN, "age", "demographics",
                  ("demographic",), (ProcessingMode.ALLOW_DERIVED,),
                  permissions=(PermissionCategory.ANALYTICS_USE,
                               PermissionCategory.ADULT_POPULATION)),
        _passport(CUSTOMER_PROFILES_URN, "analytics_permission", "product_usage",
                  ("permission_signal",),
                  (ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY,)),
        _passport(CUSTOMER_PROFILES_URN, "height_cm", "demographics",
                  ("body_measurement",), (ProcessingMode.ALLOW_DERIVED,)),
        _passport(CUSTOMER_PROFILES_URN, "weight_kg", "biometric",
                  ("biometric", "body_measurement"),
                  (ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY,),
                  permissions=sensitive, reviewers=privacy),
        _passport(CUSTOMER_PROFILES_URN, "device_type", "product_usage",
                  ("device_metadata",), (ProcessingMode.ALLOW_AGGREGATED,)),
        _passport(CUSTOMER_PROFILES_URN, "time_zone", "demographics",
                  ("coarse_location",), (ProcessingMode.ALLOW_DERIVED,)),
        _passport(WORKOUT_SESSIONS_URN, "customer_id", "identifier",
                  ("pseudonymous_identifier", "join_key"),
                  (ProcessingMode.ALLOW_TOKENIZED,),
                  join_targets=(f"{CUSTOMER_PROFILES_URN}#customer_id",)),
        _passport(WORKOUT_SESSIONS_URN, "email", "identifier",
                  ("direct_identifier", "identity_resolution_only", "join_key"),
                  (ProcessingMode.ALLOW_TOKENIZED,), reviewers=privacy,
                  join_targets=(f"{CUSTOMER_PROFILES_URN}#email",)),
        _passport(WORKOUT_SESSIONS_URN, "week_number", "product_usage",
                  ("behavioral",), (ProcessingMode.ALLOW_AGGREGATED,)),
        _passport(WORKOUT_SESSIONS_URN, "workout_frequency", "product_usage",
                  ("behavioral",), (ProcessingMode.ALLOW_AGGREGATED,)),
        _passport(WORKOUT_SESSIONS_URN, "plan_difficulty", "product_usage",
                  ("product_configuration",), (ProcessingMode.ALLOW_AGGREGATED,)),
        _passport(SUBSCRIPTION_EVENTS_URN, "customer_id", "identifier",
                  ("pseudonymous_identifier", "join_key"),
                  (ProcessingMode.ALLOW_TOKENIZED,),
                  join_targets=(f"{CUSTOMER_PROFILES_URN}#customer_id",)),
        _passport(SUBSCRIPTION_EVENTS_URN, "email", "identifier",
                  ("direct_identifier", "identity_resolution_only", "join_key"),
                  (ProcessingMode.ALLOW_TOKENIZED,), reviewers=privacy,
                  join_targets=(f"{CUSTOMER_PROFILES_URN}#email",)),
        _passport(SUBSCRIPTION_EVENTS_URN, "subscription_tier", "subscription",
                  ("commercial_attribute",), (ProcessingMode.ALLOW_AGGREGATED,)),
        _passport(SUBSCRIPTION_EVENTS_URN, "plan_abandoned", "subscription",
                  ("behavioral", "analysis_outcome"),
                  (ProcessingMode.ALLOW_AGGREGATED,)),
        _passport(BIOMETRIC_SUMMARIES_URN, "customer_id", "identifier",
                  ("pseudonymous_identifier", "join_key"),
                  (ProcessingMode.ALLOW_TOKENIZED,),
                  join_targets=(f"{CUSTOMER_PROFILES_URN}#customer_id",)),
        _passport(BIOMETRIC_SUMMARIES_URN, "email", "identifier",
                  ("direct_identifier", "identity_resolution_only", "join_key"),
                  (ProcessingMode.ALLOW_TOKENIZED,), reviewers=privacy,
                  join_targets=(f"{CUSTOMER_PROFILES_URN}#email",)),
        _passport(BIOMETRIC_SUMMARIES_URN, "baseline_resting_heart_rate",
                  "biometric", ("biometric", "health_like"),
                  (ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY,),
                  permissions=sensitive, reviewers=privacy),
        _passport(BIOMETRIC_SUMMARIES_URN, "resting_heart_rate", "biometric",
                  ("biometric", "health_like"),
                  (ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY,),
                  permissions=sensitive, reviewers=privacy),
        _passport(BIOMETRIC_SUMMARIES_URN, "resting_heart_rate_trend", "biometric",
                  ("biometric", "derived"), (ProcessingMode.ALLOW_DERIVED,),
                  permissions=sensitive, reviewers=privacy),
        _passport(BIOMETRIC_SUMMARIES_URN, "sensitive_permission", "biometric",
                  ("permission_signal",),
                  (ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY,)),
    )


def build_metadata_gateway() -> InMemoryAnalyticsMetadataGateway:
    return InMemoryAnalyticsMetadataGateway(build_passports())


def build_requested_fields() -> tuple[RequestedField, ...]:
    return (
        RequestedField(CUSTOMER_PROFILES_URN, "email", "tokenize"),
        RequestedField(CUSTOMER_PROFILES_URN, "age", "age_band"),
        RequestedField(CUSTOMER_PROFILES_URN, "analytics_permission"),
        RequestedField(CUSTOMER_PROFILES_URN, "device_type"),
        RequestedField(CUSTOMER_PROFILES_URN, "time_zone", "time_zone_region"),
        RequestedField(WORKOUT_SESSIONS_URN, "email", "tokenize"),
        RequestedField(WORKOUT_SESSIONS_URN, "week_number"),
        RequestedField(WORKOUT_SESSIONS_URN, "workout_frequency",
                       "workout_frequency_band"),
        RequestedField(WORKOUT_SESSIONS_URN, "plan_difficulty"),
        RequestedField(SUBSCRIPTION_EVENTS_URN, "email", "tokenize"),
        RequestedField(SUBSCRIPTION_EVENTS_URN, "subscription_tier"),
        RequestedField(SUBSCRIPTION_EVENTS_URN, "plan_abandoned"),
        RequestedField(BIOMETRIC_SUMMARIES_URN, "email", "tokenize"),
        RequestedField(BIOMETRIC_SUMMARIES_URN,
                       "baseline_resting_heart_rate"),
        RequestedField(BIOMETRIC_SUMMARIES_URN, "resting_heart_rate"),
        RequestedField(BIOMETRIC_SUMMARIES_URN, "resting_heart_rate_trend",
                       "trend_band"),
        RequestedField(BIOMETRIC_SUMMARIES_URN, "sensitive_permission"),
    )


def build_requested_joins() -> tuple[RequestedJoin, ...]:
    def join(name: str, right: str) -> RequestedJoin:
        return RequestedJoin(
            name,
            CUSTOMER_PROFILES_URN,
            right,
            "email",
            "email",
            "ONE_TO_MANY",
            True,
        )

    return (
        join("profiles_to_workouts", WORKOUT_SESSIONS_URN),
        join("profiles_to_subscriptions", SUBSCRIPTION_EVENTS_URN),
        join("profiles_to_biometrics", BIOMETRIC_SUMMARIES_URN),
    )


def build_policy_resolution(*, now: datetime = FIXTURE_TIME):
    """Resolve the canonical fixture policy through the real deterministic parser."""

    from reglineage.analytics.policy_contract import resolve_policy_documents
    from reglineage.datahub.context_fixtures import build_approved_context_documents

    fields = build_requested_fields()
    return resolve_policy_documents(
        build_approved_context_documents(),
        jurisdiction=JURISDICTION,
        purpose=PURPOSE,
        requested_dataset_urns=INPUT_URNS,
        requested_fields=tuple(item.identity for item in fields),
        requested_dimensions=(
            "plan_difficulty",
            "workout_frequency_band",
            "subscription_tier",
            "recovery_trend_band",
        ),
        requested_output_class="AGGREGATE_ONLY",
        now=now,
    )
