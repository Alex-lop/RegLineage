"""Validation of claimed paths against recorded DataHub lineage."""

from __future__ import annotations

from dataclasses import dataclass

from reglineage.datahub.gateway import DataHubGateway
from reglineage.models import LineagePath


@dataclass(frozen=True, slots=True)
class GraphPathValidationResult:
    passed: bool
    coverage: str
    failure_codes: tuple[str, ...]
    checked_edges: tuple[tuple[str, str], ...]


def _edge_pairs(path: LineagePath) -> tuple[tuple[str, str], ...]:
    return tuple(
        (edge.upstream_urn, edge.downstream_urn) for edge in path.ordered_edges
    )


def validate_graph_path(
    claimed: LineagePath,
    gateway: DataHubGateway,
    *,
    max_depth: int,
) -> GraphPathValidationResult:
    failures: list[str] = []
    checked_edges = _edge_pairs(claimed)

    if claimed.ordered_urns[0] != claimed.start_urn:
        failures.append("START_MISMATCH")
    if claimed.ordered_urns[-1] != claimed.end_urn:
        failures.append("END_MISMATCH")
    if len(claimed.ordered_edges) != len(claimed.ordered_urns) - 1:
        failures.append("EDGE_COUNT_MISMATCH")
    if len(claimed.ordered_edges) > max_depth:
        failures.append("MAX_DEPTH_EXCEEDED")
    if len(set(checked_edges)) != len(checked_edges):
        failures.append("DUPLICATE_EDGE")
    if len(set(claimed.ordered_urns)) != len(claimed.ordered_urns):
        failures.append("DUPLICATE_NODE")

    for index, edge in enumerate(claimed.ordered_edges):
        if index + 1 >= len(claimed.ordered_urns):
            break
        if (
            edge.upstream_urn != claimed.ordered_urns[index]
            or edge.downstream_urn != claimed.ordered_urns[index + 1]
        ):
            failures.append("DISCONTINUOUS_EDGE")

    authoritative = gateway.get_lineage_path(
        claimed.start_urn,
        claimed.end_urn,
        max_depth,
    )
    if authoritative is None:
        failures.append("UNKNOWN_COVERAGE")
        coverage = "UNKNOWN"
    else:
        authoritative_edges = _edge_pairs(authoritative)
        if checked_edges != authoritative_edges:
            failures.append("EDGE_NOT_FOUND")
            if len(checked_edges) < len(authoritative_edges):
                failures.append("SHORTCUT_INFERRED")
        coverage = "VERIFIED"

    return GraphPathValidationResult(
        passed=not failures,
        coverage=coverage,
        failure_codes=tuple(dict.fromkeys(failures)),
        checked_edges=checked_edges,
    )
