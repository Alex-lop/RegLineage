"""Fixed DataHub control repair and approved-correction publication boundaries."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, Mapping, Protocol, runtime_checkable

from reglineage.analytics.fixtures import (
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    COHORT_OUTPUT_URN,
    CUSTOMER_PROFILES_URN,
    INPUT_URNS,
    build_passports,
)
from reglineage.analytics.models import CAPABILITY_ORDER, Capability, ProcessingMode
from reglineage.analytics.output_schema import (
    OUTPUT_SCHEMA_NAMES,
    OUTPUT_SCHEMA_TYPES,
    build_field_lineage,
    field_lineage_summary,
)
from reglineage.analytics.policy import catalog_capability_ceiling
from reglineage.canonical import canonical_sha256, sha256_text
from reglineage.config import Settings
from reglineage.datahub.analytics_gateway import (
    AnalyticsMetadataGateway,
    InMemoryAnalyticsMetadataGateway,
    SDKAnalyticsMetadataGateway,
)
from reglineage.datahub.analytics_publisher import (
    ANALYTICS_DOMAIN_URN,
    ANALYTICS_OWNER_URN,
    ANALYTICS_SYNTHETIC_TAG_URN,
    InMemoryAnalyticsPublisher,
    SDKAnalyticsPublisher,
)
from reglineage.datahub.publisher import IdempotencyConflictError
from reglineage.runtime.models import (
    CorrectionPublicationReceipt,
    GovernanceSnapshot,
    RepairApplication,
    ScopedCapability,
    with_runtime_hash,
)

if TYPE_CHECKING:
    from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
REGISTERED_TEMPLATE_ID = "fitness_week_2_abandonment"
REGISTERED_FIELD_PATH = "email"
REGISTERED_TARGET = f"{CUSTOMER_PROFILES_URN}#{REGISTERED_FIELD_PATH}"
_TARGET = (CUSTOMER_PROFILES_URN, REGISTERED_FIELD_PATH)
_REGISTERED_MODES = (ProcessingMode.ALLOW_TOKENIZED,)
_DENIED_MODES = (ProcessingMode.DENY,)
_RELATED_ASSETS = (
    *INPUT_URNS,
    ANALYTICS_FLOW_URN,
    ANALYTICS_JOB_URN,
    COHORT_OUTPUT_URN,
)
_LINEAGE = (
    *((urn, ANALYTICS_JOB_URN) for urn in INPUT_URNS),
    (ANALYTICS_JOB_URN, COHORT_OUTPUT_URN),
)
_TITLE = "Approved RegLineage correction"


class RepairBoundaryError(RuntimeError):
    """The fixed repair could not prove its precondition or postcondition."""


class CorrectionPublicationError(RuntimeError):
    """The correction Document or registered analytics graph failed readback."""


def _digest(value: str, name: str) -> None:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError(f"{name} must be SHA-256 hex")


def _registered_passport():
    return next(
        passport
        for passport in build_passports()
        if (passport.asset_urn, passport.field_path) == _TARGET
    )


def registered_policy_properties_hash(
    modes: tuple[ProcessingMode, ...] = _REGISTERED_MODES,
) -> str:
    """Hash the exact policyProperties shape normalized by the live gateway."""

    passport = _registered_passport()
    return canonical_sha256(
        {
            "data_category": passport.data_category,
            "source_system": passport.source_system,
            "sensitivity": passport.sensitivity,
            "provenance": passport.provenance,
            "permitted_purposes": passport.permitted_purposes,
            "prohibited_purposes": passport.prohibited_purposes,
            "allowed_processing_modes": tuple(item.value for item in modes),
            "required_permissions": tuple(
                item.value for item in passport.required_permissions
            ),
            "jurisdictions": passport.jurisdictions,
            "retention_expires_at": passport.retention_expires_at,
            "required_reviewers": passport.required_reviewers,
            "allowed_join_targets": passport.allowed_join_targets,
            # Overrides change only the processing mode; the registered catalog
            # capability assignments remain the fixed values emitted by the seeder.
            "capability_grants": catalog_capability_ceiling(passport),
        }
    )


REGISTERED_DENY_POLICY_PROPERTIES_HASH = registered_policy_properties_hash(
    _DENIED_MODES
)
REGISTERED_ALLOW_POLICY_PROPERTIES_HASH = registered_policy_properties_hash()


def _passport_policy_hash(passport: object, *, fixture: bool = False) -> str:
    if fixture:
        return registered_policy_properties_hash(
            tuple(getattr(passport, "allowed_processing_modes"))
        )
    values = dict(getattr(passport, "aspect_fingerprints", ()))
    digest = values.get("policyProperties")
    if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
        raise RepairBoundaryError("Registered policyProperties are not readable")
    return digest


def _snapshot(
    approved: GovernanceSnapshot,
    state: "_ControlState",
    observed_at: datetime,
) -> GovernanceSnapshot:
    metadata = dict(approved.metadata_snapshot_hashes)
    if REGISTERED_TARGET not in metadata:
        raise RepairBoundaryError("Approved snapshot lacks the registered target")
    metadata[REGISTERED_TARGET] = state.metadata_hash
    identity = canonical_sha256(
        (
            approved.analysis_id,
            state.policy_hash,
            state.metadata_hash,
            state.property_mode,
            tuple(item.value for item in state.modes),
            observed_at,
        )
    )
    return with_runtime_hash(
        GovernanceSnapshot,
        snapshot_id=f"governance:{identity[:16]}",
        analysis_id=approved.analysis_id,
        policy_evidence_hash=approved.policy_evidence_hash,
        policy_resolution_set_fingerprint=(
            approved.policy_resolution_set_fingerprint
        ),
        metadata_snapshot_hashes=tuple(sorted(metadata.items())),
        source_snapshot_hashes=approved.source_snapshot_hashes,
        target=REGISTERED_TARGET,
        policy_properties_hash=state.policy_hash,
        field_property_mode=state.property_mode,
        control_value=tuple(item.value for item in state.modes),
        observed_at=observed_at,
    )


@runtime_checkable
class RegisteredRepairControl(Protocol):
    def read(
        self,
        *,
        target: str,
        observed_at: datetime,
    ) -> GovernanceSnapshot: ...

    def restore(
        self,
        *,
        target: str,
        expected_policy_properties_hash: str,
        replacement_value: tuple[str, ...],
        observed_at: datetime,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class _ControlState:
    modes: tuple[ProcessingMode, ...]
    policy_hash: str
    metadata_hash: str
    property_mode: str


class _FixedRegisteredRepairControl:
    def __init__(self, approved: GovernanceSnapshot) -> None:
        if (
            approved.target != REGISTERED_TARGET
            or approved.policy_properties_hash
            != REGISTERED_ALLOW_POLICY_PROPERTIES_HASH
            or approved.control_value != tuple(item.value for item in _REGISTERED_MODES)
        ):
            raise RepairBoundaryError("Approved snapshot is not the registered control")
        self._approved = approved

    def read(
        self, *, target: str, observed_at: datetime
    ) -> GovernanceSnapshot:
        _fixed_target(target)
        return _snapshot(self._approved, self._read_control(), observed_at)

    def restore(
        self,
        *,
        target: str,
        expected_policy_properties_hash: str,
        replacement_value: tuple[str, ...],
        observed_at: datetime,
    ) -> None:
        _fixed_target(target)
        _digest(
            expected_policy_properties_hash,
            "expected_policy_properties_hash",
        )
        if replacement_value != tuple(item.value for item in _REGISTERED_MODES):
            raise RepairBoundaryError("Repair value is not the registered control")
        before = self._read_control()
        _validate_before(before, expected_policy_properties_hash)
        if before.property_mode != self._approved.field_property_mode:
            raise RepairBoundaryError("Registered field property mode changed")
        immediate = self._read_control()
        _validate_before(immediate, expected_policy_properties_hash)
        if immediate != before:
            raise RepairBoundaryError("Registered control changed before mutation")
        self._write_registered_control()
        after = self._fresh_after()
        _validate_after(after, before)
        if after.metadata_hash != dict(self._approved.metadata_snapshot_hashes)[
            REGISTERED_TARGET
        ]:
            raise RepairBoundaryError("Registered control metadata did not restore")
        # Constructing the fresh snapshot also proves the approved target remains
        # present in the immutable metadata evidence set.
        _snapshot(self._approved, after, observed_at)

    def _fresh_after(self) -> _ControlState:
        return self._read_control()

    def _read_control(self) -> _ControlState:
        raise NotImplementedError

    def _write_registered_control(self) -> None:
        raise NotImplementedError


class InMemoryRegisteredRepairControl(_FixedRegisteredRepairControl):
    """Deterministic fake with the same fixed compare-before-write behavior."""

    def __init__(
        self,
        approved: GovernanceSnapshot,
        current: GovernanceSnapshot,
        *,
        metadata: InMemoryAnalyticsMetadataGateway | None = None,
    ) -> None:
        super().__init__(approved)
        if (
            current.analysis_id != approved.analysis_id
            or current.target != REGISTERED_TARGET
            or current.control_value != tuple(item.value for item in _DENIED_MODES)
            or current.field_property_mode != approved.field_property_mode
        ):
            raise RepairBoundaryError("Current snapshot is not the registered denial")
        current_metadata = dict(current.metadata_snapshot_hashes)
        if REGISTERED_TARGET not in current_metadata:
            raise RepairBoundaryError("Current snapshot lacks the registered target")
        self._state = _ControlState(
            _DENIED_MODES,
            current.policy_properties_hash,
            current_metadata[REGISTERED_TARGET],
            current.field_property_mode,
        )
        self._metadata = metadata
        if metadata is not None and self._read_control() != self._state:
            raise RepairBoundaryError(
                "Current snapshot does not match the fixture control"
            )
        self.mutation_targets: list[tuple[str, str]] = []

    def _read_control(self) -> _ControlState:
        if self._metadata is not None:
            passport = self._metadata.get_field_passport(*_TARGET)
            if passport is None:
                raise RepairBoundaryError("Registered control is not readable")
            return _ControlState(
                tuple(passport.allowed_processing_modes),
                _passport_policy_hash(passport, fixture=True),
                passport.metadata_snapshot_hash,
                self._metadata.capabilities().field_property_mode,
            )
        return self._state

    def _write_registered_control(self) -> None:
        self.mutation_targets.append(_TARGET)
        if self._metadata is not None:
            self._metadata.reset_demo_governance(*_TARGET)
            return
        approved_metadata = dict(self._approved.metadata_snapshot_hashes)
        self._state = replace(
            self._state,
            modes=_REGISTERED_MODES,
            policy_hash=REGISTERED_ALLOW_POLICY_PROPERTIES_HASH,
            metadata_hash=approved_metadata[REGISTERED_TARGET],
        )


class SDKRegisteredRepairControl(_FixedRegisteredRepairControl):
    """Restore only the registered field through the pinned SDK seeder primitive."""

    def __init__(
        self,
        settings: Settings,
        approved: GovernanceSnapshot,
        *,
        metadata: AnalyticsMetadataGateway | None = None,
        seeder: SDKAnalyticsDataHubSeeder | None = None,
        read_attempts: int = 12,
        read_delay_seconds: float = 0.5,
    ) -> None:
        _guard_sdk_mutation(settings)
        super().__init__(approved)
        self._metadata = metadata or SDKAnalyticsMetadataGateway(
            settings.datahub_gms_url, settings.datahub_gms_token
        )
        if seeder is None:
            from reglineage.datahub.analytics_seed import SDKAnalyticsDataHubSeeder

            seeder = SDKAnalyticsDataHubSeeder(
                settings.datahub_gms_url, settings.datahub_gms_token
            )
        self._seeder = seeder
        self._read_attempts = read_attempts
        self._read_delay_seconds = read_delay_seconds

    def _read_control(self) -> _ControlState:
        try:
            passport = self._metadata.get_field_passport(*_TARGET)
            mode = self._metadata.capabilities().field_property_mode
        except Exception:
            raise RepairBoundaryError("Registered control read failed") from None
        if passport is None:
            raise RepairBoundaryError("Registered control is not readable")
        if not mode or mode == "unavailable":
            raise RepairBoundaryError("Registered field property mode is unavailable")
        return _ControlState(
            tuple(passport.allowed_processing_modes),
            _passport_policy_hash(passport),
            passport.metadata_snapshot_hash,
            mode,
        )

    def _write_registered_control(self) -> None:
        try:
            self._seeder._emit_field_property_assignments(  # noqa: SLF001
                (_registered_passport(),), {_TARGET: _REGISTERED_MODES}
            )
        except Exception:
            raise RepairBoundaryError("Registered control mutation failed") from None

    def _fresh_after(self) -> _ControlState:
        last: _ControlState | None = None
        for attempt in range(self._read_attempts):
            try:
                last = self._read_control()
            except RepairBoundaryError:
                last = None
            if last is not None and (
                last.modes == _REGISTERED_MODES
                and last.policy_hash == REGISTERED_ALLOW_POLICY_PROPERTIES_HASH
            ):
                break
            if attempt + 1 < self._read_attempts:
                time.sleep(self._read_delay_seconds)
        if last is None:
            raise RepairBoundaryError("Registered control post-read failed")
        return last


def _fixed_target(target: str) -> None:
    if target != REGISTERED_TARGET:
        raise RepairBoundaryError("Repair target is not registered")


def _validate_before(state: _ControlState, expected_hash: str) -> None:
    if (
        expected_hash != REGISTERED_DENY_POLICY_PROPERTIES_HASH
        or state.modes != _DENIED_MODES
        or state.policy_hash != expected_hash
    ):
        raise RepairBoundaryError("Registered control precondition changed")


def _validate_after(
    state: _ControlState, before: _ControlState
) -> None:
    if state.property_mode != before.property_mode:
        raise RepairBoundaryError("Registered field property mode changed")
    approved_hash = REGISTERED_ALLOW_POLICY_PROPERTIES_HASH
    if state.modes != _REGISTERED_MODES or state.policy_hash != approved_hash:
        raise RepairBoundaryError("Registered control postcondition failed")


def _guard_sdk_mutation(settings: Settings) -> None:
    if not settings.live_datahub:
        raise RepairBoundaryError("DataHub mode must be live")
    if not settings.loopback_gms:
        raise RepairBoundaryError("DataHub GMS must be loopback")
    if not settings.live_demo_mutations_enabled:
        raise RepairBoundaryError("Explicit live mutation enablement is required")


@runtime_checkable
class CorrectionGraphReader(Protocol):
    def read_published_graph(self, document_urn: str) -> dict[str, object]: ...


@runtime_checkable
class CorrectionPublisher(Protocol):
    def correction_payload_hash(
        self,
        application: RepairApplication,
        capability: ScopedCapability,
        governance: GovernanceSnapshot,
        *,
        published_at: datetime,
    ) -> str: ...

    def publish_correction(
        self,
        application: RepairApplication,
        capability: ScopedCapability,
        governance: GovernanceSnapshot,
        *,
        idempotency_key: str,
        published_at: datetime,
    ) -> CorrectionPublicationReceipt: ...

    def verify_for_inheritance(
        self, receipt: CorrectionPublicationReceipt
    ) -> str: ...


class _CorrectionPublisher:
    def __init__(
        self,
        graph: CorrectionGraphReader,
        *,
        evidence_label: str,
        read_attempts: int = 1,
        read_delay_seconds: float = 0.0,
    ) -> None:
        self._graph = graph
        self._evidence_label = evidence_label
        self._read_attempts = read_attempts
        self._read_delay_seconds = read_delay_seconds
        self._idempotency: dict[
            str, tuple[str, CorrectionPublicationReceipt]
        ] = {}

    def correction_payload_hash(
        self,
        application: RepairApplication,
        capability: ScopedCapability,
        governance: GovernanceSnapshot,
        *,
        published_at: datetime,
    ) -> str:
        return canonical_sha256(
            _correction_payload(
                application,
                capability,
                governance,
                self._evidence_label,
                published_at,
            )
        )

    def publish_correction(
        self,
        application: RepairApplication,
        capability: ScopedCapability,
        governance: GovernanceSnapshot,
        *,
        idempotency_key: str,
        published_at: datetime,
    ) -> CorrectionPublicationReceipt:
        if not isinstance(idempotency_key, str) or not _IDEMPOTENCY_KEY.fullmatch(
            idempotency_key
        ):
            raise ValueError("idempotency_key must be an opaque safe token")
        existing = self._idempotency.get(idempotency_key)
        validation_time = (
            published_at if existing is None else existing[1].published_at
        )
        payload = _correction_payload(
            application,
            capability,
            governance,
            self._evidence_label,
            validation_time,
        )
        payload_hash = canonical_sha256(payload)
        if existing is not None:
            previous_hash, receipt = existing
            if previous_hash != payload_hash:
                raise IdempotencyConflictError(
                    "Idempotency key reused with changed correction content"
                )
            fingerprint = self.verify_for_inheritance(receipt)
            if fingerprint != receipt.read_back_fingerprint:
                raise CorrectionPublicationError(
                    "Correction readback changed before duplicate publication"
                )
            return _receipt(
                analysis_id=receipt.analysis_id,
                application_hash=receipt.application_hash,
                capability_hash=receipt.capability_hash,
                idempotency_key=receipt.idempotency_key,
                payload_hash=receipt.payload_hash,
                document_urn=receipt.document_urn,
                document_content_hash=receipt.document_content_hash,
                verified_lineage_edges=receipt.verified_lineage_edges,
                read_back_fingerprint=receipt.read_back_fingerprint,
                verified=True,
                was_duplicate=True,
                published_at=receipt.published_at,
            )

        document_id = canonical_sha256((payload_hash, idempotency_key))
        document_urn = (
            "urn:li:document:reglineage_probe_approved_correction_"
            f"{document_id}"
        )
        text = _document_text(payload)
        custom = _document_anchors(payload, payload_hash, text, published_at)
        self._write_document(document_urn, text, custom)
        read_back = self._read_verified(
            document_urn,
            expected_text=text,
            expected_anchors=custom,
        )
        lineage = tuple(read_back["lineage"])  # type: ignore[arg-type]
        fingerprint = canonical_sha256(read_back)
        receipt = _receipt(
            analysis_id=capability.analysis_id,
            application_hash=application.application_hash,
            capability_hash=capability.capability_hash,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            document_urn=document_urn,
            document_content_hash=sha256_text(text),
            verified_lineage_edges=tuple(sorted(lineage)),
            read_back_fingerprint=fingerprint,
            verified=True,
            was_duplicate=False,
            published_at=published_at,
        )
        self._idempotency[idempotency_key] = (payload_hash, receipt)
        return receipt

    def verify_for_inheritance(
        self, receipt: CorrectionPublicationReceipt
    ) -> str:
        anchors = {
            "reglineage_context_kind": "APPROVED_CORRECTION",
            "reglineage_approval_status": "APPROVED",
            "application_hash": receipt.application_hash,
            "capability_hash": receipt.capability_hash,
            "payload_hash": receipt.payload_hash,
            "reglineage_artifact_hash": receipt.document_content_hash,
            "reglineage_effective_at": receipt.published_at.isoformat(),
            "reglineage_output_class": "AGGREGATE_ONLY",
        }
        read_back = self._read_verified(
            receipt.document_urn,
            expected_content_hash=receipt.document_content_hash,
            expected_anchors=anchors,
        )
        return canonical_sha256(read_back)

    def _read_verified(
        self,
        document_urn: str,
        *,
        expected_anchors: Mapping[str, str],
        expected_text: str | None = None,
        expected_content_hash: str | None = None,
    ) -> dict[str, object]:
        last_error: Exception | None = None
        for attempt in range(self._read_attempts):
            try:
                read_back = self._graph.read_published_graph(document_urn)
                _verify_read_back(
                    read_back,
                    expected_anchors=expected_anchors,
                    expected_text=expected_text,
                    expected_content_hash=expected_content_hash,
                )
                return read_back
            except (KeyError, RuntimeError, ValueError) as exc:
                last_error = exc
                if attempt + 1 < self._read_attempts:
                    time.sleep(self._read_delay_seconds)
        raise CorrectionPublicationError(
            "Correction DataHub readback failed"
        ) from last_error

    def _write_document(
        self, document_urn: str, text: str, custom: dict[str, str]
    ) -> None:
        raise NotImplementedError


class InMemoryCorrectionPublisher(_CorrectionPublisher):
    """Correction Document fake backed by the existing in-memory analytics graph."""

    def __init__(self, graph: InMemoryAnalyticsPublisher) -> None:
        super().__init__(graph, evidence_label="SYNTHETIC")
        self._memory_graph = graph

    def _write_document(
        self, document_urn: str, text: str, custom: dict[str, str]
    ) -> None:
        document: dict[str, object] = {
            "type": "document",
            "title": _TITLE,
            "text": text,
            "status": "PUBLISHED",
            "show_in_global_context": True,
            "related_asset_urns": _RELATED_ASSETS,
            "custom_properties": dict(custom),
        }
        self._memory_graph.documents[document_urn] = document
        self._memory_graph.entities[document_urn] = document


class SDKCorrectionPublisher(_CorrectionPublisher):
    """Write one fixed Document and verify the existing graph through SDK reads."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: Any | None = None,
        graph: CorrectionGraphReader | None = None,
    ) -> None:
        if not settings.live_datahub:
            raise CorrectionPublicationError("DataHub mode must be live")
        if client is None:
            from datahub.sdk import DataHubClient

            client = DataHubClient(
                server=settings.datahub_gms_url,
                token=settings.datahub_gms_token,
            )
            client.test_connection()
        graph = graph or SDKAnalyticsPublisher(
            settings.datahub_gms_url,
            settings.datahub_gms_token,
            client=client,
        )
        super().__init__(
            graph,
            evidence_label="DATAHUB_SDK_POINT_IN_TIME",
            read_attempts=12,
            read_delay_seconds=0.5,
        )
        self._client = client

    def _write_document(
        self, document_urn: str, text: str, custom: dict[str, str]
    ) -> None:
        from datahub.sdk.document import Document

        document = Document.create_document(
            id=document_urn.removeprefix("urn:li:document:"),
            title=_TITLE,
            text=text,
            status="PUBLISHED",
            show_in_global_context=True,
            subtype="APPROVED_CORRECTION",
            related_assets=list(_RELATED_ASSETS),
            owners=[ANALYTICS_OWNER_URN],
            domain=ANALYTICS_DOMAIN_URN,
            tags=[ANALYTICS_SYNTHETIC_TAG_URN],
            custom_properties=custom,
        )
        try:
            self._client.entities.upsert(document)
        except Exception:
            raise CorrectionPublicationError(
                "Correction Context Document write failed"
            ) from None


def _correction_payload(
    application: RepairApplication,
    capability: ScopedCapability,
    governance: GovernanceSnapshot,
    evidence_label: str,
    published_at: datetime,
) -> dict[str, str]:
    if published_at.tzinfo is None or published_at.utcoffset() is None:
        raise ValueError("published_at must be timezone-aware")
    if not evidence_label.strip():
        raise ValueError("evidence label is required")
    if not application.verified:
        raise CorrectionPublicationError("Only a successful repair may be published")
    if (
        application.target != REGISTERED_TARGET
        or application.expected_before_policy_properties_hash
        != REGISTERED_DENY_POLICY_PROPERTIES_HASH
        or application.expected_after_policy_properties_hash
        != REGISTERED_ALLOW_POLICY_PROPERTIES_HASH
    ):
        raise CorrectionPublicationError("Repair target is not registered")
    if application.expected_after_policy_properties_hash != (
        governance.policy_properties_hash
    ):
        raise CorrectionPublicationError("Repair postcondition is not current")
    if governance.target != REGISTERED_TARGET or governance.control_value != tuple(
        item.value for item in _REGISTERED_MODES
    ):
        raise CorrectionPublicationError("Governance is not the registered control")
    if capability.template_id != REGISTERED_TEMPLATE_ID:
        raise CorrectionPublicationError("Capability template is not registered")
    if (
        capability.session_id != application.replacement_session_id
        or capability.analysis_id != application.replacement_analysis_id
        or capability.plan_hash != application.replacement_plan_hash
    ):
        raise CorrectionPublicationError("Correction is not replacement-bound")
    if (
        capability.analysis_id != governance.analysis_id
        or capability.governance_snapshot_hash != governance.snapshot_hash
    ):
        raise CorrectionPublicationError(
            "Scoped capability is not bound to fresh corrected governance"
        )
    if capability.predecessor_capability_hash is None:
        raise CorrectionPublicationError("Replacement capability lacks a predecessor")
    if not (
        application.applied_at
        <= governance.observed_at
        <= capability.issued_at
        <= published_at
    ):
        raise CorrectionPublicationError("Correction boundary timestamps are invalid")
    if capability.expires_at <= published_at:
        raise CorrectionPublicationError("Scoped capability has expired")
    if not all(
        (
            capability.manifest_hash,
            capability.attestation_hash,
            capability.result_approval_hash,
        )
    ):
        raise CorrectionPublicationError(
            "Correction publication requires the independent result gate"
        )
    if tuple(scope.operation for scope in capability.scopes) != CAPABILITY_ORDER:
        raise CorrectionPublicationError("Scoped capability operation set changed")
    if not capability.scope(Capability.PUBLISH).allowed_fields:
        raise CorrectionPublicationError("Scoped capability cannot publish")
    return {
        "context_kind": "APPROVED_CORRECTION",
        "application_hash": application.application_hash,
        "capability_hash": capability.capability_hash,
        "governance_snapshot_hash": governance.snapshot_hash,
        "policy_properties_hash": governance.policy_properties_hash,
        "plan_hash": capability.plan_hash,
        "plan_approval_hash": capability.plan_approval_hash,
        "manifest_hash": str(capability.manifest_hash),
        "attestation_hash": str(capability.attestation_hash),
        "result_approval_hash": str(capability.result_approval_hash),
        "evidence_label": evidence_label,
        "output_class": "AGGREGATE_ONLY",
    }


def _document_text(payload: Mapping[str, str]) -> str:
    return (
        "# Approved RegLineage correction\n\n"
        "A human-approved fixed repair restored the registered governance control. "
        "This Context Document binds the verified repair, governed capability, and "
        "point-in-time DataHub graph readback. It is not legal advice, a compliance "
        "determination, authenticated identity proof, or current source-data proof.\n\n"
        f"- Evidence label: {payload['evidence_label']}\n"
        f"- Application hash: {payload['application_hash']}\n"
        f"- Capability hash: {payload['capability_hash']}\n"
        f"- Governance snapshot hash: {payload['governance_snapshot_hash']}\n"
    )


def _document_anchors(
    payload: Mapping[str, str],
    payload_hash: str,
    text: str,
    published_at: datetime,
) -> dict[str, str]:
    return {
        "reglineage_context_kind": "APPROVED_CORRECTION",
        "reglineage_approval_status": "APPROVED",
        "application_hash": payload["application_hash"],
        "capability_hash": payload["capability_hash"],
        "governance_snapshot_hash": payload["governance_snapshot_hash"],
        "policy_properties_hash": payload["policy_properties_hash"],
        "plan_hash": payload["plan_hash"],
        "plan_approval_hash": payload["plan_approval_hash"],
        "manifest_hash": payload["manifest_hash"],
        "attestation_hash": payload["attestation_hash"],
        "result_approval_hash": payload["result_approval_hash"],
        "payload_hash": payload_hash,
        "evidence_label": payload["evidence_label"],
        "reglineage_artifact_hash": sha256_text(text),
        "reglineage_effective_at": published_at.isoformat(),
        "reglineage_output_class": "AGGREGATE_ONLY",
    }


def _verify_read_back(
    read_back: Mapping[str, object],
    *,
    expected_anchors: Mapping[str, str],
    expected_text: str | None,
    expected_content_hash: str | None,
) -> None:
    if read_back.get("dataflow_urn") != ANALYTICS_FLOW_URN:
        raise RuntimeError("Registered DataFlow is missing")
    if read_back.get("datajob_urn") != ANALYTICS_JOB_URN:
        raise RuntimeError("Registered DataJob is missing")
    if read_back.get("output_dataset_urn") != COHORT_OUTPUT_URN:
        raise RuntimeError("Registered output Dataset is missing")
    document = read_back.get("document")
    if not isinstance(document, Mapping):
        raise RuntimeError("Correction Context Document is missing")
    text = document.get("text")
    if not isinstance(text, str):
        raise RuntimeError("Correction Context Document text is missing")
    if expected_text is not None and text != expected_text:
        raise RuntimeError("Correction Context Document content changed")
    if expected_content_hash is not None and sha256_text(text) != expected_content_hash:
        raise RuntimeError("Correction Context Document content hash changed")
    if document.get("title") != _TITLE or document.get("status") != "PUBLISHED":
        raise RuntimeError("Correction Context Document is not published")
    if document.get("show_in_global_context") is not True:
        raise RuntimeError("Correction Context Document is not globally visible")
    if tuple(sorted(document.get("related_asset_urns", ()))) != tuple(
        sorted(_RELATED_ASSETS)
    ):
        raise RuntimeError("Correction Context Document related assets changed")
    anchors = document.get("custom_properties")
    if not isinstance(anchors, Mapping) or any(
        anchors.get(name) != value for name, value in expected_anchors.items()
    ):
        raise RuntimeError("Correction Context Document anchors changed")
    if tuple(read_back.get("output_schema", ())) != OUTPUT_SCHEMA_NAMES:
        raise RuntimeError("Registered output schema names changed")
    if tuple(read_back.get("output_schema_types", ())) != OUTPUT_SCHEMA_TYPES:
        raise RuntimeError("Registered output schema types changed")
    if tuple(sorted(read_back.get("lineage", ()))) != tuple(sorted(_LINEAGE)):
        raise RuntimeError("Registered five-edge process lineage changed")
    if tuple(sorted(read_back.get("job_inlets", ()))) != tuple(sorted(INPUT_URNS)):
        raise RuntimeError("Registered DataJob inlets changed")
    if tuple(read_back.get("job_outlets", ())) != (COHORT_OUTPUT_URN,):
        raise RuntimeError("Registered DataJob outlet changed")
    if canonical_sha256(read_back.get("field_lineage", ())) != canonical_sha256(
        field_lineage_summary(build_field_lineage())
    ):
        raise RuntimeError("Registered fine-grained lineage changed")


def _receipt(**values: object) -> CorrectionPublicationReceipt:
    identity = canonical_sha256(
        (
            values["application_hash"],
            values["capability_hash"],
            values["idempotency_key"],
            values["payload_hash"],
            values["document_content_hash"],
        )
    )
    return with_runtime_hash(
        CorrectionPublicationReceipt,
        receipt_id=f"correction-receipt:{identity[:16]}",
        **values,
    )


__all__ = [
    "CorrectionPublicationError",
    "CorrectionGraphReader",
    "CorrectionPublisher",
    "InMemoryCorrectionPublisher",
    "InMemoryRegisteredRepairControl",
    "REGISTERED_ALLOW_POLICY_PROPERTIES_HASH",
    "REGISTERED_DENY_POLICY_PROPERTIES_HASH",
    "REGISTERED_TARGET",
    "RegisteredRepairControl",
    "RepairBoundaryError",
    "SDKCorrectionPublisher",
    "SDKRegisteredRepairControl",
    "registered_policy_properties_hash",
]
