"""Observed original-game Siege Destroyer shot vs modeled damage.

Unlike the GroundBreaker oracle, this module evaluates Mortar's one main
MortarMissile and five instant-on-contact Shards. It consumes only OBSERVED
AIR trace data and the matching pre-shot snapshot. Game-object positions
are frame samples (not atomic substeps); the original engine can delete a
projectile between samples, and a target can disappear after dying.
Missing observations are UNKNOWN, not evidence of zero damage.

No observed sample, even a perfect match, certifies full physics parity.
"""
from __future__ import annotations

from collections import Counter
import math

from bridge import Terrain, Worm, simulate


def _valid_number(value) -> float | None:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(float(value))):
        return None
    return float(value)


def _state(verified_status: str, **fields) -> dict:
    return {"status": verified_status, "engine_verified": False, **fields}


def _sample_unit(sample: dict, ident: str) -> dict | None:
    rows = sample.get("units", [])
    if not isinstance(rows, list):
        return None
    return next((row for row in rows
                 if isinstance(row, dict)
                 and str(row.get("id")) == ident), None)


def observed_damage_from_trace(trace: dict) -> dict:
    """Read-only Siege HUD summary; no saved snapshot or physics replay needed.

    The original SWF embeds its pre-analysis worm states in initial_worms
    and then records actual game-unit HP in the final observed frame.
    Just as compare_mortar(), do NOT substitute an older intermediate
    frame when the target is absent from the final sampled frame: death,
    disposal and missing observations cannot be silently inferred.
    Snapshot-seed and ensemble mean are DIFFERENT model predictions.
    """
    target_id = str(trace.get("target_id", ""))
    before = trace.get("initial_worms")
    samples = trace.get("samples")
    original = next((unit for unit in before
                     if isinstance(unit, dict)
                     and str(unit.get("id")) == target_id), None
                    ) if isinstance(before, list) else None
    last = _sample_unit(samples[-1], target_id) if (
        isinstance(samples, list) and samples
        and isinstance(samples[-1], dict)) else None
    hp_initial = _valid_number(original.get("hp")) if original else None
    hp_final = _valid_number(last.get("hp")) if last else None
    real = (round(hp_initial - hp_final, 4)
            if hp_initial is not None and hp_final is not None else None)
    seed = _valid_number(trace.get("predicted_snapshot_seed_damage"))
    mean = _valid_number(trace.get("predicted_expected_damage"))
    minimum = _valid_number(trace.get("predicted_minimum_modeled_damage"))
    maximum = _valid_number(trace.get("predicted_maximum_modeled_damage"))
    return {
        "observed_target_hp_loss": real,
        "predicted_snapshot_seed_damage": seed,
        "predicted_expected_damage": mean,
        "damage_delta_from_snapshot_seed": (
            round(real - seed, 4) if real is not None and seed is not None
            else None),
        "damage_delta_from_mean": (
            round(real - mean, 4) if real is not None and mean is not None
            else None),
        "damage_outside_modeled_range": (
            real < minimum - .0001 or real > maximum + .0001
            if real is not None and minimum is not None and maximum is not None
            else None),
        "damage_observation_status": (
            "observed_snapshot_to_last_frame"
            if real is not None else "target_hp_missing_in_last_frame"),
    }


def _projectile_series(samples: list, class_name: str) -> dict[str, list]:
    """Collect observed AIR object samples in their real arrival order."""
    grouped: dict[str, list] = {}
    for frame in samples:
        for obj in frame.get("objects", []):
            if not isinstance(obj, dict):
                continue
            kind = str(obj.get("kind", ""))
            if kind.rsplit("::", 1)[-1] != class_name:
                continue
            # Source GameObject.getId() returns 0 for every Mortar
            # Shard, so it is not a valid trajectory key. New traces
            # contain a stable per-object reference ID assigned by the
            # read-only SWF recorder; old traces keep the old fallback.
            uid = obj.get("trace_uid")
            ident = ("instance:" + str(uid)
                     if isinstance(uid, int) and uid > 0
                     else str(obj.get("id")))
            grouped.setdefault(ident, []).append(
                (frame.get("elapsed_ms"), obj))
    return grouped



def _peak_shard_sample(samples: list[dict]) -> tuple[float | None, list[dict]]:
    """Count actual simultaneous Shard objects, not reused getId() values."""
    peak_ms, peak_objs = None, []
    for sample in samples:
        objs = [
            obj for obj in sample.get("objects", [])
            if isinstance(obj, dict)
            and str(obj.get("kind", "")).rsplit("::", 1)[-1] == "Shard"
        ]
        if len(objs) > len(peak_objs):
            peak_ms, peak_objs = sample.get("elapsed_ms"), objs
    return peak_ms, peak_objs


def _seeded_shard_launch(snapshot: dict, trace: dict,
                         peak_ms, peak_objs: list[dict]) -> dict:
    """Compare first observed Shards against original-source seeded launches.

    The target worm is a valid center proxy only if the original game
    snapshot had no other worm inside main blast range. Even a match
    validates shard SPAWNS alone, never every later physics contact.
    """
    if len(peak_objs) != 5:
        return _state("not_all_five_shards_simultaneously_sampled",
                      observed_simultaneously=len(peak_objs))
    if trace.get("predicted_source_weapon_id") not in (304, 305):
        return _state("source_variant_not_confirmed")
    main = next((
        event for event in trace.get("damage_events", [])
        if isinstance(event, dict)
        and str(event.get("source_kind", "")).endswith("::MortarMissile")
        and str(event.get("victim_id")) == str(trace.get("target_id"))
        and isinstance(event.get("source_position"), list)
        and isinstance(event.get("victim_position"), list)), None)
    if main is None:
        return _state("main_explosion_center_not_recorded")
    try:
        impact = tuple(float(z) for z in main["source_position"])
        victim = tuple(float(z) for z in main["victim_position"])
        if (len(impact) != 2 or len(victim) != 2
                or not all(math.isfinite(z) for z in (*impact, *victim))):
            return _state("invalid_explosion_coordinates")
        blast_radius = float(snapshot["damage_radius"])
        other_in_circle = [
            str(w["id"]) for w in snapshot["worms"]
            if str(w["id"]) != str(trace["target_id"])
            and math.hypot(float(w["x"]) - impact[0],
                           float(w["y"]) - impact[1]) <= blast_radius
        ]
        if other_in_circle:
            return _state("reference_worm_ambiguous",
                          other_original_worm_ids=other_in_circle)
        from game_rng import GameRNG
        rng = GameRNG.from_snapshot(snapshot)
        center = math.atan2(victim[1] - impact[1],
                            victim[0] - impact[0])
        expected = []
        for _ in range(5):
            angle = rng.get_num_in_range(
                center - math.pi / 48, center + math.pi / 48)
            expected.append({
                "x": int(impact[0] + 10 * math.cos(angle)),
                "y": int(impact[1] + 10 * math.sin(angle)),
                "vx": 15 * math.cos(angle),
                "vy": 15 * math.sin(angle),
            })
        unmatched = peak_objs[:]
        velocity_errors = []
        for pred in expected:
            match = next((i for i, obj in enumerate(unmatched)
                          if (int(obj["x"]) == pred["x"]
                              and int(obj["y"]) == pred["y"]
                              and abs(float(obj["vx"]) - pred["vx"]) < .0001
                              and abs(float(obj["vy"]) - pred["vy"]) < .0001)),
                         None)
            if match is None:
                continue
            obj = unmatched.pop(match)
            velocity_errors.append(
                math.hypot(float(obj["vx"]) - pred["vx"],
                           float(obj["vy"]) - pred["vy"]))
        count = len(velocity_errors)
        return _state(
            "five_original_launches_match_captured_rng" if count == 5
            else "captured_rng_launch_disagrees",
            observed_simultaneously=len(peak_objs),
            matched_spawn_position_velocity_pairs=count,
            maximum_velocity_error=(
                round(max(velocity_errors), 9) if velocity_errors else None),
            source_main_impact=list(impact),
            predicted_rng_after_five_launches=rng.state(),
            peak_frame_elapsed_ms=peak_ms,
            note="Original-source RNG spawn agreement is not proof of "
                 "full engine physics parity or atomic fire-time capture.")
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        return _state("spawn_reconstruction_unavailable", error=str(exc))


def _unique_motion(series: list) -> list:
    unique = []
    for elapsed, obj in series:
        position = tuple(_valid_number(obj.get(k))
                         for k in ("x", "y", "vx", "vy"))
        if None in position:
            continue
        if not unique or unique[-1][2] != position:
            unique.append((elapsed, obj, position))
    return unique


def _flight(snapshot: dict, samples: list, rows: dict) -> dict:
    if not rows:
        return _state("main_missile_not_observed",
                      note="Original game did not expose a live MortarMissile sample.")
    # First missile born after the observed firing transition. If several
    # are observed, only the earliest is used as the reference flight.
    ident, series = min(
        rows.items(), key=lambda r: (
            _valid_number(r[1][0][0])
            if _valid_number(r[1][0][0]) is not None
            else float("inf")))
    observed = _unique_motion(series)
    info = {"observed_distinct_missiles": len(rows),
            "observed_frames": len(series),
            "unique_physics_states": len(observed),
            "original_missile_id": ident,
            "first_observed_state": observed[0][1] if observed else None}
    if not observed:
        return _state("no_valid_projectile_positions", **info)
    try:
        terrain = Terrain.from_snapshot(snapshot["terrain"])
        shooter = Worm.from_snapshot(snapshot["shooter"], terrain)
        worms = [Worm.from_snapshot(w, terrain) for w in snapshot["worms"]]
        first = observed[0][1]
        vx = float(first["vx"])
        vy = float(first["vy"])
        states = []
        impact = simulate(
            terrain, shooter, worms, math.atan2(vy, vx), math.hypot(vx, vy),
            float(snapshot["gravity"]), 0.0, frame_states=states,
            start=(float(first["x"]), float(first["y"])),
            initial_velocity=(vx, vy))
        expected = [x for x in states if x["phase"] == "pre_move"]
        cursor = 0
        first_mismatch = None
        compared = 0
        for elapsed, actual, _ in observed:
            subset = expected[cursor:cursor + 3]
            if not subset:
                break
            best = min(subset, key=lambda state: math.hypot(
                state["x"] - actual["x"], state["y"] - actual["y"]))
            error = math.hypot(
                best["x"] - actual["x"], best["y"] - actual["y"])
            compared += 1
            if error > 2.5:
                first_mismatch = {
                    "elapsed_ms": elapsed,
                    "real_x": actual["x"], "real_y": actual["y"],
                    "model_x": best["x"], "model_y": best["y"],
                    "position_error_px": round(error, 3)
                }
                break
            cursor = expected.index(best) + 1
        if first_mismatch is not None:
            status = "sampled_main_flight_diverges"
        elif compared >= 3:
            status = "sampled_main_flight_agrees"
        else:
            status = "insufficient_distinct_samples"
        return _state(
            status, **info, compared_unique_states=compared,
            first_mismatch=first_mismatch,
            extrapolated_model_impact=[impact.x, impact.y] if impact else None,
            note="Model starts at the first SAMPLED integer missile position; "
                 "this may differ from the true fractional spawn state. "
                 "A missing impact is not proof of a miss."
        )
    except (KeyError, ValueError, TypeError, OverflowError) as error:
        return _state("flight_replay_unavailable", **info,
                      error=str(error))


def compare_mortar(snapshot: dict, trace: dict) -> dict:
    """Fail-closed comparison of one Mortar shot's recorded AIR evidence."""
    if (snapshot.get("version") != 2 or trace.get("type") != "shot_trace"
            or snapshot.get("weapon") != "Mortar"
            or trace.get("weapon") != "Mortar"):
        raise ValueError("Mortar oracle requires matching v2 Mortar snapshot/trace")
    if str(snapshot.get("id")) != str(trace.get("snapshot_id")):
        raise ValueError("snapshot/trace IDs do not match")
    rng = snapshot.get("rng_state")
    rng_anchor = trace.get("rng_at_snapshot")
    if isinstance(rng, dict) and isinstance(rng_anchor, dict):
        if rng != rng_anchor:
            raise ValueError("snapshot/trace RNG anchors disagree: likely mismatched shots")
    if str(snapshot.get("target_id")) != str(trace.get("target_id")):
        raise ValueError("snapshot/trace target IDs differ")
    samples = trace.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ValueError("Mortar trace has no observed frames")
    target_id = str(trace["target_id"])
    initial = next((w for w in snapshot.get("worms", [])
                    if str(w.get("id")) == target_id), None)
    if initial is None:
        raise ValueError("selected target absent from original snapshot")
    hp_initial = _valid_number(initial.get("hp"))
    first = _sample_unit(samples[0], target_id)
    last = _sample_unit(samples[-1], target_id)
    final_hp = _valid_number(last.get("hp")) if last else None
    real_loss = (round(hp_initial - final_hp, 4)
                 if hp_initial is not None and final_hp is not None else None)
    expected = _valid_number(trace.get("predicted_expected_damage"))
    min_damage = _valid_number(trace.get("predicted_minimum_modeled_damage"))
    max_damage = _valid_number(trace.get("predicted_maximum_modeled_damage"))
    seeded = _valid_number(trace.get("predicted_snapshot_seed_damage"))
    outside = None
    if (real_loss is not None and min_damage is not None
            and max_damage is not None):
        outside = real_loss < min_damage - .0001 or real_loss > max_damage + .0001

    missile_ids = _projectile_series(samples, "MortarMissile")
    shard_ids = _projectile_series(samples, "Shard")
    shard_peak_ms, shard_peak_objs = _peak_shard_sample(samples)
    fired_main = _flight(snapshot, samples, missile_ids)
    # SWF's actual shot recorder serializes these as trace.events,
    # while old/synthetic fixtures use physics_events.
    observed_events = trace.get("events")
    if not isinstance(observed_events, list):
        observed_events = trace.get("physics_events", [])
    real_damage_events = [
        event for event in trace.get("damage_events", [])
        if isinstance(event, dict)
        and str(event.get("victim_id")) == target_id]
    event_sources = Counter(
        str(e.get("source_kind") or "unknown") for e in real_damage_events)
    observed_powers = [
        _valid_number(e.get("event_power")) for e in real_damage_events]
    elapsed = _valid_number(samples[-1].get("elapsed_ms"))
    motion = {}
    if first and last:
        x0, y0 = _valid_number(first.get("x")), _valid_number(first.get("y"))
        x1, y1 = _valid_number(last.get("x")), _valid_number(last.get("y"))
        if None not in (x0, y0, x1, y1):
            motion = {"observed_target_dx": round(x1 - x0, 3),
                      "observed_target_dy": round(y1 - y0, 3)}
    elif last:
        x0, y0 = _valid_number(initial.get("x")), _valid_number(initial.get("y"))
        x1, y1 = _valid_number(last.get("x")), _valid_number(last.get("y"))
        if None not in (x0, y0, x1, y1):
            motion = {"observed_target_dx": round(x1 - x0, 3),
                      "observed_target_dy": round(y1 - y0, 3)}

    # Original scene-wide §_-Z1C§.drawGroundDamage emits each crater,
    # even if it damages no worm. The new read-only SWF listener captures
    # these events atomically with the ground carve.
    recorded_craters = trace.get("terrain_damage_events")
    terrain_hooked = isinstance(recorded_craters, list)
    if not terrain_hooked:
        recorded_craters = []
    crater_rows = [
        {"source_kind": str(e.get("source_kind", "")),
         "source_trace_uid": e.get("source_trace_uid"),
         "x": e.get("x"), "y": e.get("y"),
         "radius": e.get("radius"), "elapsed_ms": e.get("elapsed_ms")}
        for e in recorded_craters if isinstance(e, dict)
    ]
    components = {
        "main_flight": fired_main,
        "all_ground_damage_explosions": _state(
            "craters_recorded" if crater_rows else
            "recorder_active_no_craters" if terrain_hooked else
            "older_swf_did_not_record_crater_events",
            observed_events=len(crater_rows),
            original_events=crater_rows,
            capture_error=trace.get("terrain_damage_capture_error"),
            truncated=bool(trace.get("terrain_damage_events_truncated")),
            note="Original scene ground-damage event contains every main "
                 "and Shard explosion, including explosions damaging no worm. "
                 "Event observation does not prove engine parity."),
        "five_shards": _state(
            "five_simultaneous_shards_observed" if len(shard_peak_objs) == 5 else
            "partial_shard_observation" if shard_ids else
            "no_shard_objects_observed",
            observed_distinct_ids=len(shard_ids), expected_count=5,
            max_simultaneous_objects=len(shard_peak_objs),
            peak_frame_elapsed_ms=shard_peak_ms,
            ids_unique_within_peak_frame=(
                len({str(obj.get("id")) for obj in shard_peak_objs})
                == len(shard_peak_objs)),
            samples_by_id={ident: len(rows) for ident, rows in shard_ids.items()},
            first_observed_states={
                ident: rows[0][1] for ident, rows in shard_ids.items()},
            all_objects_at_peak_frame=shard_peak_objs,
            note="Original Shard getId() may be zero for all five projectiles. "
                 "Count simultaneously visible objects instead of unique IDs."
        ),
        "source_rng_shard_launch": _seeded_shard_launch(
            snapshot, trace, shard_peak_ms, shard_peak_objs),
        "target_hp_damage": _state(
            "target_hp_observed_and_outside_modeled_range"
            if outside is True else "target_hp_observed_in_modeled_range"
            if outside is False else "target_hp_observed_no_modeled_range"
            if real_loss is not None else "target_missing_in_last_frame",
            initial_hp=hp_initial, last_observed_hp=final_hp,
            observed_hp_loss=real_loss, predicted_mean_hp_loss=expected,
            predicted_minimum_hp_loss=min_damage,
            predicted_maximum_hp_loss=max_damage,
            predicted_snapshot_seed_hp_loss=seeded,
            delta_from_mean=round(real_loss - expected, 4)
            if real_loss is not None and expected is not None else None,
            outside_modeled_range=outside,
            last_observed_target=last, **motion
        ),
        "damage_events": _state(
            "real_target_damage_events_recorded" if real_damage_events else
            "no_damage_events_recorded",
            observed_target_event_count=len(real_damage_events),
            source_counts=dict(event_sources),
            real_adjusted_powers=observed_powers,
            observed_target_events=real_damage_events[:128],
            event_capture_error=trace.get("damage_event_capture_error"),
            events_truncated=bool(trace.get("damage_events_truncated")),
            note="Events contain pre-HP-rounding power. Individual HP losses "
                 "cannot be inferred by directly summing event_power."
        ),
        "game_rng": _state(
            "observed_snapshots_only",
            snapshot_rng=rng,
            shot_time_rng_atomically_verified=False,
            first_observed_rng=samples[0].get("rng"),
            first_rng_drift_elapsed_ms=next(
                (s.get("elapsed_ms") for s in samples
                 if isinstance(s.get("rng"), dict)
                 and isinstance(rng, dict)
                 and s["rng"] != rng), None)
        ),
        "physics_and_terrain_events": _state(
            "real_events_sampled" if observed_events else "no_events_sampled",
            real_event_counts=dict(Counter(str(e.get("type")) for e
                                           in observed_events if isinstance(e, dict))),
            object_sample_error=trace.get("object_sample_error"),
            event_capture_error=trace.get("event_capture_error"),
            object_cap_exceeded=bool(trace.get("object_cap_exceeded")),
            events_truncated=bool(trace.get("events_truncated")),
            note="Physics events do not provide an exhaustive list of collisions."
        )
    }
    return {
        "snapshot_id": snapshot.get("id"),
        "weapon": "Mortar",
        "source_weapon_id": trace.get("predicted_source_weapon_id"),
        "verification": "NOT_VERIFIED",
        "original_game_recorded": True,
        "prediction_contradicted": False,
        "observed_outcome": ("selected_target_observed_after_attack"
                             if last else "selected_target_missing_after_attack"),
        "predicted_expected_damage": expected,
        "predicted_minimum_modeled_damage": min_damage,
        "predicted_maximum_modeled_damage": max_damage,
        "predicted_snapshot_seed_damage": seeded,
        "observed_target_hp_loss": real_loss,
        "damage_outside_modeled_range": outside,
        "observed_target_final_hp": final_hp,
        "observation_duration_ms": elapsed,
        "observed_frames": len(samples),
        "event_detection": trace.get("event_reason"),
        "subsystems": components,
        "limitations": [
            "A before/after HP difference is real observed HP change, "
            "but cannot by itself assign every point to a particular projectile.",
            "Frame samples cannot resolve all intermediate physics or exactly "
            "identify atomic fire-time RNG.",
            "Five observed shard IDs do not certify their every explosion or "
            "the full Python multi-hit physics.",
            "A fixed eight-scenario RNG ensemble is a reproducible estimate, "
            "not the exact statistical damage expectation.",
            "No engine subsystem is marked verified without comprehensive parity."
        ]
    }
