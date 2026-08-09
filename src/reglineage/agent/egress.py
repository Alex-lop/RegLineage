"""Runtime enforcement of the MODEL_CONTEXT and DESCRIBE capabilities.

Prompt text cannot keep a value out of a context window; only code can.  Every
payload that leaves the governed boundary -- toward a language model or toward
the browser -- is screened here against the capability grants of the approved
plan.  A violation blocks the payload.  Nothing is silently redacted, because a
redacted payload would hide the fact that an unauthorized value was assembled
in the first place.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from reglineage.analytics.models import (
    AnalysisPlan,
    Capability,
    CapabilityDecision,
    ProcessingMode,
    ReasonCode,
)

# Shapes that are raw identifiers whichever field produced them.
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[A-Za-z]{2,}")
_IDENTITY_TOKEN = re.compile(r"hmac-sha256:[0-9a-f]{64}")
_SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
_PHONE = re.compile(
    r"(?<!\w)(?:\+?1[ .-]?)?(?:\([2-9]\d{2}\)|[2-9]\d{2})"
    r"[ .-]\d{3}[ .-]\d{4}(?!\w)"
)

# Governance vocabulary may name a denied field without carrying its value.
_GOVERNANCE_TOKENS: frozenset[str] = frozenset(
    {item.value for item in CapabilityDecision}
    | {item.value for item in ProcessingMode}
    | {item.value for item in ReasonCode}
    | {item.value for item in Capability}
)

RAW_IDENTIFIER = "RAW_IDENTIFIER_NOT_RELEASABLE"
IDENTITY_TOKEN = "IDENTITY_TOKEN_NOT_RELEASABLE"
DENIED_FIELD_VALUE = "FIELD_VALUE_NOT_RELEASABLE"
FORBIDDEN_VALUE = "SOURCE_VALUE_NOT_RELEASABLE"


class EgressViolation(RuntimeError):
    """A payload would carry a value the approved plan does not release."""

    def __init__(self, reason: str, path: str, detail: str) -> None:
        super().__init__(f"{reason} at {path}: {detail}")
        self.reason = reason
        self.path = path


@dataclass(frozen=True, slots=True)
class EgressBoundary:
    """The field values one capability permits to cross one boundary."""

    capability: Capability
    denied_field_paths: frozenset[str]
    permitted_field_paths: frozenset[str]
    forbidden_values: frozenset[str] = frozenset()

    @classmethod
    def for_plan(
        cls,
        plan: AnalysisPlan,
        capability: Capability,
        *,
        forbidden_values: Iterable[object] = (),
    ) -> "EgressBoundary":
        denied: set[str] = set()
        permitted: set[str] = set()
        for decision in plan.field_decisions:
            target = permitted if decision.permits(capability) else denied
            target.add(decision.field_path)
        # A name shared by several assets stays denied unless every asset grants
        # it, so an ambiguous field cannot leak on a technicality.
        return cls(
            capability=capability,
            denied_field_paths=frozenset(denied),
            permitted_field_paths=frozenset(permitted - denied),
            forbidden_values=frozenset(
                str(item) for item in forbidden_values if item is not None
            ),
        )

    @classmethod
    def closed(cls, capability: Capability) -> "EgressBoundary":
        """A boundary with no plan behind it. Only shape rules apply."""
        return cls(capability, frozenset(), frozenset())

    def denies(self, field_path: str) -> bool:
        return field_path in self.denied_field_paths


def _carries_data(value: Any) -> bool:
    """True when a value looks like measured data rather than governance text."""
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return True
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or stripped in _GOVERNANCE_TOKENS:
            return False
        # A field decision legitimately names the field it denies.
        return not stripped.isupper()
    return False


def screen(payload: Any, boundary: EgressBoundary, *, where: str = "payload") -> Any:
    """Raise if any value in ``payload`` may not cross ``boundary``.

    Returns the payload unchanged so call sites can wrap an expression.
    """

    _walk(payload, boundary, where)
    return payload


def _walk(value: Any, boundary: EgressBoundary, path: str) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            child = f"{path}.{key}"
            if isinstance(key, str) and boundary.denies(key) and _carries_data(item):
                raise EgressViolation(
                    DENIED_FIELD_VALUE,
                    child,
                    (
                        f"{key} has no {boundary.capability.value} grant in the "
                        "approved plan"
                    ),
                )
            _walk(item, boundary, child)
        return
    if isinstance(value, (str, bytes)):
        _screen_scalar(value, boundary, path)
        return
    if isinstance(value, Sequence):
        for index, item in enumerate(value):
            _walk(item, boundary, f"{path}[{index}]")
        return
    _screen_scalar(value, boundary, path)


def _screen_scalar(value: Any, boundary: EgressBoundary, path: str) -> None:
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    elif isinstance(value, str):
        text = value
    else:
        text = "" if value is None or isinstance(value, bool) else str(value)
    if not text:
        return
    if _EMAIL.search(text) or _SSN.search(text) or _PHONE.search(text):
        raise EgressViolation(RAW_IDENTIFIER, path, "a direct identifier was assembled")
    if _IDENTITY_TOKEN.search(text):
        raise EgressViolation(
            IDENTITY_TOKEN, path, "a pseudonymous join key was assembled"
        )
    for forbidden in boundary.forbidden_values:
        if forbidden and forbidden in text:
            raise EgressViolation(
                FORBIDDEN_VALUE, path, "a raw source value was assembled"
            )
