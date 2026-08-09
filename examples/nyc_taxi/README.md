# NYC Taxi replay

Provision the pinned official January 2024 TLC files once:

```shell
uv run --locked python -m reglineage.replay provision \
  --cache-dir /absolute/external/cache
```

Then disconnect the network and rehearse entirely from that verified cache:

```shell
uv run --locked python examples/nyc_taxi/rehearse_offline.py \
  --cache-dir /absolute/external/cache \
  --database /absolute/external/replay.duckdb
```

The replay is checksum-verified historical evidence emitted under an
accelerated clock. It is not current traffic and is not called CDC.
