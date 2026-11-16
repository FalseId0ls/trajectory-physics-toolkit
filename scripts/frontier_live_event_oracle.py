#!/usr/bin/env python3
"""Compare source-ordered GroundBreaker character frames with original AIR.

This tool compares the live game snapshots/scene frames in supplied shot
traces with the current Python replay, using the ORIGINAL game's recorded
main collision as the anchor. No modeled main impact or RNG is substituted.
It reports the FIRST model-vs-AIR divergence for each sampled unit and
for ordered main/shard explosions. It is diagnostic, not game verification.

Usage:
  python3 scripts/frontier_live_event_oracle.py SNAPSHOT.json TRACE.json
  python3 scripts/frontier_live_event_oracle.py SNAPSHOT.json TRACE.json --output diff.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from bridge import Terrain, Worm, Impact
from game_rng import GameRNG
from shards import run_sample


def _unit_by_id(units: list, ident: str):
    return next((u for u in units if str(u.get("id")) == ident), None)


def _game_frame_anchor(trace: dict) -> tuple[int | None, int | None]:
    events = trace.get("terrain_damage_events", [])
    if not events:
        return None, None
    source_frame = events[0].get("scene_frame")
    if isinstance(source_frame, int):
        # New SWF: sampled INSIDE the actual terrain-damage callback.
        # This is exact source timing, unlike the old stage-frame bracket.
        return source_frame, 0
    start_ms = events[0].get("elapsed_ms")
    if not isinstance(start_ms, (int, float)):
        return None, None
    # Native ENTER_FRAME samples can occur before or after the same
    # scene processor tick. Only accept a near-in-time post-explosion
    # sample: missing recordings must not create a guessed scene frame.
    later = [f for f in trace.get("samples", [])
             if isinstance(f.get("scene_frame"), int)
             and isinstance(f.get("elapsed_ms"), (int, float))
             and 0 <= f["elapsed_ms"] - start_ms <= 75]
    if not later:
        return None, None
    first = min(later, key=lambda f: f["elapsed_ms"])
    return int(first["scene_frame"]), int(first["elapsed_ms"] - start_ms)


def compare(snapshot: dict, trace: dict) -> dict:
    if snapshot.get("weapon") != "GroundBreaker" or trace.get("weapon") != "GroundBreaker":
        raise ValueError("GroundBreaker snapshot and AIR shot trace required")
    if str(snapshot.get("id")) != str(trace.get("snapshot_id")):
        raise ValueError("snapshot/trace shot IDs do not match")
    if snapshot.get("rng_state") != trace.get("rng_at_snapshot"):
        raise ValueError("AIR snapshot/trace RNG anchors disagree")
    if str(snapshot.get("target_id")) != str(trace.get("target_id")):
        raise ValueError("snapshot/trace target IDs disagree")
    events = trace.get("terrain_damage_events", [])
    if not isinstance(events, list) or not events:
        raise ValueError("AIR trace lacks observed main terrain explosion")
    main = events[0]
    if not str(main.get("source_kind", "")).endswith("::GroundBreakerMissile"):
        raise ValueError("first AIR terrain damage is not GroundBreakerMissile")
    velocity = main.get("source_physics")
    if not isinstance(velocity, dict) or not all(k in velocity for k in ("dx", "dy")):
        raise ValueError("AIR main impact needs observed dx and dy")

    terrain = Terrain.from_snapshot(snapshot["terrain"])
    permanent = Terrain.from_permanent_snapshot(snapshot["terrain"])
    worms = [Worm.from_snapshot(w, terrain) for w in snapshot["worms"]]
    target = next(
        (w for w in worms if w.id == str(snapshot["target_id"])), None)
    shooter = next(
        (w for w in worms if w.id == str(snapshot["shooter"]["id"])), None)
    if target is None or shooter is None:
        raise ValueError("captured shooter or selected target is missing")
    impact = Impact(main["x"], main["y"], None,
                    velocity["dx"], velocity["dy"])
    detail = {"include_frames": True, "include_event_order": True}
    drowned, allied_drowning, _ = run_sample(
        terrain, permanent, impact, target, worms,
        snapshot["gravity"], snapshot["explosion_radius"],
        snapshot["damage"], snapshot["damage_radius"],
        GameRNG.from_snapshot(snapshot),
        trace_out=detail, shooter=shooter)

    main_frame, delay_ms = _game_frame_anchor(trace)
    observed = {}
    for frame in trace.get("samples", []):
        number = frame.get("scene_frame")
        if isinstance(number, int) and number not in observed:
            observed[number] = frame

    pairs = 0
    first_mismatch = None
    per_unit = {}
    for index, model_frame in enumerate(detail.get("frames", [])):
        if main_frame is None:
            break
        air_frame = main_frame + index + 1
        air = observed.get(air_frame)
        if air is None:
            continue
        simulated_units = {
            str(unit["id"]): unit
            for unit in model_frame["worms"]
        }
        for original in air.get("units", []):
            if not isinstance(original, dict):
                continue
            ident = str(original.get("id", ""))
            modeled = simulated_units.get(ident)
            if modeled is None:
                continue
            pairs += 1
            compare_fields = ("x", "y", "hp")
            diffs = {
                key: {"original": original.get(key), "python": modeled.get(key)}
                for key in compare_fields
                if original.get(key) is not None
                and abs(float(original[key]) - float(modeled[key])) > 1e-6
            }
            model_state = original.get("model_state")
            if isinstance(model_state, dict):
                for key in ("rolling", "crawling", "rollable"):
                    if key in model_state and key in modeled:
                        if model_state[key] != modeled[key]:
                            diffs[key] = {
                                "original": model_state[key],
                                "python": modeled[key],
                            }
            if diffs:
                row = {
                    "scene_frame": air_frame,
                    "python_tick": index,
                    "unit_id": ident,
                    "differences": diffs,
                }
                per_unit.setdefault(ident, row)
                if first_mismatch is None or (
                    air_frame, ident
                ) < (first_mismatch["scene_frame"],
                     first_mismatch["unit_id"]):
                    first_mismatch = row

    modeled_explosions = detail.get("explosions", [])
    explosion_differences = []
    explosion_frame_differences = []
    for index in range(max(len(events), len(modeled_explosions))):
        actual = events[index] if index < len(events) else None
        modeled = modeled_explosions[index] if index < len(modeled_explosions) else None
        source = ([actual.get("x"), actual.get("y"), actual.get("radius")]
                  if actual else None)
        predicted = ([modeled.get("x"), modeled.get("y"),
                      modeled.get("crater_radius")] if modeled else None)
        if source != predicted:
            explosion_differences.append({
                "sequence_index": index,
                "air": source, "python": predicted,
            })
        if (main_frame is not None and actual is not None
                and modeled is not None
                and isinstance(actual.get("scene_frame"), int)):
            predicted_frame = main_frame + modeled["frame"] + 1
            if actual["scene_frame"] != predicted_frame:
                explosion_frame_differences.append({
                    "sequence_index": index,
                    "air_scene_frame": actual["scene_frame"],
                    "python_scene_frame": predicted_frame,
                })
    return {
        "snapshot_id": snapshot["id"],
        "weapon": "GroundBreaker",
        "verification": "NOT_VERIFIED",
        "original_air_recorded": True,
        "game_main_frame_anchor": main_frame,
        "game_anchor_delay_ms": delay_ms,
        "frame_alignment_available": main_frame is not None,
        "observed_unit_frame_pairs": pairs,
        "first_unit_state_mismatch": first_mismatch,
        "first_mismatch_per_unit": per_unit,
        "observed_explosions": len(events),
        "modeled_explosions": len(modeled_explosions),
        "explosion_mismatches": explosion_differences,
        "exact_observed_explosion_frame_mismatches": explosion_frame_differences,
        "model_enemy_drowned": bool(drowned),
        "model_ally_drowned": bool(allied_drowning),
        "source_scheduled_events": len(detail.get("source_event_order", [])),
        "unit_custom_damage_calls": len(detail.get("unit_custom_damage", [])),
        "unverified_crawl_event_receivers": bool(
            detail.get("source_crawl_event_unverified")),
        "missing_scene_subsystems": [
            "Flash BEST-quality ERASE raster",
            "complete Scene object cache and arbitrary event listeners",
            "dynamic AIR event receiver behavior",
            "fire-time RNG proof",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = compare(
        json.loads(args.snapshot.read_text(encoding="utf-8")),
        json.loads(args.trace.read_text(encoding="utf-8")))
    text = json.dumps(report, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
