#!/usr/bin/env python3
"""Seed or clean the deterministic Phase 1A DataHub graph."""

from __future__ import annotations

import argparse

from reglineage.canonical import canonical_json
from reglineage.config import Settings
from reglineage.datahub.sdk_gateway import SDKDataHubGateway


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("seed", "cleanup"))
    parser.add_argument(
        "--hard",
        action="store_true",
        help="Permanently delete synthetic entities during cleanup.",
    )
    args = parser.parse_args()

    settings = Settings.from_env()
    gateway = SDKDataHubGateway(
        settings.datahub_gms_url,
        settings.datahub_gms_token,
    )
    if args.action == "seed":
        print(canonical_json(gateway.seed_demo_graph()))
    else:
        print(
            canonical_json(
                {
                    "deleted_urns": gateway.cleanup_demo_graph(hard=args.hard),
                    "hard": args.hard,
                }
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
