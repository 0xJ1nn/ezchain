# SPDX-License-Identifier: AGPL-3.0-or-later
"""Command line entry point: python3 -m tools.testbench up|down|status|check."""

from __future__ import annotations

import argparse
import json
import shlex
import sys

from .bench import ToolMissing, env_for, start_evm, start_solana, status
from .config import BenchConfigError, load
from .processes import ProcessHandle, state_dir, stop


def main() -> int:
    parser = argparse.ArgumentParser(description="Local chains for ezCHAIN live E2E tests")
    parser.add_argument("command", choices=("up", "down", "status", "check", "env"))
    parser.add_argument("--json", action="store_true", help="print machine-readable status")
    args = parser.parse_args()
    try:
        config = load()
    except BenchConfigError as exc:
        print(f"bench refuses to start: {exc}", file=sys.stderr)
        return 2

    if args.command == "env":
        for key, value in sorted(env_for(config).items()):
            print(f"export {key}={shlex.quote(value)}")
        return 0

    if args.command == "check":
        for fork in config.forks:
            print(f"{fork.name}: chain {fork.chain_id} pinned at block {fork.block}")
        if config.solana:
            print("solana: local validator with pinned program clones")
        return 0

    if args.command == "down":
        directory = state_dir()
        stopped: list[str] = []
        for pidfile in sorted(directory.glob("*.pid")):
            name = pidfile.stem
            if stop(ProcessHandle(name, 0, directory / f"{name}.log", pidfile)):
                stopped.append(name)
        print("stopped: " + (", ".join(stopped) if stopped else "none"))
        return 0

    if args.command == "status":
        report = status(config)
        if args.json:
            print(json.dumps(report, sort_keys=True))
        else:
            for name, up in report["evm"].items():
                print(f"{name}: {'up' if up else 'down'}")
            print(f"solana: {'up' if report['solana'] else 'down'}")
        return 0

    started = 0
    for fork in config.forks:
        try:
            start_evm(fork)
        except ToolMissing as exc:
            print(f"skip {fork.name}: {exc}", file=sys.stderr)
            continue
        print(f"up {fork.name}: chain {fork.chain_id} at block {fork.block}")
        started += 1
    if config.solana is not None:
        try:
            start_solana(config)
        except ToolMissing as exc:
            print(f"skip solana: {exc}", file=sys.stderr)
        else:
            print("up solana: local validator")
            started += 1
    if started == 0:
        print("no local node started; check the skipped chains above", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(env_for(config), sort_keys=True))
    else:
        print("export these for the suites:")
        for key, value in sorted(env_for(config).items()):
            print(f"  {key}={value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
