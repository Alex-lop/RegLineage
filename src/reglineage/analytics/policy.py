"""Deterministic, fail-closed policy evaluation for the Phase 2A slice."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from reglineage.analytics.models import (
    CAPABILITY_ORDER,
    AnalysisPlan,
    Capability,
    CapabilityDecision,
    DataUsePassport,
    FieldAccessDecision,
    FieldCapabilityGrant,
    JoinAccessDecision,
    PermissionCategory,
    ProcessingMode,
    PurposeContract,
    ReasonCode,
    RequestedField,
    RequestedJoin,
    UserPermissionState,
    with_canonical_hash,
)
from reglineage.analytics.policy_contract import ApplicablePolicyEvidence
from reglineage.datahub.analytics_gateway import AnalyticsMetadataGateway

POLICY_ENGINE_VERSION = "reglineage-analytics-policy-3"
MINIMUM_QUALITY_SCORE = 0.80
MAX_PROFILE_AGE = timedelta(days=7)
DEFAULT_MINIMUM_COHORT_SIZE = 20

# Classifications that must never reach a model, a narrative, or a publication.
_IDENTIFIER_CLASSIFICATIONS = frozenset(
    {"direct_identifier", "pseudonymous_identifier", "join_key"}
)
_PERMISSION_SIGNAL = "permission_signal"

# Ordered from most to least restrictive so a catalog grant can only tighten.
_RESTRICTION_RANK: dict[CapabilityDecision, int] = {
    CapabilityDecision.DENY: 0,
    CapabilityDecision.REQUIRE_CONSENT: 1,
    CapabilityDecision.REQUIRE_REVIEW: 2,
    CapabilityDecision.ALLOW_TRANSFORMED: 3,
    CapabilityDecision.ALLOW: 4,
}

# Used only to pick which allowed mode a field's catalog ceiling reflects.
_MODE_PERMISSIVENESS: dict[ProcessingMode, int] = {
    ProcessingMode.DENY: 0,
    ProcessingMode.REQUIRE_REVIEW: 1,
    ProcessingMode.REQUIRE_CONSENT: 2,
    ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY: 3,
    ProcessingMode.ALLOW_TOKENIZED: 4,
    ProcessingMode.ALLOW_AGGREGATED: 5,
    ProcessingMode.ALLOW_DERIVED: 6,
    ProcessingMode.ALLOW_RAW: 7,
}


@dataclass(frozen=True, slots=True)
class PolicyRejection:
    code: ReasonCode
    subject: str
    detail: str


@dataclass(frozen=True, slots=True)
class PolicyGateResult:
    plan: AnalysisPlan | None
    field_decisions: tuple[FieldAccessDecision, ...]
    join_decisions: tuple[JoinAccessDecision, ...]
    rejections: tuple[PolicyRejection, ...]

    @property
    def approved(self) -> bool:
        return self.plan is not None and not self.rejections


def _permission_allowed(
    state: UserPermissionState,
    category: PermissionCategory,
    purpose: str,
    data_category: str,
    evaluated_at: datetime,
) -> bool:
    return any(
        grant.category == category
        and grant.allowed
        and purpose in grant.purposes
        and (data_category in grant.data_categories or "*" in grant.data_categories)
        and grant.effective_at <= evaluated_at < grant.expires_at
        for grant in state.grants
    )


def _permission_expiries(
    state: UserPermissionState,
    required_categories: tuple[PermissionCategory, ...],
    purpose: str,
    data_category: str,
    evaluated_at: datetime,
) -> tuple[datetime, ...]:
    return tuple(
        grant.expires_at
        for grant in state.grants
        if grant.category in required_categories
        and grant.allowed
        and purpose in grant.purposes
        and (data_category in grant.data_categories or "*" in grant.data_categories)
        and grant.effective_at <= evaluated_at < grant.expires_at
    )


def _blocked_decision(mode: ProcessingMode) -> CapabilityDecision | None:
    """Map a blocking processing mode onto the equivalent capability decision."""
    if mode == ProcessingMode.DENY:
        return CapabilityDecision.DENY
    if mode == ProcessingMode.REQUIRE_CONSENT:
        return CapabilityDecision.REQUIRE_CONSENT
    if mode == ProcessingMode.REQUIRE_REVIEW:
        return CapabilityDecision.REQUIRE_REVIEW
    return None


def _catalog_ceiling(
    passport: DataUsePassport, capability: Capability
) -> CapabilityDecision | None:
    for name, value in passport.capability_grants:
        if name == capability.value:
            try:
                return CapabilityDecision(value)
            except ValueError:
                return CapabilityDecision.DENY
    return None


def _apply_ceiling(
    passport: DataUsePassport,
    capability: Capability,
    decision: CapabilityDecision,
    transformation: str | None,
    reasons: list[ReasonCode],
) -> tuple[CapabilityDecision, str | None]:
    """Let DataHub tighten a derived grant. It can never loosen one."""
    ceiling = _catalog_ceiling(passport, capability)
    if ceiling is None:
        return decision, transformation
    if _RESTRICTION_RANK[ceiling] >= _RESTRICTION_RANK[decision]:
        return decision, transformation
    reasons.append(ReasonCode.CAPABILITY_NOT_GRANTED_BY_CATALOG)
    if ceiling == CapabilityDecision.ALLOW_TRANSFORMED:
        return ceiling, transformation or "aggregate before release"
    return ceiling, None


def _classification_decision(
    capability: Capability,
    classifications: frozenset[str],
    mode: ProcessingMode,
    cohort_rule: str,
) -> tuple[CapabilityDecision, str | None, ReasonCode | None]:
    """Decide one capability from what the catalog says the field contains.

    Accessing a value, computing with it, showing it to a model, describing a
    subject with it, and publishing a derived result are five different
    permissions.  A tokenized email may cross the first two and none of the
    last three; a raw heart rate may compute but never leave the boundary.
    """

    is_identifier = bool(classifications & _IDENTIFIER_CLASSIFICATIONS)
    secure_only = mode == ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY

    if capability in (Capability.ACCESS, Capability.COMPUTE):
        # Inside the boundary sensitive values are usable; identifiers are
        # usable only in tokenized form.
        if is_identifier:
            return (
                CapabilityDecision.ALLOW_TRANSFORMED,
                "tokenize",
                ReasonCode.DIRECT_IDENTIFIER_TOKENIZATION_REQUIRED,
            )
        return (
            CapabilityDecision.ALLOW,
            None,
            ReasonCode.BIOMETRIC_SECURE_COMPUTE_ONLY if secure_only else None,
        )
    if is_identifier:
        return (
            CapabilityDecision.DENY,
            None,
            ReasonCode.MODEL_CONTEXT_DENIED_DIRECT_IDENTIFIER,
        )
    if _PERMISSION_SIGNAL in classifications:
        return (
            CapabilityDecision.DENY,
            None,
            ReasonCode.PUBLISH_DENIED_PERMISSION_SIGNAL
            if capability == Capability.PUBLISH
            else ReasonCode.CAPABILITY_NOT_GRANTED_BY_CATALOG,
        )
    if secure_only:
        return CapabilityDecision.DENY, None, ReasonCode.MODEL_CONTEXT_DENIED_BIOMETRIC
    if mode == ProcessingMode.ALLOW_RAW:
        return CapabilityDecision.ALLOW, None, None
    return (
        CapabilityDecision.ALLOW_TRANSFORMED,
        cohort_rule,
        ReasonCode.DESCRIBE_REQUIRES_COHORT_AGGREGATION,
    )


def _cohort_rule(minimum_cohort_size: int) -> str:
    return f"aggregate to cohorts of at least {minimum_cohort_size} before release"


def _preferred_mode(passport: DataUsePassport) -> ProcessingMode:
    """The least restrictive mode the catalog allows for this field."""
    ranked = sorted(
        passport.allowed_processing_modes,
        key=lambda item: _MODE_PERMISSIVENESS.get(item, -1),
        reverse=True,
    )
    return ranked[0] if ranked else ProcessingMode.DENY


def catalog_capability_ceiling(
    passport: DataUsePassport,
    *,
    minimum_cohort_size: int = DEFAULT_MINIMUM_COHORT_SIZE,
) -> tuple[tuple[str, str], ...]:
    """The capability ceiling implied by a field's catalog classifications.

    RegLineage writes this onto the DataHub schema field so each grant is
    visible and editable in the catalog instead of buried in code.
    """

    classifications = frozenset(passport.classifications)
    mode = _preferred_mode(passport)
    rule = _cohort_rule(minimum_cohort_size)
    return tuple(
        (
            capability.value,
            _classification_decision(capability, classifications, mode, rule)[0].value,
        )
        for capability in CAPABILITY_ORDER
    )


def _capability_grants(
    passport: DataUsePassport,
    mode: ProcessingMode,
    base_reasons: tuple[ReasonCode, ...],
    access_transformation: str | None,
    minimum_cohort_size: int,
) -> tuple[FieldCapabilityGrant, ...]:
    """Decide all five capabilities for one field, then let the catalog tighten."""

    classifications = frozenset(passport.classifications)
    blocked = _blocked_decision(mode)
    rule = _cohort_rule(minimum_cohort_size)

    grants: list[FieldCapabilityGrant] = []
    for capability in CAPABILITY_ORDER:
        reasons: list[ReasonCode] = list(base_reasons)
        if blocked is not None:
            decision, transformation = blocked, None
        else:
            decision, transformation, reason = _classification_decision(
                capability, classifications, mode, rule
            )
            if reason is not None:
                reasons.append(reason)
            if (
                capability == Capability.ACCESS
                and decision == CapabilityDecision.ALLOW_TRANSFORMED
                and access_transformation
            ):
                transformation = access_transformation

        decision, transformation = _apply_ceiling(
            passport, capability, decision, transformation, reasons
        )
        grants.append(
            with_canonical_hash(
                FieldCapabilityGrant,
                capability=capability,
                decision=decision,
                reason_codes=tuple(dict.fromkeys(reasons)),
                required_transformation=transformation,
            )
        )
    return tuple(grants)


def _field_decision(
    purpose: PurposeContract,
    permission: UserPermissionState,
    passport: DataUsePassport,
    request: RequestedField,
    evaluated_at: datetime,
    minimum_cohort_size: int = DEFAULT_MINIMUM_COHORT_SIZE,
) -> FieldAccessDecision:
    reasons: list[ReasonCode] = []
    mode = passport.allowed_processing_modes[0]
    transformation = request.requested_transformation

    if (
        purpose.approved_purpose in passport.prohibited_purposes
        or purpose.approved_purpose not in passport.permitted_purposes
    ):
        mode = ProcessingMode.DENY
        reasons.append(ReasonCode.PURPOSE_NOT_ALLOWED)
    else:
        reasons.append(ReasonCode.PURPOSE_ALLOWED)

    if passport.data_category not in purpose.requested_data_categories and (
        passport.data_category != "identifier"
    ):
        mode = ProcessingMode.DENY
        reasons.append(ReasonCode.CATEGORY_NOT_REQUESTED)
    if purpose.jurisdiction not in passport.jurisdictions:
        mode = ProcessingMode.DENY
        reasons.append(ReasonCode.JURISDICTION_NOT_SUPPORTED)
    if passport.retention_expires_at <= evaluated_at:
        mode = ProcessingMode.DENY
        reasons.append(ReasonCode.RETENTION_EXPIRED)
    if passport.quality_score < MINIMUM_QUALITY_SCORE:
        mode = ProcessingMode.DENY
        reasons.append(ReasonCode.QUALITY_BELOW_THRESHOLD)
    if any(name == "datasetProfile" for name, _ in passport.aspect_fingerprints) and (
        passport.freshness_observed_at > evaluated_at
        or evaluated_at - passport.freshness_observed_at > MAX_PROFILE_AGE
    ):
        mode = ProcessingMode.DENY
        reasons.append(ReasonCode.PROFILE_STALE)

    missing_permission = any(
        not _permission_allowed(
            permission,
            required,
            purpose.approved_purpose,
            passport.data_category,
            evaluated_at,
        )
        for required in passport.required_permissions
    )
    if missing_permission:
        mode = ProcessingMode.REQUIRE_CONSENT
        reasons.append(ReasonCode.CONSENT_MISSING)

    if "direct_identifier" in passport.classifications:
        if ProcessingMode.ALLOW_TOKENIZED not in passport.allowed_processing_modes:
            mode = ProcessingMode.DENY
            reasons.append(ReasonCode.PROCESSING_MODE_NOT_ALLOWED)
        elif mode not in {ProcessingMode.DENY, ProcessingMode.REQUIRE_CONSENT}:
            mode = ProcessingMode.ALLOW_TOKENIZED
            transformation = "tokenize"
            reasons.append(ReasonCode.DIRECT_IDENTIFIER_TOKENIZATION_REQUIRED)
    if "biometric" in passport.classifications and (
        mode not in {ProcessingMode.DENY, ProcessingMode.REQUIRE_CONSENT}
    ):
        if (
            ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY
            in passport.allowed_processing_modes
        ):
            mode = ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY
            reasons.append(ReasonCode.BIOMETRIC_SECURE_COMPUTE_ONLY)
    if passport.required_reviewers:
        reasons.append(ReasonCode.OWNER_REVIEW_REQUIRED)

    ordered_reasons = tuple(dict.fromkeys(reasons))
    return with_canonical_hash(
        FieldAccessDecision,
        decision_id=f"field:{request.identity}",
        purpose_hash=purpose.purpose_hash,
        passport_snapshot_hash=passport.metadata_snapshot_hash,
        permission_snapshot_hash=permission.permission_hash,
        asset_urn=request.asset_urn,
        field_path=request.field_path,
        mode=mode,
        capabilities=_capability_grants(
            passport, mode, ordered_reasons, transformation, minimum_cohort_size
        ),
        reason_codes=ordered_reasons,
        required_transformation=transformation,
        decision_engine_version=POLICY_ENGINE_VERSION,
        expires_at=min(
            purpose.expires_at,
            passport.retention_expires_at,
            *_permission_expiries(
                permission,
                passport.required_permissions,
                purpose.approved_purpose,
                passport.data_category,
                evaluated_at,
            ),
        ),
    )


def _join_decision(
    purpose: PurposeContract,
    permission: UserPermissionState,
    join: RequestedJoin,
    left: DataUsePassport,
    right: DataUsePassport,
    evaluated_at: datetime,
) -> JoinAccessDecision:
    right_identity = f"{right.asset_urn}#{right.field_path}"
    left_identity = f"{left.asset_urn}#{left.field_path}"
    authorized = (
        right_identity in left.allowed_join_targets
        and left_identity in right.allowed_join_targets
    )
    reasons: list[ReasonCode] = []
    restrictions: list[str] = []
    mode = ProcessingMode.ALLOW_TOKENIZED

    if not authorized:
        mode = ProcessingMode.DENY
        reasons.append(ReasonCode.JOIN_NOT_AUTHORIZED)
    elif not join.identity_resolution:
        mode = ProcessingMode.DENY
        reasons.append(ReasonCode.CROSS_PURPOSE_JOIN)
    else:
        reasons.extend(
            (ReasonCode.JOIN_ALLOWED, ReasonCode.JOIN_KEY_TOKENIZATION_REQUIRED)
        )
        restrictions.extend(
            ("tokenize both join keys before linkage", "do not project join keys")
        )

    if any(
        not _permission_allowed(
            permission,
            required,
            purpose.approved_purpose,
            passport.data_category,
            evaluated_at,
        )
        for passport in (left, right)
        for required in passport.required_permissions
    ):
        mode = ProcessingMode.REQUIRE_CONSENT
        reasons.append(ReasonCode.CONSENT_MISSING)

    return with_canonical_hash(
        JoinAccessDecision,
        decision_id=f"join:{join.join_id}",
        purpose_hash=purpose.purpose_hash,
        permission_snapshot_hash=permission.permission_hash,
        join=join,
        left_passport_hash=left.metadata_snapshot_hash,
        right_passport_hash=right.metadata_snapshot_hash,
        mode=mode,
        reason_codes=tuple(dict.fromkeys(reasons)),
        processing_restrictions=tuple(restrictions),
        decision_engine_version=POLICY_ENGINE_VERSION,
        expires_at=min(
            purpose.expires_at,
            left.retention_expires_at,
            right.retention_expires_at,
            *(
                expiry
                for passport in (left, right)
                for expiry in _permission_expiries(
                    permission,
                    passport.required_permissions,
                    purpose.approved_purpose,
                    passport.data_category,
                    evaluated_at,
                )
            ),
        ),
    )


def evaluate_policy(
    *,
    purpose: PurposeContract,
    permission_state: UserPermissionState,
    requested_fields: tuple[RequestedField, ...],
    requested_joins: tuple[RequestedJoin, ...],
    metadata: AnalyticsMetadataGateway,
    policy_evidence: ApplicablePolicyEvidence | None = None,
    evaluated_at: datetime | None = None,
) -> PolicyGateResult:
    """Evaluate requested use and return an immutable plan or structured rejection."""

    now = evaluated_at or datetime.now(timezone.utc)
    if policy_evidence is None:
        # Low-level evaluator compatibility for focused decision tests. Application
        # callers must cross AnalyticsWorkflowService with an explicit resolution.
        from reglineage.analytics.fixtures import build_policy_resolution

        policy_evidence = build_policy_resolution(now=now).evidence
        if policy_evidence is None:
            raise ValueError("Fixture policy evidence did not resolve")
    requested_identities = {item.identity for item in requested_fields}
    if not requested_identities.issubset(policy_evidence.allowed_fields):
        return PolicyGateResult(
            None,
            (),
            (),
            (
                PolicyRejection(
                    ReasonCode.POLICY_FIELD_DENIED,
                    policy_evidence.policy_document_urn,
                    "Applicable policy evidence does not authorize every requested field",
                ),
            ),
        )
    if (
        purpose.approved_purpose not in policy_evidence.authorized_purposes
        or purpose.jurisdiction != policy_evidence.jurisdiction
        or now < policy_evidence.effective_at
        or now >= policy_evidence.expires_at
    ):
        return PolicyGateResult(
            None,
            (),
            (),
            (
                PolicyRejection(
                    ReasonCode.POLICY_SCOPE_MISMATCH,
                    policy_evidence.policy_document_urn,
                    "Applicable policy evidence does not authorize this request",
                ),
            ),
        )
    minimum_cohort_size = policy_evidence.minimum_cohort_size
    if not metadata.capabilities().supports_policy_gate:
        return PolicyGateResult(
            None,
            (),
            (),
            (
                PolicyRejection(
                    ReasonCode.METADATA_MISSING,
                    "metadata_gateway",
                    "Required field-governance capabilities are unavailable",
                ),
            ),
        )
    if purpose.expires_at <= now:
        return PolicyGateResult(
            None,
            (),
            (),
            (
                PolicyRejection(
                    ReasonCode.RETENTION_EXPIRED,
                    purpose.purpose_id,
                    "Purpose Contract has expired",
                ),
            ),
        )
    if purpose.jurisdiction != permission_state.jurisdiction:
        return PolicyGateResult(
            None,
            (),
            (),
            (
                PolicyRejection(
                    ReasonCode.JURISDICTION_NOT_SUPPORTED,
                    permission_state.permission_state_id,
                    "Permission state jurisdiction does not match the purpose",
                ),
            ),
        )

    field_decisions: list[FieldAccessDecision] = []
    rejections: list[PolicyRejection] = []
    passports: dict[tuple[str, str], DataUsePassport] = {}
    for request in requested_fields:
        passport = metadata.get_field_passport(request.asset_urn, request.field_path)
        if passport is None:
            rejections.append(
                PolicyRejection(
                    ReasonCode.METADATA_MISSING,
                    request.identity,
                    "No field-level Data Use Passport is available",
                )
            )
            continue
        passports[(request.asset_urn, request.field_path)] = passport
        decision = _field_decision(
            purpose,
            permission_state,
            passport,
            request,
            now,
            minimum_cohort_size,
        )
        field_decisions.append(decision)
        if decision.mode in {ProcessingMode.DENY, ProcessingMode.REQUIRE_CONSENT}:
            code = (
                ReasonCode.CONSENT_MISSING
                if decision.mode == ProcessingMode.REQUIRE_CONSENT
                else decision.reason_codes[-1]
            )
            rejections.append(
                PolicyRejection(code, request.identity, "Field request is blocked")
            )

    join_decisions: list[JoinAccessDecision] = []
    for join in requested_joins:
        left = metadata.get_field_passport(join.left_asset_urn, join.left_key)
        right = metadata.get_field_passport(join.right_asset_urn, join.right_key)
        if left is None or right is None:
            rejections.append(
                PolicyRejection(
                    ReasonCode.JOIN_METADATA_MISSING,
                    join.join_id,
                    "Join-key governance metadata is missing",
                )
            )
            continue
        passports[(left.asset_urn, left.field_path)] = left
        passports[(right.asset_urn, right.field_path)] = right
        decision = _join_decision(purpose, permission_state, join, left, right, now)
        join_decisions.append(decision)
        if decision.mode in {ProcessingMode.DENY, ProcessingMode.REQUIRE_CONSENT}:
            rejections.append(
                PolicyRejection(
                    decision.reason_codes[-1],
                    join.join_id,
                    "Join request is blocked",
                )
            )

    if rejections:
        return PolicyGateResult(
            None,
            tuple(field_decisions),
            tuple(join_decisions),
            tuple(rejections),
        )

    required_reviewers = set(policy_evidence.plan_review.allowed_principal_urns)
    result_reviewers = set(policy_evidence.result_review.allowed_principal_urns)
    transformations: set[str] = set()
    secure_inputs: set[str] = set()
    for request, decision in zip(requested_fields, field_decisions, strict=True):
        passport = passports[(request.asset_urn, request.field_path)]
        required_reviewers.update(passport.required_reviewers)
        result_reviewers.update(passport.required_reviewers)
        if decision.required_transformation:
            transformations.add(
                f"{request.identity}:{decision.required_transformation}"
            )
        if decision.mode == ProcessingMode.ALLOW_SECURE_COMPUTE_ONLY:
            secure_inputs.add(request.identity)
    for decision in join_decisions:
        transformations.update(
            f"{decision.join.join_id}:{item}"
            for item in decision.processing_restrictions
        )

    plan = with_canonical_hash(
        AnalysisPlan,
        plan_id=f"plan:{purpose.purpose_id}:v{purpose.version}",
        version=1,
        purpose_contract=purpose,
        policy_evidence=policy_evidence,
        permission_snapshot_hash=permission_state.permission_hash,
        approved_datasets=tuple(sorted(policy_evidence.covered_dataset_urns)),
        field_decisions=tuple(field_decisions),
        join_decisions=tuple(join_decisions),
        required_transformations=tuple(sorted(transformations)),
        secure_compute_only_inputs=tuple(sorted(secure_inputs)),
        model_visible_outputs=(
            "week_2_abandonment_rate_by_approved_cohort",
            "cohort_level_product_recommendations",
        ),
        expected_aggregate_outputs=("week_2_abandonment_cohorts",),
        approved_grouping_dimensions=(
            "plan_difficulty",
            "workout_frequency_band",
            "subscription_tier",
            "recovery_trend_band",
        ),
        approved_aggregate_metrics=(
            "cohort_size",
            "abandonment_count",
            "week_2_abandonment_rate",
        ),
        approved_output_schema=(
            "plan_difficulty",
            "workout_frequency_band",
            "subscription_tier",
            "recovery_trend_band",
            "cohort_size",
            "abandonment_count",
            "week_2_abandonment_rate",
        ),
        prohibited_outputs=purpose.prohibited_outputs,
        minimum_cohort_size=minimum_cohort_size,
        metadata_snapshot_hashes=tuple(
            sorted(
                {decision.passport_snapshot_hash for decision in field_decisions}
                | {
                    value
                    for decision in join_decisions
                    for value in (
                        decision.left_passport_hash,
                        decision.right_passport_hash,
                    )
                }
            )
        ),
        required_reviewers=tuple(sorted(required_reviewers)),
        result_reviewers=tuple(sorted(result_reviewers)),
        created_at=now,
        expires_at=min(
            purpose.expires_at,
            policy_evidence.expires_at,
            *(decision.expires_at for decision in field_decisions),
            *(decision.expires_at for decision in join_decisions),
        ),
    )
    return PolicyGateResult(plan, tuple(field_decisions), tuple(join_decisions), ())
