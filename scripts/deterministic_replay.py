#!/usr/bin/env python3
"""One-shot and exhaustive deterministic *model* replay for GroundBreaker.

Runs the existing Python flight + mutable crater + 10 BouncingShard +
worm-motion models in a single sequential shot. There is no Monte Carlo,
unseeded RNG, wall-clock-based ranking, or shared world state. Each
hypothetical shot creates its own cloned game RNG and terrain.

Determinism means: identical snapshot, angle, charge and code -> identical
modeled result. It does NOT prove 100% fidelity to the original AIR
engine: snapshot RNG is not an atomic fire-time state; some original
Scene, Unit, explosion, buffs and listener callbacks remain unported.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from bridge import (
    EPSILON, Terrain, Worm, aim_candidates, integer, number, simulate,
)
from game_rng import GameRNG
from shards import SHARDS_COUNT, run_sample


@dataclass(frozen=True)
class ReplayPlan:
    terrain: Terrain
    permanent: Terrain
    worms: tuple[Worm, ...]
    shooter: Worm
    target: Worm
    current: float
    direction: int
    step: float
    gravity: float
    wind_ax: float
    damage: float
    damage_radius: float
    crater: int
    rng_seed: float
    rng_counter: int
    profiles: tuple[tuple[int, float], ...]
    launch_origins: dict
    snapshot_id: object
    unit_motion_state_captured: bool
    scene_frame: int | None

    @classmethod
    def from_snapshot(cls, snapshot: dict) -> "ReplayPlan":
        if snapshot.get("version") != 2:
            raise ValueError("deterministic replay requires version 2")
        if snapshot.get("weapon") != "GroundBreaker":
            raise ValueError(
                "exact-source deterministic secondary-projectile replay "
                "is not implemented for this weapon")
        if snapshot.get("mode") != "drown":
            raise ValueError("GroundBreaker replay requires drown mode")

        # Do NOT fall back to random.Random or a guessed seed.
        rng = GameRNG.from_snapshot(snapshot)
        data = snapshot["terrain"]
        if "permanent_data" not in data:
            raise ValueError("permanent terrain bitmap is required")
        terrain = Terrain.from_snapshot(data)
        permanent = Terrain.from_permanent_snapshot(data)
        if not isinstance(snapshot.get("worms"), list) or not (
                1 <= len(snapshot["worms"]) <= 256):
            raise ValueError("invalid worm list")
        worms = tuple(Worm.from_snapshot(w, terrain)
                      for w in snapshot["worms"])
        if len({w.id for w in worms}) != len(worms):
            raise ValueError("duplicate worm IDs")
        shooter = Worm.from_snapshot(snapshot["shooter"], terrain)
        if shooter.enemy or shooter not in worms:
            raise ValueError("shooter must be in the friendly worm list")
        ident = str(snapshot.get("target_id", ""))
        target = next(
            (w for w in worms if w.id == ident and w.enemy and w.hp > 0),
            None)
        if target is None:
            raise ValueError("target_id must select a living enemy")
        unit_state_complete = True
        for w in snapshot["worms"]:
            if (abs(number(w["speed_x"], "speed_x", -1000, 1000)) > EPSILON
                    or abs(number(w["speed_y"], "speed_y", -1000, 1000)) > EPSILON):
                raise ValueError(
                    "moving worms: a complete dynamic state capture is needed")
            if "physics_state_valid" not in w:
                # Legacy SWF: never treat absent rolling/crawling state
                # as evidence that a unit was stationary.
                unit_state_complete = False
                continue
            if w["physics_state_valid"] is not True:
                raise ValueError(
                    "incomplete AIR UnitPhysicModel state: cannot replay")
            for key in ("rolling", "crawling"):
                value = integer(w[key], key, -(1 << 31), (1 << 31) - 1)
                if value != 0:
                    raise ValueError(
                        "moving worms: original physics has nonzero " + key)
            if w.get("physics_stable") is not True or w.get("stable") is not True:
                raise ValueError(
                    "unstable worm cannot be replayed from a stationary snapshot")

        direction = integer(snapshot["direction"], "direction", -1, 1)
        if not direction:
            raise ValueError("invalid direction")
        current = number(snapshot["current_angle"], "current_angle",
                         -math.pi / 2, 3 * math.pi / 2)
        if abs(current if direction == 1 else math.pi - current) > (
                math.pi / 2 + EPSILON):
            raise ValueError("angle/facing mismatch")
        step = number(snapshot["angle_step"], "angle_step",
                      math.pi / 180, math.pi / 4)
        gravity = number(snapshot["gravity"], "gravity", EPSILON, 10)
        wind = integer(snapshot["wind_power"], "wind_power", -100000, 100000)
        wind_ax = number(snapshot["wind_ax"], "wind_ax", -100, 100)
        if abs(wind_ax - wind / 1000.0) > EPSILON:
            raise ValueError("wind fields disagree")
        damage = number(snapshot["damage"], "damage", 0, 1e6)
        damage_radius = number(snapshot["damage_radius"], "damage_radius",
                               EPSILON, 10000)
        radius = number(snapshot["explosion_radius"], "explosion_radius",
                        1, 10000)
        raw = snapshot.get("shot_profiles")
        if raw is None:
            raw = [{"charge": snapshot["charge"], "power": snapshot["power"]}]
        if not isinstance(raw, list) or not 1 <= len(raw) <= 2:
            raise ValueError("invalid shot profiles")
        profiles = []
        seen = set()
        for item in raw:
            charge = integer(item["charge"], "charge", 0, 20)
            power = number(item["power"], "power", 1, 45)
            # The crosshair starts at charge 1 and the GroundBreaker
            # power formula is uint(15 + 30 * charge / 20). Older SWFs
            # called charge 0 or 2 "one tap"; interpret either as charge 1.
            if (charge, power) in ((0, 15), (2, 18)):
                charge, power = 1, 16
            if (charge, power) not in ((1, 16), (20, 45)):
                raise ValueError("GroundBreaker supports only one-tap "
                                 "charge 1/power 16 and full charge 20/power 45")
            if charge in seen:
                raise ValueError("duplicate GroundBreaker profile")
            seen.add(charge)
            profiles.append((charge, power))
        origins = snapshot.get("launch_origins", {})
        if not isinstance(origins, dict):
            raise ValueError("launch_origins must be an object")
        # Cannot replay trajectories beyond the captured 420px circle.
        if not terrain.covered(math.floor(shooter.x), math.floor(shooter.y)):
            raise ValueError("shooter outside captured terrain ROI")
        if not terrain.covered(math.floor(target.x), math.floor(target.y),
                               margin=18):
            raise ValueError("target collision body outside captured terrain ROI")
        return cls(terrain, permanent, worms, shooter, target, current,
                   direction, step, gravity, wind_ax, damage, damage_radius,
                   math.floor(radius), rng.seed, rng.counter,
                   tuple(profiles), origins, snapshot.get("id"),
                   unit_state_complete,
                   integer(snapshot["scene_frame"], "scene_frame", 0, 1e12)
                   if "scene_frame" in snapshot else None)

    def candidate_inputs(self):
        angles = aim_candidates(self.current, self.direction, self.step)
        for charge, power in self.profiles:
            for angle in angles:
                yield angle, charge, power

    def replay(self, angle: float, charge: int, power: float,
               include_frames: bool = False, *,
               raster_policy: str = "half_pixel_y",
               crater_radius_override: int | None = None) -> dict:
        # Two independently justified but approximate rasterizations help
        # expose terrain-sensitive outcomes. The original AIR engine's
        # BEST-quality ERASE is not equivalent to either of these models.
        if raster_policy not in ("half_pixel_y", "full_pixel_erase"):
            raise ValueError("invalid GroundBreaker raster policy")
        if crater_radius_override is not None and (
                isinstance(crater_radius_override, bool)
                or not isinstance(crater_radius_override, int)
                or crater_radius_override < 0
                or crater_radius_override > 10000):
            raise ValueError("invalid crater radius override")
        # The angle/profile must be one of the original reachable controls.
        taps_f = (angle - self.current) / (self.direction * self.step)
        taps = int(round(taps_f))
        if abs(taps - taps_f) > 1e-5:
            raise ValueError("angle not aligned with aim controls")
        if (charge, power) not in self.profiles:
            raise ValueError("invalid shot profile")
        origin = self.launch_origins.get(str(taps))
        start = None
        if origin is not None:
            if not isinstance(origin, (tuple, list)) or len(origin) != 2:
                raise ValueError("malformed launch origin")
            start = (number(origin[0], "origin.x", -self.terrain.width,
                            2 * self.terrain.width),
                     number(origin[1], "origin.y", -self.terrain.height,
                            self.terrain.height))
        trajectory = []
        main_states = [] if include_frames else None
        impact = simulate(
            self.terrain, self.shooter, list(self.worms), angle, power,
            self.gravity, self.wind_ax, trajectory, start=start,
            frame_states=main_states)
        result = {
            "angle": angle, "angle_degrees": math.degrees(angle),
            "charge": charge, "power": power,
            "taps_up": max(0, -taps), "taps_down": max(0, taps),
            "target": self.target.id,
            "snapshot_seed": self.rng_seed,
            "snapshot_counter": self.rng_counter,
            "seeded_model_deterministic": True,
            "game_physics_verified": False,
            "fire_time_rng_verified": False,
            "shard_count": SHARDS_COUNT,
            "rng_replay": "snapshot_conditioned",
            "unit_motion_state_captured": self.unit_motion_state_captured,
            "scene_frame_at_snapshot": self.scene_frame,
            "terrain_raster_policy": raster_policy,
            "modeled_crater_radius": (self.crater if crater_radius_override is None
                                      else crater_radius_override),
        }
        if impact is None:
            result.update({
                "model_outcome": "unknown_no_impact_in_captured_terrain",
                "seeded_enemy_drowned": False,
                "seeded_ally_drowned": False,
                "rng_shard_counter_delta": 0,
                "impact": None, "trajectory": trajectory,
                "fall_path": [],
            })
        else:
            rng = GameRNG(self.rng_seed, self.rng_counter)
            before = rng.counter
            detail = {"include_frames": bool(include_frames)}
            drowned, ally_drowned, path = run_sample(
                self.terrain, self.permanent, impact, self.target,
                list(self.worms), self.gravity,
                self.crater if crater_radius_override is None
                else crater_radius_override,
                self.damage, self.damage_radius, rng, trace_out=detail,
                shooter=self.shooter, raster_policy=raster_policy)
            counter_delta = (rng.counter - before) % (1 << 32)
            if counter_delta != 4 * SHARDS_COUNT:
                # Fail closed on any unnoticed random-call-order change.
                raise RuntimeError(
                    "shard RNG usage no longer matches observed 40-tick stream")
            last_worms = detail.get("final_worms", [])
            target_state = next((w for w in last_worms
                                 if w["id"] == self.target.id), None)
            # We now execute source-shaped synchronous unstick terrain
            # erasure and AnimalPhysicModel crawling callbacks. But the
            # Flash BEST erase raster and external AIR event receivers are
            # NOT proven. An unresolved source side effect must never be
            # turned into a confident drowning recommendation.
            unverified_unit_events = bool(
                detail.get("unit_custom_damage")
                or detail.get("source_crawl_event_unverified"))
            unresolved = (
                detail.get("incomplete_roi", False)
                or unverified_unit_events
                or target_state is None
                or target_state["state"] in ("lost", "falling", "crawling"))
            outcome = (
                "unknown_incomplete_state" if unresolved else
                "modeled_drowned" if drowned else "modeled_survived")
            result.update({
                "model_outcome": outcome,
                "seeded_enemy_drowned": bool(drowned),
                "seeded_ally_drowned": bool(ally_drowned),
                "rng_shard_counter_delta": counter_delta,
                "rng_after_replay": rng.state(),
                "damage_inputs_captured": detail.get("damage_inputs_captured", False),
                "damage_event_count": len(detail.get("damage_events", [])),
                "damage_stats_verified": bool(detail.get("damage_events")) and
                    all(e["stats_verified"] for e in detail["damage_events"]),
                "impact": [impact.x, impact.y],
                "impact_velocity": [impact.vx, impact.vy],
                "trajectory": trajectory, "fall_path": path,
                "final_worms": last_worms,
                "explosion_count": detail.get("explosion_count"),
                "simulation_frames": detail.get("simulation_frames"),
                "incomplete_roi": bool(detail.get("incomplete_roi", False)),
                "unverified_unit_events": unverified_unit_events,
                "unit_custom_damage_events": len(
                    detail.get("unit_custom_damage", ())),
                "source_crawl_event_receiver_verified": False,
                "full_scene_event_order_verified": False,
                "shard_spawns": detail.get("shard_spawns", []),
            })
            if include_frames:
                result["shot_frames"] = detail.get("frames", [])
                result["main_frames"] = main_states
                result["physics_events"] = detail.get("events", [])
                result["explosions"] = detail.get("explosions", [])
        # The digest is over physics outputs only, never execution timing,
        # worker ID, thread schedule or dict insertion order.
        canonical = json.dumps(result, sort_keys=True, allow_nan=False,
                               separators=(",", ":")).encode("utf-8")
        result["replay_sha256"] = hashlib.sha256(canonical).hexdigest()
        return result


def assess_raster_sensitivity(plan: ReplayPlan, prediction: dict) -> dict:
    """Bound a shot by independently modeled crater-edge interpretations.

    The pcode sends the original radius (70/55) directly into
    SceneGround.drawDamage -> GroundTile.drawWithQuality(BEST, ERASE).
    Production now uses the exact source radius. Compare the source radius
    against the legacy contracted radius as a sensitivity check, NOT as
    a change to the production constants. Both radius inputs and both
    approximate edge models must agree before recommending drowning.
    This is a sensitivity test, NEVER a proof of exact Flash raster.
    """
    cases = []
    for radius in (plan.crater, max(0, plan.crater - 1)):
        for policy in ("half_pixel_y", "full_pixel_erase"):
            if radius == plan.crater and policy == "half_pixel_y":
                result = prediction
            else:
                result = plan.replay(
                    prediction["angle"], prediction["charge"],
                    prediction["power"], raster_policy=policy,
                    crater_radius_override=radius)
            cases.append({
                "radius": radius, "policy": policy,
                "model_outcome": result["model_outcome"],
                "seeded_enemy_drowned": bool(result.get("seeded_enemy_drowned")),
                "seeded_ally_drowned": bool(result.get("seeded_ally_drowned")),
                "impact": result.get("impact")
            })
    robust = all(
        case["model_outcome"] == "modeled_drowned"
        and case["seeded_enemy_drowned"]
        and not case["seeded_ally_drowned"]
        for case in cases)
    return {
        "model_agreement": robust,
        "interpretations_tested": len(cases),
        "cases": cases,
        "original_air_raster_verified": False,
        "note": "A four-variant agreement does NOT verify Flash BEST ERASE "
                "or other game engine state/event ordering.",
    }


def _batch(args):
    plan, indexed = args
    return [(index, plan.replay(*candidate))
            for index, candidate in indexed]


def search_snapshot(snapshot: dict, workers: int = 1,
                    max_candidates: int | None = None) -> dict:
    """All reachable candidate shots; deterministic across worker counts.

    The optional candidate cap is diagnostic only: a capped search MUST
    not claim no modeled drowning shot exists in the full aim range.
    """
    plan = ReplayPlan.from_snapshot(snapshot)
    candidates = list(plan.candidate_inputs())
    if max_candidates is not None:
        if max_candidates < 1:
            raise ValueError("max_candidates must be positive")
        candidates = candidates[:max_candidates]
    total = len(list(plan.candidate_inputs()))
    if workers < 1 or workers > 16:
        raise ValueError("workers must be between 1 and 16")
    enumerated = list(enumerate(candidates))
    if workers == 1 or len(enumerated) < 4:
        ranked = _batch((plan, enumerated))
    else:
        groups = [enumerated[i::workers] for i in range(workers)]
        with ProcessPoolExecutor(max_workers=workers) as pool:
            batches = list(pool.map(_batch, [(plan, g) for g in groups if g]))
        ranked = [item for batch in batches for item in batch]
    ranked.sort(key=lambda item: item[0])
    reports = [report for _, report in ranked]
    safe = [r for r in reports if (
        r["model_outcome"] == "modeled_drowned"
        and not r["seeded_ally_drowned"])]
    unsafe = [r for r in reports if (
        r["model_outcome"] == "modeled_drowned"
        and r["seeded_ally_drowned"])]
    # New captures include ORIGINAL TileData.bitmapData RGB24. Even with
    # exact initial pixels, Python does not execute Flash's antialiased
    # drawWithQuality(BEST, ERASE) and can invent a drowning by deleting a
    # single foothold. Fail closed on that ambiguity. Old non-RGB captures
    # retain legacy model behavior but are never marked engine-verified.
    has_original_rgb = plan.terrain.rgb24 is not None
    checked_candidates = 0
    rejected_raster_sensitive = 0
    consensus_safe = []
    consensus_unsafe = []
    if has_original_rgb:
        for candidate in safe + unsafe:
            checked_candidates += 1
            assessment = assess_raster_sensitivity(plan, candidate)
            if not assessment["model_agreement"]:
                rejected_raster_sensitive += 1
                continue
            audited = {**candidate, "raster_sensitivity": assessment}
            if candidate in safe:
                consensus_safe.append(audited)
            else:
                consensus_unsafe.append(audited)
    else:
        consensus_safe = safe
        consensus_unsafe = unsafe
    # Within the same drowning category, full charge outranks quick tap.
    # An unshifted safe drowning shot ALWAYS outranks a conditional one.
    priority = lambda r: (int(r["charge"]),
                          -int(r.get("taps_up", 0)) - int(r.get("taps_down", 0)),
                          -abs(float(r["angle"])))
    selected = (max(consensus_safe, key=priority) if consensus_safe else
                max(consensus_unsafe, key=priority) if consensus_unsafe else None)
    if selected is None:
        if has_original_rgb and rejected_raster_sensitive:
            explanation = (
                "Cannot recommend a drowning shot: %d nominally drowning "
                "candidate(s) disagreed across crater-edge models and/or "
                "lost ally safety. The original Flash BEST ERASE raster, "
                "physics events and fire-time RNG remain unverified."
                % rejected_raster_sensitive)
        else:
            explanation = (
                "No drowning result in the deterministic SNAPSHOT-SEED "
                "Python model. This is not proof of an AIR-game safe miss. "
                "Original event/state parity and fire-time seed are unverified.")
        result = {
            "version": 2, "id": snapshot.get("id"),
            "status": "incomplete",
            "message": explanation,
        }
    else:
        result = {
            **selected,
            "version": 2, "id": snapshot.get("id"),
            "status": "unsafe" if selected["seeded_ally_drowned"] else "conditional",
            "message": (
                "Deterministic snapshot-conditioned Python model reports "
                "drowning%s. Original RGB crater sensitivity %s. "
                "NOT A VERIFIED GAME OUTCOME: exact Flash ERASE raster, "
                "physics/event fidelity and fire-time RNG are missing." %
                (" and allied drowning" if selected["seeded_ally_drowned"] else "",
                 "passed four approximate policies" if has_original_rgb
                 else "NOT checked without original RGB")),
        }
    # Compare the exact same final shot states with the NEXT-TURN PVP
    # submersion. Scene.increaseWaterHeight shifts ground AND units down:
    # this is mathematically equivalent to checking terminal y+delta against
    # source GenericPhysicModel.getSinkLevel (waterline or scene bottom).
    # Crucially, do not change the water threshold DURING replay; it would
    # alter collision timing and could manufacture a drowning shot.
    target_source = next((w for w in snapshot.get("worms", [])
                          if str(w.get("id")) == plan.target.id), {})
    protected = bool(target_source.get("water_protection") is True or
                     target_source.get("sinkable") is False)
    rise = snapshot.get("water_rise_next_turn_px")
    if not isinstance(rise, int) or isinstance(rise, bool) or not 0 <= rise <= 300:
        rise = 0
    result["water_rise_next_turn_px"] = rise
    result["target_special_sink_threshold"] = protected
    if selected is not None:
        result["water_dependence"] = "without_turn_shift"
        result["message"] += (
            " MODELED DROWN WITHOUT post-turn map submersion. " +
            ("Demon/underwater protection: scene-bottom threshold."
             if protected else ""))
    elif result.get("status") == "incomplete" and rise > 0 and (
            len(candidates) == total and plan.unit_motion_state_captured):
        # Do not call full-shot physics a second time: the shot's end state
        # already contains everything available before the turn transition.
        # A candidate is provisional unless the target is clearly standing
        # and no friendly worm would cross its own sink threshold.
        def post_shift_eligible(shot):
            if shot.get("model_outcome") != "modeled_survived" or shot.get("incomplete_roi"):
                return False
            units = shot.get("final_worms", ())
            final = next((w for w in units if w.get("id") == plan.target.id), None)
            if final is None or final.get("state") not in ("standing", "walking", "rollable"):
                return False
            if not isinstance(final.get("y"), (int, float)):
                return False
            if float(final["y"]) + rise < float(plan.target.sink_level):
                return False
            for ally in (w for w in plan.worms if not w.enemy):
                present = next((w for w in units if w.get("id") == ally.id), None)
                if present is None or not isinstance(present.get("y"), (int, float)):
                    return False
                if float(present["y"]) + rise >= float(ally.sink_level):
                    return False
            return True
        provisional = [r for r in reports if post_shift_eligible(r)]
        # A once-per-turn map shift may kill a worm without this shot at all.
        # Avoid falsely crediting this shot when its target already stands
        # inside the upcoming 20px submersion band.
        already_in_band = plan.target.y + rise >= plan.target.sink_level
        if provisional and not already_in_band:
            shot = max(provisional, key=priority)
            result.update(shot)
            result.update({"version": 2, "id": snapshot.get("id"),
                           "status": "conditional",
                           "water_dependence": "requires_next_turn_ground_shift",
                           "water_shift_only_candidates": len(provisional),
                           "message": (
                               "WATER-SHIFT-ONLY: modeled target survives the "
                               "shot itself; it crosses the %spx next-turn "
                               "ground/worm submersion threshold only IF that "
                               "shift executes. No fire-time or post-turn AIR "
                               "parity verified. " % rise +
                               ("DEMON/UNDERWATER PROTECTION: conditional "
                                "scene-bottom crossing. " if protected else "") +
                               "Do not confuse with an unshifted drowning shot.")})
            result["physics_verified"] = False
            result["water_rise_next_turn_px"] = rise
            result["target_special_sink_threshold"] = protected
        elif provisional and already_in_band:
            result["water_dependence"] = "shift_alone_may_drown_target"
            result["message"] += " Target already stands in the next-turn submersion band, irrespective of this shot."
        else:
            result["water_dependence"] = "no_modeled_drown"
    else:
        result["water_dependence"] = "no_modeled_drown"

    if not plan.unit_motion_state_captured:
        # Old SWF snapshots cannot prove a 0-speed unit was actually
        # motionless; do not recommend a shot based on assumed state.
        result["status"] = "incomplete"
        result["message"] = (
            "Legacy snapshot lacks original UnitPhysicModel rolling/"
            "crawling state. Replay is deterministic as Python code "
            "but not safe to recommend as a game shot.")
    result.update({
        "angles_checked": len(candidates),
        "candidate_count_full": total,
        "complete_angle_search": len(candidates) == total,
        "model_deterministic": True,
        "physics_verified": False,
        "fire_time_rng_verified": False,
        "simulation_mode": "deterministic_python_full_shard_model",
        "unit_motion_state_captured": plan.unit_motion_state_captured,
        "seeded_safe_shots": len(safe),
        "seeded_unsafe_shots": len(unsafe),
        "original_rgb_captured": has_original_rgb,
        "raster_sensitivity_checked": has_original_rgb,
        "raster_candidates_checked": checked_candidates,
        "raster_sensitive_candidates_rejected": rejected_raster_sensitive,
        "raster_consensus_safe_shots": len(consensus_safe),
        "raster_consensus_unsafe_shots": len(consensus_unsafe),
        "flash_best_erase_verified": False,
    })
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--angle", type=float,
                        help="evaluate this one angle (requires --charge)")
    parser.add_argument("--charge", type=int)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--max-candidates", type=int)
    parser.add_argument("--include-frames", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    payload = json.loads(args.snapshot.read_text(encoding="utf-8"))
    if args.angle is not None:
        plan = ReplayPlan.from_snapshot(payload)
        profiles = [entry for entry in plan.profiles if entry[0] == args.charge]
        if not profiles:
            parser.error("--charge must select a captured launch profile")
        result = plan.replay(args.angle, *profiles[0],
                             include_frames=args.include_frames)
    else:
        result = search_snapshot(payload, workers=args.workers,
                                 max_candidates=args.max_candidates)
    rendered = json.dumps(result, indent=2, allow_nan=False)
    if args.out:
        args.out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
