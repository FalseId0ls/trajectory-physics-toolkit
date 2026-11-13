"""Conservative open-fall drowning search for the v5 analysis button.

Only reports shots with a clear post-crater fall to water. Does not invent
rolling, immunity, shard or buff behavior; unsupported outcomes yield no shot.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from bridge import EPSILON, Terrain, Worm, aim_candidates, expected_damage, integer, number, simulate


def row_solid(terrain: Terrain, y: int, left: int, right: int) -> bool:
    if left > right or y < 0 or y >= terrain.height or right < 0 or left >= terrain.width:
        return False
    left, right = max(0, left), min(terrain.width - 1, right)
    stride = (terrain.width + 7) // 8
    data = terrain.bits[y * stride + left // 8:y * stride + right // 8 + 1]
    return bool((int.from_bytes(data, "big") >> (7 - right % 8)) & ((1 << (right - left + 1)) - 1))


@dataclass(frozen=True)
class Crater:
    terrain: Terrain
    permanent: Terrain
    x: int
    y: int
    radius: int

    def row_clear(self, y: int, left: int, right: int) -> bool:
        if row_solid(self.permanent, y, left, right):
            return False
        remaining = self.radius * self.radius - (y - self.y) ** 2
        if remaining < 0:
            return not row_solid(self.terrain, y, left, right)
        half = math.isqrt(remaining)
        cut_left, cut_right = self.x - half, self.x + half
        return not (row_solid(self.terrain, y, left, min(right, cut_left - 1)) if left < cut_left else False) and not (row_solid(self.terrain, y, max(left, cut_right + 1), right) if right > cut_right else False)

    def rectangle_clear(self, box: tuple[int, int, int, int]) -> bool:
        left, top, right, bottom = box
        return all(self.row_clear(y, left, right) for y in range(top, bottom + 1))


def bounds(x: int, y: int, worm: Worm) -> tuple[int, int, int, int]:
    # An enclosing rectangle is stricter than Wormix's actual body hit samples.
    return (math.floor(x - worm.width / 2), math.floor(y - 18),
            math.ceil(x + worm.width / 2), math.ceil(y + 18))


def exposed_clear(crater: Crater, before, after) -> bool:
    left, top, right, bottom = after
    old_l, old_t, old_r, old_b = before
    if top < old_t and not crater.rectangle_clear((left, top, right, old_t - 1)):
        return False
    if bottom > old_b and not crater.rectangle_clear((left, old_b + 1, right, bottom)):
        return False
    if left < old_l and not crater.rectangle_clear((left, top, old_l - 1, bottom)):
        return False
    if right > old_r and not crater.rectangle_clear((old_r + 1, top, right, bottom)):
        return False
    return True


def overlaps_other(box, target: Worm, worms: list[Worm]) -> bool:
    left, top, right, bottom = box
    return any(w.id != target.id and w.hp > 0 and
               left <= w.x + w.width / 2 and right >= w.x - w.width / 2 and
               top <= w.y + w.height / 2 and bottom >= w.y - w.height / 2
               for w in worms)


def clear_fall(crater: Crater, target: Worm, worms: list[Worm], gravity: float,
               vx=0.0, vy=-2.0) -> list[list[int]] | None:
    px, py = target.x, target.y
    x, y = math.floor(px), math.floor(py)
    box = bounds(x, y, target)
    if not crater.rectangle_clear(box) or overlaps_other(box, target, worms):
        return None
    path = [[x, y]]
    for _tick in range(1200):
        longest = max(abs(vx), abs(vy))
        if longest:
            sx, sy = vx / longest, vy / longest
            for _substep in range(int(longest)):
                px, py = px + sx, py + sy
                x, y = math.floor(px), math.floor(py)
                if y > crater.terrain.water_y:
                    path.append([x, y])
                    return path
                if x < 0 or x >= crater.terrain.width or y < -1.2 * crater.terrain.height:
                    return None
                next_box = bounds(x, y, target)
                if not exposed_clear(crater, box, next_box) or overlaps_other(next_box, target, worms):
                    return None
                box = next_box
        if path[-1] != [x, y]:
            path.append([x, y])
        vy += gravity
    return None


def analyze_drown(snapshot: dict) -> dict:
    result = {"version": 2, "id": snapshot.get("id"), "status": "none",
              "message": "No clear-fall drowning shot found at full power."}
    if snapshot.get("weapon") != "GroundBreaker" or snapshot.get("mode") != "drown":
        raise ValueError("unsupported analysis mode/weapon")
    terrain_data = snapshot["terrain"]
    terrain = Terrain.from_snapshot(terrain_data)
    permanent = Terrain.from_snapshot({**terrain_data, "data": terrain_data["permanent_data"]})
    if not isinstance(snapshot["worms"], list) or not 1 <= len(snapshot["worms"]) <= 256:
        raise ValueError("invalid worm list")
    worms = [Worm.from_snapshot(w, terrain) for w in snapshot["worms"]]
    if len({w.id for w in worms}) != len(worms):
        raise ValueError("duplicate worm id")
    shooter = Worm.from_snapshot(snapshot["shooter"], terrain)
    if shooter.enemy or shooter not in worms:
        raise ValueError("invalid shooter")
    direction = integer(snapshot["direction"], "direction", -1, 1)
    if direction == 0:
        raise ValueError("invalid direction")
    current = number(snapshot["current_angle"], "current_angle", -math.pi / 2, 3 * math.pi / 2)
    if abs(current if direction == 1 else math.pi - current) > math.pi / 2 + EPSILON:
        raise ValueError("current angle/facing mismatch")
    step = number(snapshot["angle_step"], "angle_step", math.pi / 180, math.pi / 4)
    power = number(snapshot["power"], "power", 15, 45)
    if integer(snapshot["charge"], "charge", 0, 20) != 20 or power != 45:
        raise ValueError("full power required")
    gravity = number(snapshot["gravity"], "gravity", EPSILON, 10)
    wind = integer(snapshot["wind_power"], "wind_power", -100000, 100000)
    wind_ax = number(snapshot["wind_ax"], "wind_ax", -100, 100)
    if abs(wind_ax - wind / 1000) > EPSILON:
        raise ValueError("wind fields disagree")
    damage = number(snapshot["damage"], "damage", 0, 1e6)
    damage_radius = number(snapshot["damage_radius"], "damage_radius", EPSILON, 10000)
    radius = number(snapshot["explosion_radius"], "explosion_radius", 1, 10000)
    for data in snapshot["worms"]:
        if abs(number(data["speed_x"], "speed_x", -1000, 1000)) > EPSILON or abs(number(data["speed_y"], "speed_y", -1000, 1000)) > EPSILON:
            return {**result, "status": "unsupported", "message": "Wait until all worms stop moving."}
    best_rank = None
    for angle in aim_candidates(current, direction, step):
        trajectory = []
        impact = simulate(terrain, shooter, worms, angle, power, gravity, wind_ax, trajectory)
        if impact is None:
            continue
        # Leave the outermost pixel ring solid rather than assume antialiased
        # crater edges are fully erased. Permanent terrain is never erased.
        crater = Crater(terrain, permanent, impact.x, impact.y, max(0, math.floor(radius) - 1))
        for target in worms:
            if not target.enemy or target.y >= terrain.water_y or target.hp <= math.ceil(expected_damage(impact, target, damage, damage_radius)):
                continue
            if math.hypot(target.x - impact.x, target.y - impact.y) > radius + 18:
                continue
            fall = clear_fall(crater, target, worms, gravity)
            if fall is None:
                continue
            # Enclose stationary damage nudges without guessing Math2.sign(0).
            if any(clear_fall(crater, target, worms, gravity, vx, vy) is None
                   for vx in (-.2, .2) for vy in (-2.0, 0.0)):
                continue
            # Do not suggest a shot that opens the same clear fall for an ally.
            if any(not w.enemy and clear_fall(crater, w, worms, gravity) is not None for w in worms):
                continue
            taps = int(round((angle - current) / (direction * step)))
            rank = (-abs(taps), target.hp, -abs(angle))
            if best_rank is None or rank > best_rank:
                best_rank = rank
                result = {"version": 2, "id": snapshot.get("id"), "status": "predicted",
                          "message": "Predicted clear-fall drowning shot; full power.",
                          "angle": angle, "angle_degrees": math.degrees(angle),
                          "power": power, "charge": 20, "target": target.id,
                          "taps_up": max(0, -taps), "taps_down": max(0, taps),
                          "impact": [impact.x, impact.y], "explosion_radius": radius,
                          "trajectory": trajectory, "fall_path": fall,
                          "limitations": "No rolling, shards, buffs or non-worm dynamic collisions modeled."}
    return result
