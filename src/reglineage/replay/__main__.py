"""Narrow terminal commands for cache provisioning and replay control."""

from __future__ import annotations

import argparse

from reglineage.canonical import canonical_json
from reglineage.replay.provision import provision_cache
from reglineage.replay.replay import TaxiReplay


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m reglineage.replay")
    subcommands = parser.add_subparsers(dest="command", required=True)
    provision = subcommands.add_parser("provision")
    provision.add_argument("--cache-dir", required=True)
    provision.add_argument("--offline", action="store_true")
    for name in ("start", "resume", "pause", "status", "reset"):
        command = subcommands.add_parser(name)
        command.add_argument("--database", required=True)
        command.add_argument("--stage", required=True)
        if name in {"start", "resume"}:
            command.add_argument("--batch-size", type=int, required=True)
            command.add_argument("--max-batches", type=int)
    return parser


def main() -> None:
    arguments = _parser().parse_args()
    if arguments.command == "provision":
        result = provision_cache(arguments.cache_dir, offline=arguments.offline)
    else:
        replay = TaxiReplay(arguments.database, arguments.stage)
        if arguments.command in {"start", "resume"}:
            result = getattr(replay, arguments.command)(
                batch_size=arguments.batch_size, max_batches=arguments.max_batches
            )
        else:
            result = getattr(replay, arguments.command)()
    print(canonical_json(result))


if __name__ == "__main__":
    main()
