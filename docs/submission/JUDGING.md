# RegLineage in 60 seconds

RegLineage turns DataHub governance into runtime enforcement for AI data tools. When governed context changes, it suspends only the affected capability, keeps unrelated work available, and activates a repaired replacement only after separate approval, DataHub publication, and fresh semantic readback.

## Watch the proof

The [19-second terminal replay](captures/reglineage-terminal-proof-loop.gif) is made from one verified run of the committed 22-step rehearsal. It shows:

1. 2,964,606 checksum-bound historical NYC Taxi rows and 21 governed MCP tools.
2. An injected `PULocationID` restriction suspending `zone-v1` while `overall-v1` stays active.
3. A borough-scoped replacement remaining quarantined until separate repair and publication approvals.
4. DataHub writeback and fresh readback matching exact hashes before activation.
5. A fresh official-SDK STDIO process discovering the repaired tool, followed by exact state restoration.

## Run it

Requires Python `>=3.11,<3.12`, [uv](https://docs.astral.sh/uv/), and about 125 MB for the verified source cache.

```shell
uv sync --locked
DEMO_CACHE="$(pwd)/var/demo-cache"
DEMO_PREP="$(mktemp -d "${TMPDIR:-/tmp}/reglineage-prep.XXXXXX")"
uv run --locked python -m reglineage demo \
  --cache-dir "$DEMO_CACHE" --work-dir "$DEMO_PREP" \
  --evidence "$DEMO_PREP/rehearsal.json" --prepare-only --no-color
DEMO_RUN="$(mktemp -d "${TMPDIR:-/tmp}/reglineage-demo.XXXXXX")"
uv run --locked python -m reglineage demo \
  --cache-dir "$DEMO_CACHE" --work-dir "$DEMO_RUN" \
  --evidence "$DEMO_RUN/rehearsal.json" --offline --no-color
```

Open the printed local URL. The full preparation, recording, and recovery procedure is in the [UI demo runbook](UI_DEMO_RUNBOOK.md).

## Why DataHub is essential

- Native DataHub governance aspects define the allowed purpose, fields, operations, and policy.
- DataHub lineage scopes the impact so unrelated capabilities do not fail closed.
- Dataset, Flow, Job, fine-grained lineage, and Context Document publication record the repair.
- Fresh semantic readback is an activation gate, not a best-effort audit log.

## Inspect the evidence

- [Raw 22-step rehearsal](../../evidence/north-star/agent-05-rehearsal.json)
- [Adversarial benchmark](../../docs/benchmark/north-star-benchmark.md)
- [Architecture and trust boundaries](../phase-3a/architecture.md)

## Claim boundary

The source is a checksum-verified historical replay; the governance event is injected and observed by bounded complete-snapshot polling. The project does not claim current traffic, production CDC, authenticated reviewer identity, legal compliance, autonomous approval, or self-healing.
