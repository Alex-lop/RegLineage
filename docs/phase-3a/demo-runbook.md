# Judged demo runbook

Target length: 2:50–3:10. Record RegLineage, DataHub, and MCP as separate
1920×1080/30fps takes. Presenter mode focuses scenes and prefills reviews but never
automates either approval.

1. Ask the prefilled week-two abandonment question. Point out the interpreted intent, four discovered DataHub assets, and two approved Context Documents. Emphasize that the regulatory document is context while the data-use policy is authorization.
2. Show the field matrix: email is tokenized, biometric summaries are secure-only, customer-level output is denied, and unsupported dimensions are stated honestly.
3. Approve the plan. Before executing, open the Governance Plan tab and click **Wildcard: change scratch policy**. Show `APPROVAL_INVALIDATED`, then reset governance and start a fresh session. This is the fail-closed wildcard moment.
4. On the fresh session, approve and execute. Show the fixed query, runtime attestation, permission exclusions, suppression count, aggregate finding, and limitations.
5. Approve the result and publish. Show the DataHub Document URN, output Dataset, DataJob, and five lineage edges.
6. Click **Verify fresh DataHub state**. End on the green `VERIFIED` trust receipt, then show the Trust tab MCP handoff prompt (external read-only verifier).

## Three-minute edit

- **0:00–0:12 — Hook:** “Most agents ask what data exists. RegLineage asks whether this use has a right to exist.”
- **0:12–0:35 — Intent:** submit the question; show four DataHub assets and approved policy/regulatory context.
- **0:35–0:58 — Plan:** show tokenized email, secure-only biometrics, denied raw output, and approve the plan.
- **0:58–1:18 — Wildcard:** change the disposable policy, show `APPROVAL_INVALIDATED`, reset, then start a fresh plan.
- **1:18–1:52 — Execution:** approve the fresh plan, run the fixed compiler, and show exclusions, suppression, and the finding.
- **1:52–2:15 — Publication:** approve and publish the DataFlow, DataJob, aggregate Dataset, five edges, and Context Document.
- **2:15–2:35 — DataHub:** cut to the document and lineage at `http://localhost:9002`.
- **2:35–2:53 — Skill + MCP:** invoke `datahub-purpose-bound-analysis` in a separate read-only MCP session and corroborate document, schema, lineage, and hashes.
- **2:53–3:00 — Finale:** return to the green trust receipt and “auditable right to exist.”

## Presenter language

Use “purpose-bound,” “fails closed,” “freshly verified,” and “auditable right to exist.” Do not say that RegLineage proves compliance, provides legal advice, or cryptographically proves reviewer identity.

## Local commands

```shell
export REGLINEAGE_TOKENIZATION_KEY="replace-with-a-secure-demo-key-of-32-bytes"
uv run python scripts/rehearse_phase3a_demo.py   # offline judged-path assertions
uv run python -m reglineage serve
```

Open `http://127.0.0.1:8000/?demo=1` for presenter mode (truncated hashes on camera).

For the live DataHub version, seed first with `analytics-seed-datahub`, then set `REGLINEAGE_DATAHUB_MODE=live`, `DATAHUB_GMS_URL`, and the PAT when required. Set `OPENAI_API_KEY` and `REGLINEAGE_AGENT_MODEL` to demonstrate live intent/directive generation; otherwise the deterministic provider runs the identical governed workflow.

Live wildcard mutations additionally require
`REGLINEAGE_LIVE_DEMO_MUTATIONS_ENABLED=true`, loopback GMS, the exact disposable
`reglineage_probe_customer_profiles#email` target, and the confirmation phrase.
Reset reseeds the baseline; the invalidated approval is never restored.

Before the MCP take, revoke the previously exposed PAT, create a dedicated local
demo replacement, store it in macOS Keychain, export it as `DATAHUB_GMS_TOKEN` only
for the recording session, run `python scripts/mcp_preflight.py`, then fully restart
Codex. Never paste the PAT into the repo, transcript, terminal recording, or
`config.toml`.

Filming order for the ≤3-minute Devpost video is in [`video-shot-list.md`](video-shot-list.md). Post-publish MCP inheritance evidence is in [`../phase-2c/mcp-discovery-transcript.md`](../phase-2c/mcp-discovery-transcript.md).
