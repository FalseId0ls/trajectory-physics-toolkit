#!/usr/bin/env python3
"""Differential replay: exact captured RNG, unmodified production physics.

Records modeled main/shard contacts, unit coordinates/velocities before
and after explosions, movement ticks, and aligns them to recorded AIR
damage events. Source shot parity is NEVER inferred from total HP alone.

Usage: python3 siege_live_diff.py SNAPSHOT.json SHOT-TRACE.json
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from unittest.mock import patch

from game_rng import GameRNG
import siege_destroyer as siege


def observed_zero_dx_target_moves(trace: dict, target_id: str) -> list[dict]:
    """Find sampled X displacement while both snapshots report zero dx.

    Report OBSERVED positions and velocities, not a guessed cause.
    Rolling, crawling, contact correction, scene mutation, and unseen
    intermediate physics updates are all possible explanations.
    """
    transitions = []
    previous = None
    for frame in trace.get("samples", []):
        target = next((w for w in frame.get("units", [])
                       if isinstance(w, dict)
                       and str(w.get("id")) == str(target_id)), None)
        if target is None:
            continue
        phys = target.get("physics") or {}
        model = target.get("model_state") or {}
        try:
            current = {
                "ms": frame.get("elapsed_ms"),
                "scene_frame": frame.get("scene_frame"),
                "x": int(target["x"]), "y": int(target["y"]),
                "dx": float(phys.get("dx", target.get("speed_x"))),
                "hp": float(target["hp"]),
                # The patched SWF nests the original UnitPhysicModel
                # fields inside model_state; they are NOT unit top-level.
                "rolling": model.get("rolling", target.get("rolling")),
                "rollable": model.get("rollable", target.get("rollable")),
                "crawling": model.get("crawling", target.get("crawling")),
                "model_stable": model.get("model_stable"),
                "unit_stable": model.get("unit_stable"),
                "ground_probe": target.get("ground_probe"),
            }
        except (TypeError, ValueError, KeyError):
            previous = None
            continue
        # Do not join two different battle scenes or post-turn resets.
        # Scene frame counter may wrap/reinitialize between observations.
        frames_known = (
            previous is not None
            and isinstance(previous["scene_frame"], int)
            and isinstance(current["scene_frame"], int)
        )
        contiguous_scene = (
            previous is not None
            and (not frames_known or
                 0 <= current["scene_frame"] - previous["scene_frame"] <= 1)
        )
        if (contiguous_scene and current["x"] != previous["x"]
                and current["hp"] == previous["hp"]
                and current["dx"] == previous["dx"] == 0.0):
            transitions.append({
                "before": previous, "after": current,
                "status": "observed_zero_dx_displacement",
                "explanation": "cause unknown; compare rolling, crawling, "
                               "collision corrections and event order",
            })
        previous = current
    return transitions


def replay(snapshot: dict, trace: dict) -> dict:
    if snapshot.get("weapon") != "Mortar" or trace.get("weapon") != "Mortar":
        raise ValueError("requires Mortar snapshot and shot trace")
    if snapshot.get("id") != trace.get("snapshot_id"):
        raise ValueError("mismatched snapshot IDs")
    if snapshot.get("rng_state") != trace.get("rng_at_snapshot"):
        raise ValueError("mismatched RNG anchors")
    if str(snapshot.get("target_id")) != str(trace.get("target_id")):
        raise ValueError("mismatched target IDs")
    if int(trace.get("predicted_power", 0)) != siege.SHELL_POWER:
        raise ValueError("Mortar power not confirmed as fixed 30")
    angle = float(trace["predicted_angle"])
    if not math.isfinite(angle):
        raise ValueError("invalid selected angle")
    # Mortar charge is always zero; it is NOT the signed aim tap index.
    # Match maximize_mortar_damage's exact barrel-origin lookup.
    current = float(snapshot["current_angle"])
    step = float(snapshot["angle_step"])
    direction = int(snapshot["direction"])
    if step <= 0 or direction not in (-1, 1):
        raise ValueError("invalid aim grid")
    taps = int(round((angle - current) / (direction * step)))
    legal_angle = current + (taps * direction * step)
    if abs(legal_angle - angle) > 0.00001:
        raise ValueError("recorded angle not on captured aim grid")
    if str(taps) not in snapshot.get("launch_origins", {}):
        raise ValueError("barrel origin unavailable for actual signed taps")
    target_id = str(snapshot["target_id"])
    explosions, projectile_steps, worm_steps, spawns = [], [], [], []
    model_unit_states = {}
    original_explode = siege.explode
    original_step_ammo = siege._step_ammo
    original_step_worm = siege.step_worm
    original_shards = siege._clever_shards

    def worm_state(w):
        return {"x": w.x, "y": w.y, "px": w.px, "py": w.py,
                "dx": w.dx, "dy": w.dy, "hp": w.hp, "state": w.state}

    def record_explode(world, bx, by, crater, damage, radius,
                       worms, shards, **kw):
        target = next(w for w in worms if w.ident == target_id)
        before = worm_state(target)
        details = kw.get("trace_out")
        index = len(details.get("damage_events", [])) if details else 0
        result = original_explode(
            world, bx, by, crater, damage, radius, worms, shards, **kw)
        events = details.get("damage_events", [])[index:] if details else []
        # Record all impacted/adjacent worms (allied, enemy, shooter).
        # Their HP and movement matter for FULL game-state parity.
        for worm in worms:
            model_unit_states[worm.ident] = worm_state(worm)
        explosions.append({
            "tick": kw.get("frame_tick"),
            "kind": "main" if damage == 50 and radius == 90 else "shard",
            "source": [bx, by], "raw_damage": damage,
            "target_before": before, "target_after": worm_state(target),
            "target_events": [dict(e) for e in events
                              if e.get("worm") == target_id],
            "all_events": [dict(e) for e in events],
        })
        return result

    def record_ammo(ammo, world, units):
        state = {"kind": ammo.kind, "x": ammo.body.x,
                 "y": ammo.body.y, "px": ammo.body.px,
                 "py": ammo.body.py, "dx": ammo.body.dx, "dy": ammo.body.dy}
        impact = original_step_ammo(ammo, world, units)
        projectile_steps.append({
            **state, "after_x": ammo.body.x, "after_y": ammo.body.y,
            "after_dx": ammo.body.dx, "after_dy": ammo.body.dy,
            "impact": [impact.x, impact.y] if impact else None,
            "victim": impact.victim if impact else None})
        return impact

    def record_worm(world, worm, gravity, trace_out=None, frame_tick=-1):
        before = worm_state(worm) if worm.ident == target_id else None
        result = original_step_worm(
            world, worm, gravity, trace_out, frame_tick)
        model_unit_states[worm.ident] = worm_state(worm)
        if before is not None and before != worm_state(worm):
            worm_steps.append({"tick": frame_tick, "before": before,
                               "after": worm_state(worm)})
        return result

    def record_shards(*args, **kwargs):
        new = original_shards(*args, **kwargs)
        for i, ammo in enumerate(new):
            spawns.append({
                "index": i, "x": ammo.body.x, "y": ammo.body.y,
                "px": ammo.body.px, "py": ammo.body.py,
                "dx": ammo.body.dx, "dy": ammo.body.dy})
        return new

    with (patch.object(siege, "explode", record_explode),
          patch.object(siege, "_step_ammo", record_ammo),
          patch.object(siege, "step_worm", record_worm),
          patch.object(siege, "_clever_shards", record_shards)):
        try:
            modeled = siege._shot(
                snapshot, angle, taps, GameRNG.from_snapshot(snapshot))
            error = None
        except siege._Unknown as exc:
            modeled, error = None, "UNKNOWN: " + str(exc)
        except (ValueError, KeyError, TypeError) as exc:
            modeled, error = None, type(exc).__name__ + ": " + str(exc)

    observed = [
        {"kind": "main" if str(e.get("source_kind", "")).endswith(
            "::MortarMissile") else "shard",
         "source": e.get("source_position"),
         "victim": e.get("victim_position"),
         "power": e.get("event_power"),
         "hp_after": e.get("hp_at_event"),
         "elapsed_ms": e.get("elapsed_ms")}
        for e in trace.get("damage_events", [])
        if str(e.get("victim_id")) == target_id
    ]
    # Greedy nearest by source type and impact, without assuming Shard
    # IDs are unique. Missing events remain missing, not zero damage.
    remaining = [e for e in explosions if e["target_events"]]
    aligned = []
    for real in observed:
        choices = [
            (math.hypot(m["source"][0] - real["source"][0],
                        m["source"][1] - real["source"][1]), m)
            for m in remaining if m["kind"] == real["kind"]
            and isinstance(real["source"], list)]
        distance, model = min(choices, key=lambda t: t[0]) if choices else (None, None)
        if model is not None:
            remaining.remove(model)
        aligned.append({
            "real": real, "modeled": model,
            "impact_error_px": round(distance, 4) if distance is not None else None,
        })
    init_hp = next(w["hp"] for w in snapshot["worms"]
                   if str(w["id"]) == target_id)
    final = next((w for w in trace["samples"][-1].get("units", [])
                  if str(w.get("id")) == target_id), None)
    game_unit_states = {
        str(w["id"]): w for w in trace["samples"][-1].get("units", [])
        if isinstance(w, dict) and "id" in w
    }
    all_unit_discrepancies = []
    for ident, state in model_unit_states.items():
        game = game_unit_states.get(ident)
        if game is None:
            all_unit_discrepancies.append(
                {"id": ident, "status": "not_observed_at_end",
                 "model": state})
            continue
        all_unit_discrepancies.append({
            "id": ident, "status": "compared",
            "hp_delta_model_minus_game": round(state["hp"] - game["hp"], 5),
            "x_delta_model_minus_game": state["x"] - game["x"],
            "y_delta_model_minus_game": state["y"] - game["y"],
            "modeled": state,
            "observed": game,
        })
    real_craters = [
        {"kind": "main" if str(e.get("source_kind", "")).endswith(
            "::MortarMissile") else "shard" if str(e.get("source_kind", ""))
            .endswith("::Shard") else "other",
         "source": [e.get("x"), e.get("y")],
         "radius": e.get("radius"),
         "elapsed_ms": e.get("elapsed_ms"),
         "trace_uid": e.get("source_trace_uid")}
        for e in trace.get("terrain_damage_events", [])
        if isinstance(e, dict)
    ]
    crater_pairs = []
    for n, source_crater in enumerate(real_craters):
        modeled_crater = explosions[n] if n < len(explosions) else None
        crater_pairs.append({
            "observed": source_crater,
            "modeled": ({"kind": modeled_crater["kind"],
                         "source": modeled_crater["source"]}
                        if modeled_crater else None),
            "match": bool(
                modeled_crater
                and modeled_crater["kind"] == source_crater["kind"]
                and modeled_crater["source"] == source_crater["source"])
        })
    return {
        "snapshot_id": snapshot["id"], "target_id": target_id,
        "captured_rng": snapshot["rng_state"],
        "captured_seed_prediction": trace.get("predicted_snapshot_seed_damage"),
        "signed_aim_taps": taps,
        "actual_loss": init_hp - final["hp"] if final else None,
        "actual_target_final": final,
        "model": modeled, "replay_error": error,
        "modeled_target_hits": [e for e in explosions if e["target_events"]],
        "modeled_all_explosions": explosions,
        "real_target_hits": observed, "nearest_hit_pairs": aligned,
        "unmatched_modeled_hits": remaining, "shard_launches": spawns,
        "projectile_ticks": projectile_steps, "target_movement_ticks": worm_steps,
        "observed_target_zero_dx_moves":
            observed_zero_dx_target_moves(trace, target_id),
        "all_unit_differences": all_unit_discrepancies,
        "real_ground_damage_events": real_craters,
        "ordered_ground_damage_pairs": crater_pairs,
        "ground_damage_capture_error": trace.get(
            "terrain_damage_capture_error"),
        "verification": "NOT_VERIFIED",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    snap = json.loads(args.snapshot.read_text())
    trace = json.loads(args.trace.read_text())
    result = replay(snap, trace)
    if args.summary:
        result = {k:v for k,v in result.items()
                  if k not in ("projectile_ticks", "target_movement_ticks",
                               "modeled_all_explosions")}
    rendered = json.dumps(result, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(rendered + "\n")
    print(rendered)


if __name__ == "__main__":
    main()
