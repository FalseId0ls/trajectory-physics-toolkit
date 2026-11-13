"""Game-faithful open-fall drowning search for the v5 analysis button.

Only reports shots whose post-crater fall drowns the target under the unit
physics read from the decompiled game (download/scripts.zip). The movement
order and projectile side live in bridge.simulate; this module owns the
post-explosion worm fall:

- Knockback (§_-219§.defaultOnDamaged): a worm that takes non-lethal damage
  is set to speed (+0.2, -2): speedY is forced to -2 and speedX becomes
  Math2.sign(speedX)*0.2, and Math2.sign returns 1 for 0 (it is
  `value < 0 ? -1 : 1`), so a stationary worm always pops up and drifts
  RIGHT. A worm that only loses ground is merely destabilized
  (§_-b1k§.defaultOnGroundDamaged) and falls from rest. The snapshot
  validation guarantees every worm is stationary, so both cases are
  deterministic; no nudge fan-out is needed.
- Per-substep ground tests (AnimalPhysicModel.hitTestGround ->
  physics/HitTest.pcode, GOBJ_HALF_WIDTH = 4, halfHeight =
  Physics.UNIT_HALF_HEIGHT = 18):
    * a vertical step samples gobjUpDown: 9 points forming a V under the
      feet, columns x-4..x+4 on rows y+14..y+18 when falling (mirrored
      above the head when rising);
    * a horizontal step samples gobjLeftRight: the leading edge column
      x+/-4 from row y-14 to y+18 plus the top diagonal;
    * a step that changes both runs both sample sets.
  The 34x36 body box is never sampled while falling, so demanding a clear
  box (the previous model) rejects most real drowning shots.
- Falling units never collide with other units (§_-219§.initPhysicModel
  sets collidesWith = COLLIDES_WITH_GROUND; the per-substep unit check is
  gated by collidesWithUnit, which is false for units), so the fall ignores
  all other worms.
- A unit drowns once its center passes the water line
  (GenericPhysicModel.checkBounds -> getSinkLevel, equal to
  Scene.getWaterLevel) and only leaves the world past x < -width,
  x > 2*width or y < -1.2*height.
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


def foot_points(x: int, y: int, up: bool) -> list[tuple[int, int]]:
    """HitTest.gobjUpDown sample set: 9 points in a V under the feet."""
    points: list[tuple[int, int]] = []
    row, step = (y - 14, -1) if up else (y + 14, 1)
    for d in range(-4, 5):
        points.append((x - d, row))
        if d == 0:
            step = -step
        row += step
    return points


def side_points(x: int, y: int, left: bool) -> list[tuple[int, int]]:
    """HitTest.gobjLeftRight sample set: leading edge column plus diagonal."""
    edge = x - 4 if left else x + 4
    points: list[tuple[int, int]] = []
    for i in range(5):
        col = x - i if left else x + i
        points.append((max(col, edge) if left else min(col, edge), y - 18 + i))
    points.extend((edge, row) for row in range(y - 13, y + 19))
    return points


def clear_fall(crater: Crater, target: Worm, worms: list[Worm], gravity: float,
               vx=0.2, vy=-2.0) -> list[list[int]] | None:
    """Simulate the post-crater fall with the game's own footprint.

    ``worms`` is accepted for call compatibility but unused: falling units
    never collide with other units in the game.
    """
    px, py = target.x, target.y
    x, y = math.floor(px), math.floor(py)
    path = [[x, y]]
    for _tick in range(1200):
        longest = max(abs(vx), abs(vy))
        if longest:
            sx, sy = vx / longest, vy / longest
            for _substep in range(int(longest)):
                old_x, old_y = x, y
                px, py = px + sx, py + sy
                x, y = math.floor(px), math.floor(py)
                if y > crater.terrain.water_y:
                    path.append([x, y])
                    return path
                if y < -1.2 * crater.terrain.height or x < -crater.terrain.width or x > 2 * crater.terrain.width:
                    return None
                dx, dy = x - old_x, y - old_y
                if dy and any(not crater.row_clear(row, col, col)
                              for col, row in foot_points(x, y, dy < 0)):
                    return None
                if dx and any(not crater.row_clear(row, col, col)
                              for col, row in side_points(x, y, dx < 0)):
                    return None
                if path[-1] != [x, y]:
                    path.append([x, y])
        vy += gravity
    return None


def knockback(impact, worm: Worm, damage: float, damage_radius: float) -> tuple[float, float]:
    """Post-explosion velocity: (+0.2, -2) when damaged, rest when not."""
    if expected_damage(impact, worm, damage, damage_radius) > EPSILON:
        return (0.2, -2.0)
    return (0.0, 0.0)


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
            fall = clear_fall(crater, target, worms, gravity,
                              *knockback(impact, target, damage, damage_radius))
            if fall is None:
                continue
            # Do not suggest a shot that opens the same drowning fall for an
            # ally; a blast-killed ally cannot fall at all.
            if any(not w.enemy and w.hp > math.ceil(expected_damage(impact, w, damage, damage_radius))
                   and clear_fall(crater, w, worms, gravity,
                                  *knockback(impact, w, damage, damage_radius)) is not None
                   for w in worms):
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
                          "limitations": "No rolling, shards, buffs, armor/dodge effects or non-worm dynamic collisions modeled; falls use the game's 9-point feet footprint and ignore other worms."}
    return result
