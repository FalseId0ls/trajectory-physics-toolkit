#!/usr/bin/env python3
"""Compare REAL AIR frame/physics trace to the Python Fugas model.

Requires one existing snapshot-*.json and one shot-trace-*.json from the
same shot. The oracle is the original running AIR game: this report never
calls approximate model results "verified" merely because tests pass.

The game exposes getAllObjects(), physics bounce/hit_wall/stop_moving
events and hitTestPoint; the patched SWF records their observed values.
Frames are sampled, not atomic sub-step events. Only a true original
engine clone could prove every intermediate collision and event.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import statistics

from bridge import Impact, Terrain, Worm, simulate
from game_rng import GameRNG
from shards import run_sample
from shot_trace_report import report as outcome_report


def _component(status: str, **details) -> dict:
    return {"status": status, "engine_verified": False, **details}


def _objects(trace, needle):
    items = []
    for frame in trace.get("samples", []):
        for obj in frame.get("objects", []):
            if needle in str(obj.get("kind", "")):
                items.append((float(frame["elapsed_ms"]), obj))
    return items


def _by_id(rows):
    found = {}
    for elapsed, obj in rows:
        ident = str(obj.get("id", ""))
        found.setdefault(ident, []).append((elapsed, obj))
    return found


def _vector_diff(a, b):
    return math.hypot(float(a[0]) - float(b[0]),
                      float(a[1]) - float(b[1]))


def _probe_points(probes: list) -> list[tuple[int, int]]:
    points = []
    for section in probes:
        cx, cy = int(section["cx"]), int(section["cy"])
        step = int(section["spacing"])
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                points.append((cx + dx * step, cy + dy * step))
    return points


def _probe_bits(probes: list) -> list[bool]:
    bits = []
    for section in probes:
        pattern = str(section["bits"])
        if len(pattern) != 25 or any(c not in "01" for c in pattern):
            raise ValueError("terrain probe pattern must contain 25 bits")
        bits.extend(c == "1" for c in pattern)
    return bits


def _num(data, key):
    value = data.get(key)
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"bad numeric {key}")
    return float(value)


def _recommended_impact_confirmed_by_shards(snapshot, trace, pieces, main):
    """Use the original recommended impact ONLY when all ten original
    shard initial XY/velocity pairs match deterministic source RNG.

    Physics-oracle missile reconstruction starts from a ROUNDED sampled
    integer XY (not original PhysParams.px/py), which can change impact
    by a pixel and thereby change shard terrain contacts and HP.
    A successful 10/10 shard match independently validates the original
    recommendation's exact explosion pixel and impact flight angle.
    """
    from shards import SHARDS_COUNT, spawn_shards

    predicted = trace.get("predicted_impact")
    if (not isinstance(predicted, list) or len(predicted) != 2
            or not all(isinstance(a, int) and not isinstance(a, bool)
                       for a in predicted)
            or len(pieces) != SHARDS_COUNT or not main
            or not isinstance(snapshot.get("rng_state"), dict)):
        return None
    try:
        last_projectile = main[-1][1]
        vx, vy = _num(last_projectile, "vx"), _num(last_projectile, "vy")
        candidate = Impact(predicted[0], predicted[1], None, vx, vy)
        rng = GameRNG.from_snapshot(snapshot)
        generated = spawn_shards(candidate, math.atan2(vy, vx), rng)
        actual = [rows[0][1] for rows in pieces.values() if rows]
        if len(actual) != SHARDS_COUNT:
            return None
        # Multiset match rather than guessing how game object IDs map to
        # fragment spawn indices; repeated spawn pixels are permitted.
        for launched in generated:
            match = next((i for i, observed in enumerate(actual)
                          if int(_num(observed, "x")) == launched.x
                          and int(_num(observed, "y")) == launched.y
                          and abs(_num(observed, "vx") - launched.dx) < .0001
                          and abs(_num(observed, "vy") - launched.dy) < .0001),
                         None)
            if match is None:
                return None
            actual.pop(match)
        return candidate
    except (ValueError, TypeError, OverflowError, KeyError):
        return None


def _compare_shard_detonations(trace: dict, model_trace: dict | None) -> dict:
    """Compare actual terrain-damage callbacks to modeled explosions.

    The game records GroundBreakerMissile/BouncingShard impact XY at the
    explosion callback, independently of sampled visual frames. Align
    BouncingShard explosions by chronological fuse order, not wall-clock
    time: AIR render/frame timings are not exact substep timestamps.
    This does NOT verify unobserved physics, ground raster or callbacks.
    """
    raw = trace.get("terrain_damage_events", [])
    actual = sorted(
        (e for e in raw
         if isinstance(e, dict) and
         "BouncingShard" in str(e.get("source_kind", "")) and
         all(isinstance(e.get(k), (int, float)) and
             not isinstance(e[k], bool) for k in ("x", "y", "elapsed_ms"))),
        key=lambda e: e["elapsed_ms"],
    ) if isinstance(raw, list) else []
    modeled = ((model_trace or {}).get("explosions") or [])[1:]
    pairs = []
    for idx, (game, sim) in enumerate(zip(actual, modeled), start=1):
        distance = _vector_diff((game["x"], game["y"]),
                                (sim["x"], sim["y"]))
        pairs.append({
            "shard_ordinal": idx,
            "game_source_trace_uid": game.get("source_trace_uid"),
            "game_elapsed_ms": game["elapsed_ms"],
            "game_xy": [game["x"], game["y"]],
            "model_frame": sim.get("frame"),
            "model_xy": [sim["x"], sim["y"]],
            "error_px": round(distance, 6),
        })
    first = next((p for p in pairs if p["error_px"] != 0), None)
    complete = len(actual) == 10 and len(modeled) == 10
    if first is not None:
        status = "detonation_position_diverges"
    elif not complete:
        status = "incomplete_detonation_comparison"
    else:
        status = "observed_detonation_positions_agree"
    return {
        "detonation_position_status": status,
        "real_shard_detonations": len(actual),
        "modeled_shard_detonations": len(modeled),
        "first_detonation_mismatch": first,
        "paired_detonation_errors_px": [p["error_px"] for p in pairs],
        "detonation_comparison_pairs": pairs,
        "detonation_alignment": "chronological_shard_fuse_order_not_wall_time",
        "detonation_positions_engine_verified": False,
    }


def _compare_shard_sampled_paths(trace: dict, pieces: dict,
                                 model_trace: dict | None) -> dict:
    """Diagnose the first sampled state difference of each real shard.

    Match identity using a complete source RNG spawn (integer XY and
    velocity), never object ID order. Compare unique AIR physics states
    against the model's tick sequence with a small forward alignment
    window because ENTER_FRAME render samples repeat/skip physics ticks.
    This is observational, not proof of unobserved substeps.
    """
    modeled_spawns = (model_trace or {}).get("shard_spawns", ())
    modeled_frames = (model_trace or {}).get("frames", ())
    if not modeled_spawns or not modeled_frames:
        return {"shard_path_status": "model_path_unavailable",
                "shard_paths_compared": 0, "shard_path_first_mismatch": None,
                "shard_subpixel_states_compared": 0,
                "shard_subpixel_first_mismatch": None,
                "shard_path_engine_verified": False}
    deaths = {
        e.get("source_trace_uid"): float(e["elapsed_ms"])
        for e in trace.get("terrain_damage_events", ())
        if isinstance(e, dict)
        and "BouncingShard" in str(e.get("source_kind", ""))
        and isinstance(e.get("elapsed_ms"), (int, float))
    }
    mapped = []
    used = set()
    for observed_id, measured in pieces.items():
        if not measured:
            continue
        first = measured[0][1]
        choices = []
        for i, spawn in enumerate(modeled_spawns):
            if i in used:
                continue
            try:
                pos_delta = _vector_diff(
                    (_num(first, "x"), _num(first, "y")),
                    (spawn["x"], spawn["y"]))
                vel_delta = _vector_diff(
                    (_num(first, "vx"), _num(first, "vy")),
                    (spawn["vx"], spawn["vy"]))
                choices.append((pos_delta + vel_delta, i, pos_delta,
                                vel_delta))
            except (KeyError, TypeError, ValueError):
                continue
        if not choices:
            continue
        _, index, position_error, velocity_error = min(choices)
        # The observed shard must be sampled at its actual initial spawn;
        # otherwise a later frame cannot independently identify its index.
        if position_error > 0 or velocity_error > .0002:
            continue
        mapped.append((observed_id, index, measured))
        used.add(index)

    comparisons = []
    for observed_id, index, measured in mapped:
        spawn = modeled_spawns[index]
        model_states = [{
            "tick": -1, "x": spawn["x"], "y": spawn["y"],
            "px": float(spawn["x"]), "py": float(spawn["y"]),
            "vx": spawn["vx"], "vy": spawn["vy"],
        }]
        for frame in modeled_frames:
            try:
                shard = frame["shards"][index]
                if not shard["live"]:
                    break
                model_states.append({"tick": frame["tick"], **shard})
            except (KeyError, TypeError, IndexError):
                break
        cursor, seen, first_difference, compared = 0, set(), None, 0
        first_subpixel_difference = None
        subpixel_states_compared = 0
        uid = measured[0][1].get("trace_uid")
        last_ms = deaths.get(uid, math.inf)
        for elapsed, observed in measured:
            if elapsed >= last_ms:
                break
            try:
                state = (_num(observed, "x"), _num(observed, "y"),
                         _num(observed, "vx"), _num(observed, "vy"))
            except (KeyError, TypeError, ValueError):
                continue
            # Original AIR records PhysParams.px/py as 1e-7 precision.
            # Keep observations with identical rounded XY and velocity but
            # different fractional coordinates: these can diverge before
            # any pixel-level mismatch or bounce event appears.
            try:
                fractional = (_num(observed, "px"), _num(observed, "py"))
            except (KeyError, TypeError, ValueError):
                fractional = None
            identity = state + fractional if fractional is not None else state
            if identity in seen:
                continue
            seen.add(identity)
            # The real and modeled tick counts can be offset at attachment,
            # and render frames may skip a physics tick. Beyond this small
            # window the result is UNALIGNED, not a proved collision fault.
            window = model_states[cursor:cursor + 9]
            if not window:
                first_difference = {"elapsed_ms": elapsed,
                                    "reason": "model_path_exhausted",
                                    "game_state": list(state)}
                break
            ranked = sorted(
                ((_vector_diff(state[:2], (m["x"], m["y"]))
                  + _vector_diff(state[2:], (m["vx"], m["vy"])), m)
                 for m in window),
                key=lambda pair: pair[0])
            error, nearest = ranked[0]
            xy_error = _vector_diff(state[:2],
                                    (nearest["x"], nearest["y"]))
            velocity_error = _vector_diff(
                state[2:], (nearest["vx"], nearest["vy"]))
            if (fractional is not None
                    and isinstance(nearest.get("px"), (int, float))
                    and isinstance(nearest.get("py"), (int, float))):
                subpixel_states_compared += 1
                fractional_error = _vector_diff(
                    fractional, (nearest["px"], nearest["py"]))
                if (fractional_error > .00001
                        and first_subpixel_difference is None):
                    first_subpixel_difference = {
                        "elapsed_ms": elapsed,
                        "game_pxpy": list(fractional),
                        "model_pxpy": [nearest["px"], nearest["py"]],
                        "error_px": round(fractional_error, 7),
                        "matched_model_tick": nearest.get("tick")}
            if xy_error > 1.0 or velocity_error > .05:
                first_difference = {
                    "elapsed_ms": elapsed, "reason": "sampled_state_disagrees",
                    "game_state": list(state),
                    "model_state": dict(nearest),
                    "xy_error_px": round(xy_error, 6),
                    "velocity_error": round(velocity_error, 6)}
                break
            compared += 1
            cursor = model_states.index(nearest) + 1
        comparisons.append({
            "game_object_id": observed_id, "model_shard_index": index,
            "compared_unique_states": compared,
            "subpixel_states_compared": subpixel_states_compared,
            "first_subpixel_difference": first_subpixel_difference,
            "first_difference": first_difference,
        })
    mismatches = [
        e for e in comparisons if e["first_difference"] is not None
    ]
    first = min(mismatches,
                key=lambda e: e["first_difference"]["elapsed_ms"],
                default=None)
    subpixel = [e for e in comparisons
                if e.get("first_subpixel_difference") is not None]
    subpixel_first = min(
        subpixel,
        key=lambda e: e["first_subpixel_difference"]["elapsed_ms"],
        default=None)
    return {
        "shard_subpixel_first_mismatch": subpixel_first,
        "shard_subpixel_states_compared": sum(
            e["subpixel_states_compared"] for e in comparisons),
        "shard_path_status": ("sampled_path_disagrees" if first else
                              "sampled_paths_agree" if len(comparisons) == 10 else
                              "incomplete_path_comparison"),
        "shard_paths_compared": len(comparisons),
        "shard_path_first_mismatch": first,
        "shard_path_details": comparisons,
        "shard_path_engine_verified": False,
        "shard_path_alignment": "spawn_signature_and_forward_model_tick_window",
    }


def compare(snapshot: dict, trace: dict) -> dict:
    if snapshot.get("version") != 2 or trace.get("type") != "shot_trace":
        raise ValueError("expected v2 snapshot and shot_trace")
    if str(snapshot.get("id")) != str(trace.get("snapshot_id")):
        raise ValueError("snapshot/trace IDs do not match")
    if (isinstance(snapshot.get("rng_state"), dict)
            and isinstance(trace.get("rng_at_snapshot"), dict)
            and snapshot["rng_state"] != trace["rng_at_snapshot"]):
        raise ValueError("snapshot/trace RNG anchors disagree: likely files from different battles")
    if snapshot.get("weapon") == "Mortar" and trace.get("weapon") == "Mortar":
        from mortar_oracle import compare_mortar
        return compare_mortar(snapshot, trace)
    if snapshot.get("weapon") != "GroundBreaker" or trace.get("weapon") != "GroundBreaker":
        raise ValueError("this oracle supports GroundBreaker and Mortar only")
    observed = outcome_report(trace)
    samples = trace.get("samples", [])
    components = {}
    limitations = [
        "Original game events were observed only after our SWF hook was attached.",
        "ENTER_FRAME samples are not atomic physics substeps or pre-fire RNG hooks.",
        "Projectile spawn/cleanup and other engine events may occur between frames.",
        "Sampled terrain probes do not represent the entire destructible map.",
        "Original engine effects, buffs and every dynamic object are not cloned.",
    ]

    # The seed can be stable before firing, yet our model can still disagree
    # because the physics port and event ordering are incomplete.
    captured = snapshot.get("rng_state")
    sampled_rngs = [(f.get("elapsed_ms"), f["rng"])
                    for f in samples if isinstance(f.get("rng"), dict)]
    first_rng = sampled_rngs[0][1] if sampled_rngs else None
    first_drift = next((t for t, state in sampled_rngs
                        if isinstance(captured, dict) and
                        (state.get("seed"), state.get("counter")) !=
                        (captured.get("seed"), captured.get("counter"))), None)
    components["game_rng"] = _component(
        "observed_stream_only" if sampled_rngs else "not_observed",
        snapshot=captured, first_observed=first_rng,
        first_difference_ms=first_drift,
        counter_inferred_not_locked=True,
        note="A post-firing RNG change is expected, not proof of pre-fire drift.")

    # Actual game objects, not names assigned by the Python solver.
    missiles = _by_id(_objects(trace, "GroundBreakerMissile"))
    pieces = _by_id(_objects(trace, "BouncingShard"))
    actual_events = trace.get("physics_events", [])
    events_by_kind = Counter(str(x.get("type")) for x in actual_events
                             if isinstance(x, dict))
    components["other_game_events"] = _component(
        "partial_hooks" if actual_events else "no_event_callbacks_observed",
        real_events=dict(events_by_kind),
        object_cap_exceeded=bool(trace.get("object_cap_exceeded")),
        events_truncated=bool(trace.get("events_truncated")),
        object_sample_error=trace.get("object_sample_error"),
        event_capture_error=trace.get("event_capture_error"),
        event_types_hooked=["bounce", "hit_wall", "stop_moving"],
        note="Unhooked effects and event types remain unknown.")

    terrain = Terrain.from_snapshot(snapshot["terrain"])
    permanent_info = dict(snapshot["terrain"])
    permanent_info["data"] = snapshot["terrain"].get(
        "permanent_data", snapshot["terrain"]["data"])
    permanent = Terrain.from_permanent_snapshot(permanent_info)
    worms = [Worm.from_snapshot(w, terrain) for w in snapshot["worms"]]
    shooter = Worm.from_snapshot(snapshot["shooter"], terrain)
    target_id = str(trace.get("target_id"))
    target = next((w for w in worms if w.id == target_id), None)
    if target is None:
        raise ValueError("target not in original snapshot")

    observed_main = None
    game_main_collision = None
    modeled_impact = None
    if missiles:
        # The earliest tracked main projectile is the one associated with
        # the shot, unless another player launched one concurrently.
        _, main = min(missiles.items(), key=lambda pair: pair[1][0][0])
        observed_main = main
        observed_id = str(main[0][1].get("id"))
        for evt in actual_events:
            if (str(evt.get("object_id")) == observed_id and
                    evt.get("type") in ("hit_wall", "bounce")):
                game_main_collision = evt
                break
        first_ms, first_obj = main[0]
        states = []
        try:
            vx, vy = _num(first_obj, "vx"), _num(first_obj, "vy")
            modeled_impact = simulate(
                terrain, shooter, worms,
                math.atan2(vy, vx), math.hypot(vx, vy),
                _num(snapshot, "gravity"), _num(snapshot, "wind_ax"),
                start=(_num(first_obj, "x"), _num(first_obj, "y")),
                initial_velocity=(vx, vy), frame_states=states)
            deltas = [b["elapsed_ms"] - a["elapsed_ms"]
                      for a, b in zip(samples, samples[1:])
                      if b.get("elapsed_ms", 0) > a.get("elapsed_ms", 0)]
            frame_ms = statistics.median(deltas) if deltas else 16.67
            # ENTER_FRAME samples at ~60 Hz but the projectile advances
            # at ~30 Hz. Compare deduplicated game physics states to
            # sequential model ticks, not milliseconds/render_frame_ms.
            unique = []
            for elapsed, actual in main:
                signature = (actual["x"], actual["y"],
                             actual["vx"], actual["vy"])
                if not unique or signature != unique[-1][2]:
                    unique.append((elapsed, actual, signature))
            pre_move = [s for s in states if s["phase"] == "pre_move"]
            mismatch, compared, cursor = None, 0, 0
            for elapsed, actual, _ in unique:
                options = pre_move[cursor:cursor + 3]
                if not options:
                    break
                best = min(options, key=lambda s: _vector_diff(
                    (s["x"], s["y"]), (actual["x"], actual["y"])))
                error = _vector_diff(
                    (best["x"], best["y"]), (actual["x"], actual["y"]))
                compared += 1
                if error > 2.5:
                    mismatch = {"elapsed_ms": elapsed, "game": actual,
                                "model": best, "distance_pixels": round(error, 3)}
                    break
                cursor = pre_move.index(best) + 1
            components["main_flight"] = _component(
                "first_divergence" if mismatch else
                "sampled_positions_agree" if compared >= 3 else
                "insufficient_samples",
                observed_frames=len(main),
                unique_physics_states=len(unique), compared_frames=compared,
                first_mismatch=mismatch,
                model_impact=([modeled_impact.x, modeled_impact.y]
                              if modeled_impact else None),
                note="Unique physics states are compared by update order; "
                     "unobserved substeps and engine events remain unverified.")
        except (ValueError, TypeError, OverflowError) as exc:
            components["main_flight"] = _component(
                "not_comparable", error=str(exc))
    else:
        components["main_flight"] = _component(
            "main_missile_not_observed",
            note="No game GroundBreakerMissile objects were recorded.")

    if game_main_collision is not None and modeled_impact is not None:
        try:
            coords = (_num(game_main_collision, "physics_x"),
                      _num(game_main_collision, "physics_y"))
            distance = _vector_diff(
                coords, (modeled_impact.x, modeled_impact.y))
            components["terrain_collision"] = _component(
                "impact_disagrees" if distance > 2.5 else
                "sampled_impact_agrees",
                game_impact=list(coords),
                model_impact=[modeled_impact.x, modeled_impact.y],
                error_pixels=round(distance, 3))
        except (ValueError, TypeError):
            components["terrain_collision"] = _component(
                "collision_event_without_coordinates", event=game_main_collision)
    else:
        components["terrain_collision"] = _component(
            "no_matched_impact_event",
            game_event=game_main_collision,
            model_impact=([modeled_impact.x, modeled_impact.y]
                          if modeled_impact else None))

    # Compare each actual BouncingShard's first-seen state to the Python
    # model, then inspect modeled worm/damage/explosion and crater states.
    # For the model we prefer the measured collision point where available.
    components["ten_shards"] = _component(
        "ten_ids_observed" if len(pieces) == 10 else
        "partial_shard_observation" if pieces else
        "no_shard_objects_observed",
        observed_distinct_ids=len(pieces),
        expected_count=10,
        sample_counts={ident: len(rows) for ident, rows in pieces.items()})
    components["shard_collisions_and_explosions"] = _component(
        "event_count_only" if pieces or actual_events else "not_observed",
        actual_bounces=events_by_kind.get("bounce", 0),
        actual_hit_walls=events_by_kind.get("hit_wall", 0),
        actual_stop_moving=events_by_kind.get("stop_moving", 0),
        note="Cannot equate engine bounce event dispatch with every contact substep.")

    probes = [f for f in samples if f.get("terrain_probes")]
    model_trace = None
    if modeled_impact and isinstance(captured, dict):
        try:
            impact = modeled_impact
            if game_main_collision is not None:
                try:
                    impact = Impact(
                        int(_num(game_main_collision, "physics_x")),
                        int(_num(game_main_collision, "physics_y")), None,
                        _num(game_main_collision, "physics_vx"),
                        _num(game_main_collision, "physics_vy"))
                except (ValueError, TypeError):
                    pass
            # Prefer the aim's explosion pixel only if ALL TEN original
            # shard launch positions AND velocities independently prove it.
            # Otherwise retain the provisional sampled-missile reconstruction.
            observed_impact = _recommended_impact_confirmed_by_shards(
                snapshot, trace, pieces, observed_main)
            impact_source = "sampled_integer_missile_reconstruction"
            if observed_impact is not None:
                impact = observed_impact
                impact_source = "aim_impact_confirmed_by_ten_original_shards"
            components["ten_shards"]["postblast_impact_source"] = impact_source
            components["ten_shards"]["postblast_impact"] = [
                impact.x, impact.y]
            components["ten_shards"]["aim_impact_matches_all_ten_shards"] = (
                observed_impact is not None)
            model_trace = {}
            if probes:
                model_trace["probe_points"] = _probe_points(
                    probes[-1]["terrain_probes"])
            rng = GameRNG.from_snapshot(snapshot)
            drowned, ally_drowned, _path = run_sample(
                terrain, permanent, impact, target, worms,
                _num(snapshot, "gravity"),
                max(0, math.floor(_num(snapshot, "explosion_radius")) - 1),
                _num(snapshot, "damage"), _num(snapshot, "damage_radius"),
                rng, trace_out=model_trace, shooter=shooter)
            model_trace["predicted_drowned"] = drowned
            model_trace["predicted_ally_drowned"] = ally_drowned
            model_trace["conditional_game_seed"] = captured
            spawn_states = model_trace.get("shard_spawns", [])
            real_spawns = [rows[0][1] for rows in pieces.values()]
            if real_spawns and spawn_states:
                # No stable mapping from game IDs to the spawning index has
                # been proven; report nearest distances only, not 1:1 match.
                distances = [min(_vector_diff(
                    (g["x"], g["y"]), (p["x"], p["y"]))
                    for p in spawn_states) for g in real_spawns]
                components["ten_shards"]["initial_position_nearest_errors_px"] = [
                    round(x, 3) for x in distances]
            model_events = Counter(x["type"] for x in
                                   model_trace.get("events", []))
            components["ten_shards"].update(
                _compare_shard_sampled_paths(trace, pieces, model_trace))
            components["shard_collisions_and_explosions"].update(
                _compare_shard_detonations(trace, model_trace))
            components["shard_collisions_and_explosions"].update({
                "modeled_ground_contacts": model_events.get(
                    "shard_ground_contact", 0),
                "modeled_shard_explosions": max(
                    0, len(model_trace.get("explosions", [])) - 1),
                "note": "Counts are diagnostic only; event capture and time alignment are incomplete."
            })
        except (ValueError, TypeError, OverflowError) as exc:
            components["ten_shards"]["model_replay_error"] = str(exc)

    if probes:
        try:
            start_probe = _probe_bits(probes[0]["terrain_probes"])
            end_probe = _probe_bits(probes[-1]["terrain_probes"])
            changed = sum(a != b for a, b in zip(start_probe, end_probe))
            modeled = model_trace.get("final_terrain_probe") if model_trace else None
            if modeled is not None and len(modeled) == len(end_probe):
                mismatch = sum(x != y for x, y in zip(modeled, end_probe))
                status = "final_probe_mismatch" if mismatch else "sampled_probes_agree"
            else:
                mismatch, status = None, "game_probes_only"
            components["main_explosion_and_crater"] = _component(
                status, probed_points=len(end_probe),
                changed_points=changed, final_model_game_mismatch=mismatch,
                note="Fragments can modify these points after the main explosion.")
        except (ValueError, TypeError, KeyError) as exc:
            components["main_explosion_and_crater"] = _component(
                "invalid_probes", error=str(exc))
    else:
        components["main_explosion_and_crater"] = _component(
            "no_terrain_probes", note="Cannot verify crater without game samples.")

    # Worm velocity/HP can change due to game effects beyond the main blast.
    observed_last = observed.get("last_observed_target")
    if observed_last and model_trace and model_trace.get("frames"):
        modeled_worms = model_trace["frames"][-1]["worms"]
        final = next((w for w in modeled_worms if w["id"] == target_id), None)
        if final:
            hp_delta = round(_num(observed_last, "hp") - float(final["hp"]), 3)
            pos_delta = round(_vector_diff(
                (observed_last["x"], observed_last["y"]),
                (final["x"], final["y"])), 3)
            components["worm_movement_and_knockback"] = _component(
                "final_state_diverges" if hp_delta or pos_delta > 2.5 else
                "sampled_final_state_agrees",
                game=observed_last, model=final,
                hp_error=hp_delta, position_error_px=pos_delta,
                damage_inputs_captured=model_trace.get("damage_inputs_captured", False),
                damage_stats_verified=bool(model_trace.get("damage_events")) and
                    all(e["stats_verified"] for e in model_trace["damage_events"]),
                modeled_target_damage=[
                    e for e in model_trace.get("damage_events", [])
                    if e["worm"] == target_id],
                note="Observed HP is ground truth; older snapshots lack "
                     "attacker level/attack and defender armor inputs.")
        else:
            components["worm_movement_and_knockback"] = _component(
                "model_target_missing")
    else:
        components["worm_movement_and_knockback"] = _component(
            "not_comparable", final_game_target=observed_last)

    # The newer SWF records the source engine's §_-E11§ damage events.
    # Their power is the float passed to physics/HP, before HP rounding.
    # Compare event order as a diagnostic only: a missing hook, shield or
    # asynchronous listener can alter observed events.
    real_damage = trace.get("damage_events", [])
    if isinstance(real_damage, list):
        target_events = [
            e for e in real_damage if str(e.get("victim_id")) == target_id
            and isinstance(e.get("event_power"), (int, float))]
        modeled_events = [
            e for e in (model_trace or {}).get("damage_events", [])
            if e.get("worm") == target_id]
        paired = min(len(target_events), len(modeled_events))
        power_errors = [
            round(float(target_events[i]["event_power"]) -
                  float(modeled_events[i]["adjusted_power"]), 6)
            for i in range(paired)]
        components["worm_movement_and_knockback"].update({
            "real_damage_event_count": len(target_events),
            "model_damage_event_count": len(modeled_events),
            "paired_event_power_errors": power_errors[:64],
            "damage_event_capture_error": trace.get("damage_event_capture_error"),
            "damage_events_truncated": trace.get("damage_events_truncated", False),
            "damage_comparison_verified": bool(target_events)
                and len(target_events) == len(modeled_events)
                and (model_trace or {}).get("damage_inputs_captured") is True
                and all(e.get("stats_verified") for e in modeled_events)
                and not trace.get("damage_event_capture_error")
                and not trace.get("damage_events_truncated")
                and all(abs(delta) <= .001 for delta in power_errors),
        })

    # Even a missing model replay must produce an explicit incomplete
    # detonation comparison, rather than omitting the field and silently
    # treating the ten shard count as sufficient.
    if "detonation_position_status" not in components[
            "shard_collisions_and_explosions"]:
        components["shard_collisions_and_explosions"].update(
            _compare_shard_detonations(trace, model_trace))

    if "shard_path_status" not in components["ten_shards"]:
        components["ten_shards"].update(
            _compare_shard_sampled_paths(trace, pieces, model_trace))

    # The report is intentionally fail-closed. Even every sampled probe
    # agreeing would not prove that ALL original game events were replayed.
    for required in ("main_flight", "terrain_collision",
                     "main_explosion_and_crater", "worm_movement_and_knockback",
                     "ten_shards", "shard_collisions_and_explosions",
                     "game_rng", "other_game_events"):
        assert required in components
        assert components[required]["engine_verified"] is False
    return {
        "snapshot_id": snapshot["id"],
        "verification": "NOT_VERIFIED",
        "original_game_recorded": bool(samples),
        "prediction_contradicted": observed["prediction_contradicted"],
        "observed_outcome": observed["observed_assessment"],
        "subsystems": components,
        "limitations": limitations,
    }


def _find_snapshot(folder: Path, shot_id, rng_anchor=None) -> Path:
    # Snapshot IDs restart with the AIR process. Matching ID alone can
    # silently pair shots from different sessions and fabricate a physics
    # mismatch. Match the captured RNG anchor whenever it is available.
    for candidate in sorted(folder.glob("snapshot-*.json"), reverse=True):
        try:
            with candidate.open(encoding="utf-8") as infile:
                data = json.load(infile)
            if str(data.get("id")) != str(shot_id):
                continue
            if rng_anchor is not None and data.get("rng_state") != rng_anchor:
                continue
            return candidate
        except (OSError, ValueError, TypeError):
            continue
    raise FileNotFoundError(
        f"cannot find matching snapshot ID {shot_id} with RNG anchor in {folder}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--snapshot", type=Path,
                        help="matching snapshot JSON; auto-find in trace directory if omitted")
    parser.add_argument("--output", type=Path, help="optional report output JSON")
    args = parser.parse_args()
    try:
        trace = json.loads(args.trace.read_text(encoding="utf-8"))
        snap_path = args.snapshot or _find_snapshot(
            args.trace.parent, trace["snapshot_id"],
            trace.get("rng_at_snapshot"))
        snapshot = json.loads(snap_path.read_text(encoding="utf-8"))
        result = compare(snapshot, trace)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(result, indent=2, allow_nan=False)
    print(rendered)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print("No subsystem is marked fully verified; live engine replay "
          "requires matching all relevant intermediate game events.")


if __name__ == "__main__":
    main()
