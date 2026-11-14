"""Game-faithful open-fall drowning search for the v5 analysis button.

Only reports shots whose post-crater fall drowns the target under the unit
physics read from the decompiled game (download/scripts.zip plus the patched
SWF's ABC, where the GroundBreakerMissile explosion closure - method 25777,
hoisted from the constructor's newfunction - was recovered and disassembled).
The movement order and projectile side live in bridge.simulate; this module
owns the post-explosion worm fall:

- Knockback (§_-219§.defaultOnDamaged): a worm that takes non-lethal damage
  is set to speed (+0.2, -2): speedY is forced to -2 and speedX becomes
  Math2.sign(speedX)*0.2, and Math2.sign returns 1 for 0 (it is
  `value < 0 ? -1 : 1`), so a stationary worm always pops up and drifts
  RIGHT. A worm that only loses ground is merely destabilized and falls
  from rest. The snapshot validation guarantees every worm is stationary,
  so both cases are deterministic; no nudge fan-out is needed. (In practice
  the from-rest case barely exists for the GroundBreaker: the damage radius
  (90) exceeds the crater radius (70), so any worm that loses its footing
  to the crater is always inside the damage circle and takes the knockback
  instead.)
- FROZEN worms never receive that knockback: the IMMOBILITY buff
  (objects/buffs/debuff/_-W19) listens to the damage event at priority -10
  (i.e. after defaultOnDamaged) and calls unit.setSpeedXY(0, 0) unless 200
  damage has accumulated, the source is a Drill, or it is FIRE damage.
  GroundBreaker (50) and its shards (10) never thaw a frozen worm, so a
  frozen enemy only ever falls from rest - and only when the crater removes
  its footing. The snapshot carries an optional per-worm "frozen" flag for
  exactly that; without it a worm is treated as unfrozen.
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
  box (the pre-v5.1 model) rejects most real drowning shots.
- A fall contact is NOT fatal (UnitPhysicModel.processCollision). The full
  state machine is ported in worm_collide:
    * unstick carve - when the landing diamond is blocked even at the last
      free pixel, the game carves a circle of radius UNIT_HALF_HEIGHT+1 =
      19 (§_-Z1C.customDamage -> drawGroundDamage) there and the fall keeps
      going through the hole;
    * a landing with ground inside the +/-4 px diamond below (HitTest.unit)
      pops the worm up by at most 9 px and it STANDS (stopUnit) - no drown;
    * every other contact - a wall beside the drop, a ledge the 9-px
      leading edge clips, a ceiling hit during the -2 pop - bounces it
      (dx *= -0.3, dy *= -0.5, back to the previous pixel, drop one more
      row if free) and the fall continues;
    * rolling needs landing speed >= 4 AND |dx/dy| >= 0.1, which the
      (+0.2, -2) knockback and every rest fall fail at every fall
      duration, so rolls never start after a GroundBreaker hit.
- Falling units never collide with other units (§_-219§.initPhysicModel
  sets collidesWith = COLLIDES_WITH_GROUND; the per-substep unit check is
  gated by collidesWithUnit, which is false for units), so the fall ignores
  all other worms.
- A unit drowns once its center passes the water line
  (GenericPhysicModel.checkBounds -> getSinkLevel, equal to
  Scene.getWaterLevel) and only leaves the world past x < -width,
  x > 2*width or y < -1.2*height. Ammo is different: PhysParams._sinkable
  defaults to false and no GroundBreaker/BouncingShard code sets it, so the
  missile and its shards fly through water (see bridge.simulate) and only
  dispose past the scene bottom.
- Target reach is decided by the damage falloff itself
  (getDamagePowerOnObject: factor 1 - d^2/damageRadius^2 with the +/-18
  vertical body band), not by an explosionRadius+18 box: damage reaches
  damageRadius + 18 vertically, and §_-b1k/graves aside, the destabilize
  rule for crates and worms beyond the damage band is a rest fall that
  immediately re-stands on intact ground. The pre-v5.2 gate cut off every
  enemy between 88 and 108 px from the blast.

How the enemy is chosen: the AS3 mod snapshots every unit of
master.getAllUnits() (enemy = master.getEnemies(activeUnit) membership) and
analyze_drown evaluates each enemy worm per candidate angle - stationary,
above water, surviving the blast, with a drowning fall - preferring fewest
taps, then lowest HP, then lower angle. A frozen shooter cannot reach the
analysis at all (readState requires an active crosshair). When no
deterministic shot exists, the second tier Monte-Carlos the weapon's ten
BouncingShards (scripts/shards.py) over the impacts whose blast reached an
enemy and reports RNG-dependent shots separately.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from bridge import EPSILON, Terrain, Worm, aim_candidates, expected_damage, integer, number, simulate

# UnitPhysicModel.UNIT_CRAWL_HEIGHT (pop-up budget on landing).
CRAWL_HEIGHT = 10
# §_-Z1C.customDamage(null, x, y, ..., UNIT_HALF_HEIGHT + 1, false): the
# unstick self-carve opens a 19-px circle at a blocked landing diamond.
UNSTICK_RADIUS = 19
# §_-b1k.defaultOnGroundDamaged destabilizes within explosionRadius +
# clip.width; used only to attempt rest falls that re-stand immediately.
DESTABILIZE_SLACK = 58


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

    def point_solid(self, x: int, y: int) -> bool:
        return not self.row_clear(y, x, x)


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


def diamond_solid(solid, x: int, y: int) -> bool:
    """HitTest.unit / HitTest.gameObject(x, y, 18): the +/-4 px diamond."""
    for dx in range(-4, 5):
        span = abs(dx)
        for row in range(y - 18 + span, y + 19 - span):
            if solid(x + dx, row):
                return True
    return False


def feet_solid(solid, x: int, y: int) -> bool:
    """not HitTest.gobjUpDown(x, y): ground under the 9-point feet V."""
    return any(solid(col, row) for col, row in foot_points(x, y, False))


def worm_collide(solid, old_x: int, old_y: int, x: int, y: int,
                 dx: float, dy: float, carve=None):
    """UnitPhysicModel.processCollision for a ground hit (param1 == null).

    Returns (x, y, dx, dy, stopped): ``stopped`` means the worm landed and
    stands (stopUnit). ``carve(cx, cy, radius)`` is called for the unstick
    self-carve when the landing diamond is blocked at the pre-collision
    pixel; the game opens a 19-px circle there (customDamage with
    UNIT_HALF_HEIGHT + 1) and the fall continues through the hole. For a
    knockback fall (|dx| = 0.2) the landing branch's inner condition
    ``|dx/dy| < 0.1 || speed < 4`` always holds, and the roll branch
    (rollable && speed > 1) also ends the fall - rolling is not modeled -
    so both are treated as a landing.
    """
    if abs(dx) < 0.001:
        dx = 0.0
    if abs(dy) < 0.001:
        dy = 0.0
    if carve is not None and diamond_solid(solid, old_x, old_y):
        carve(old_x, old_y, UNSTICK_RADIUS)
    if dy > 0 and diamond_solid(solid, x, y + 1):
        pop = 0
        for i in range(1, CRAWL_HEIGHT + 1):
            if not diamond_solid(solid, x, y - i):
                pop = i
                break
        if pop and pop < CRAWL_HEIGHT:
            # Landing: stand at the first free diamond row (<= 9 px up).
            return (x, y - pop, 0.0, 0.0, True)
    else:
        dy *= -0.5
    # Bounce tail: restore x, settle one row lower if the feet are free,
    # otherwise stand still; bounce dx away from the wall.
    x = old_x
    if not feet_solid(solid, old_x, old_y + 1):
        y = old_y + 1
        stopped = False
    else:
        y = old_y
        stopped = True
    dx *= -0.3
    if abs(dx) < 0.001:
        dx = 0.0
    if abs(dy) < 0.001:
        dy = 0.0
    return (x, y, dx, dy, stopped)


def clear_fall(crater: Crater, target: Worm, worms: list[Worm], gravity: float,
               vx=0.2, vy=-2.0) -> list[list[int]] | None:
    """Simulate the post-crater fall with the game's own footprint.

    ``worms`` is accepted for call compatibility but unused: falling units
    never collide with other units in the game. Unstick carves during the
    fall extend the crater locally (the caller's crater is not mutated).
    """
    extra_disks: list[tuple[int, int, int]] = []

    def solid(x: int, y: int) -> bool:
        if not crater.point_solid(x, y):
            return False
        for cx, cy, radius in extra_disks:
            if (x - cx) ** 2 + (y - cy) ** 2 <= radius * radius:
                return False
        return True

    def carve(cx: int, cy: int, radius: int) -> None:
        extra_disks.append((cx, cy, radius))

    px, py = target.x, target.y
    x, y = math.floor(px), math.floor(py)
    dx, dy = float(vx), float(vy)
    path = [[x, y]]
    for _tick in range(1200):
        longest = max(abs(dx), abs(dy))
        if longest:
            sx, sy = dx / longest, dy / longest
            for _substep in range(int(longest)):
                old_x, old_y = x, y
                px, py = px + sx, py + sy
                x, y = math.floor(px), math.floor(py)
                if y > crater.terrain.water_y:
                    path.append([x, y])
                    return path
                if y < -1.2 * crater.terrain.height or x < -crater.terrain.width or x > 2 * crater.terrain.width:
                    return None
                dx_step, dy_step = x - old_x, y - old_y
                hit = False
                if dy_step:
                    hit = any(solid(col, row) for col, row in foot_points(x, y, dy_step < 0))
                if dx_step and not hit:
                    hit = any(solid(col, row) for col, row in side_points(x, y, dx_step < 0))
                if hit:
                    x, y, dx, dy, stopped = worm_collide(solid, old_x, old_y, x, y, dx, dy, carve)
                    px, py = float(x), float(y)
                    if stopped:
                        return None
                    break  # physParams.stopped ends this tick's substeps
                if path[-1] != [x, y]:
                    path.append([x, y])
        dy += gravity
    return None


def post_blast_state(impact, worm: Worm, damage: float, damage_radius: float,
                     blast_radius: float, frozen: bool) -> tuple[float, float] | None:
    """Velocity the worm starts its fall with, or None when it cannot fall.

    Dead worms do not fall; frozen worms get no knockback (IMMOBILITY
    re-zeroes the speed on every damage event below 200 accumulated) and
    fall from rest only when destabilized; unfrozen survivors get the
    (+0.2, -2) knockback; undamaged worms fall from rest only within the
    destabilization reach (explosionRadius + clip.width), and that rest
    fall immediately re-stands unless the crater actually opened the
    ground under them.
    """
    dmg = expected_damage(impact, worm, damage, damage_radius)
    if dmg > EPSILON and worm.hp <= math.ceil(dmg):
        return None  # the blast itself kills it
    reach = math.hypot(worm.x - impact.x, worm.y - impact.y)
    if frozen:
        return (0.0, 0.0) if reach <= blast_radius + DESTABILIZE_SLACK else None
    if dmg > EPSILON:
        return (0.2, -2.0)
    return (0.0, 0.0) if reach <= blast_radius + DESTABILIZE_SLACK else None


def shard_assisted_result(snapshot, terrain, permanent, worms, gravity, damage,
                          damage_radius, radius, current, direction, step, power,
                          candidates, frozen_ids) -> dict | None:
    """Second tier: Monte Carlo the game's 10 BouncingShards for impacts whose
    deterministic fall failed but whose blast still reaches an enemy."""
    import shards

    ranked = []
    for entry in candidates:
        impact, angle, trajectory, target = entry
        distance = math.hypot(target.x - impact.x, target.y - impact.y)
        if distance <= shards.SHARD_REACH:
            ranked.append((distance, entry))
    ranked.sort(key=lambda item: item[0])
    best = None
    for distance, (impact, angle, trajectory, target) in ranked[:shards.MAX_CANDIDATES]:
        probability, ally_probability, n, fall = shards.sample_impact(
            terrain, permanent, impact, target, worms, gravity,
            max(0, math.floor(radius) - 1), damage, damage_radius,
            shards.MAX_SAMPLES, (snapshot.get("id"), target.id), frozen_ids)
        if probability < shards.REPORT_THRESHOLD or ally_probability > shards.ALLY_DROWN_LIMIT:
            continue
        taps = int(round((angle - current) / (direction * step)))
        rank = (probability, -abs(taps))
        if best is None or rank > best[0]:
            best = (rank, {"version": 2, "id": snapshot.get("id"), "status": "predicted",
                           "message": ("Shard-assisted drowning shot: drowns in {:.0%} of {} "
                                       "simulated shard outcomes; full power.").format(probability, n),
                           "angle": angle, "angle_degrees": math.degrees(angle),
                           "power": power, "charge": 20, "target": target.id,
                           "taps_up": max(0, -taps), "taps_down": max(0, taps),
                           "impact": [impact.x, impact.y], "explosion_radius": radius,
                           "trajectory": trajectory, "fall_path": fall,
                           "shard_assisted": True, "drown_probability": probability,
                           "ally_drown_probability": ally_probability,
                           "shard_samples": n, "shard_count": shards.SHARDS_COUNT,
                           "limitations": "Shard outcomes are Monte Carlo (battle RNG); retrying the shot can change the result. No rolling, buffs or armor/dodge effects modeled; falls use the game's 9-point feet footprint, the unstick self-carve and wall bounces, and ignore other worms."})
    return None if best is None else best[1]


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
    frozen_ids: set[str] = set()
    for data in snapshot["worms"]:
        flag = data.get("frozen", False)
        if flag not in (True, False):
            raise ValueError("frozen must be boolean")
        if flag:
            frozen_ids.add(str(data["id"]))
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
    candidates = []
    seen_impacts = set()

    def add_candidate(impact, angle, trajectory, target):
        # The deterministic fall failed (or the blast never reached the
        # target), but the shard burst covers far more ground than the
        # main crater: shards land up to ~250 px back from the impact.
        import shards
        key = (impact.x, impact.y, target.id)
        if key not in seen_impacts and math.hypot(target.x - impact.x, target.y - impact.y) <= shards.SHARD_REACH:
            seen_impacts.add(key)
            candidates.append((impact, angle, trajectory, target))

    for angle in aim_candidates(current, direction, step):
        trajectory = []
        impact = simulate(terrain, shooter, worms, angle, power, gravity, wind_ax, trajectory)
        if impact is None:
            continue
        # Leave the outermost pixel ring solid rather than assume antialiased
        # crater edges are fully erased. Permanent terrain is never erased.
        crater = Crater(terrain, permanent, impact.x, impact.y, max(0, math.floor(radius) - 1))
        for target in worms:
            if not target.enemy or target.y >= terrain.water_y:
                continue
            knock = post_blast_state(impact, target, damage, damage_radius, radius,
                                     target.id in frozen_ids)
            if knock is None:
                # post_blast_state returns None only for a live-but-untouched
                # worm beyond the destabilize reach, or for a worm the blast
                # kills outright. The dead cannot drown later (shards explode
                # long after the kill), but a live target up to ~250 px away
                # can still be drowned by a shard landing beside it.
                dmg = expected_damage(impact, target, damage, damage_radius)
                if not (dmg > EPSILON and target.hp <= math.ceil(dmg)):
                    add_candidate(impact, angle, trajectory, target)
                continue
            fall = clear_fall(crater, target, worms, gravity, *knock)
            if fall is None:
                # The blast reaches the target but the main crater alone
                # cannot finish the fall: keep it for the shard tier.
                add_candidate(impact, angle, trajectory, target)
                continue
            # Do not suggest a shot that opens the same drowning fall for an
            # ally; a blast-killed ally cannot fall at all.
            ally_drowns = False
            for ally in worms:
                if ally.enemy:
                    continue
                ally_knock = post_blast_state(impact, ally, damage, damage_radius, radius,
                                              ally.id in frozen_ids)
                if ally_knock is not None and clear_fall(crater, ally, worms, gravity, *ally_knock) is not None:
                    ally_drowns = True
                    break
            if ally_drowns:
                continue
            taps = int(round((angle - current) / (direction * step)))
            rank = (-abs(taps), target.hp, -abs(angle))
            if best_rank is None or rank > best_rank:
                best_rank = rank
                frozen_note = " (frozen target: falls from rest only)" if target.id in frozen_ids else ""
                result = {"version": 2, "id": snapshot.get("id"), "status": "predicted",
                          "message": "Predicted clear-fall drowning shot; full power." + frozen_note,
                          "angle": angle, "angle_degrees": math.degrees(angle),
                          "power": power, "charge": 20, "target": target.id,
                          "taps_up": max(0, -taps), "taps_down": max(0, taps),
                          "impact": [impact.x, impact.y], "explosion_radius": radius,
                          "trajectory": trajectory, "fall_path": fall,
                          "limitations": "No rolling, buffs, armor/dodge effects or non-worm dynamic collisions modeled; falls use the game's 9-point feet footprint, the unstick self-carve and wall bounces, and ignore other worms."}
    if best_rank is None:
        shard_result = shard_assisted_result(
            snapshot, terrain, permanent, worms, gravity, damage, damage_radius,
            radius, current, direction, step, power, candidates, frozen_ids)
        if shard_result is not None:
            return shard_result
    return result
