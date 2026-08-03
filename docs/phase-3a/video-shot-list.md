# Devpost video shot list (≤3 minutes)

Record against synthetic mode unless a live DataHub tab is already warm.
Rehearse first: `uv run python scripts/rehearse_phase3a_demo.py`.

## Setup (off camera)

```shell
export REGLINEAGE_TOKENIZATION_KEY="replace-with-a-secure-demo-key-of-32-bytes!!"
uv run python -m reglineage serve
```

Open `http://127.0.0.1:8000/?demo=1` (presenter mode). Clear any prior session
(new private window). Keep a second tab ready with DataHub frontend or the MCP
transcript for the inheritance beat.

## Shot list

| Time | Beat | On screen | Say |
|---|---|---|---|
| 0:00–0:15 | Hook | Brand topbar + “Auditable right to exist” | “RegLineage is purpose-bound data activation on DataHub — not text-to-SQL.” |
| 0:15–0:45 | Discover | Start prefilled question → Intent + evidence rail (4 assets, 2 Context Docs) | “Four governed sources. DATA_USE_POLICY authorizes; REGULATORY_IMPACT informs.” |
| 0:45–1:05 | Field matrix | Governance Plan tab: tokenize / secure-only / denied / unsupported pills | “Using data does not mean showing it to the model.” |
| 1:05–1:35 | Wildcard | Approve plan → **Wildcard: change scratch policy** → `APPROVAL_INVALIDATED` | “Governance drift after approval fails closed. DataHub is the control plane.” |
| 1:35–1:50 | Reset | Reset governance baseline → new session → approve → execute | “Fresh plan, fixed SQL, attestation, aggregate finding.” |
| 1:50–2:20 | Publish | Approve result → Publish → Publication tab (Document/Dataset/Job links) | “Write-back: Context Document, output Dataset, DataJob, five lineage edges.” |
| 2:20–2:40 | Verify | **Verify fresh DataHub state** → Trust tab green receipt | “Independent fresh read. Zero raw sensitive fields. Trust receipt.” |
| 2:40–3:00 | MCP inherit | Trust tab MCP handoff / copy prompt, or transcript | “A later agent discovers the artifact read-only — the cycle continues.” |

## Language rules

Use: purpose-bound, fails closed, freshly verified, auditable right to exist.
Do **not** say: compliant, legal advice, cryptographically proves reviewer identity.

## Cut checklist

- [ ] Drift invalidation is visible before the happy-path publish
- [ ] Trust receipt ends green (`VERIFIED`)
- [ ] MCP handoff / document discovery beat shows write-back mattered
- [ ] Total runtime ≤ 3:00
- [ ] No PATs, `.env`, or raw emails in frame
- [ ] Prefer `?demo=1` so hashes stay truncated on camera
