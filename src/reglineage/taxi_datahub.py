"""Strict durable DataHub-shaped adapter for the integrated taxi slice."""

from __future__ import annotations

import json
import sqlite3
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
            },
            related_assets=(value.target.dataset_urn,),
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
        client = self._client()
        if client is not None:
            document = client.entities.get("urn:li:document:reglineage_probe_nyc_taxi_governance")
            if document is None:
                raise KeyError("Live DataHub taxi governance document is missing")
            info = self._aspect_object(document, "documentInfo")
            settings = self._aspect_object(document, "documentSettings")
            status = info.get("status")
            state = status.get("state") if isinstance(status, dict) else status
            if state != "PUBLISHED" or settings.get("showInGlobalContext") is not True:
                raise RuntimeError("Live taxi governance document is not published and global")
            contents = info.get("contents") or {}
            body = json.loads(str(contents.get("text") or info.get("text") or ""))
            aspects = tuple(
                AspectSnapshot(
                    name=item["name"],
                    payload_json=item["payload_json"],
                    fingerprint=item["fingerprint"],
                )
                for item in body["aspects"]
            )
            return hashed(
                GovernanceSnapshot,
                target=target,
                source_version=int(body["source_version"]),
                aspects=aspects,
                allowed_processing_modes=tuple(body["allowed_processing_modes"]),
                lineage_urns=tuple(body["lineage_urns"]),
                observed_at=datetime.now(timezone.utc),
                truth_label=TruthLabel(body["truth_label"]),
            )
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
                    TruthLabel.INJECTED.value,
                    target.identity,
                    current.source_version,
                ),
            )
            if connection.total_changes != 1:
                raise MonitoringConflict("DataHub governance changed before compare-and-set")
        replacement = self._read_local_snapshot(target)
        self._write_live_snapshot(replacement)
        return self.read_governance_snapshot(target)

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

    @staticmethod
    def _dataset_identity(urn: str) -> tuple[str, str, str]:
        inner = urn.removeprefix("urn:li:dataset:(").removesuffix(")")
        platform_urn, name, env = inner.rsplit(",", 2)
        return platform_urn.rsplit(":", 1)[-1], name, env

    @staticmethod
    def _schema_field_identity(urn: str) -> tuple[str, str]:
        inner = urn.removeprefix("urn:li:schemaField:(").removesuffix(")")
        return inner.rsplit(",", 1)

    def _publish_live_manifest(self, manifest: PublicationManifest) -> None:
        client = self._client()
        if client is None:
            return
        from datahub.sdk.dataflow import DataFlow
        from datahub.sdk.datajob import DataJob
        from datahub.sdk.dataset import Dataset
        from datahub.sdk.document import Document

        memberships = {item.job_urn: item for item in manifest.memberships}
        field_hashes: dict[str, list[str]] = {}
        for item in manifest.field_lineage:
            downstream, _ = self._schema_field_identity(item.downstream_field_urn)
            field_hashes.setdefault(downstream, []).append(item.lineage_hash)
        flow = DataFlow(
            platform="duckdb",
            name="reglineage.nyc_taxi.replay_and_aggregate",
            env="PROD",
            display_name="NYC Taxi governed replay",
            custom_properties={
                "reglineage_entity_hash": next(
                    item.entity_hash for item in manifest.entities if item.urn == TAXI_FLOW_URN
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
                    custom_properties={
                        "reglineage_entity_hash": item.entity_hash,
                        "reglineage_quality_hash": canonical_sha256(item.quality_assertions),
                        "reglineage_field_lineage_hashes": ",".join(field_hashes.get(item.urn, ())),
                    },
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
                    custom_properties={
                        "reglineage_entity_hash": item.entity_hash,
                        "reglineage_membership_hash": membership.membership_hash,
                    },
                )
            )
        for upstream, downstream in manifest.dataset_lineage:
            client.lineage.add_lineage(upstream=upstream, downstream=downstream)
        columns: dict[tuple[str, str], dict[str, list[str]]] = {}
        for item in manifest.field_lineage:
            upstream_dataset, upstream_field = self._schema_field_identity(item.upstream_field_urn)
            downstream_dataset, downstream_field = self._schema_field_identity(item.downstream_field_urn)
            mapping = columns.setdefault((upstream_dataset, downstream_dataset), {})
            mapping.setdefault(downstream_field, []).append(upstream_field)
        for (upstream, downstream), mapping in columns.items():
            client.lineage.add_lineage(
                upstream=upstream,
                downstream=downstream,
                column_lineage=mapping,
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
            aspect = {
                "DATASET": "datasetProperties",
                "DATA_FLOW": "dataFlowInfo",
                "DATA_JOB": "dataJobInfo",
            }[json.loads(row["payload_json"])["entity_type"]]
            observed = self._custom_properties(entity, aspect).get("reglineage_entity_hash")
            if observed is None:
                raise RuntimeError("Published entity hash missing")
            entities.append((row["identity"], observed))
        memberships = []
        for row in grouped.get("membership", []):
            entity = client.entities.get(row["identity"])
            observed = self._custom_properties(entity, "dataJobInfo").get("reglineage_membership_hash")
            if observed is None:
                raise RuntimeError("Published Job membership hash missing")
            memberships.append(observed)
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
            observed = self._custom_properties(entity, "datasetProperties").get(
                "reglineage_field_lineage_hashes", ""
            ).split(",")
            if row["payload_hash"] not in observed:
                raise RuntimeError("Published fine-grained field lineage hash missing")
            if not self._aspect_object(entity, "upstreamLineage").get("fineGrainedLineages"):
                raise RuntimeError("Published fine-grained field lineage aspect missing")
            field_lineage.append(row["payload_hash"])
        documents = []
        header = None
        for row in grouped.get("document", []):
            entity = client.entities.get(row["identity"])
            if entity is None:
                raise RuntimeError("Published Context Document missing")
            info = self._aspect_object(entity, "documentInfo")
            settings = self._aspect_object(entity, "documentSettings")
            status = info.get("status")
            state = status.get("state") if isinstance(status, dict) else status
            if state != "PUBLISHED" or settings.get("showInGlobalContext") is not True:
                raise RuntimeError("Context Document is not published and global")
            properties = self._custom_properties(entity, "documentInfo")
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
