# Hackathon fit and winning wedge

RegLineage is a DataHub Skill backed by a governed execution runtime. It closes the loop from DataHub context to an approved data use, protected execution, graph publication, and fresh verification.

Its core category contribution is an agent that uses DataHub's catalog, schema, ownership, classifications, quality, lineage, and Context Documents to produce useful analytics without treating the model as a policy authority. The reusable `datahub-purpose-bound-analysis` skill packages this pattern for other DataHub agents.

The wildcard contribution is adversarial and visual: governance changes after a human approves the plan. A conventional analytics agent would continue with stale assumptions; RegLineage invalidates approval and blocks. That makes DataHub active control-plane state, not decorative retrieval context.

This complements DataHub's Analytics Agent: DataHub Skills and read-only MCP handle discovery and explanation, while RegLineage adds a deterministic purpose/permission boundary, two human gates, aggregate-only execution, and verified write-back. It does not claim to replace general analytics or text-to-SQL.

The real-world wedge is governed self-service analytics for privacy, healthcare, finance, and enterprise AI teams that otherwise choose between slow manual review and unsafe broad access. The MVP stays viable by supporting one valuable synthetic question, one compiler-owned template, two explicit human gates, an aggregate-only runtime, and one verified publication graph.

Success is demonstrable rather than aspirational:

- exact DataHub URNs are discovered and inspected;
- approved context hashes enter the plan;
- stale context or field governance invalidates approval;
- the model has no execution or mutation tool;
- the runtime releases no raw identifier or secure-only value;
- publication creates a searchable governed artifact and lineage;
- a fresh read produces a visible trust receipt or exact failure reasons.
