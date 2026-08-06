#!/usr/bin/env python3
"""Apply the one external DataHub-admin mutation used in the judge demo."""

from __future__ import annotations

import argparse
import json
import sys
import time

from reglineage.analytics.fixtures import CUSTOMER_PROFILES_URN, build_passports
from reglineage.analytics.models import ProcessingMode
from reglineage.config import Settings
from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway
from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder

FIELD_PATH = "email"
TARGET = (CUSTOMER_PROFILES_URN, FIELD_PATH)


class MutationError(RuntimeError):
    """A safe-to-print mutation failure."""


def _guard(settings: Settings) -> None:
    if not settings.live_datahub:
        raise MutationError("REGLINEAGE_DATAHUB_MODE must be live")
    if not settings.loopback_gms:
        raise MutationError("DataHub GMS must be loopback")
    if not settings.live_demo_mutations_enabled:
        raise MutationError("REGLINEAGE_LIVE_DEMO_MUTATIONS_ENABLED must be true")


def mutate_email_governance(
    action: str,
    *,
    settings: Settings,
    seeder=None,
    metadata=None,
) -> dict[str, object]:
    """Deny or restore the seeded email processing mode and verify fresh readback."""
    _guard(settings)
    if action not in {"deny", "restore"}:
        raise MutationError("Action must be deny or restore")

    seeder = seeder or SDKAnalyticsDataHubSeeder(
        settings.datahub_gms_url, settings.datahub_gms_token
    )
    metadata = metadata or SDKAnalyticsMetadataGateway(
        settings.datahub_gms_url, settings.datahub_gms_token
    )
    passport = next(
        item
        for item in build_passports()
        if (item.asset_urn, item.field_path) == TARGET
    )
    expected = (
        (ProcessingMode.DENY,)
        if action == "deny"
        else passport.allowed_processing_modes
    )
    state = "DENIED" if action == "deny" else "RESTORED"
    before = metadata.get_field_passport(*TARGET)
    if before is None:
        raise MutationError("Target governance is not readable")
    if before.allowed_processing_modes == expected:
        return {
            "action": action,
            "changed": False,
            "metadata_snapshot_hash": before.metadata_snapshot_hash,
            "processing_modes": [item.value for item in expected],
            "status": f"ALREADY_{state}",
            "target": f"{CUSTOMER_PROFILES_URN}#{FIELD_PATH}",
        }

    seeder._emit_field_property_assignments(  # noqa: SLF001 - exact demo field only
        (passport,), {TARGET: expected}
    )
    after = None
    for _ in range(12):
        after = metadata.get_field_passport(*TARGET)
        if after is not None and after.allowed_processing_modes == expected:
            break
        time.sleep(0.5)
    if after is None or after.allowed_processing_modes != expected:
        raise MutationError("DataHub readback did not reach the requested state")
    if after.metadata_snapshot_hash == before.metadata_snapshot_hash:
        raise MutationError("DataHub readback hash did not change")
    return {
        "action": action,
        "after_metadata_snapshot_hash": after.metadata_snapshot_hash,
        "before_metadata_snapshot_hash": before.metadata_snapshot_hash,
        "changed": True,
        "processing_modes": [item.value for item in expected],
        "status": state,
        "target": f"{CUSTOMER_PROFILES_URN}#{FIELD_PATH}",
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Mutate only customer_profiles#email on loopback DataHub."
    )
    parser.add_argument("action", choices=("deny", "restore"))
    args = parser.parse_args()
    try:
        result = mutate_email_governance(
            args.action, settings=Settings.from_env()
        )
    except MutationError as error:
        print(json.dumps({"status": "FAILED", "error": str(error)}), file=sys.stderr)
        return 1
    except Exception as error:
        print(
            json.dumps({"status": "FAILED", "error": type(error).__name__}),
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
