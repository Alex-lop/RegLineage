"""Raw, deterministic fitness fixtures used only inside the secure test boundary."""

from __future__ import annotations

from reglineage.analytics.execution_models import SourceSnapshot, SyntheticSources
from reglineage.analytics.fixtures import (
    BIOMETRIC_SUMMARIES_URN,
    CUSTOMER_PROFILES_URN,
    SUBSCRIPTION_EVENTS_URN,
    WORKOUT_SESSIONS_URN,
)
from reglineage.canonical import canonical_sha256

RAW_EMAIL_SENTINEL = "sentinel.raw.email@example.test"
RAW_BIOMETRIC_SENTINEL = 123.456


def build_synthetic_sources() -> SyntheticSources:
    profiles: list[dict[str, object]] = []
    workouts: list[dict[str, object]] = []
    subscriptions: list[dict[str, object]] = []
    biometrics: list[dict[str, object]] = []

    for index in range(55):
        email = (
            RAW_EMAIL_SENTINEL
            if index == 0
            else f"synthetic.user.{index:03d}@example.test"
        )
        if index < 25:
            difficulty = "HIGH"
            frequency = 1 if index % 2 == 0 else 2
            tier = "PREMIUM"
            abandoned = index < 18
            baseline = 117.456 if index == 0 else 64.0 + (index % 3)
            current = RAW_BIOMETRIC_SENTINEL if index == 0 else baseline + 6.0
            permission = index != 24
        elif index < 50:
            difficulty = "MODERATE"
            frequency = 4
            tier = "STANDARD"
            abandoned = index < 30
            baseline = 63.0 + (index % 4)
            current = baseline + 1.0
            permission = True
        else:
            difficulty = "EXPERIMENTAL"
            frequency = 1
            tier = "TRIAL"
            abandoned = index < 53
            baseline = 68.0
            current = 62.0
            permission = True

        profiles.append(
            {
                "email": email,
                "age": 22 + (index % 38),
                "device_type": "ios" if index % 2 == 0 else "android",
                "time_zone": "America/New_York",
                "analytics_permission": index != 23,
            }
        )
        workouts.append(
            {
                "email": email,
                "week_number": 2,
                "workout_frequency": frequency,
                "plan_difficulty": difficulty,
            }
        )
        subscriptions.append(
            {
                "email": email,
                "subscription_tier": tier,
                "plan_abandoned": abandoned,
            }
        )
        biometrics.append(
            {
                "email": email,
                "baseline_resting_heart_rate": baseline,
                "resting_heart_rate": current,
                "resting_heart_rate_trend": (
                    "ELEVATED"
                    if current - baseline >= 5
                    else "IMPROVING"
                    if current - baseline <= -5
                    else "STABLE"
                ),
                "sensitive_permission": permission,
            }
        )

    return SyntheticSources(
        customer_profiles=tuple(profiles),
        workout_sessions=tuple(workouts),
        subscription_events=tuple(subscriptions),
        biometric_summaries=tuple(biometrics),
    )


def source_snapshots(sources: SyntheticSources) -> tuple[SourceSnapshot, ...]:
    pairs = (
        (CUSTOMER_PROFILES_URN, sources.customer_profiles),
        (WORKOUT_SESSIONS_URN, sources.workout_sessions),
        (SUBSCRIPTION_EVENTS_URN, sources.subscription_events),
        (BIOMETRIC_SUMMARIES_URN, sources.biometric_summaries),
    )
    return tuple(
        SourceSnapshot(
            asset_urn=asset_urn,
            row_count=len(rows),
            content_hash=canonical_sha256(rows),
        )
        for asset_urn, rows in pairs
    )
