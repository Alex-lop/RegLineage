---
name: reglineage-nyc-taxi
description: Discover and request RegLineage's governed, registered NYC Taxi revenue tools through the client-neutral runtime. Use for checksum-verified historical taxi replay, pickup-zone or overall revenue requests, repair status, and the approved pickup-borough replacement. Never use for arbitrary SQL, raw taxi rows, approval, direct DuckDB access, or DataHub mutation.
---

# RegLineage NYC Taxi

Use the RegLineage MCP runtime as the authority. Use DataHub MCP only for
read-oriented organizational discovery.

1. Discover registered tools and current capability status. Do not infer tool
   availability from this file.
2. Select only `taxi_revenue_by_pickup_zone_v1`,
   `taxi_revenue_overall_v1`, or an actually discovered
   `taxi_revenue_by_pickup_borough_v2`.
3. Supply only `start_at` and `end_at` within January 2024. Treat timestamps as
   NYC TLC source-local values.
4. Request a plan approval through the runtime and wait. Never approve a plan,
   result, repair, database mutation, ContextPatch, or publication.
5. Execute only after the runtime returns an active scoped capability lease.
   Execution returns sealed candidate evidence, not releasable rows.
6. Request separate human result approval. Ask the runtime to perform its fresh
   lease/epoch release check before showing the approved aggregate.
7. If `PULocationID` governance changes, report the zone lease state exactly.
   The overall tool is a separate fallback and may be used only if its own
   lease remains active.
8. Treat borough v2 as unavailable unless runtime discovery shows activation
   after database validation, DataHub publication and fresh readback, and a new
   replacement lease. Never execute the candidate manifest directly.

Label the source records `HISTORICAL` and accelerated emissions
`LIVE_REPLAYED`. Say explicitly that this is not current traffic. Never expose
raw rows, suppressed cohorts, source paths, credentials, or approval overrides.
