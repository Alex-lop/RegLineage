# Agent 5 — Integrated Vertical Slice

- North-Star contract blob: `672d24306b1ab8e6d3bdee7c972f591ca7776094`
- Accepted capability dependency: `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3`
- Status: PASS
- Alignment: ALIGNED_WITH_EXPLICIT_CLIENT_EVIDENCE_GAPS

## Integrated commit map

| Component | Accepted head | Integration evidence |
|---|---|---|
| Agent 1 capability runtime | `f59a1359611122ef8e8fe85a4177a5bb8cd57dc3` | integration base |
| Agent 2 replay/tools/repair | `8183707205d5664ba97b9bcfbe77457c55e355b7` | no-ff merge `e1ffd3b`; exact event predicate patch `41457e54c585d9d8fceaf32d16bc3261e2e3f8c6` |
| Agent 3 monitoring/ContextPatch | `60bcafca0792074b26647746b8bf485c4863c3cc` | no-ff merge `beb3615`; repair-validation naming patch `5ba6ef4e4b6a6f21fc92dc114ab9377e65d991e1` |
| Agent 4 MCP terminal | `c40253876533d7552231fe7b6b48d9b784c58802` | no-ff merge `ea6d7b8`; accepted owner egress patch `14cdd770ebb4ad439b6612b0dc792cc0753c2e9c` through merge `de43da1` |
| Agent 5 MCP fail-closed rework | `5b1ec78bf6253615d425e47bba00b5888cba2e13` | independently accepted and no-ff merged as `ce8a33e` |
| Superseded prototype ancestry | `d08b1969a0fd49519e3720bf0ac0d3736dd2b9c5` | `git merge -s ours --no-ff`; ancestry only |

`d08b1969a0fd49519e3720bf0ac0d3736dd2b9c5` is a superseded fitness prototype. Its runtime, service, DataHub, MCP, test, fitness-correction, and CLI implementations were not imported. Only small shared hardening ideas were manually reimplemented against the accepted North-Star interfaces.

## Implemented behavior

- `TaxiSlice` composes the accepted capability runtime, checksum replay, registered tools, fixed repair, monitoring, ContextPatch, strict DataHub adapter, durable approval records, and MCP backend.
- Every source-open, post-execution, result-release, database-commit, and DataHub-publication boundary obtains a fresh runtime grant and compares fresh governance epoch, policy, native-aspect, and lineage hashes.
- Plans and approvals are append-only and bind manifest, fixed window, watermark, policy, permission, metadata, lineage, and client attribution. Hash-valid caller objects are rejected unless the exact plan, request, and human approval exist durably.
- Current governance hides zone-v1 after the borough-only restriction, denies reacquisition, keeps overall-v1 available, and switches polling from the former zone dependency to active borough-v2.
- Repair uses distinct plan, result, pre-mutation repair, post-validation, and ContextPatch/publication approvals. Database success cannot activate borough-v2 without exact DataHub publication and fresh readback.
- A crash after borough activation but before old-lease supersession converges after restart using the durable activation, validation, publication, and replacement-lease evidence.
- Live DataHub governance reads seven native semantic aspects: schema, ownership, latest native profile, classifications, domains, policy/version properties, and native/graph lineage. Writes use compare-read-write-fresh-read conflict detection. This is optimistic conflict detection, not an atomic DataHub transaction.
- Live publication verifies actual schemas, owners, domains, classifications, quality/structured properties, DataJob inlets/outlets, graph edges, fine-grained mappings and transformations, document bodies, publication/global state, relations, and binding properties. Expected custom hashes alone cannot authorize activation.
- The official Python MCP SDK is pinned at `mcp==2.0.0`; the stdio boundary exposes exactly 21 governed methods and three resources. MCP cannot approve, accept SQL, or perform a generic mutation.

## Shared-file changes

| Path | Integration purpose |
|---|---|
| `pyproject.toml`, `uv.lock` | clean official MCP SDK pin |
| `src/reglineage/config.py`, `src/reglineage/cli.py` | project settings, live loopback guards, replay/watcher/approval/restore/rehearsal commands |
| `src/reglineage/integration.py` | minimal durable plans, requests, and authoritative human approval records |
| `src/reglineage/composition.py` | specialist composition, boundary freshness, active-tool filtering, repair convergence |
| `src/reglineage/taxi_datahub.py` | strict local and native SDK/GMS governance/publication adapter |
| `src/reglineage/mcp_backend.py`, `src/reglineage/mcp_sdk.py`, `src/reglineage/rehearsal.py` | fail-closed 21-method backend, official-SDK STDIO client, and complete two-process rehearsal |
| `src/reglineage/analytics/execution_service.py`, `source_gateway.py` | exact order-independent source snapshot and projection-before-hash hardening |
| `src/reglineage/datahub/analytics_publisher.py` | strict published/global Context Document evidence |
| `src/reglineage/agent/egress.py`, `src/reglineage/mcp_runtime/server.py` | direct-identifier and raw-row egress denial |

## Verification

| Command | Observed result |
|---|---|
| `uv run --locked python -m unittest tests.integration.test_mcp_security_rework -v` | 3 passed; all 21 methods, nonexistent/foreign identifiers, exact retries, bindings, and nested raw-row egress fail closed |
| `uv run --locked python -m unittest tests.integration.test_north_star_vertical_slice -v` | 15 cases: 12 passed and 3 explicit live skips |
| `uv run --locked python -m unittest discover -s tests/{unit,capability,replay,monitoring,mcp_runtime,integration,e2e} -q` (one directory per invocation) | 337 cases: 325 passed and 12 explicit provider/live skips; per-suite totals 207, 35, 26, 26, 13, 27, and 3 |
| `RUN_TAXI_DATAHUB_INTEGRATION=1 ...` for the three named live vertical-slice tests | 3 passed in 21.738s against local DataHub GMS with `acryl-datahub==1.5.0.6`; native drift conflicted, corrupt document content was denied, exact republication/readback succeeded, and Settings propagated server/token |
| external-cache `taxi-rehearse` using `/private/tmp/reglineage-agent-02-fetched-cache` | 22/22 PROVEN, no network, 2,964,606 historical rows, source SHA `c4d59da7bbc8abaeeeb1727947ee93d9891a71acb42854bd80db1571b2030510`, stage hash `a53da4e2c4d153872d697cb8d65aa10b0b3e6fa739f98076f0f4a087afff7377` |
| `codex -c <project-scoped overrides> mcp list/get` | Codex CLI 0.147.0 listed `reglineage` enabled over STDIO; `CODEX_CONFIG_LISTING_ONLY`, not tool inheritance |
| temporary-project `claude mcp add --scope project ...`; `claude mcp list` | Claude Code 2.1.205 discovered `reglineage` but reported Pending approval; `CLAUDE_CONFIG_DISCOVERED_PENDING_APPROVAL` |
| `git rev-parse HEAD:docs/NORTH_STAR.md` | protected blob remains `672d24306b1ab8e6d3bdee7c972f591ca7776094` |

The committed raw rehearsal is `evidence/north-star/agent-05-rehearsal.json` (file SHA-256 `c49a6b71521a2515c96820ea584189c8a93a20471fbbc26907823b3e3679c53d`; canonical evidence hash `46f47eac3037a683de20be531a419587c8e84a321285e8506c1c61ba190db22f`). It records every step, external approval channel, SDK-STDIO evidence mode, source/stage hashes, and outer-finally restoration receipt.

## Truthful client and platform labels

- The deterministic real historical replay is `LOCAL_LIVE_REPLAY`; it is not current traffic.
- The loopback SDK/GMS tests are `LIVE_DATAHUB`; fixture rows used by those focused tests remain `OFFLINE_REAL_FIXTURE`. The full 22-step external replay uses the durable strict local adapter, not live GMS.
- The injected policy change is `INJECTED_GOVERNANCE_EVENT`.
- The stdio two-process proof is `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST` unless an actual named client invocation succeeds.
- Codex CLI 0.147.0 listed the project-scoped server, but the attempted agent invocation did not load the tool; evidence is `CODEX_CONFIG_LISTING_ONLY`, not inherited context.
- Claude Code 2.1.205 found the temporary project-scoped configuration pending approval; evidence is `CLAUDE_CONFIG_DISCOVERED_PENDING_APPROVAL`, not inherited context.
- Reviewer labels are local demo attribution, not authenticated identity.

## Limitations

- DataHub provides no transaction spanning all seven aspects, graph writes, documents, and the local capability runtime. The adapter uses optimistic compare-read-write-fresh-read conflict detection and fails closed on drift.
- The recorded approvals prove separate durable process boundaries and exact hashes; they do not prove authenticated human identity.
- Actual Codex/Claude inherited-context execution remains NOT_RUN. The production STDIO path is proven with the official SDK's fresh client process and is labeled `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST`.
- No production CDC, current taxi traffic, autonomous legal judgment, or autonomous self-healing is claimed.

Final alignment verdict: **PASS** for the reproducible 22-step integrated vertical slice. Exact named-client context inheritance remains explicitly NOT_RUN and is not needed to interpret the protocol evidence as such.
