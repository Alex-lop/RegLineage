#!/usr/bin/env python3
"""Rehearse the complete fail-closed RegLineage judge path."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from itertools import count
from pathlib import Path
from typing import Iterator
from unittest.mock import patch
from uuid import UUID

from reglineage.agent.models import ScriptedAgentModel
from reglineage.agent.service import GuidedAgentService
from reglineage.analytics.fixtures import (
    CUSTOMER_PROFILES_URN,
    INPUT_URNS,
    build_metadata_gateway,
    build_passports,
)
from reglineage.analytics.models import ProcessingMode
from reglineage.analytics.source_gateway import DuckDBSourceGateway, bootstrap_duckdb
from reglineage.analytics.store import AnalyticsStore
from reglineage.canonical import canonical_data, canonical_json, canonical_sha256, sha256_text
from reglineage.config import Settings
from reglineage.datahub.analytics_publisher import (
    InMemoryAnalyticsPublisher,
    SDKAnalyticsPublisher,
)
from reglineage.datahub.context_fixtures import (
    DATA_USE_POLICY_DOCUMENT_URN,
    build_approved_context_documents,
)
from reglineage.datahub.discovery import (
    InMemoryCatalogDiscoveryGateway,
    SDKCatalogDiscoveryGateway,
)

QUESTION = (
    "Why are California fitness customers abandoning their plans in week two, "
    "and may we segment results by plan difficulty, workout frequency, "
    "subscription tier, and recovery trend?"
)
REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"
FIXED_TIME = datetime(2026, 7, 1, 12, tzinfo=timezone.utc)
LOCAL_KEY = hashlib.sha256(b"phase-3a-local-rehearsal-key").digest()
ARTIFACT_DIR = Path(__file__).resolve().parents[1] / "examples" / "reglineage"
ARTIFACT_NAMES = (
    "approved-plan.json",
    "field-matrix.json",
    "runtime-attestation.json",
    "aggregate-result.json",
    "publication-summary.json",
    "verified-execution-receipt.json",
)
LEAK_PATTERNS = (
    re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I),
    re.compile(r"(?:/Users/|/home/|/private/tmp/|/tmp/|[A-Z]:\\)"),
    re.compile(r"sentinel\.raw|123\.456|hmac-sha256:|tokenization_key", re.I),
)


class _FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXED_TIME if tz else FIXED_TIME.replace(tzinfo=None)


@contextmanager
def _deterministic_runtime() -> Iterator[None]:
    identifiers = count(1)

    def next_uuid() -> UUID:
        return UUID(hex=f"{next(identifiers):012x}" + "0" * 20)

    datetime_modules = (
        "reglineage.agent.service.datetime",
        "reglineage.analytics.execution_service.datetime",
        "reglineage.analytics.lifecycle.datetime",
        "reglineage.analytics.publication_service.datetime",
        "reglineage.analytics.service.datetime",
        "reglineage.analytics.store.datetime",
    )
    uuid_modules = (
        "reglineage.agent.service.uuid4",
        "reglineage.analytics.lifecycle.uuid4",
        "reglineage.analytics.store.uuid4",
        "reglineage.datahub.analytics_publisher.uuid4",
    )
    with ExitStack() as stack:
        for target in datetime_modules:
            stack.enter_context(patch(target, _FrozenDateTime))
        for target in uuid_modules:
            stack.enter_context(patch(target, next_uuid))
        yield


class CountingSourceGateway:
    def __init__(self, delegate: DuckDBSourceGateway) -> None:
        self.delegate = delegate
        self.load_count = 0

    @property
    def identity(self) -> str:
        return self.delegate.identity

    @property
    def telemetry(self) -> dict[str, int]:
        return self.delegate.telemetry

    def permission_state(self, *, observed_at: datetime):
        return self.delegate.permission_state(observed_at=observed_at)

    def load(self, **kwargs):
        self.load_count += 1
        return self.delegate.load(**kwargs)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _set_policy_status(document: dict[str, object], status: str) -> None:
    body = json.loads(str(document["text"]))
    body["status"] = status
    body["contract_hash"] = canonical_sha256(
        {name: value for name, value in body.items() if name != "contract_hash"}
    )
    text = canonical_json(body)
    custom = document["custom_properties"]
    assert isinstance(custom, dict)
    document["text"] = text
    custom["reglineage_artifact_hash"] = sha256_text(text)
    custom["reglineage_policy_status"] = status
    custom["reglineage_contract_hash"] = body["contract_hash"]


def _offline_service(
    db_path: Path, source_path: Path
) -> tuple[
    GuidedAgentService,
    InMemoryAnalyticsPublisher,
    object,
    CountingSourceGateway,
]:
    documents = build_approved_context_documents()
    publisher = InMemoryAnalyticsPublisher()
    publisher.documents.update(deepcopy(documents))
    publisher.entities.update(deepcopy(documents))
    metadata = build_metadata_gateway()
    source = CountingSourceGateway(DuckDBSourceGateway(source_path))
    service = GuidedAgentService(
        store=AnalyticsStore(db_path),
        model=ScriptedAgentModel(),
        catalog=InMemoryCatalogDiscoveryGateway(
            build_passports(), publisher.documents
        ),
        metadata=metadata,
        publisher=publisher,
        tokenization_key=LOCAL_KEY,
        source_gateway=source,
    )
    return service, publisher, metadata, source


def _exercise_story(
    service: GuidedAgentService,
    metadata: object,
    source: CountingSourceGateway,
    *,
    deactivate_policy,
    restore_policy,
) -> dict[str, object]:
    print("1/7 deactivate policy → exact question must produce no reviewable plan")
    deactivate_policy()
    rejected = service.start(QUESTION)
    _require(rejected["state"] == "PLAN_REJECTED", str(rejected["state"]))
    _require(rejected["plan"] is None, "inactive policy produced a plan")
    _require("POLICY_INACTIVE" in str(rejected["error"]), str(rejected["error"]))

    print("2/7 restore policy → create and approve a governed plan")
    restore_policy()
    first = service.start(QUESTION)
    _require(first["state"] == "PLAN_AWAITING_REVIEW", str(first["state"]))
    first = service.approve_plan(
        first["session_id"], REVIEWER, "Reviewed the policy-bound aggregate plan."
    )
    _require(first["state"] == "PLAN_APPROVED", str(first["state"]))

    print("3/7 change email governance → execution invalidates before source load")
    metadata.set_processing_modes(
        CUSTOMER_PROFILES_URN, "email", (ProcessingMode.DENY,)
    )
    loads_before = source.load_count
    try:
        service.execute(first["session_id"])
    except PermissionError:
        pass
    invalidated = service.get_session(first["session_id"])
    _require(
        invalidated["state"] == "APPROVAL_INVALIDATED",
        str(invalidated["state"]),
    )
    _require(
        invalidated["source_gateway_observation"]
        == {
            "gateway_invocation_attempts": 0,
            "source_open_attempts": 0,
            "successful_source_loads": 0,
        },
        str(invalidated["source_gateway_observation"]),
    )
    _require(source.load_count == loads_before, "DuckDB was queried before drift check")
    metadata.reset_demo_governance()

    print("4/7 fresh approval → execute only through external DuckDB gateway")
    view = service.start(QUESTION)
    view = service.approve_plan(
        view["session_id"], REVIEWER, "Reviewed fresh policy and metadata evidence."
    )
    view = service.execute(view["session_id"])
    _require(view["state"] == "RESULT_AWAITING_REVIEW", str(view["state"]))
    execution = view["execution"]
    _require(execution["permission_exclusion_count"] == 2, str(execution))
    _require(execution["suppressed_group_count"] == 1, str(execution))
    _require(execution["emitted_cohort_count"] == 2, str(execution))
    _require(
        view["source_gateway_observation"]
        == {
            "gateway_invocation_attempts": 1,
            "source_open_attempts": 1,
            "successful_source_loads": 1,
        },
        str(view["source_gateway_observation"]),
    )
    _require(source.load_count == loads_before + 1, "external source not loaded once")

    print("5/7 approve result separately → publish DataHub graph and Context Document")
    view = service.approve_result(
        view["session_id"], REVIEWER, "Reviewed aggregate output and limitations."
    )
    _require(view["state"] == "RESULT_APPROVED", str(view["state"]))
    view = service.publish(
        view["session_id"], REVIEWER, "phase3a-deterministic-judge-story-v2"
    )
    _require(view["state"] == "PUBLISHED", str(view["state"]))

    print("6/7 strict fresh readback → Verified DataHub Execution Receipt")
    view = service.verify_publication(view["session_id"])
    receipt = view["trust_receipt"]
    _require(receipt["status"] == "VERIFIED", str(receipt))
    _require(receipt["permission_exclusion_count"] == 2, str(receipt))
    _require(receipt["suppressed_group_count"] == 1, str(receipt))
    _require(
        "legal compliance or legal advice" in receipt["does_not_prove"],
        str(receipt["does_not_prove"]),
    )

    print("7/7 aggregate-only and leakage boundaries")
    serialized = canonical_json(view)
    _require("@example.test" not in serialized, "raw email escaped")
    _require("123.456" not in serialized, "raw biometric escaped")
    _require("hmac-sha256:" not in serialized, "linkage token escaped")
    return view


def _artifact_payloads(service: GuidedAgentService, view: dict[str, object]):
    artifacts = service._artifacts(  # noqa: SLF001 - rehearsal inspects persisted evidence
        service.store.load_agent_session(str(view["session_id"])), executed=True
    )
    policy = artifacts["plan"].policy_evidence
    label = {
        "evidence_scope": "LOCAL_DETERMINISTIC",
        "verification_basis": "temporary external DuckDB plus in-memory DataHub adapter",
        "does_not_claim": "live DataHub verification",
    }
    return {
        "approved-plan.json": {
            **label,
            "plan": view["plan"],
            "policy": {
                "document_urn": policy.policy_document_urn,
                "policy_id": policy.policy_id,
                "version": policy.policy_version,
                "contract_hash": policy.policy_hash,
                "resolution_set_fingerprint": (
                    policy.policy_resolution_set_fingerprint
                ),
            },
        },
        "field-matrix.json": {**label, "field_matrix": view["field_matrix"]},
        "runtime-attestation.json": {**label, "attestation": view["execution"]},
        "aggregate-result.json": {**label, "result": view["result"]},
        "publication-summary.json": {
            **label,
            "publication": view["publication"],
        },
        "verified-execution-receipt.json": {
            **label,
            "receipt": view["trust_receipt"],
            "independent_mcp_status": "SKIPPED",
        },
    }


def _verify_artifacts(
    payloads, *, update: bool, warn_artifact_drift: bool = False
) -> None:
    rendered = {
        name: json.dumps(canonical_data(value), indent=2, sort_keys=True) + "\n"
        for name, value in payloads.items()
    }
    combined = "".join(rendered.values())
    leaks = [pattern.pattern for pattern in LEAK_PATTERNS if pattern.search(combined)]
    secret = os.getenv("DATAHUB_GMS_TOKEN")
    if secret and secret in combined:
        leaks.append("DATAHUB_GMS_TOKEN value")
    _require(not leaks, f"artifact leakage scan failed: {leaks}")
    if update:
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        for name, text in rendered.items():
            (ARTIFACT_DIR / name).write_text(text, encoding="utf-8")
        print(f"Updated {len(rendered)} deterministic artifacts in {ARTIFACT_DIR}")
        return
    missing = [name for name in ARTIFACT_NAMES if not (ARTIFACT_DIR / name).is_file()]
    _require(not missing, f"missing artifacts {missing}; run with --update-artifacts")
    changed = [
        name
        for name, text in rendered.items()
        if (ARTIFACT_DIR / name).read_text(encoding="utf-8") != text
    ]
    if changed:
        message = f"artifact drift {changed}; run with --update-artifacts"
        if warn_artifact_drift:
            print(f"::warning::{message}", file=sys.stderr)
            return
        _require(False, message)
    print(f"Artifacts: {len(rendered)} byte-exact comparisons PASS")


def run_offline(
    *, update_artifacts: bool, warn_artifact_drift: bool = False
) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as tmp, _deterministic_runtime():
        source_path = Path(tmp) / "external-source.duckdb"
        counts = bootstrap_duckdb(source_path)
        _require(set(counts.values()) == {55}, str(counts))
        service, publisher, metadata, source = _offline_service(
            Path(tmp) / "rehearsal.db", source_path
        )
        baseline = deepcopy(publisher.documents)

        def deactivate() -> None:
            _set_policy_status(
                publisher.documents[DATA_USE_POLICY_DOCUMENT_URN], "INACTIVE"
            )

        def restore() -> None:
            publisher.documents.clear()
            publisher.documents.update(deepcopy(baseline))
            publisher.entities.update(deepcopy(baseline))

        try:
            view = _exercise_story(
                service,
                metadata,
                source,
                deactivate_policy=deactivate,
                restore_policy=restore,
            )
            _verify_artifacts(
                _artifact_payloads(service, view),
                update=update_artifacts,
                warn_artifact_drift=warn_artifact_drift,
            )
            return {
                "status": "PASS",
                "evidence_scope": "LOCAL_DETERMINISTIC",
                "external_source": source.identity,
                "permission_exclusions": 2,
                "suppressed_groups": 1,
                "receipt_hash": view["trust_receipt"]["receipt_hash"],
                "independent_mcp_status": "SKIPPED",
            }
        finally:
            service.close()


def _entity_aspects(client, urn: str, names: tuple[str, ...]) -> dict[str, object]:
    if urn.startswith("urn:li:schemaField:"):
        from datahub.metadata.schema_classes import StructuredPropertiesClass

        aspect = client._graph.get_aspect(
            entity_urn=urn, aspect_type=StructuredPropertiesClass
        )
        aspects = {"structuredProperties": aspect}
    else:
        entity = client.entities.get(urn)
        if entity is None:
            raise RuntimeError(f"DataHub entity is not readable: {urn}")
        aspects = (
            getattr(entity, "_aspects", None)
            or getattr(entity, "aspects", None)
            or {}
        )
    return {
        name: (
            aspects[name].to_obj()
            if hasattr(aspects.get(name), "to_obj")
            else aspects.get(name)
        )
        for name in names
    }


def _upsert_document(client, urn: str, values: dict[str, object]) -> None:
    from datahub.sdk.document import Document

    client.entities.upsert(
        Document.create_document(
            id=urn.removeprefix("urn:li:document:"),
            title=str(values["title"]),
            text=str(values["text"]),
            status="PUBLISHED",
            show_in_global_context=True,
            subtype=str(values["custom_properties"]["reglineage_context_kind"]),
            related_assets=list(values["related_asset_urns"]),
            owners=[REVIEWER],
            domain="urn:li:domain:reglineage_probe_fitness_analytics",
            tags=["urn:li:tag:reglineage_probe_synthetic"],
            custom_properties={
                str(key): str(value)
                for key, value in values["custom_properties"].items()
            },
        )
    )


def run_live(*, run_mcp: bool) -> dict[str, object]:
    from datahub.emitter.mcp import MetadataChangeProposalWrapper
    from datahub.metadata.schema_classes import StructuredPropertiesClass
    from datahub.sdk import DataHubClient

    from reglineage.datahub.analytics_gateway import SDKAnalyticsMetadataGateway
    from reglineage.datahub.analytics_seed import (
        SDKAnalyticsDataHubSeeder,
        schema_field_urn,
    )

    settings = Settings.from_env()
    key = os.getenv("REGLINEAGE_TOKENIZATION_KEY", "").encode()
    if not settings.live_datahub:
        raise RuntimeError("live rehearsal requires REGLINEAGE_DATAHUB_MODE=live")
    if settings.duckdb_path is None:
        raise RuntimeError("live rehearsal requires REGLINEAGE_DUCKDB_PATH")
    if len(key) < 32:
        raise RuntimeError("live rehearsal requires a 32+ byte tokenization key")
    if not settings.live_demo_mutations_enabled or not settings.loopback_gms:
        raise RuntimeError(
            "live rehearsal requires explicit mutation enablement on loopback DataHub"
        )

    bootstrap_duckdb(settings.duckdb_path, replace=True)
    client = DataHubClient(
        server=settings.datahub_gms_url, token=settings.datahub_gms_token
    )
    client.test_connection()
    seeder = SDKAnalyticsDataHubSeeder(
        settings.datahub_gms_url, settings.datahub_gms_token, client=client
    )
    seeder.seed()
    baseline_documents = build_approved_context_documents()
    field_urn = schema_field_urn(CUSTOMER_PROFILES_URN, "email")
    policy_entity = client.entities.get(DATA_USE_POLICY_DOCUMENT_URN)
    policy_aspects = (
        getattr(policy_entity, "_aspects", None)
        or getattr(policy_entity, "aspects", None)
        or {}
    )
    policy_original = deepcopy(policy_aspects.get("documentInfo"))
    field_original = deepcopy(
        client._graph.get_aspect(
            entity_urn=field_urn, aspect_type=StructuredPropertiesClass
        )
    )
    if policy_original is None or field_original is None:
        raise RuntimeError("live mutation snapshots are not readable")
    policy_before = {"documentInfo": policy_original.to_obj()}
    field_before = {"structuredProperties": field_original.to_obj()}
    source = CountingSourceGateway(DuckDBSourceGateway(settings.duckdb_path))
    metadata = SDKAnalyticsMetadataGateway(client=client)
    state_directory = tempfile.TemporaryDirectory(prefix="reglineage-live-")
    service = GuidedAgentService(
        store=AnalyticsStore(Path(state_directory.name) / "agent.db"),
        model=ScriptedAgentModel(),
        catalog=SDKCatalogDiscoveryGateway(
            settings.datahub_gms_url, settings.datahub_gms_token, client=client
        ),
        metadata=metadata,
        publisher=SDKAnalyticsPublisher(
            settings.datahub_gms_url, settings.datahub_gms_token, client=client
        ),
        tokenization_key=key,
        settings=settings,
        source_gateway=source,
    )

    inactive = deepcopy(baseline_documents[DATA_USE_POLICY_DOCUMENT_URN])
    _set_policy_status(inactive, "INACTIVE")

    def restore_aspect(urn: str, aspect: object) -> None:
        seeder._emitter.emit(  # noqa: SLF001 - exact live-probe rollback
            MetadataChangeProposalWrapper(entityUrn=urn, aspect=deepcopy(aspect))
        )

    def deactivate() -> None:
        _upsert_document(client, DATA_USE_POLICY_DOCUMENT_URN, inactive)
        time.sleep(0.5)

    def restore_policy() -> None:
        restore_aspect(DATA_USE_POLICY_DOCUMENT_URN, policy_original)
        time.sleep(0.5)

    original_set = metadata.set_processing_modes if hasattr(metadata, "set_processing_modes") else None
    email_passport = next(
        item
        for item in build_passports()
        if item.asset_urn == CUSTOMER_PROFILES_URN and item.field_path == "email"
    )

    def set_processing_modes(asset_urn, field_path, modes):
        seeder._emit_field_property_assignments(  # noqa: SLF001 - scoped live probe
            (email_passport,), {(asset_urn, field_path): modes}
        )
        time.sleep(0.5)

    def reset_demo_governance():
        restore_aspect(field_urn, field_original)
        time.sleep(0.5)

    metadata.set_processing_modes = set_processing_modes  # type: ignore[attr-defined]
    metadata.reset_demo_governance = reset_demo_governance  # type: ignore[attr-defined]
    try:
        view = _exercise_story(
            service,
            metadata,
            source,
            deactivate_policy=deactivate,
            restore_policy=restore_policy,
        )
        handoff = service.mcp_handoff(view["session_id"])
        mcp_status = "SKIPPED"
        if run_mcp:
            from scripts.probes.datahub_mcp_contract_probe import run_receipt

            mcp_status = run_receipt(handoff)["status"]
            _require(mcp_status == "INDEPENDENT_MCP_VERIFIED", mcp_status)
    finally:
        try:
            restore_policy()
            reset_demo_governance()
        finally:
            service.close()
            state_directory.cleanup()
            if original_set is not None:
                metadata.set_processing_modes = original_set  # type: ignore[attr-defined]

    policy_after = _entity_aspects(client, DATA_USE_POLICY_DOCUMENT_URN, ("documentInfo",))
    field_after = _entity_aspects(client, field_urn, ("structuredProperties",))
    _require(
        canonical_sha256(policy_after) == canonical_sha256(policy_before),
        "live policy aspect restoration mismatch",
    )
    _require(
        canonical_sha256(field_after) == canonical_sha256(field_before),
        "live field-governance aspect restoration mismatch",
    )
    return {
        "status": "PASS",
        "evidence_scope": "LIVE_DATAHUB",
        "policy_aspect_restored": canonical_sha256(policy_after),
        "field_aspects_restored": canonical_sha256(field_after),
        "receipt_hash": view["trust_receipt"]["receipt_hash"],
        "independent_mcp_status": mcp_status,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--update-artifacts", action="store_true")
    parser.add_argument("--warn-artifact-drift", action="store_true")
    parser.add_argument("--mcp", action="store_true", help="run read-only MCP receipt verification")
    args = parser.parse_args(argv)
    if args.update_artifacts and args.warn_artifact_drift:
        parser.error("choose either --update-artifacts or --warn-artifact-drift")
    if args.mode == "live" and (args.update_artifacts or args.warn_artifact_drift):
        parser.error("live evidence does not compare committed deterministic artifacts")
    report = (
        run_offline(
            update_artifacts=args.update_artifacts,
            warn_artifact_drift=args.warn_artifact_drift,
        )
        if args.mode == "offline"
        else run_live(run_mcp=args.mcp)
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    print("RegLineage judge-path rehearsal: PASS")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 - surface the first failed judge beat
        token = os.getenv("DATAHUB_GMS_TOKEN", "")
        message = str(exc).replace(token, "<REDACTED>") if token else str(exc)
        print(f"RegLineage judge-path rehearsal: FAIL\n{message}", file=sys.stderr)
        raise SystemExit(1) from exc
