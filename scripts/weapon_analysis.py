"""Weapon-aware aim analysis. Target selection is always by stable worm ID.

The user-facing menu labels enemies by HP; IDs are retained on the wire.
Mortar is a fixed-power (30) weapon that starts at the barrel point.
GroundBreaker and WatermelonBomb use their own launch power limits.
"""
from __future__ import annotations

import math
from bridge import (
    EPSILON, Terrain, Worm, aim_candidates, expected_damage, integer,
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
    for angle in aim_candidates(current, direction, step):
        taps = int(round((angle - current) / (direction * step)))
        origin = origins.get(str(taps))
        if not (isinstance(origin, list) and len(origin) == 2):
            continue
        ox = number(origin[0], "barrel.x", -terrain.width, 2 * terrain.width)
        oy = number(origin[1], "barrel.y", -1.2 * terrain.height, terrain.height)
        trajectory = []
        impact = simulate(terrain, shooter, worms, angle, 30, gravity, wind_ax,
                          trajectory, start=(ox, oy))
        if impact is None:
            continue
        hit = expected_damage(impact, target, damage, damage_radius)
        if hit <= EPSILON:
            continue
        # Maximize the main shell's estimated hit damage, then fewest taps.
        rank = (hit, -abs(taps), -abs(angle - current))
        if best is None or rank > best[0]:
            best = (rank, {
                "version": 2, "id": snapshot.get("id"), "status": "predicted",
                "message": "Siege Destroyer: best estimated main-shell hit. Fixed power 30; aim and fire manually.",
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
    return {"version": 2, "id": snapshot.get("id"), "status": "unreachable",
            "target": target.id,
            "message": "Siege Destroyer: no modeled angle reaches or damages the selected enemy."}


def analyze_weapon(snapshot: dict) -> dict:
    if snapshot.get("version") != 2:
        raise ValueError("unsupported snapshot version")
    if snapshot.get("weapon") == "Mortar":
        return mortar_aim(snapshot)
    if snapshot.get("weapon") in ("GroundBreaker", "WatermelonBomb"):
        from drown_solver import analyze_drown
        return analyze_drown(snapshot)
    return {"version": 2, "id": snapshot.get("id"),
            "status": "unsupported",
            "message": "Equipped weapon has no supported analysis model."}
