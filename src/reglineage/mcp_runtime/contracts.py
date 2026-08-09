"""Typed, safe response contract implemented by RegLineage composition."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping, Protocol, runtime_checkable

from reglineage.runtime import TruthLabel

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class EvidenceStatement:
    label: TruthLabel
    statement: str

    def __post_init__(self) -> None:
        if not isinstance(self.label, TruthLabel):
            raise ValueError("Evidence label must use the North-Star vocabulary")
        if not self.statement.strip():
            raise ValueError("Evidence statement is required")


@dataclass(frozen=True, slots=True)
class GovernedResponse:
    """One uniform, metadata-only MCP response envelope."""

    state: str
    reason: str
    affected_capability: Mapping[str, object] | None
    exact_scope: Mapping[str, object]
    unaffected_alternatives: tuple[Mapping[str, object], ...]
    repair_proposal_id: str | None
    evidence_hashes: Mapping[str, str]
    datahub_urns: tuple[str, ...]
    valid_next_actions: tuple[str, ...]
    evidence: tuple[EvidenceStatement, ...]
    payload: Mapping[str, object]

    def __post_init__(self) -> None:
        if not self.state.strip() or not self.reason.strip():
            raise ValueError("Response state and reason are required")
        if not self.evidence:
            raise ValueError("At least one truth-labeled evidence statement is required")
        if any(not _SHA256.fullmatch(value) for value in self.evidence_hashes.values()):
            raise ValueError("Evidence hashes must be SHA-256 hex")
        if any(not urn.startswith("urn:li:") for urn in self.datahub_urns):
            raise ValueError("Only DataHub URNs may appear in datahub_urns")
        if any(not action.strip() for action in self.valid_next_actions):
            raise ValueError("Next actions must be non-empty")

    def as_dict(self) -> dict[str, object]:
        return {
            "state": self.state,
            "reason": self.reason,
            "affected_capability": dict(self.affected_capability or {}),
            "exact_scope": dict(self.exact_scope),
            "unaffected_alternatives": [dict(item) for item in self.unaffected_alternatives],
            "repair_proposal_id": self.repair_proposal_id,
            "evidence_hashes": dict(self.evidence_hashes),
            "datahub_urns": list(self.datahub_urns),
            "valid_next_actions": list(self.valid_next_actions),
            "evidence": [
                {"label": item.label.value, "statement": item.statement}
                for item in self.evidence
            ],
            "payload": dict(self.payload),
        }


class ToolDenied(PermissionError):
    """A safe, deterministic denial intended for an MCP client."""

    def __init__(self, reason: str, *, next_actions: tuple[str, ...] = ()) -> None:
        if not reason.isupper() or not reason.replace("_", "").isalnum():
            raise ValueError("Tool denial reason must be a stable upper-case code")
        super().__init__(reason)
        self.reason = reason
        self.next_actions = next_actions


@runtime_checkable
class TerminalBackend(Protocol):
    """Composition boundary; implementations retain all domain authority."""

    def system_status(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def discover_governed_context(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def list_registered_analyses(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def create_analysis_plan(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def request_plan_approval(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def plan_approval_status(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def analysis_status(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def capability_status(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def execute_registered_analysis(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def result_candidate_status(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def request_result_approval(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def result_approval_status(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def release_approved_result(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def list_change_events(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def propose_safe_repair(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def request_repair_approval(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def repair_status(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def submit_context_patch(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def patch_status(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def request_publication_approval(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
    def publication_verification(self, arguments: Mapping[str, object]) -> GovernedResponse: ...
