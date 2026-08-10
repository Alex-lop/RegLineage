# North-Star UI demo shot script

Target: **2:38–2:40**; hard-stop the final edit at **2:45**. The 224-word narration is about 1:52 at 120 words per minute, leaving 46–48 seconds for the specified holds, actions, and cuts. The canonical commands, recovery, and truth matrix are in [UI_DEMO_RUNBOOK.md](UI_DEMO_RUNBOOK.md). This cut is terminal-first NYC Taxi proof; it does not claim actual Claude Code/Codex invocation, actual human approval, or live local DataHub.

| Time | Screen and action | Word-for-word narration | Transition cue |
|---|---|---|---|
| 0:00–0:10 | Title over primary terminal header. | “AI agents keep working with yesterday's permissions. RegLineage turns DataHub governance and lineage into revocable, scoped capabilities.” | Cut when replay verification appears. |
| 0:10–0:26 | Steps 1–2: checksum/count and tool count. | “This registered analysis replays 2.96 million checksum-bound January 2024 taxi trips. Its MCP surface exposes twenty-one versioned tools only—no arbitrary SQL.” | Cut on `21 registered tools`. |
| 0:26–0:42 | Session or steps 3–7. | “The zone analysis receives an exact plan approval, runs behind a scoped lease, seals its result, and passes a separate result approval before aggregate-only release.” | Move when the result appears. |
| 0:42–0:59 | Steps 8–9 with the injected-event label. | “A deliberate governance change now restricts PULocationID to borough use. Bounded complete-snapshot polling observes and durably binds the injected event.” | Cut on the event ID. |
| 0:59–1:17 | Change view; hold red/green comparison. | “Event acceptance puts only zone-v1 into revalidation. Exact repair confirmation suspends it, while overall-v1 remains active. Claude or Codex is not globally shut down.” | Hold two seconds, then select Repair. |
| 1:17–1:35 | Repair view and exact proposal hashes. | “The fixed borough repair binds the exact event, snapshots, reviewed DDL, tests, and hashes. It cannot mutate anything before separate repair approval.” | Move on the repair-approval gate. |
| 1:35–1:52 | Quarantined candidate and publication gate. | “After approval, the physical candidate validates but stays quarantined. Database success is not enough: a different approval must authorize publication.” | Cut on `QUARANTINED`, then select Evidence. |
| 1:52–2:12 | Evidence view and verified counts. | “This run constructs, persists, and freshly verifies the exact DataHub-native graph, field lineage, ContextPatch, and decisions in its strict local semantic adapter. A mismatch keeps the replacement inactive.” | Cut when readback shows `VERIFIED`. |
| 2:12–2:32 | Steps 17–22 and final browser state. | “Only after verified readback does borough-v2 activate and zone-v1 become superseded. A fresh client-neutral STDIO process inherits the correction with new approvals—none are transferred.” | Cut on the replacement state. |
| 2:32–2:40 | Press Enter; restoration receipt and wordmark. | “Fix it once; every agent inherits the verified resolution. This is historical replay with polling—not current traffic, CDC, legal advice, or authenticated identity.” | End by 2:40. |

## Capture rules

- Record the real one-command run and browser during its explicit post-step-22/pre-restoration pause. After exit, restored `ALLOW_RAW` state is not a substitute for current borough-v2 discovery.
- The canonical full-row run uses `STRICT_LOCAL_SEMANTIC_ADAPTER`; do not pair it with a DataHub web-UI shot or call it live local DataHub.
- Presenter watcher/injection lines are history from one orchestrated rehearsal unless a distinct process was actually captured. The mutation is deliberate and injected, not a natural incident.
- Automated separate CLI/PTY approvals are exact process-boundary evidence, not actual human or authenticated approval.
- Show `CLIENT_NEUTRAL_STDIO_PROTOCOL_TEST`. Do not label it Claude Code or Codex unless an actual named-client invocation is separately captured.
- Do not expose tokens, environment dumps, absolute developer paths, raw rows, source identifiers, suppressed values, reviewer overrides, or internal exceptions.
- Rendered 1280×720 and 1440×900 verification and screenshots remain `BLOCKED` until browser tooling is available; static/API tests do not replace that check.

Video status: **NOT_RUN**. No inspected recording artifact or public URL is committed.
