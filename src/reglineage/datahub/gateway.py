"""Read-only DataHub interface plus deterministic in-memory test fake."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from typing import Protocol, runtime_checkable

from reglineage.canonical import canonical_sha256
from reglineage.models import AssetSnapshot, LineageEdge, LineagePath


@runtime_checkable
class DataHubGateway(Protocol):
    def get_asset(self, urn: str) -> AssetSnapshot:
        ...

    def get_lineage_path(
        self,
        start_urn: str,
        end_urn: str,
        max_depth: int,
    ) -> LineagePath | None:
        ...

    def list_downstream_paths(
        self,
        start_urn: str,
        max_depth: int,
    ) -> list[LineagePath]:
        ...


class InMemoryDataHubGateway:
    def __init__(
        self,
        assets: list[AssetSnapshot] | None = None,
        edges: list[LineageEdge] | None = None,
        *,
        snapshot_time: datetime | None = None,
    ) -> None:
        self._assets = {asset.urn: asset for asset in assets or []}
        self._edges = list(edges or [])
        self._snapshot_time = snapshot_time or datetime.now(timezone.utc)

    def add_asset(self, asset: AssetSnapshot) -> None:
        self._assets[asset.urn] = asset

    def add_edge(self, edge: LineageEdge) -> None:
        if edge not in self._edges:
            self._edges.append(edge)

    def get_asset(self, urn: str) -> AssetSnapshot:
        try:
            return self._assets[urn]
        except KeyError as exc:
            raise KeyError(f"Unknown in-memory DataHub asset: {urn}") from exc

    def get_lineage_path(
        self,
        start_urn: str,
        end_urn: str,
        max_depth: int,
    ) -> LineagePath | None:
        if max_depth < 0:
            raise ValueError("max_depth cannot be negative")
        for path in self._walk(start_urn, max_depth):
            if path.end_urn == end_urn:
                return path
        return None

    def list_downstream_paths(
        self,
        start_urn: str,
        max_depth: int,
    ) -> list[LineagePath]:
        if max_depth < 1:
            return []
        return list(self._walk(start_urn, max_depth))

    def _walk(self, start_urn: str, max_depth: int):
        adjacency: dict[str, list[LineageEdge]] = {}
        for edge in self._edges:
            adjacency.setdefault(edge.upstream_urn, []).append(edge)
        queue = deque([(start_urn, (start_urn,), tuple())])
        while queue:
            current, urns, edges = queue.popleft()
            if len(edges) >= max_depth:
                continue
            for edge in adjacency.get(current, []):
                if edge.downstream_urn in urns:
                    continue
                next_urns = (*urns, edge.downstream_urn)
                next_edges = (*edges, edge)
                path = LineagePath(
                    ordered_urns=next_urns,
                    ordered_edges=next_edges,
                    start_urn=start_urn,
                    end_urn=edge.downstream_urn,
                    max_depth_used=max_depth,
                    snapshot_time=self._snapshot_time,
                    snapshot_fingerprint=canonical_sha256(
                        {
                            "urns": next_urns,
                            "edges": [
                                {
                                    "upstream": item.upstream_urn,
                                    "downstream": item.downstream_urn,
                                    "relationship_type": item.relationship_type,
                                    "source": item.source,
                                }
                                for item in next_edges
                            ],
                        }
                    ),
                )
                yield path
                queue.append((edge.downstream_urn, next_urns, next_edges))
