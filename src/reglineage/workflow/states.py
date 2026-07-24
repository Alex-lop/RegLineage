"""Enforced analysis lifecycle transitions."""

from __future__ import annotations

from reglineage.models.workflow import AnalysisState


ALLOWED_TRANSITIONS: dict[AnalysisState, frozenset[AnalysisState]] = {
    AnalysisState.DRAFT: frozenset(
        {
            AnalysisState.VALIDATION_FAILED,
            AnalysisState.MACHINE_VALIDATED,
        }
    ),
    AnalysisState.VALIDATION_FAILED: frozenset(
        {
            AnalysisState.RETRYING,
            AnalysisState.ESCALATED,
            AnalysisState.REJECTED,
        }
    ),
    AnalysisState.RETRYING: frozenset(
        {
            AnalysisState.MACHINE_VALIDATED,
            AnalysisState.VALIDATION_FAILED,
            AnalysisState.ESCALATED,
        }
    ),
    AnalysisState.MACHINE_VALIDATED: frozenset(
        {
            AnalysisState.AWAITING_HUMAN_REVIEW,
        }
    ),
    AnalysisState.AWAITING_HUMAN_REVIEW: frozenset(
        {
            AnalysisState.APPROVED,
            AnalysisState.REJECTED,
            AnalysisState.ESCALATED,
        }
    ),
    AnalysisState.APPROVED: frozenset(
        {
            AnalysisState.PUBLISHING,
            AnalysisState.APPROVAL_INVALIDATED,
        }
    ),
    AnalysisState.PUBLISHING: frozenset(
        {
            AnalysisState.PUBLISHED,
            AnalysisState.PUBLICATION_FAILED,
        }
    ),
    AnalysisState.PUBLISHED: frozenset(),
    AnalysisState.ESCALATED: frozenset(),
    AnalysisState.REJECTED: frozenset(),
    AnalysisState.APPROVAL_INVALIDATED: frozenset(
        {
            AnalysisState.DRAFT,
            AnalysisState.ESCALATED,
        }
    ),
    AnalysisState.PUBLICATION_FAILED: frozenset(
        {
            AnalysisState.APPROVED,
            AnalysisState.ESCALATED,
        }
    ),
}


class InvalidStateTransition(ValueError):
    """Raised when a lifecycle transition is not permitted."""


def assert_transition(current: AnalysisState, target: AnalysisState) -> None:
    allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise InvalidStateTransition(
            f"Invalid analysis state transition: {current.value} → {target.value}"
        )
