#!/usr/bin/env python3
"""Summarize a recorded real-shot RNG/HP trace from the AIR client.

The first inactive-crosshair/unstable frame is only frame-level evidence;
it is NOT an atomic pre-fire hook. Therefore even a matching observed RNG
state is insufficient to certify the actual projectile's random sequence.

Usage:
    python3 shot_trace_report.py snapshots/shot-trace-12345.json
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def _unit_at(sample: dict, ident: str) -> dict | None:
    units = sample.get("units")
    if not isinstance(units, list):
        return None
    return next((u for u in units if isinstance(u, dict)
                 and str(u.get("id")) == ident), None)


def report(trace: dict) -> dict:
    if not isinstance(trace, dict) or trace.get("type") != "shot_trace":
        raise ValueError("not a Wormix shot_trace JSON")
    samples = trace.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ValueError("shot trace has no observed frames")
    target_id = str(trace.get("target_id"))
    source_rng = trace.get("rng_at_snapshot")
    trigger_ms = trace.get("trigger_elapsed_ms")
    before = next((s for s in reversed(samples)
                   if trigger_ms is not None and
                   s.get("elapsed_ms", float("inf")) < trigger_ms
                   and s.get("rng") is not None), None)
    after = next((s for s in samples
                  if trigger_ms is not None and
                  s.get("elapsed_ms", -1) >= trigger_ms
                  and s.get("rng") is not None), None)
    first_change = next((s for s in samples if isinstance(s.get("rng"), dict)
                         and isinstance(source_rng, dict)
                         and (s["rng"].get("seed"), s["rng"].get("counter"))
                         != (source_rng.get("seed"), source_rng.get("counter"))), None)
    last = samples[-1]
    observed = _unit_at(last, target_id)
    initial = next((w for w in trace.get("initial_worms", []) if
                    isinstance(w, dict) and str(w.get("id")) == target_id), None)
    water_y = trace.get("water_y")
    observed_alive = (
        observed is not None
        and isinstance(observed.get("hp"), (int, float))
        and observed["hp"] > 0
        and isinstance(observed.get("y"), (int, float))
        and isinstance(water_y, (int, float))
        and math.isfinite(float(water_y))
        and observed["y"] < water_y
    )
    # If a worm disappears we cannot infer whether it drowned or was killed
    # by damage, and some game state changes may remove it before resolution.
    if observed_alive:
        assessment = "alive_above_water_after_observation"
    elif observed is None:
        assessment = "target_not_present_at_last_frame_unknown_cause"
    else:
        assessment = "target_seen_outcome_not_confirmed"
    return {
        "snapshot_id": trace.get("snapshot_id"),
        "weapon": trace.get("weapon"),
        "target_id": target_id,
        "predicted_seeded_enemy_drowned": trace.get("predicted_seeded_enemy_drowned"),
        "observed_frames": len(samples),
        "observed_duration_ms": last.get("elapsed_ms"),
        "event_detection": trace.get("event_reason"),
        "event_is_frame_approximation": True,
        "snapshot_rng": source_rng,
        "pre_event_sample_rng": before.get("rng") if before else None,
        "first_event_sample_rng": after.get("rng") if after else None,
        "first_rng_difference_elapsed_ms": (first_change.get("elapsed_ms")
                                             if first_change else None),
        "rng_difference_was_before_observed_event": (
            bool(first_change and trigger_ms is not None
                 and first_change.get("elapsed_ms", float("inf")) < trigger_ms)),
        "initial_target_hp": initial.get("hp") if initial else None,
        "last_observed_target": observed,
        "observed_assessment": assessment,
        "prediction_contradicted": (
            bool(trace.get("predicted_seeded_enemy_drowned") and observed_alive)),
        "fire_time_rng_verified": False,
        "physics_parity_verified": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace_file", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.trace_file.read_text(encoding="utf-8"))
        result = report(data)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    if result["prediction_contradicted"]:
        print("WARNING: target remained alive above water, contrary to "
              "the previous seed-conditioned model.", flush=True)
    print("Fire-time RNG was NOT atomically recorded; the frame samples "
          "cannot establish 100%-accurate trajectories.", flush=True)


if __name__ == "__main__":
    main()
