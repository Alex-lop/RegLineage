"""Strict durable DataHub-shaped adapter for the integrated taxi slice."""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from reglineage.canonical import canonical_json, canonical_sha256
from reglineage.monitoring import (
    AspectSnapshot,
    ContextPatchGateway,
    GovernanceAspectGateway,
    GovernanceSnapshot,
    GovernanceTarget,
    MonitoringConflict,
    PULOCATION_TARGET,
    PublicationManifest,
    TAXI_BOROUGH_JOB_URN,
    TAXI_BOROUGH_OUTPUT_URN,
    TAXI_FLOW_URN,
    TAXI_LOOKUP_URN,
    TAXI_OVERALL_JOB_URN,
    TAXI_OVERALL_OUTPUT_URN,
    TAXI_RAW_URN,
    TAXI_REGISTERED_OUTPUT_URN,
    TAXI_REPAIR_CANDIDATE_URN,
    TAXI_REPLAY_JOB_URN,
    TAXI_REPLAY_URN,
    TAXI_ZONE_JOB_URN,
    expected_readback,
    hashed,
)
from reglineage.replay import PublicationReadbackEvidence
from reglineage.runtime import TruthLabel


_SCHEMA = """
CREATE TABLE IF NOT EXISTS taxi_governance (
    target_identity TEXT PRIMARY KEY,
    source_version INTEGER NOT NULL,
    aspects_json TEXT NOT NULL,
    modes_json TEXT NOT NULL,
    lineage_json TEXT NOT NULL,
    truth_label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS taxi_publication_parts (
    manifest_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    position INTEGER NOT NULL,
    identity TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    PRIMARY KEY (manifest_id, kind, position)
);
CREATE TABLE IF NOT EXISTS taxi_publication_evidence (
    evidence_hash TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    manifest_id TEXT NOT NULL
);
"""


def _aspect(name: str, payload: object) -> AspectSnapshot:
    return AspectSnapshot(
        name=name,
        payload_json=canonical_json(payload),
        fingerprint=canonical_sha256(payload),
    )


def baseline_taxi_snapshot(
    *, source_version: int = 1, observed_at: datetime | None = None
) -> GovernanceSnapshot:
    """Seed the seven complete aspects required by the taxi poll contract."""

    modes = ("ALLOW_RAW",)
    lineage = (
        TAXI_RAW_URN,
        TAXI_REPLAY_URN,
        TAXI_REPLAY_JOB_URN,
        TAXI_ZONE_JOB_URN,
        TAXI_REGISTERED_OUTPUT_URN,
        TAXI_OVERALL_JOB_URN,
        TAXI_OVERALL_OUTPUT_URN,
    )
    aspects = tuple(
        _aspect(name, payload)
        for name, payload in (
            (
                "schemaMetadata",
                {
                    "field": "PULocationID",
                    "native_type": "INTEGER",
                    "dataset": TAXI_REPLAY_URN,
                },
            ),
            ("ownership", {"owners": ["urn:li:corpuser:reglineage_probe_data_owner"]}),
            ("datasetProfile", {"schema_complete": "PASS", "row_count": "CHECKSUM_BOUND"}),
            ("classification", {"tags": ["reglineage_probe_historical_public_data"]}),
            ("domains", {"domains": ["urn:li:domain:reglineage_probe_nyc_taxi"]}),
            ("policyProperties", {"allowed_processing_modes": list(modes)}),
            ("lineage", {"downstream_urns": list(lineage)}),
        )
    )
    return hashed(
        GovernanceSnapshot,
        target=PULOCATION_TARGET,
        source_version=source_version,
        aspects=aspects,
        allowed_processing_modes=modes,
        lineage_urns=lineage,
        observed_at=observed_at or datetime.now(timezone.utc),
        truth_label=TruthLabel.OBSERVED,
    )


class StrictTaxiDataHub(GovernanceAspectGateway, ContextPatchGateway):
    """SQLite-backed strict adapter; every read opens a fresh connection."""

    def __init__(
        self,
        path: Path | str,
        *,
        server: str | None = None,
        token: str | None = None,
    ) -> None:
        self.path = Path(path)
        self.server = server
        self.token = token
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(_SCHEMA)

    @staticmethod
    def _aspect_object(entity: object, name: str) -> dict[str, object]:
        aspects = getattr(entity, "_aspects", None) or getattr(entity, "aspects", None) or {}
        aspect = aspects.get(name) if isinstance(aspects, dict) else None
        value = aspect.to_obj() if hasattr(aspect, "to_obj") else aspect
        return value if isinstance(value, dict) else {}

    def _client(self):
        if self.server is None:
            return None
        from datahub.sdk import DataHubClient

        client = DataHubClient(server=self.server, token=self.token)
        client.test_connection()
        return client

    def _write_live_document(
        self,
        document_id: str,
        *,
        title: str,
        text: str,
        properties: dict[str, str],
        related_assets: tuple[str, ...] = (),
    ) -> None:
        client = self._client()
        if client is None:
            return
        from datahub.sdk.document import Document

        client.entities.upsert(
            Document.create_document(
                id=document_id,
                title=title,
                text=text,
                status="PUBLISHED",
                show_in_global_context=True,
                subtype="RegLineageTaxiContext",
                related_assets=list(related_assets),
                custom_properties=properties,
            )
        )

    @staticmethod
    def _snapshot_body(value: GovernanceSnapshot) -> str:
        return canonical_json(
            {
                "source_version": value.source_version,
                "aspects": value.aspects,
                "allowed_processing_modes": value.allowed_processing_modes,
                "lineage_urns": value.lineage_urns,
                "truth_label": value.truth_label.value,
            }
        )

    def _write_live_snapshot(self, value: GovernanceSnapshot) -> None:
        self._write_live_document(
            "reglineage_probe_nyc_taxi_governance",
            title="RegLineage NYC Taxi field governance",
            text=self._snapshot_body(value),
            properties={
                "reglineage_snapshot_hash": value.snapshot_hash,
                "reglineage_source_version": str(value.source_version),
                "reglineage_publication_status": "PUBLISHED",
                "reglineage_show_in_global_context": "true",
            },
            related_assets=(value.target.dataset_urn,),
        )

    def _write_live_native_snapshot(
        self,
        value: GovernanceSnapshot,
        *,
        expected_snapshot_hash: str | None = None,
    ) -> None:
        client = self._client()
        if client is None:
            return
        from datahub.metadata import schema_classes as models
        from datahub.sdk.dataset import Dataset

        if expected_snapshot_hash is not None:
            observed = self.read_governance_snapshot(value.target)
            if observed.snapshot_hash != expected_snapshot_hash:
                raise MonitoringConflict("Live DataHub governance changed before compare-and-set")
        entity = client.entities.get(value.target.dataset_urn)
        aspect_payloads = {
            item.name: json.loads(item.payload_json) for item in value.aspects
        }
        schema_payload = aspect_payloads["schemaMetadata"]
        field = schema_payload.get("field") or {
            "fieldPath": value.target.field_path,
            "nativeDataType": "INTEGER",
        }
        created = entity is None
        if created:
            platform, name, env = self._dataset_identity(value.target.dataset_urn)
            entity = Dataset(
                platform=platform,
                name=name,
                env=env,
                schema=[
                    (
                        str(field["fieldPath"]),
                        str(field.get("nativeDataType") or "INTEGER"),
                        "RegLineage governed taxi field",
                    )
                ],
                owners=["urn:li:corpuser:reglineage_probe_data_owner"],
                domain="urn:li:domain:reglineage_probe_nyc_taxi",
                tags=["urn:li:tag:reglineage_probe_historical_public_data"],
            )
        current_properties = self._aspect_object(entity, "datasetProperties")
        properties = dict(current_properties.get("customProperties") or {})
        properties.update(
            reglineage_allowed_processing_modes=canonical_json(
                value.allowed_processing_modes
            ),
            reglineage_governance_source_version=str(value.source_version),
            reglineage_governance_truth_label=value.truth_label.value,
        )
        current_properties["customProperties"] = properties
        current_properties.setdefault("name", "NYC Taxi accelerated replay")
        entity._set_aspect(models.DatasetPropertiesClass.from_obj(current_properties))
        if created:
            lineage = dict(aspect_payloads["lineage"].get("native") or {})
            if lineage:
                entity._set_aspect(models.UpstreamLineageClass.from_obj(lineage))
        client.entities.update(entity)
        graph = getattr(client, "_graph", None)
        profile_missing = graph is None or graph.get_latest_timeseries_value(
            value.target.dataset_urn, models.DatasetProfileClass, {}
        ) is None
        if profile_missing:
            profile = dict(aspect_payloads["datasetProfile"].get("native") or {})
            profile.pop("timestampMillis", None)
            profile.pop("messageId", None)
            profile["timestampMillis"] = int(time.time() * 1000)
            from datahub.emitter.mcp import MetadataChangeProposalWrapper
            from datahub.emitter.rest_emitter import DatahubRestEmitter

            DatahubRestEmitter(gms_server=self.server, token=self.token).emit(
                MetadataChangeProposalWrapper(
                    entityUrn=value.target.dataset_urn,
                    aspect=models.DatasetProfileClass.from_obj(profile),
                )
            )
        self._write_live_snapshot(value)

    @staticmethod
    def _native_aspect(entity: object, name: str) -> dict[str, object]:
        value = StrictTaxiDataHub._aspect_object(entity, name)
        if not value:
            raise RuntimeError(f"Live DataHub native aspect is missing: {name}")
        return value

    def _read_live_governance_snapshot(
        self, target: GovernanceTarget
    ) -> GovernanceSnapshot:
        client = self._client()
        if client is None:
            raise RuntimeError("Live DataHub is not configured")
        entity = client.entities.get(target.dataset_urn)
        if entity is None:
            raise KeyError(f"Live DataHub dataset is missing: {target.dataset_urn}")
        schema = self._native_aspect(entity, "schemaMetadata")
        ownership = self._native_aspect(entity, "ownership")
        graph = getattr(client, "_graph", None)
        if graph is None:
            raise RuntimeError("Live DataHub graph client is unavailable")
        from datahub.metadata.schema_classes import DatasetProfileClass

        profile_value = graph.get_latest_timeseries_value(
            target.dataset_urn,
            DatasetProfileClass,
            {},
        )
        if profile_value is None:
            raise RuntimeError("Live DataHub native aspect is missing: datasetProfile")
        profile = profile_value.to_obj()
        profile.pop("timestampMillis", None)
        profile.pop("messageId", None)
        tags = self._native_aspect(entity, "globalTags")
        domains = self._native_aspect(entity, "domains")
        properties = self._native_aspect(entity, "datasetProperties")
        upstream = self._native_aspect(entity, "upstreamLineage")
        custom = properties.get("customProperties") or {}
        if not isinstance(custom, dict):
            raise RuntimeError("Live DataHub policy custom properties are malformed")
        try:
            modes = tuple(json.loads(str(custom["reglineage_allowed_processing_modes"])))
            source_version = int(custom["reglineage_governance_source_version"])
            truth_label = TruthLabel(str(custom["reglineage_governance_truth_label"]))
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError("Live DataHub policy/version evidence is incomplete") from exc
        fields = schema.get("fields") or []
        field = next(
            (
                item
                for item in fields
                if isinstance(item, dict) and item.get("fieldPath") == target.field_path
            ),
            None,
        )
        if field is None:
            raise RuntimeError("Live DataHub governed field is missing from native schema")
        normalized_schema = {
            "fields": [
                {
                    "fieldPath": str(item.get("fieldPath")),
                    "nativeDataType": str(item.get("nativeDataType")),
                    "nullable": bool(item.get("nullable")),
                }
                for item in fields
                if isinstance(item, dict)
            ]
        }
        normalized_ownership = {
            "owners": sorted(
                (
                    str(item.get("owner")),
                    str(item.get("type")),
                )
                for item in ownership.get("owners", ()) or ()
                if isinstance(item, dict) and item.get("owner")
            )
        }
        normalized_tags = {
            "tags": sorted(
                str(item.get("tag"))
                for item in tags.get("tags", ()) or ()
                if isinstance(item, dict) and item.get("tag")
            )
        }
        normalized_domains = {
            "domains": sorted(str(item) for item in domains.get("domains", ()) or ())
        }
        governance_custom = {
            str(key): str(value)
            for key, value in custom.items()
            if key == "reglineage_allowed_processing_modes"
        }
        upstreams = tuple(
            str(item.get("dataset"))
            for item in upstream.get("upstreams", ())
            if isinstance(item, dict) and item.get("dataset")
        )
        normalized_upstream = {
            "upstreams": sorted(
                (
                    str(item.get("dataset")),
                    str(item.get("type")),
                )
                for item in upstream.get("upstreams", ()) or ()
                if isinstance(item, dict) and item.get("dataset")
            )
        }
        downstream = client.lineage.get_lineage(
            source_urn=target.dataset_urn,
            direction="downstream",
            max_hops=2,
        )
        lineage_urns = tuple(
            sorted({*upstreams, target.dataset_urn, *(str(item.urn) for item in downstream)})
        )
        values = (
            ("schemaMetadata", {"native": normalized_schema, "field": field}),
            ("ownership", {"native": normalized_ownership}),
            ("datasetProfile", {"native": profile}),
            ("classification", {"native": normalized_tags}),
            ("domains", {"native": normalized_domains}),
            (
                "policyProperties",
                {
                    "native": {"customProperties": governance_custom},
                    "allowed_processing_modes": list(modes),
                },
            ),
            (
                "lineage",
                {"native": normalized_upstream, "downstream_urns": list(lineage_urns)},
            ),
        )
        return hashed(
            GovernanceSnapshot,
            target=target,
            source_version=source_version,
            aspects=tuple(_aspect(name, payload) for name, payload in values),
            allowed_processing_modes=modes,
            lineage_urns=lineage_urns,
            observed_at=datetime.now(timezone.utc),
            truth_label=truth_label,
        )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def seed_taxi_context(self, snapshot: GovernanceSnapshot | None = None) -> None:
        value = snapshot or baseline_taxi_snapshot()
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT 1 FROM taxi_governance WHERE target_identity = ?",
                (value.target.identity,),
            ).fetchone()
            if existing:
                return
            connection.execute(
                "INSERT INTO taxi_governance VALUES (?, ?, ?, ?, ?, ?)",
                (
                    value.target.identity,
                    value.source_version,
                    canonical_json(value.aspects),
                    canonical_json(value.allowed_processing_modes),
                    canonical_json(value.lineage_urns),
                    value.truth_label.value,
                ),
            )
        if self.server is not None:
            from datahub.metadata import schema_classes as models

            native = (
                ("schemaMetadata", {}),
                ("ownership", {}),
                (
                    "datasetProfile",
                    {
                        "native": models.DatasetProfileClass(
                            timestampMillis=0,
                            rowCount=0,
                            columnCount=1,
                        ).to_obj()
                    },
                ),
                ("classification", {}),
                ("domains", {}),
                ("policyProperties", {}),
                (
                    "lineage",
                    {"native": models.UpstreamLineageClass(upstreams=[]).to_obj()},
                ),
            )
            seeded = hashed(
                GovernanceSnapshot,
                target=value.target,
                source_version=value.source_version,
                aspects=tuple(
                    _aspect(
                        name,
                        payload
                        or json.loads(
                            next(item.payload_json for item in value.aspects if item.name == name)
                        ),
                    )
                    for name, payload in native
                ),
                allowed_processing_modes=value.allowed_processing_modes,
                lineage_urns=value.lineage_urns,
                observed_at=value.observed_at,
                truth_label=value.truth_label,
            )
            self._write_live_native_snapshot(seeded)
        else:
            self._write_live_snapshot(value)

    def _read_local_snapshot(self, target: GovernanceTarget) -> GovernanceSnapshot:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM taxi_governance WHERE target_identity = ?",
                (target.identity,),
            ).fetchone()
        if row is None:
            raise KeyError(f"No taxi governance for {target.identity}")
        aspects = tuple(
            AspectSnapshot(
                name=item["name"],
                payload_json=item["payload_json"],
                fingerprint=item["fingerprint"],
            )
            for item in json.loads(row["aspects_json"])
        )
        return hashed(
            GovernanceSnapshot,
            target=target,
            source_version=int(row["source_version"]),
            aspects=aspects,
            allowed_processing_modes=tuple(json.loads(row["modes_json"])),
            lineage_urns=tuple(json.loads(row["lineage_json"])),
            observed_at=datetime.now(timezone.utc),
            truth_label=TruthLabel(row["truth_label"]),
        )

    def read_governance_snapshot(self, target: GovernanceTarget) -> GovernanceSnapshot:
        if self.server is not None:
            return self._read_live_governance_snapshot(target)
        return self._read_local_snapshot(target)

    def replace_governance_aspects(
        self,
        target: GovernanceTarget,
        aspects: tuple[AspectSnapshot, ...],
        *,
        expected_snapshot_hash: str,
        allowed_processing_modes: tuple[str, ...],
    ) -> GovernanceSnapshot:
        current = self.read_governance_snapshot(target)
        if current.snapshot_hash != expected_snapshot_hash:
            raise MonitoringConflict("DataHub governance changed before compare-and-set")
        names = tuple(item.name for item in aspects)
        if set(names) != set(target.required_aspects) or len(names) != len(set(names)):
            raise ValueError("Replacement must contain the seven exact complete aspects")
        policy = json.loads(next(item.payload_json for item in aspects if item.name == "policyProperties"))
        lineage = json.loads(next(item.payload_json for item in aspects if item.name == "lineage"))
        if tuple(policy.get("allowed_processing_modes", ())) != allowed_processing_modes:
            raise ValueError("Policy aspect does not match normalized modes")
        truth_label = (
            TruthLabel.OBSERVED
            if allowed_processing_modes == ("ALLOW_RAW",)
            else TruthLabel.INJECTED
        )
        if self.server is not None:
            replacement = hashed(
                GovernanceSnapshot,
                target=target,
                source_version=current.source_version + 1,
                aspects=aspects,
                allowed_processing_modes=allowed_processing_modes,
                lineage_urns=tuple(lineage.get("downstream_urns", ())),
                observed_at=datetime.now(timezone.utc),
                truth_label=truth_label,
            )
            self._write_live_native_snapshot(
                replacement,
                expected_snapshot_hash=expected_snapshot_hash,
            )
            observed = self.read_governance_snapshot(target)
            expected_fingerprints = dict(replacement.aspect_fingerprints)
            actual_fingerprints = dict(observed.aspect_fingerprints)
            if (
                observed.source_version != replacement.source_version
                or observed.allowed_processing_modes != allowed_processing_modes
                or any(
                    actual_fingerprints.get(name) != fingerprint
                    for name, fingerprint in expected_fingerprints.items()
                    if name != "policyProperties"
                )
            ):
                raise MonitoringConflict("Live DataHub compare-and-set readback changed")
            with self._connect() as connection:
                connection.execute(
                    "INSERT OR REPLACE INTO taxi_governance VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        target.identity,
                        observed.source_version,
                        canonical_json(observed.aspects),
                        canonical_json(observed.allowed_processing_modes),
                        canonical_json(observed.lineage_urns),
                        observed.truth_label.value,
                    ),
                )
            return observed
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE taxi_governance SET source_version = ?, aspects_json = ?, "
                "modes_json = ?, lineage_json = ?, truth_label = ? "
                "WHERE target_identity = ? AND source_version = ?",
                (
                    current.source_version + 1,
                    canonical_json(aspects),
                    canonical_json(allowed_processing_modes),
                    canonical_json(tuple(lineage.get("downstream_urns", ()))),
                    truth_label.value,
                    target.identity,
                    current.source_version,
                ),
            )
            if connection.total_changes != 1:
                raise MonitoringConflict("DataHub governance changed before compare-and-set")
        replacement = self._read_local_snapshot(target)
        return replacement

    def publish_context_patch(self, manifest: PublicationManifest) -> None:
        parts: list[tuple[str, int, str, object, str]] = []
        parts.extend(
            ("entity", index, item.urn, item, item.entity_hash)
            for index, item in enumerate(manifest.entities)
        )
        parts.extend(
            ("membership", index, item.job_urn, item, item.membership_hash)
            for index, item in enumerate(manifest.memberships)
        )
        parts.extend(
            ("dataset_lineage", index, f"{item[0]}->{item[1]}", item, canonical_sha256(item))
            for index, item in enumerate(manifest.dataset_lineage)
        )
        parts.extend(
            ("field_lineage", index, f"{item.upstream_field_urn}->{item.downstream_field_urn}", item, item.lineage_hash)
            for index, item in enumerate(manifest.field_lineage)
        )
        parts.extend(
            ("document", index, item.document_urn, item, item.document_hash)
            for index, item in enumerate(manifest.documents)
        )
        header = {
            "manifest_id": manifest.manifest_id,
            "patch_hash": manifest.patch_hash,
            "repair_validation_hash": manifest.repair_validation_hash,
            "manifest_hash": manifest.manifest_hash,
        }
        parts.append(("header", 0, manifest.manifest_id, header, canonical_sha256(header)))
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for kind, position, identity, payload, payload_hash in parts:
                encoded = canonical_json(payload)
                prior = connection.execute(
                    "SELECT payload_json, payload_hash FROM taxi_publication_parts "
                    "WHERE manifest_id = ? AND kind = ? AND position = ?",
                    (manifest.manifest_id, kind, position),
                ).fetchone()
                if prior:
                    if prior["payload_json"] != encoded or prior["payload_hash"] != payload_hash:
                        raise MonitoringConflict("Publication identity reused with changed content")
                    continue
                connection.execute(
                    "INSERT INTO taxi_publication_parts VALUES (?, ?, ?, ?, ?, ?)",
                    (manifest.manifest_id, kind, position, identity, encoded, payload_hash),
                )
        self._publish_live_manifest(manifest)
        if self.server is not None:
            last_error: Exception | None = None
            for _ in range(40):
                try:
                    self._read_live_context_patch(manifest.manifest_id)
                    break
                except RuntimeError as exc:
                    last_error = exc
                    time.sleep(0.25)
            else:
                raise RuntimeError("Live DataHub did not converge to the exact manifest") from last_error

    @staticmethod
    def _dataset_identity(urn: str) -> tuple[str, str, str]:
        inner = urn.removeprefix("urn:li:dataset:(").removesuffix(")")
        platform_urn, name, env = inner.rsplit(",", 2)
        return platform_urn.rsplit(":", 1)[-1], name, env

    @staticmethod
    def _schema_field_identity(urn: str) -> tuple[str, str]:
        inner = urn.removeprefix("urn:li:schemaField:(").removesuffix(")")
        return inner.rsplit(",", 1)

    @staticmethod
    def _property_urn(name: str) -> str:
        return f"urn:li:structuredProperty:reglineage_probe_{name}"

    def _publish_property_definitions(self, manifest: PublicationManifest) -> None:
        from datahub.emitter.mcp import MetadataChangeProposalWrapper
        from datahub.emitter.rest_emitter import DatahubRestEmitter
        from datahub.metadata.schema_classes import StructuredPropertyDefinitionClass

        names = {
            name
            for item in manifest.entities
            for name, _ in (*item.quality_assertions, *item.structured_properties)
        }
        emitter = DatahubRestEmitter(gms_server=self.server, token=self.token)
        for name in sorted(names):
            emitter.emit(
                MetadataChangeProposalWrapper(
                    entityUrn=self._property_urn(name),
                    aspect=StructuredPropertyDefinitionClass(
                        qualifiedName=f"reglineage_probe_{name}",
                        displayName=f"RegLineage {name}",
                        description="RegLineage exact publication evidence.",
                        valueType="urn:li:dataType:datahub.string",
                        cardinality="SINGLE",
                        entityTypes=[
                            "urn:li:entityType:datahub.dataset",
                            "urn:li:entityType:datahub.dataFlow",
                            "urn:li:entityType:datahub.dataJob",
                        ],
                        immutable=False,
                    ),
                )
            )

    def _publish_live_manifest(self, manifest: PublicationManifest) -> None:
        client = self._client()
        if client is None:
            return
        from datahub.sdk.dataflow import DataFlow
        from datahub.sdk.datajob import DataJob
        from datahub.sdk.dataset import Dataset
        from datahub.sdk.document import Document

        self._publish_property_definitions(manifest)
        memberships = {item.job_urn: item for item in manifest.memberships}
        replay_entity = client.entities.get(TAXI_REPLAY_URN)
        governance_properties = (
            {
                key: value
                for key, value in self._custom_properties(
                    replay_entity, "datasetProperties"
                ).items()
                if key.startswith("reglineage_governance_")
                or key == "reglineage_allowed_processing_modes"
            }
            if replay_entity is not None
            else {}
        )
        field_hashes: dict[str, list[str]] = {}
        for item in manifest.field_lineage:
            downstream, _ = self._schema_field_identity(item.downstream_field_urn)
            field_hashes.setdefault(downstream, []).append(item.lineage_hash)
        flow_item = next(item for item in manifest.entities if item.urn == TAXI_FLOW_URN)
        flow = DataFlow(
            platform="duckdb",
            name="reglineage.nyc_taxi.replay_and_aggregate",
            env="PROD",
            display_name="NYC Taxi governed replay",
            custom_properties={},
            owners=list(flow_item.owners),
            domain=flow_item.domain,
            tags=list(flow_item.classifications),
            structured_properties={
                self._property_urn(name): [value]
                for name, value in (
                    *flow_item.quality_assertions,
                    *flow_item.structured_properties,
                )
            },
        )
        client.entities.upsert(flow)
        for item in manifest.entities:
            if item.entity_type != "DATASET":
                continue
            platform, name, env = self._dataset_identity(item.urn)
            client.entities.upsert(
                Dataset(
                    platform=platform,
                    name=name,
                    env=env,
                    display_name=item.name,
                    schema=[(name, native_type, "RegLineage governed taxi field") for name, native_type in item.schema_fields],
                    owners=list(item.owners),
                    domain=item.domain,
                    tags=list(item.classifications),
                    structured_properties={
                        self._property_urn(name): [value]
                        for name, value in (
                            *item.quality_assertions,
                            *item.structured_properties,
                        )
                    },
                    custom_properties=(
                        governance_properties if item.urn == TAXI_REPLAY_URN else {}
                    ),
                )
            )
        for item in manifest.entities:
            if item.entity_type != "DATA_JOB":
                continue
            membership = memberships[item.urn]
            job_name = item.urn.rsplit(",", 1)[-1].removesuffix(")")
            client.entities.upsert(
                DataJob(
                    name=job_name,
                    flow_urn=TAXI_FLOW_URN,
                    display_name=item.name,
                    inlets=list(membership.input_urns),
                    outlets=list(membership.output_urns),
                    custom_properties={},
                    owners=list(item.owners),
                    domain=item.domain,
                    tags=list(item.classifications),
                    structured_properties={
                        self._property_urn(name): [value]
                        for name, value in (
                            *item.quality_assertions,
                            *item.structured_properties,
                        )
                    },
                )
            )
        for upstream, downstream in manifest.dataset_lineage:
            client.lineage.add_lineage(upstream=upstream, downstream=downstream)
        columns: dict[str, list[object]] = {}
        for item in manifest.field_lineage:
            upstream_dataset, upstream_field = self._schema_field_identity(item.upstream_field_urn)
            downstream_dataset, downstream_field = self._schema_field_identity(item.downstream_field_urn)
            from datahub.metadata.schema_classes import FineGrainedLineageClass

            columns.setdefault(downstream_dataset, []).append(
                FineGrainedLineageClass(
                    upstreamType="FIELD_SET",
                    downstreamType="FIELD",
                    upstreams=[item.upstream_field_urn],
                    downstreams=[item.downstream_field_urn],
                    transformOperation=item.transformation,
                    confidenceScore=1.0,
                )
            )
        from datahub.emitter.mcp import MetadataChangeProposalWrapper
        from datahub.emitter.rest_emitter import DatahubRestEmitter
        from datahub.metadata.schema_classes import UpstreamLineageClass

        emitter = DatahubRestEmitter(gms_server=self.server, token=self.token)
        for downstream, fine in columns.items():
            entity = client.entities.get(downstream)
            native = self._aspect_object(entity, "upstreamLineage") if entity else {}
            native["fineGrainedLineages"] = [item.to_obj() for item in fine]
            emitter.emit(
                MetadataChangeProposalWrapper(
                    entityUrn=downstream,
                    aspect=UpstreamLineageClass.from_obj(native),
                )
            )
        for item in manifest.documents:
            client.entities.upsert(
                Document.create_document(
                    id=item.document_urn.removeprefix("urn:li:document:"),
                    title=item.title,
                    text=item.body_json,
                    status="PUBLISHED",
                    show_in_global_context=True,
                    subtype=item.context_kind,
                    related_assets=list(item.related_urns),
                    custom_properties={
                        **dict(item.custom_properties),
                        "reglineage_document_hash": item.document_hash,
                        "reglineage_manifest_id": manifest.manifest_id,
                        "reglineage_manifest_hash": manifest.manifest_hash,
                        "reglineage_patch_hash": manifest.patch_hash,
                        "reglineage_repair_validation_hash": manifest.repair_validation_hash,
                        "reglineage_show_in_global_context": "true",
                    },
                )
            )

    def _read_local_parts(self, manifest_id: str) -> dict[str, list[sqlite3.Row]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM taxi_publication_parts WHERE manifest_id = ? "
                "ORDER BY kind, position",
                (manifest_id,),
            ).fetchall()
        grouped: dict[str, list[sqlite3.Row]] = {}
        for row in rows:
            grouped.setdefault(row["kind"], []).append(row)
        return grouped

    @classmethod
    def _custom_properties(cls, entity: object, aspect_name: str) -> dict[str, str]:
        aspect = cls._aspect_object(entity, aspect_name)
        return {
            str(key): str(value)
            for key, value in (aspect.get("customProperties") or {}).items()
        }

    @classmethod
    def _structured_properties(cls, entity: object) -> dict[str, str]:
        aspect = cls._aspect_object(entity, "structuredProperties")
        observed: dict[str, str] = {}
        for item in aspect.get("properties", ()) or ():
            if not isinstance(item, dict) or not item.get("propertyUrn"):
                continue
            values = item.get("values") or []
            if len(values) != 1 or not isinstance(values[0], dict):
                raise RuntimeError("Published structured property is not single-valued")
            value = next(iter(values[0].values()), None)
            if value is None:
                raise RuntimeError("Published structured property has no value")
            observed[str(item["propertyUrn"])] = str(value)
        return observed

    @classmethod
    def _verify_entity_shape(cls, entity: object, expected: dict[str, object]) -> None:
        owners = {
            str(item.get("owner"))
            for item in cls._aspect_object(entity, "ownership").get("owners", ()) or ()
            if isinstance(item, dict) and item.get("owner")
        }
        domains = set(cls._aspect_object(entity, "domains").get("domains", ()) or ())
        tags = {
            str(item.get("tag"))
            for item in cls._aspect_object(entity, "globalTags").get("tags", ()) or ()
            if isinstance(item, dict) and item.get("tag")
        }
        if owners != set(expected["owners"]):
            raise RuntimeError("Published ownership differs from the manifest")
        if domains != {expected["domain"]}:
            raise RuntimeError("Published domain differs from the manifest")
        if tags != set(expected["classifications"]):
            raise RuntimeError("Published classifications differ from the manifest")
        expected_properties = {
            cls._property_urn(str(name)): str(value)
            for name, value in (
                *expected["quality_assertions"],
                *expected["structured_properties"],
            )
        }
        observed_properties = cls._structured_properties(entity)
        if any(observed_properties.get(key) != value for key, value in expected_properties.items()):
            raise RuntimeError("Published quality or structured properties differ from the manifest")
        if expected["entity_type"] == "DATASET":
            fields = cls._aspect_object(entity, "schemaMetadata").get("fields", ()) or ()
            actual_schema = tuple(
                (str(item.get("fieldPath")), str(item.get("nativeDataType")))
                for item in fields
                if isinstance(item, dict)
            )
            if actual_schema != tuple(tuple(item) for item in expected["schema_fields"]):
                raise RuntimeError("Published dataset schema differs from the manifest")

    @classmethod
    def _verify_membership(cls, entity: object, expected: dict[str, object]) -> None:
        aspect = cls._aspect_object(entity, "dataJobInputOutput")

        def urns(values: object) -> set[str]:
            result = set()
            for item in values if isinstance(values, list) else ():
                if isinstance(item, dict):
                    value = item.get("dataset") or item.get("urn")
                else:
                    value = item
                if value:
                    result.add(str(value))
            return result

        inputs = urns(aspect.get("inputDatasets") or aspect.get("inputs") or [])
        outputs = urns(aspect.get("outputDatasets") or aspect.get("outputs") or [])
        if inputs != set(expected["input_urns"]) or outputs != set(expected["output_urns"]):
            raise RuntimeError("Published DataJob inlets/outlets differ from the manifest")

    @classmethod
    def _verify_document(cls, entity: object, expected: dict[str, object]) -> dict[str, str]:
        info = cls._aspect_object(entity, "documentInfo")
        settings = cls._aspect_object(entity, "documentSettings")
        status = info.get("status")
        state = status.get("state") if isinstance(status, dict) else status
        properties = cls._custom_properties(entity, "documentInfo")
        if (
            state != "PUBLISHED"
            or settings.get("showInGlobalContext", True) is not True
            or properties.get("reglineage_show_in_global_context") != "true"
        ):
            raise RuntimeError("Context Document is not published and global")
        contents = info.get("contents") or {}
        related = {
            str(item.get("asset"))
            for item in info.get("relatedAssets", ()) or ()
            if isinstance(item, dict) and item.get("asset")
        }
        if (
            str(info.get("title")) != expected["title"]
            or str(contents.get("text") or "") != expected["body_json"]
            or related != set(expected["related_urns"])
        ):
            raise RuntimeError("Context Document body, title, or relations differ from the manifest")
        expected_custom = dict(expected["custom_properties"])
        if any(properties.get(str(key)) != str(value) for key, value in expected_custom.items()):
            raise RuntimeError("Context Document properties differ from the manifest")
        return properties

    @classmethod
    def _verify_field_lineage(cls, entity: object, expected: dict[str, object]) -> None:
        lines = cls._aspect_object(entity, "upstreamLineage").get("fineGrainedLineages", ()) or ()
        target = (
            expected["upstream_field_urn"],
            expected["downstream_field_urn"],
            expected["transformation"],
        )
        actual = {
            (str(upstream), str(downstream), str(item.get("transformOperation") or ""))
            for item in lines
            if isinstance(item, dict)
            for upstream in item.get("upstreams", ()) or ()
            for downstream in item.get("downstreams", ()) or ()
        }
        if target not in actual:
            raise RuntimeError("Published fine-grained field lineage mapping differs from the manifest")

    def _read_live_context_patch(self, manifest_id: str) -> dict[str, object]:
        client = self._client()
        if client is None:
            raise RuntimeError("Live DataHub is not configured")
        grouped = self._read_local_parts(manifest_id)
        if not grouped:
            raise KeyError(f"ContextPatch manifest not found: {manifest_id}")
        entities = []
        for row in grouped.get("entity", []):
            entity = client.entities.get(row["identity"])
            if entity is None:
                raise RuntimeError(f"Published entity missing: {row['identity']}")
            expected = json.loads(row["payload_json"])
            self._verify_entity_shape(entity, expected)
            entities.append((row["identity"], row["payload_hash"]))
        memberships = []
        for row in grouped.get("membership", []):
            entity = client.entities.get(row["identity"])
            if entity is None:
                raise RuntimeError("Published DataJob is missing")
            self._verify_membership(entity, json.loads(row["payload_json"]))
            memberships.append(row["payload_hash"])
        dataset_lineage = []
        for row in grouped.get("dataset_lineage", []):
            upstream, downstream = tuple(json.loads(row["payload_json"]))
            neighbors = client.lineage.get_lineage(source_urn=upstream, direction="downstream", max_hops=1)
            if downstream not in {str(item.urn) for item in neighbors}:
                raise RuntimeError("Published dataset/job lineage edge missing")
            dataset_lineage.append((upstream, downstream))
        field_lineage = []
        for row in grouped.get("field_lineage", []):
            payload = json.loads(row["payload_json"])
            downstream, _ = self._schema_field_identity(payload["downstream_field_urn"])
            entity = client.entities.get(downstream)
            if entity is None:
                raise RuntimeError("Published fine-grained lineage dataset is missing")
            self._verify_field_lineage(entity, payload)
            field_lineage.append(row["payload_hash"])
        documents = []
        header = None
        for row in grouped.get("document", []):
            entity = client.entities.get(row["identity"])
            if entity is None:
                raise RuntimeError("Published Context Document missing")
            properties = self._verify_document(entity, json.loads(row["payload_json"]))
            observed = properties.get("reglineage_document_hash")
            if observed is None:
                raise RuntimeError("Context Document hash missing")
            documents.append((row["identity"], observed))
            header = properties
        assert header is not None
        return {
            "manifest_id": header["reglineage_manifest_id"],
            "patch_hash": header["reglineage_patch_hash"],
            "repair_validation_hash": header["reglineage_repair_validation_hash"],
            "entities": tuple(entities),
            "memberships": tuple(memberships),
            "dataset_lineage": tuple(dataset_lineage),
            "field_lineage": tuple(field_lineage),
            "documents": tuple(documents),
            "manifest_hash": header["reglineage_manifest_hash"],
        }

    def read_context_patch(self, manifest_id: str) -> dict[str, object]:
        """Reconstruct only from a fresh durable read; no requested-value fallback."""

        if self.server is not None:
            return self._read_live_context_patch(manifest_id)

        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM taxi_publication_parts WHERE manifest_id = ? "
                "ORDER BY kind, position",
                (manifest_id,),
            ).fetchall()
        if not rows:
            raise KeyError(f"ContextPatch manifest not found: {manifest_id}")
        grouped: dict[str, list[sqlite3.Row]] = {}
        for row in rows:
            payload = json.loads(row["payload_json"])
            own_hash = next(
                (
                    name
                    for name in payload
                    if name.endswith("_hash") and payload[name] == row["payload_hash"]
                ),
                None,
            ) if isinstance(payload, dict) else None
            content = (
                {name: value for name, value in payload.items() if name != own_hash}
                if own_hash
                else payload
            )
            if canonical_sha256(content) != row["payload_hash"]:
                raise RuntimeError("Published DataHub part hash mismatch")
            grouped.setdefault(row["kind"], []).append(row)
        header = json.loads(grouped["header"][0]["payload_json"])
        documents = grouped.get("document", [])
        for row in documents:
            payload = json.loads(row["payload_json"])
            properties = dict(payload["custom_properties"])
            if properties.get("reglineage_patch_status") not in {None, "APPROVED"}:
                raise RuntimeError("Context Document publication status is not approved")
        return {
            "manifest_id": header["manifest_id"],
            "patch_hash": header["patch_hash"],
            "repair_validation_hash": header["repair_validation_hash"],
            "entities": tuple(
                (row["identity"], row["payload_hash"])
                for row in grouped.get("entity", [])
            ),
            "memberships": tuple(row["payload_hash"] for row in grouped.get("membership", [])),
            "dataset_lineage": tuple(
                tuple(json.loads(row["payload_json"]))
                for row in grouped.get("dataset_lineage", [])
            ),
            "field_lineage": tuple(row["payload_hash"] for row in grouped.get("field_lineage", [])),
            "documents": tuple(
                (row["identity"], row["payload_hash"])
                for row in documents
            ),
            "manifest_hash": header["manifest_hash"],
        }

    def publication_verified(self, manifest: PublicationManifest) -> bool:
        try:
            return canonical_sha256(self.read_context_patch(manifest.manifest_id)) == canonical_sha256(
                expected_readback(manifest)
            )
        except Exception:
            return False

    def authorize_publication_evidence(
        self,
        evidence: PublicationReadbackEvidence,
        manifest: PublicationManifest,
    ) -> None:
        if not self.publication_verified(manifest):
            raise RuntimeError("Cannot authorize evidence without exact fresh readback")
        if evidence.fresh_readback_hash != canonical_sha256(
            self.read_context_patch(manifest.manifest_id)
        ):
            raise RuntimeError("Publication evidence does not bind the fresh readback")
        with self._connect() as connection:
            prior = connection.execute(
                "SELECT payload_json, manifest_id FROM taxi_publication_evidence "
                "WHERE evidence_hash = ?",
                (evidence.evidence_hash,),
            ).fetchone()
            payload = canonical_json(evidence)
            if prior:
                if prior["payload_json"] != payload or prior["manifest_id"] != manifest.manifest_id:
                    raise MonitoringConflict("Publication evidence identity changed")
                return
            connection.execute(
                "INSERT INTO taxi_publication_evidence VALUES (?, ?, ?)",
                (evidence.evidence_hash, payload, manifest.manifest_id),
            )

    def verify_publication_evidence(self, evidence: PublicationReadbackEvidence) -> bool:
        try:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT payload_json, manifest_id FROM taxi_publication_evidence "
                    "WHERE evidence_hash = ?",
                    (evidence.evidence_hash,),
                ).fetchone()
            return bool(
                row
                and row["payload_json"] == canonical_json(evidence)
                and evidence.fresh_readback_hash
                == canonical_sha256(self.read_context_patch(row["manifest_id"]))
            )
        except Exception:
            return False
