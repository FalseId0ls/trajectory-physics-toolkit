#!/usr/bin/env python3
"""Inspect captured Wormix RNG without modifying the game or solver.

Usage:
  python3 scripts/rng_probe.py snapshots/snapshot-123.json --draws 12

This probes the LCG from the captured snapshot's state. It does not know
the game RNG state at the later firing instant or how many random calls
occur between observations, so predictions are NOT guaranteed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from game_rng import GameRNG


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="captured JSON from bridge --dump-snapshots")
    parser.add_argument("--draws", type=int, default=12)
    args = parser.parse_args()
    data = json.loads(args.snapshot.read_text(encoding="utf-8"))
    if data.get("rng_state") is None:
        parser.error("no rng_state field: capture a snapshot with the updated patched SWF")
    try:
        rng = GameRNG.from_snapshot(data)
        draws = rng.peek(args.draws)
    except ValueError as e:
        parser.error(str(e))
    first = data.get("rng_at_request")
    print(f"Snapshot ID: {data.get('id', '?')}, weapon: {data.get('weapon', '?')}")
    print(f"RNG at snapshot send: seed={rng.seed:g}, counter={rng.counter}")
    if first is not None:
        print(f"RNG at menu selection: seed={first.get('seed')}, counter={first.get('counter')}")
        print(f"Counter drift while scanning: {data.get('rng_counter_drift', '?')}")
    print("Hypothetical future raw RNG draws (NOT confirmed firing draws):")
    for i, value in enumerate(draws, 1):
        print(f"  {i:3}: {value:.16f}")
    print("WARNING: RNG is not frozen; no exact fire-time sequence or 1:1 physics is established.")


if __name__ == "__main__":
    main()
