"""Offline replay rehearsal over an already provisioned official cache."""

from __future__ import annotations

import argparse
from pathlib import Path

from reglineage.canonical import canonical_json
from reglineage.replay import TaxiReplay, provision_cache


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=100_000)
    args = parser.parse_args()

    cache = provision_cache(args.cache_dir, offline=True)
    replay = TaxiReplay(args.database, cache["stage_path"])
    replay.reset()
    status = replay.start(batch_size=args.batch_size)
    print(
        canonical_json(
            {
                "truth": "HISTORICAL rows emitted as LIVE_REPLAYED; not current traffic",
                "network": "disabled",
                "source_sha256": cache["source_sha256"],
                "zones_sha256": cache["zones_sha256"],
                "stage_content_hash": cache["stage_content_hash"],
                "state": status.state,
                "rows": status.replayed_row_count,
                "batches": status.batch_count,
                "watermark": status.source_watermark,
            }
        )
    )


if __name__ == "__main__":
    main()
