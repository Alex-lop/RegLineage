from __future__ import annotations

import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from reglineage.canonical import canonical_sha256
from reglineage.replay import RegisteredToolManifest, provision_cache
from reglineage.replay.registry import TRIPS_REPLAY_URN, ZONE_TOOL_ID
from reglineage.runtime import (
    Boundary,
    CapabilityLease,
    ChangeEffect,
    ChangeEvent,
    ChangeKind,
    TruthLabel,
    hashed,
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "nyc_taxi"
NOW = datetime(2026, 8, 9, 12, tzinfo=timezone.utc)
WINDOW = {
    "start_at": "2024-01-01T00:00:00",
    "end_at": "2024-01-01T00:05:00",
}


def fixture_cache(root: Path) -> tuple[Path, dict[str, object]]:
    cache = root / "cache"
    raw = cache / "raw"
    raw.mkdir(parents=True)
    for name in (
        "yellow_tripdata_2024-01.fixture.csv",
        "taxi_zone_lookup.fixture.csv",
    ):
        shutil.copy2(FIXTURES / name, raw / name)
    info = provision_cache(
        cache, offline=True, manifest_path=FIXTURES / "fixture_manifest.json"
    )
    return cache, info


def lease_for(
    tool: RegisteredToolManifest,
    watermark: str,
    *,
    lease_id: str,
    policy_epoch: int = 1,
    replacement_for: str | None = None,
    tool_id: str | None = None,
    tool_version: str | None = None,
    approval_hash: str | None = None,
) -> tuple[CapabilityLease, str]:
    plan_approval_hash = approval_hash or canonical_sha256(f"plan:{lease_id}")
    purpose_hash = canonical_sha256("taxi-revenue-purpose")
    policy_hash = canonical_sha256(f"policy:{policy_epoch}")
    permission_hash = canonical_sha256("permission")
    metadata_hashes = (canonical_sha256("metadata"),)
    lineage_hashes = (canonical_sha256("lineage"),)
    approval_context_hash = canonical_sha256(
        {
            "tool_id": tool_id or tool.tool_id,
            "tool_version": tool_version or tool.version,
            "purpose_hash": purpose_hash,
            "jurisdiction": "US-NY",
            "scope_hash": tool.lease_scope.scope_hash,
            "policy_hash": policy_hash,
            "permission_hash": permission_hash,
            "metadata_hashes": metadata_hashes,
            "lineage_hashes": lineage_hashes,
            "source_watermark": watermark,
            "policy_epoch": policy_epoch,
        }
    )
    return (
        hashed(
            CapabilityLease,
            lease_id=lease_id,
            tool_id=tool_id or tool.tool_id,
            tool_version=tool_version or tool.version,
            purpose_id="nyc-taxi-revenue",
            purpose_hash=purpose_hash,
            jurisdiction="US-NY",
            scope=tool.lease_scope,
            policy_hash=policy_hash,
            permission_hash=permission_hash,
            metadata_hashes=metadata_hashes,
            lineage_hashes=lineage_hashes,
            source_watermark=watermark,
            approval_hashes=(plan_approval_hash,),
            approval_context_hash=approval_context_hash,
            policy_epoch=policy_epoch,
            issued_at=NOW,
            expires_at=NOW + timedelta(days=1),
            client_id="test-client",
            client_kind="claude-code",
            replacement_for=replacement_for,
        ),
        plan_approval_hash,
    )


def pickup_zone_event(*, event_id: str = "event-pulocation", epoch: int = 2) -> ChangeEvent:
    return hashed(
        ChangeEvent,
        event_id=event_id,
        stream_id="datahub-governance-poll",
        source="DataHub field governance",
        kind=ChangeKind.POLICY,
        effect=ChangeEffect.REPAIRABLE_RESTRICTION,
        policy_epoch=epoch,
        affected_datasets=(TRIPS_REPLAY_URN,),
        affected_fields=(f"{TRIPS_REPLAY_URN}#PULocationID",),
        affected_operations=("GROUP",),
        affected_tools=(ZONE_TOOL_ID,),
        affected_lineage_urns=(),
        affected_boundaries=(
            Boundary.SOURCE_OPEN,
            Boundary.POST_EXECUTION,
            Boundary.EGRESS,
            Boundary.RESULT_RELEASE,
            Boundary.DATABASE_COMMIT,
            Boundary.DATAHUB_PUBLICATION,
        ),
        observed_at=NOW,
        truth_label=TruthLabel.INJECTED,
    )
