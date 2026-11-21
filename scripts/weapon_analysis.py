"""Weapon-aware aim analysis. Target selection is always by stable worm ID.

The user-facing menu labels enemies by HP; IDs are retained on the wire.
Mortar is a fixed-power (30) weapon that starts at the barrel point.
GroundBreaker and WatermelonBomb use their own launch power limits.
"""
from __future__ import annotations

import math
import time
from bridge import (
    EPSILON, Impact, Terrain, Worm, aim_candidates, expected_damage, integer,
    number, simulate,
)


def _worms(snapshot, terrain):
    if not isinstance(snapshot.get("worms"), list) or not 1 <= len(snapshot["worms"]) <= 256:
        raise ValueError("invalid worm list")
    units = [Worm.from_snapshot(x, terrain) for x in snapshot["worms"]]
    if len({w.id for w in units}) != len(units):
        raise ValueError("duplicate worm id")
    shooter = Worm.from_snapshot(snapshot["shooter"], terrain)
    if shooter.enemy or shooter not in units:
        raise ValueError("invalid shooter")
    return units, shooter


def target_from_snapshot(snapshot, worms):
    ident = str(snapshot.get("target_id", ""))
    target = next((w for w in worms if w.id == ident and w.enemy), None)
    if target is None or target.hp <= 0:
        raise ValueError("target_id must identify a living enemy")
    return target


def _validate_angle(snapshot):
    direction = integer(snapshot["direction"], "direction", -1, 1)
    if direction == 0:
        raise ValueError("direction cannot be zero")
    current = number(snapshot["current_angle"], "current_angle", -math.pi / 2,
                     3 * math.pi / 2)
    local = current if direction == 1 else math.pi - current
    if abs(local) > math.pi / 2 + EPSILON:
        raise ValueError("current angle/facing mismatch")
    step = number(snapshot["angle_step"], "angle_step", math.pi / 180,
                  math.pi / 4)
    return current, direction, step


def mortar_aim(snapshot: dict) -> dict:
    """Direct main-missile aim for Mortar / Siege Destroyer.

    The game shoots at constant speed 30 from weapon.getBarrelPoint(angle).
    The client supplies one per-angle barrel coordinate, preventing an
    otherwise large muzzle-offset error on close-range shots. Mortar's
    supplementary missiles and their shard scatter remain unmodeled; never
    claim to optimize their combined random damage.
    """
    if snapshot.get("weapon") != "Mortar":
        raise ValueError("requires Mortar snapshot")
    terrain = Terrain.from_snapshot(snapshot["terrain"])
    worms, shooter = _worms(snapshot, terrain)
    target = target_from_snapshot(snapshot, worms)
    current, direction, step = _validate_angle(snapshot)
    gravity = number(snapshot["gravity"], "gravity", EPSILON, 10)
    wind = integer(snapshot["wind_power"], "wind_power", -100000, 100000)
    wind_ax = number(snapshot["wind_ax"], "wind_ax", -100, 100)
    if abs(wind_ax - wind / 1000) > EPSILON:
        raise ValueError("wind fields disagree")
    damage = number(snapshot["damage"], "damage", 0, 1e6)
    damage_radius = number(snapshot["damage_radius"], "damage_radius", EPSILON, 10000)
    for entry in snapshot["worms"]:
        if abs(float(entry.get("speed_x", 0))) > EPSILON or abs(float(entry.get("speed_y", 0))) > EPSILON:
            return {"version": 2, "id": snapshot.get("id"), "status": "unsupported",
                    "message": "Wait for all units to stop moving."}
    # Barrel positions are keyed by integer tap offset from current angle;
    # do not extrapolate from the current muzzle position.
    origins = snapshot.get("launch_origins")
    if not isinstance(origins, dict):
        return {"version": 2, "id": snapshot.get("id"), "status": "unsupported",
                "message": "Mortar requires per-angle barrel origins from the updated game client."}
    best = None
    unknown_due_to_roi = False
    for angle in aim_candidates(current, direction, step):
        taps = int(round((angle - current) / (direction * step)))
        origin = origins.get(str(taps))
        if not (isinstance(origin, list) and len(origin) == 2):
            continue
        ox = number(origin[0], "barrel.x", -terrain.width, 2 * terrain.width)
        oy = number(origin[1], "barrel.y", -1.2 * terrain.height, terrain.height)
        trajectory = []
        # MortarMissile inherits §_-SU§'s gravity-only PhysParams. Unlike
        # GroundBreakerMissile it never adds Force.WIND.
        impact = simulate(terrain, shooter, worms, angle, 30, gravity, 0.0,
                          trajectory, start=(ox, oy))
        if impact is None:
            if terrain.roi is not None:
                unknown_due_to_roi = True
            continue
        hit = expected_damage(impact, target, damage, damage_radius)
        if hit <= EPSILON:
            continue
        # Maximize the main shell's estimated hit damage, then fewest taps.
        rank = (hit, -abs(taps), -abs(angle - current))
        if best is None or rank > best[0]:
            best = (rank, {
                "version": 2, "id": snapshot.get("id"), "status": "predicted",
                "message": ("Siege Destroyer: estimated main-shell HP loss ~%d "
                            "(%.1f raw damage, before armor/buffs); fixed power 30. "
                            "Extra upgrade projectiles are not modeled." %
                            (math.ceil(hit), hit)),
                "angle": angle, "angle_degrees": math.degrees(angle),
                "power": 30, "charge": 0, "target": target.id,
                "estimated_damage": hit, "taps_up": max(0, -taps),
                "taps_down": max(0, taps), "impact": [impact.x, impact.y],
                "explosion_radius": number(snapshot["explosion_radius"],
                                           "explosion_radius", 0, 10000),
                "trajectory": trajectory, "fall_path": [],
                "limitations": "Main Mortar shell only; supplementary missiles, clever shards, buffs and armor not evaluated."
            })
    if best is not None:
        return best[1]
    return {"version": 2, "id": snapshot.get("id"),
            "status": "unsupported" if unknown_due_to_roi else "unreachable",
            "target": target.id,
            "message": ("Siege Destroyer: no impact near target inside the captured "
                        "region; a longer shot may leave the 420px scan." if unknown_due_to_roi
                        else "Siege Destroyer: no available angle reaches or damages the selected enemy.")}



def hellmelon_impact(terrain: Terrain, shooter: Worm, angle: float, power: float,
                     gravity: float, path: list, start=None):
    """Approximate FoulWatermelon main explosion after two ground contacts.

    GrenadePhysicModel has a 5x5 perimeter test; WatermelonBomb specifies a
    bounce factor of 0.7, and FoulWatermelon.onCollide explodes on contact #2.
    Its watermelon pieces and status effects are NOT modeled by this helper.
    """
    px, py = start if start is not None else (shooter.x, shooter.y)
    dx, dy = math.cos(angle) * power, math.sin(angle) * power
    path.append([math.floor(px), math.floor(py)])
    if not terrain.covered(math.floor(px), math.floor(py), margin=2):
        return None
    contacts = 0

    def hit_sides(cx: int, cy: int) -> int:
        sides = 0
        for row in range(cy - 2, cy + 3):
            if terrain.solid(cx - 2, row):
                sides |= 1
            if terrain.solid(cx + 2, row):
                sides |= 4
        for col in range(cx - 2, cx + 3):
            if terrain.solid(col, cy - 2):
                sides |= 2
            if terrain.solid(col, cy + 2):
                sides |= 8
        return sides

    for tick in range(250):
        longest = max(abs(dx), abs(dy))
        for _ in range(int(longest)):
            old_x, old_y = math.floor(px), math.floor(py)
            px += dx / longest
            py += dy / longest
            x, y = math.floor(px), math.floor(py)
            if not terrain.covered(x, y, margin=2):
                return None
            if x < -terrain.width or x > 2 * terrain.width or y > terrain.height:
                return None
            sides = hit_sides(x, y)
            if sides:
                contacts += 1
                if path[-1] != [x, y]:
                    path.append([x, y])
                if contacts >= 2:
                    return Impact(x, y, None, dx, dy)
                horizontal = int(bool(sides & 1)) - int(bool(sides & 4))
                vertical = int(bool(sides & 2)) - int(bool(sides & 8))
                if horizontal:
                    dx = abs(dx) * (1 if horizontal > 0 else -1)
                if vertical:
                    dy = abs(dy) * (1 if vertical > 0 else -1)
                dx *= 0.7
                dy *= 0.7
                px, py = float(old_x), float(old_y)
                break
            if path[-1] != [x, y]:
                path.append([x, y])
        dy += gravity
        if tick >= 89:
            x, y = math.floor(px), math.floor(py)
            return (Impact(x, y, None, dx, dy)
                    if terrain.covered(x, y, margin=2) else None)
    return None


def siege_pr18_occupancy_snapshot(snapshot: dict) -> dict:
    """Use only the original PR #18 Scene.hitTestPoint occupancy terrain.

    Later SWF builds add RGB tile diagnostics for GroundBreaker and pixel
    provenance. PR #18's Siege did not read those and must not be blocked
    by their independently observed RGB/occupancy mismatch. Preserve the
    original occupancy, permanent data, ROI, launch origins, units and RNG.
    The source snapshot is never mutated.
    """
    terrain = snapshot.get("terrain")
    if not isinstance(terrain, dict) or not any(
            key.startswith("rgb_") for key in terrain):
        return snapshot
    return {
        **snapshot,
        "terrain": {k: v for k, v in terrain.items()
                    if not k.startswith("rgb_")},
    }


def analyze_weapon(snapshot: dict) -> dict:
    started = time.perf_counter()
    if snapshot.get("version") != 2:
        raise ValueError("unsupported snapshot version")
    from source_damage_preview import WEAPONS, analyze_full_hit
    if snapshot.get("weapon") in WEAPONS:
        # Damage-only weapons skip terrain, camera, projectile and RNG search.
        result = analyze_full_hit(snapshot)
    elif snapshot.get("weapon") == "Mortar" and (
            snapshot.get("mortar_variant") == "siege_destroyer"
            or snapshot.get("weapon_display") == "Siege Destroyer"):
        # Keep PR #18's Siege terrain decoder path identical for the
        # pre-shot score and any later post-shot physics differential.
        from siege_destroyer import maximize_mortar_damage
        copied = siege_pr18_occupancy_snapshot(snapshot)
        if snapshot.get("terrain", {}).get("rgb_data") is not None:
            copied["_raster_rgb_source"] = snapshot["terrain"]
        result = maximize_mortar_damage(copied)
    elif snapshot.get("weapon") == "Mortar":
        # Other Mortar variants are NOT the same config as ID 304.
        # Preserve explicitly labeled main-shell-only fallback.
        result = mortar_aim(snapshot)
    elif snapshot.get("weapon") == "GroundBreaker" and isinstance(
            snapshot.get("rng_state"), dict):
        # End-to-end deterministic MODEL: flight -> main blast ->
        # all ten shards -> all modeled worm/terrain updates.
        # Independent angles get private copied RNG and terrain state.
        # This is conditional on snapshot-time RNG, NOT proven fire time.
        import os
        from deterministic_replay import search_snapshot
        workers = int(os.environ.get("WORMIX_DETERMINISTIC_WORKERS", "1"))
        result = search_snapshot(snapshot, workers=workers)
    elif snapshot.get("weapon") in ("GroundBreaker", "WatermelonBomb"):
        from drown_solver import analyze_drown
        result = analyze_drown(snapshot)
    else:
        result = {"version": 2, "id": snapshot.get("id"),
                  "status": "unsupported",
                  "message": "Equipped weapon has no supported analysis model."}
    # Do not include machine timing in a deterministic answer payload:
    # identical snapshots should produce identical replay JSON.
    if result.get("simulation_mode") != "deterministic_python_full_shard_model":
        result["analysis_ms"] = round(1000 * (time.perf_counter() - started))
    # We have not validated deterministic impact and physics parity against
    # the original running AIR engine for any weapon. This explicitly keeps
    # an observation-seeded replay distinct from verified ground truth.
    result["physics_verified"] = False
    result["fire_time_rng_verified"] = False
    # Older SWFs use charge=0 for their ONE-TAP display label.
    # Both old one-tap profiles are now modeled as charge 1/power 16.
    if snapshot.get("weapon") == "GroundBreaker":
        profiles = snapshot.get("shot_profiles")
        if profiles is None:
            profiles = [{"charge": snapshot.get("charge"),
                         "power": snapshot.get("power")}]
        legacy = isinstance(profiles, list) and any(
            isinstance(p, dict)
            and (p.get("charge"), p.get("power")) in ((0, 15), (2, 18))
            for p in profiles)
        if legacy and result.get("charge") == 1:
            result["modeled_charge"] = 1
            result["charge"] = 0  # old SWF expects 0 to display ONE-TAP
            result["quick_tap_calibration"] = (
                "Modeled from the GroundBreaker formula at charge 1/power 16; "
                "actual tap charge may vary.")
    # Audit the game RNG without consuming any real or simulated random
    # draws. At analysis time we do NOT know which later random calls the
    # game will make, so this cannot turn approximated physics into a
    # guaranteed real-world outcome.
    if snapshot.get("rng_state") is not None:
        from game_rng import GameRNG
        rng = GameRNG.from_snapshot(snapshot)
        result["rng_audit"] = {
            "seed": rng.seed,
            "counter": rng.counter,
            "hypothetical_next_raw_draws": rng.peek(4),
            "request_to_send_counter_drift": snapshot.get("rng_counter_drift"),
            "prediction_mode": "UNLOCKED: RNG state captured at snapshot send, not at actual fire event",
        }
    return result
