# North-Star video shot script

Target: **2:40**. Record only secret-free terminal and DataHub views. This script describes the terminal-first NYC Taxi proof; it does not claim actual Claude Code/Codex invocation or authenticated reviewer identity.

| Time | Screen | Script |
|---|---|---|
| 0:00–0:15 | Terminal question; registered analyses | “Which pickup areas produced revenue in January 2024? RegLineage exposes only registered, versioned aggregate tools under current DataHub context—never arbitrary SQL.” |
| 0:15–0:34 | Replay checksum/count; zone plan/result approval states | “We replay 2.96 million checksum-bound historical TLC trips under an accelerated clock. A separate plan approval and a separate result approval precede this aggregate-only zone result.” |
| 0:34–0:51 | Released zone aggregate; lease scope | “The capability is narrow: exact tool, purpose, fields, operations, policy, lineage, watermark, approvals, expiry, and client attribution. Raw rows and direct identifiers cannot leave the runtime.” |
| 0:51–1:08 | DataHub policy aspect changes to borough-only | “The rehearsal deliberately injects a DataHub restriction on PULocationID in process, with external-admin actor attribution: it may be used only through a borough transformation. A separate admin process is not claimed.” |
| 1:08–1:30 | Poll event, lease transitions, timing summary; overall fallback | “Complete-snapshot polling moves only zone-v1 from active, to pending, to suspended; overall stays active. Across thirty local runs, all unsafe source opens were denied, with 4.67-millisecond p95 event-to-enforcement.” |
| 1:30–1:50 | Bound repair proposal; approval wait; quarantined candidate | “RegLineage proposes one fixed borough repair bound to the event, snapshots, DDL, tests, and hashes. In all five repetitions, approval precedes mutation and the validated candidate remains quarantined.” |
| 1:50–2:13 | DataHub graph, fine lineage, five Context Documents; readback hash | “A different publication approval binds the ContextPatch manifest. RegLineage writes the Dataset, Flow, Jobs, graph and field lineage, and decision documents, then freshly reads their real semantic content back. Database success alone cannot activate the repair.” |
| 2:13–2:32 | borough-v2 ACTIVE; zone-v1 SUPERSEDED; fresh SDK-STDIO result | “Only after verified readback does borough-v2 activate and zone-v1 become permanently superseded. A fresh official-SDK STDIO process discovers the repaired tool, gets new plan and result approvals, and releases the corrected borough aggregate.” |
| 2:32–2:40 | Restoration receipt and limits | “The injected state is restored exactly. This is historical replay, polling—not CDC—and client-neutral protocol proof, not compliance, identity proof, or autonomous self-healing.” |

## Capture rules

- Show the committed raw evidence or reproduce the exact command; do not narrate a fabricated terminal transcript.
- When showing 4.67 ms, label it local in-memory polling/runtime timing without network and not a production SLA; label the five repairs `OFFLINE_REAL_FIXTURE`.
- Show `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST` on the fresh-process beat. Do not label it Claude Code or Codex unless an actual invocation is separately captured.
- If a person manually types an approval phrase during recording, describe only that observed participation; the reviewer label still is not authenticated identity.
- Do not expose a PAT, environment file, absolute developer path, raw row, source identifier, suppressed value, reviewer override, or internal exception.
- Do not call the historical replay current traffic or the complete-snapshot poller CDC.
- Do not show the legacy synthetic 78.3%/20.0% fitness result in the North-Star main cut.

Video status: **NOT_RUN**. No inspected recording artifact or public URL is committed.
