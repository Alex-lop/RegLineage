# Phase 0 probe reuse review

| Probe component | Reuse directly | Refactor | Discard | Reason |
| --- | ---: | ---: | ---: | --- |
| `reglineage_probe_` identifiers | No | Yes | No | Promoted into `reglineage.datahub.seed` as the single deterministic identifier source. |
| `clients()` | No | Yes | No | Connection construction is now private to `SDKDataHubGateway`; application code cannot access clients. |
| `aspect_object()` | No | Yes | No | Retained as a private adapter helper with typed `AssetSnapshot` output. |
| `emit_foundation()` | No | Yes | No | Expanded to the exact three terms and four properties required by matching. |
| `build_entities()` | No | Yes | No | Reduced to Phase 1A assets; Context Document publication was removed. |
| Dataset/DataJob lineage seeding | No | Yes | No | Uses `lineage.add_lineage` and verifies an exact ordered path through the gateway. |
| DataFlow membership check | No | Yes | No | Preserved as a seed postcondition against `dataJobInfo.flowUrn`. |
| Dashboard input check | No | Yes | No | Preserved as a seed postcondition against `dashboardInfo.datasetEdges`. |
| MLModel creation | No | Yes | No | Seeded only as context; no Dataset-to-MLModel edge is asserted. |
| Context Document create/update | No | No | Yes | Publication is an explicit Phase 1A non-goal. |
| `safe_probe()` and `ProbeResult` | No | No | Yes | Diagnostic result aggregation does not belong in domain or gateway code. |
| `read_back()` broad capability loop | No | No | Yes | Replaced by focused seed invariants and integration tests. |
| `add_datajob_lineage()` | No | No | Yes | It emitted a deprecation warning; the pinned adapter uses `add_lineage`. |
| Hard-delete-first cleanup | No | Yes | No | Demo cleanup defaults to reversible soft deletion; hard deletion is explicit. |
| High-level `datahub.sdk` entities | No | Yes | No | They are experimental and therefore isolated entirely in `sdk_gateway.py`. |
| Low-level MCP/aspect emitter | No | Yes | No | Used only inside `sdk_gateway.py` for governance definitions and status. |

## Probe claim review

The Phase 0 results support the core claims needed by Phase 1A:

- entity upsert and read-back;
- ownership, Domain, Glossary Term, and Structured Property retrieval;
- DataFlow membership;
- Dataset → DataJob → Dataset lineage;
- dashboard input relationship;
- idempotent synthetic writes.

Phase 0 Context Document claims were produced with client 1.6.0.6. Phase 1A pins the client to
1.5.0.6 and does not rely on Documents.

The probe does not support production authorization, mutation concurrency, or Dataset-to-MLModel
lineage claims. Those remain unresolved and are not implemented.
