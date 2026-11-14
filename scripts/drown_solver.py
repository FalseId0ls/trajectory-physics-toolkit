"""Game-faithful drowning search for the v5 Drown-shot button.

Every rule below was re-verified against the decompiled game (scripts.zip
p-code plus the patched SWF's ABC, where the anonymous explosion closure of
GroundBreakerMissile - absent from the p-code dump - was recovered and
disassembled; it is method 25777 in the patched ABC, registered via
once(this, _-U1b._-xj, closure) by the missile constructor).

POST-BLAST WORM FALL (objects/§_-219§, physics/model/*):
- Knockback (§_-219§.defaultOnDamaged): a worm that takes non-lethal damage
  gets speed (+0.2, -2) - speedY forced to -2, speedX = Math2.sign(0)*0.2 =
  +0.2 (Math2.sign returns 1 for 0). A worm that only loses ground falls
  from rest (0, 0).
- FROZEN worms never get that knockback: the IMMOBILITY buff
  (objects/buffs/debuff/_-W19) listens to the damage event at priority -10
  (i.e. AFTER defaultOnDamaged) and calls unit.setSpeedXY(0, 0) unless the
  accumulated damage >= 200, the source is a Drill, or it is FIRE damage.
  GroundBreaker (50) and its shards (10) never thaw a frozen worm, so a
  frozen enemy only ever falls from rest when the crater removes its
  footing. The snapshot therefore carries an optional per-worm "frozen"
  flag; without it a worm is assumed unfrozen.
- Falling units never collide with other units (§_-219§.initPhysicModel sets
  collidesWith = COLLIDES_WITH_GROUND) and get gravity only - no wind.
- Per-substep ground tests (AnimalPhysicModel.hitTestGround -> HitTest):
  vertical steps sample gobjUpDown (9-point feet V, half width 4, half
  height 18), horizontal steps sample gobjLeftRight. The 34x36 body box is
  never sampled in flight.
- Landing state machine (UnitPhysicModel.processCollision), ported here
  including all of its branches:
    * unstick carve: when the landing diamond is blocked, the game carves a
      circle of radius UNIT_HALF_HEIGHT+1 = 19 (weapons/damage/_-Z1C.
      customDamage -> drawGroundDamage) at the stuck pixel and the fall
      continues through the hole;
    * crawl-up landing: falling with ground below pops the worm up to 10 px
      (crawlHeight) until the diamond (HitTest.gameObject: columns x-4..x+4,
      rows y-18+|i|..y+18-|i|) is free, then it stands - no drown;
    * ceiling/side clip: dy *= -0.5 (bounce), the stopped branch restores x,
      damps dx *= -0.3, and if the ground under the restored pixel is free
      the fall CONTINUES from one pixel lower;
    * rolling (UnitPhysicModel.nextState, MIN_ROLLING 5, MAX_ROLLING 12,
      decay 9/10, MAX_ROLL_DISTANCE 250) requires landing speed >= 4 AND
      |dx/dy| >= 0.1. The knockback (+0.2, -2) and every rest fall satisfy
      at most one of the two (speed >= 4 needs >= 6 ticks by which point
      |dx/dy| <= 0.05, and early ticks are slower than 4), so rolls never
      start after a GroundBreaker hit and are not modeled.
- Drowning when the center passes the water line (checkBounds ->
  getSinkLevel = Scene.getWaterLevel); the world is only left past
  x < -width, x > 2*width, y < -1.2*height.

MAIN BLAST (GroundBreakerMissile.onCollision closure + _-Z1C.inflictDamage):
- Crater: circle int(round(explosionRadius)) at the impact pixel,
  destructible layer only (drawGroundDamage -> SceneGround.drawDamage).
- Damage: getDamagePowerOnObject - factor 1 - d^2/damageRadius^2 with d from
  the impact to the worm center, the vertical distance clamped to the
  +/-UNIT_HALF_HEIGHT (18) body band; any positive damage to a survivor
  applies the knockback above. The old solver gated targets at
  explosionRadius + 18 = 88 px even though the damage band reaches
  damageRadius + 18 = 108 px - that window was a systematic false negative
  and is gone: reach is now decided by the falloff itself.
- A worm that is not damaged but stands within the destabilization radius
  (§_-b1k.defaultOnGroundDamaged: explosionRadius + clip.width) is
  destabilized and falls from rest.

SHARD SPRAY (the missing weapon behaviour - GroundBreakerMissile.onCollision
closure, BouncingShard):
- The explosion spawns 10 BouncingShards BEFORE the main blast, each with
  shardAngle = pi + rand(alpha - pi/4, alpha + pi/4) where alpha is the
  missile's arrival velocity angle (self.angle = atan2(dy, dx)),
  spawn offset 10 px along shardAngle, launch angle
  -pi/2 + shardAngle * (i%2==0 ? 1 : -1), speed randInt(9..20),
  fuse 40 + 6*i frames.
- BouncingShard (damage 10, damageRadius 75, crater 55, bounceCoeff 0.5)
  flies with gravity, bounces off terrain (reflection * 0.5, no unit
  collisions - GrenadePhysicModel.processCollision ignores non-null others),
  and explodes where its fuse runs out: crater 55 + damage falloff 10/75,
  same knockback rules as the main blast.
- Shard outcomes are RNG; the solver samples the extreme fan angles and
  speeds and reports such shots separately as RNG-dependent. The scan is
  time-boxed so the bridge stays within the mod's 15 s reply budget.

How the enemy is chosen: the AS3 mod snapshots every unit of
master.getAllUnits() (enemy = master.getEnemies(activeUnit) membership) and
the solver evaluates every enemy worm in that list per candidate angle -
stationary, above water, surviving the blast, and with a drowning fall -
preferring the fewest crosshair taps, then the lowest HP. A frozen shooter
cannot open the weapon UI at all (readState requires an active crosshair),
so no analysis happens while your own worm is frozen.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import time

from bridge import EPSILON, Impact, Terrain, Worm, aim_candidates, expected_damage, integer, number, simulate

MAX_TICKS = 1200
UNIT_HALF_HEIGHT = 18        # Physics.UNIT_HALF_HEIGHT
GOBJ_HALF_WIDTH = 4          # HitTest.GOBJ_HALF_WIDTH
CRAWL_HEIGHT = 10            # UnitPhysicModel.UNIT_CRAWL_HEIGHT
UNSTICK_RADIUS = 19          # customDamage radius: UNIT_HALF_HEIGHT + 1
# §_-b1k.defaultOnGroundDamaged destabilizes within explosionRadius +
# clip.width of the blast. AmFugasRocket's clip is ~40 px; +18 body slack.
# The generous reach is safe: a worm on intact ground re-stands immediately.
DESTABILIZE_SLACK = 58
# BouncingShard constants (weapons/ammo/BouncingShard.pcode).
SHARD_COUNT = 10             # GroundBreakerMissile.SHARDS_COUNT
SHARD_DAMAGE = 10.0          # BouncingShard.DAMAGE
SHARD_DAMAGE_RADIUS = 75.0   # BouncingShard.DAMAGE_RADIUS
SHARD_CRATER = 55            # BouncingShard.RADIUS
SHARD_FUSE_BASE = 40         # clock = 40 + 6*i frames
SHARD_FUSE_STEP = 6
SHARD_BOUNCE = 0.5           # BouncingShard.bounceCoeff
SHARD_SPEED_SAMPLES = (9, 20)      # seed.getIntInRange(9, 20) extremes
SHARD_FAN_SAMPLES = 3              # theta samples across the +/- pi/4 fan
SHARD_DESTABILIZE_SLACK = 25       # shard clip.width + body slack
SHARD_PASS_BUDGET = 9.0            # seconds; mod reply timeout is 15 s


def row_solid(terrain: Terrain, y: int, left: int, right: int) -> bool:
    if left > right or y < 0 or y >= terrain.height or right < 0 or left >= terrain.width:
        return False
    left, right = max(0, left), min(terrain.width - 1, right)
    stride = (terrain.width + 7) // 8
    data = terrain.bits[y * stride + left // 8:y * stride + right // 8 + 1]
    return bool((int.from_bytes(data, "big") >> (7 - right % 8)) & ((1 << (right - left + 1)) - 1))


class Crater:
    """Terrain with circular carves (main blast, unstick holes, shard craters).

    A pixel is solid when the permanent layer has it, or the destructible
    layer has it outside every carved disk.
    """

    __slots__ = ("terrain", "permanent", "disks")

    def __init__(self, terrain: Terrain, permanent: Terrain, x: int = 0, y: int = 0, radius: int = 0):
        self.terrain = terrain
        self.permanent = permanent
        self.disks = ((x, y, radius),) if radius > 0 else ()

    def with_disk(self, x: int, y: int, radius: int) -> "Crater":
        clone = Crater.__new__(Crater)
        clone.terrain = self.terrain
        clone.permanent = self.permanent
        clone.disks = self.disks + ((x, y, radius),)
        return clone

    def _cut_spans(self, y: int) -> list[tuple[int, int]]:
        spans = []
        for cx, cy, radius in self.disks:
            remaining = radius * radius - (y - cy) ** 2
            if remaining >= 0:
                half = math.isqrt(remaining)
                spans.append((cx - half, cx + half))
        spans.sort()
        merged: list[list[int]] = []
        for left, right in spans:
            if merged and left <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], right)
            else:
                merged.append([left, right])
        return [(left, right) for left, right in merged]

    def row_clear(self, y: int, left: int, right: int) -> bool:
        if left > right:
            return True
        if row_solid(self.permanent, y, left, right):
            return False
        cursor = left
        for cut_left, cut_right in self._cut_spans(y):
            if cut_right < cursor:
                continue
            if cut_left > cursor:
                if row_solid(self.terrain, y, cursor, min(right, cut_left - 1)):
                    return False
            cursor = max(cursor, cut_right + 1)
            if cursor > right:
                return True
        return not row_solid(self.terrain, y, cursor, right)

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


def diamond_clear(crater: Crater, x: int, y: int) -> bool:
    """HitTest.gameObject(x, y, UNIT_HALF_HEIGHT): the landing diamond."""
    for i in range(-GOBJ_HALF_WIDTH, GOBJ_HALF_WIDTH + 1):
        top, bottom = y - UNIT_HALF_HEIGHT + abs(i), y + UNIT_HALF_HEIGHT - abs(i)
        for row in range(top, bottom + 1):
            if not crater.row_clear(row, x + i, x + i):
                return False
    return True


def feet_free(crater: Crater, x: int, y: int) -> bool:
    """not gobjUpDown(x, y): no ground under the 9-point feet V."""
    return all(crater.row_clear(row, col, col) for col, row in foot_points(x, y, False))


def _unit_landing(crater: Crater, x: int, y: int, old_x: int, old_y: int,
                  vx: float, vy: float):
    """Port UnitPhysicModel.processCollision for a ground hit.

    Returns (crater, vx, vy, x, y, standing); ``standing`` ends the fall.
    """
    # Unstick: a blocked landing diamond carves a radius-19 hole and the
    # fall continues through it.
    if not diamond_clear(crater, old_x, old_y):
        crater = crater.with_disk(old_x, old_y, UNSTICK_RADIUS)
    if vy > 0 and not diamond_clear(crater, x, y + 1):
        # Falling onto ground: crawl-up landing. (The roll branch needs
        # speed >= 4 and |dx/dy| >= 0.1; the knockback and rest falls never
        # satisfy both - see the module docstring.)
        up = 1
        while up <= CRAWL_HEIGHT and not diamond_clear(crater, x, y - up):
            up += 1
        if up < CRAWL_HEIGHT:
            return crater, 0.0, 0.0, x, y - up, True
    else:
        vy = -vy * 0.5  # ceiling / side clip: bounce off
    # Stopped branch: restore x, damp the drift; continue one pixel lower
    # when nothing supports the restored position, otherwise stand.
    vx = vx * -0.3
    if feet_free(crater, old_x, old_y + 1):
        return crater, vx, vy, old_x, old_y + 1, False
    return crater, 0.0, 0.0, old_x, old_y, True


def clear_fall(crater: Crater, target: Worm, worms: list[Worm], gravity: float,
               vx: float = 0.2, vy: float = -2.0) -> list[list[int]] | None:
    """Simulate the post-blast fall with the game's landing rules.

    ``worms`` is accepted for call compatibility and unused: falling units
    never collide with other units.
    """
    px, py = target.x, target.y
    x, y = math.floor(px), math.floor(py)
    path = [[x, y]]
    for _tick in range(MAX_TICKS):
        longest = max(abs(vx), abs(vy))
        if longest:
            sx, sy = vx / longest, vy / longest
            for _substep in range(int(longest)):
                old_x, old_y = x, y
                px, py = px + sx, py + sy
                x, y = math.floor(px), math.floor(py)
                if y > crater.terrain.water_y:
                    if path[-1] != [x, y]:
                        path.append([x, y])
                    return path
                if y < -1.2 * crater.terrain.height or x < -crater.terrain.width or x > 2 * crater.terrain.width:
                    return None
                dx, dy = x - old_x, y - old_y
                hit = bool(dy) and any(not crater.row_clear(row, col, col)
                                       for col, row in foot_points(x, y, dy < 0))
                if not hit and dx:
                    hit = any(not crater.row_clear(row, col, col)
                              for col, row in side_points(x, y, dx < 0))
                if hit:
                    crater, vx, vy, x, y, standing = _unit_landing(crater, x, y, old_x, old_y, vx, vy)
                    if standing:
                        return None
                    # processCollision + stop(): the rest of this tick's
                    # substeps are cancelled.
                    px, py = float(x), float(y)
                    break
            else:
                if path[-1] != [x, y]:
                    path.append([x, y])
        vy += gravity
    return None


def simulate_shard(crater: Crater, x: int, y: int, phi: float, speed: int,
                   fuse: int, gravity: float) -> tuple[int, int] | None:
    """BouncingShard flight: point physics, grenade bounces, fuse explosion.

    Flies over the main-blast carve (the shards spawn after drawGroundDamage
    ran). Returns the explosion pixel, or None when the shard sinks or
    leaves the world (checkBounds disposes it without exploding).
    """
    terrain = crater.terrain

    def solid(px: int, py: int) -> bool:
        return not crater.row_clear(py, px, px)

    dx, dy = math.cos(phi) * speed, math.sin(phi) * speed
    px, py = float(x), float(y)
    for _tick in range(fuse):
        longest = max(abs(dx), abs(dy))
        if longest >= 1.0:
            sx, sy = dx / longest, dy / longest
            for _substep in range(int(longest)):
                opx, opy = px, py
                px, py = px + sx, py + sy
                nx, ny = math.floor(px), math.floor(py)
                if ny > terrain.water_y or ny < -1.2 * terrain.height \
                        or nx < -terrain.width or nx > 2 * terrain.width:
                    return None
                if solid(nx, ny):
                    # GrenadePhysicModel.processCollision: reflect about the
                    # contact side, scale by bounceCoeff, back to the last
                    # free position, stop() the rest of the tick.
                    step_x, step_y = nx - math.floor(opx), ny - math.floor(opy)
                    if step_y:
                        dy = -abs(dy) * SHARD_BOUNCE if step_y > 0 else abs(dy) * SHARD_BOUNCE
                    if step_x:
                        dx = -abs(dx) * SHARD_BOUNCE if step_x > 0 else abs(dx) * SHARD_BOUNCE
                    px, py = opx, opy
                    break
        # Forces apply while unstable; epsilonSpeedCheck settles the rest.
        dy += gravity
        if max(abs(dx), abs(dy)) < 0.75:
            dx = dy = 0.0
    return math.floor(px), math.floor(py)


def shard_flight_plan(alpha: float):
    """Enumerate sampled (spawn offset, launch angle, speed, fuse) tuples.

    theta = pi + rand(alpha - pi/4, alpha + pi/4); launch angle =
    -pi/2 + theta * (+1 for even shard indices, -1 for odd).
    """
    for i in range(SHARD_COUNT):
        sign = 1.0 if i % 2 == 0 else -1.0
        fuse = SHARD_FUSE_BASE + SHARD_FUSE_STEP * i
        for k in range(SHARD_FAN_SAMPLES):
            r = alpha - math.pi / 4 + (math.pi / 2) * k / (SHARD_FAN_SAMPLES - 1)
            theta = math.pi + r
            spawn = (int(math.cos(theta) * 10), int(math.sin(theta) * 10))
            phi = theta * sign - math.pi / 2
            for speed in SHARD_SPEED_SAMPLES:
                yield spawn, phi, speed, fuse


def post_blast_state(impact: Impact, worm: Worm, damage: float, damage_radius: float,
                     blast_radius: float, frozen: bool) -> tuple[float, float] | None:
    """Velocity the worm starts its fall with, or None when it cannot fall.

    Dead worms do not fall; frozen worms get no knockback (IMMOBILITY
    re-zeroes the speed on every damage event below 200 accumulated) and
    fall from rest only when destabilized; unfrozen survivors get the
    (+0.2, -2) knockback; undamaged worms fall from rest only within the
    destabilization radius.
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


def _ally_drowns(crater: Crater, worms: list[Worm], frozen_ids: set[str],
                 gravity: float, impact: Impact, damage: float, damage_radius: float,
                 blast_radius: float, main_impact: Impact | None = None,
                 main_damage: float = 0.0, main_damage_radius: float = 0.0) -> bool:
    for ally in worms:
        if ally.enemy:
            continue
        if main_impact is not None:
            # Shard pass: an ally killed by the main blast cannot fall later.
            main_dmg = expected_damage(main_impact, ally, main_damage, main_damage_radius)
            if main_dmg > EPSILON and ally.hp <= math.ceil(main_dmg):
                continue
        knock = post_blast_state(impact, ally, damage, damage_radius, blast_radius,
                                 ally.id in frozen_ids)
        if knock is not None and clear_fall(crater, ally, worms, gravity, *knock) is not None:
            return True
    return False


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

    candidates = aim_candidates(current, direction, step)
    impacts: list[tuple[float, Impact | None, list[list[int]]]] = []
    best_rank = None
    for angle in candidates:
        trajectory: list[list[int]] = []
        impact = simulate(terrain, shooter, worms, angle, power, gravity, wind_ax, trajectory)
        impacts.append((angle, impact, trajectory))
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
                continue
            fall = clear_fall(crater, target, worms, gravity, *knock)
            if fall is None:
                continue
            # Do not suggest a shot that opens the same drowning fall for an
            # ally; a blast-killed ally cannot fall at all.
            if _ally_drowns(crater, worms, frozen_ids, gravity, impact,
                            damage, damage_radius, radius):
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
                          "limitations": "No rolling (unreachable for this weapon's knockback), buffs or armor/dodge modeled; shards are covered by the RNG spray pass; falls use the game's 9-point feet footprint, landing state machine and radius-19 unstick carve; other worms never block a fall."}
    if best_rank is not None:
        return result

    # Fallback pass: the 10-shard RNG spray. Only angles whose main blast
    # failed can qualify; ordered by crosshair taps so the easiest shot wins.
    deadline = time.monotonic() + SHARD_PASS_BUDGET
    for angle, impact, trajectory in sorted(impacts, key=lambda item: abs(item[0] - current)):
        if time.monotonic() > deadline:
            break
        if impact is None:
            continue
        alpha = math.atan2(impact.vy, impact.vx) if (impact.vx or impact.vy) else -math.pi / 2
        base = Crater(terrain, permanent, impact.x, impact.y, max(0, math.floor(radius) - 1))
        for spawn, phi, speed, fuse in shard_flight_plan(alpha):
            blast = simulate_shard(base, impact.x + spawn[0], impact.y + spawn[1],
                                   phi, speed, fuse, gravity)
            if blast is None:
                continue
            shard_impact = Impact(blast[0], blast[1])
            crater = base.with_disk(blast[0], blast[1], SHARD_CRATER)
            for target in worms:
                if not target.enemy or target.y >= terrain.water_y:
                    continue
                # The main blast already resolved: the target must have
                # survived it (shards explode 40+ frames later).
                if expected_damage(impact, target, damage, damage_radius) > EPSILON \
                        and target.hp <= math.ceil(expected_damage(impact, target, damage, damage_radius)):
                    continue
                knock = post_blast_state(shard_impact, target, SHARD_DAMAGE,
                                         SHARD_DAMAGE_RADIUS, SHARD_CRATER,
                                         target.id in frozen_ids)
                if knock is None:
                    continue
                fall = clear_fall(crater, target, worms, gravity, *knock)
                if fall is None:
                    continue
                if _ally_drowns(crater, worms, frozen_ids, gravity, shard_impact,
                                SHARD_DAMAGE, SHARD_DAMAGE_RADIUS, SHARD_CRATER,
                                main_impact=impact, main_damage=damage,
                                main_damage_radius=damage_radius):
                    continue
                taps = int(round((angle - current) / (direction * step)))
                return {"version": 2, "id": snapshot.get("id"), "status": "predicted",
                        "message": "Shard-spray drowning shot: a bomblet can blast the target into the water (10 shards, RNG - fire and retry).",
                        "angle": angle, "angle_degrees": math.degrees(angle),
                        "power": power, "charge": 20, "target": target.id,
                        "taps_up": max(0, -taps), "taps_down": max(0, taps),
                        "impact": [blast[0], blast[1]], "explosion_radius": SHARD_CRATER,
                        "trajectory": trajectory, "fall_path": fall,
                        "limitations": "Shard outcome depends on the battle RNG; the main blast alone does not drown the target."}
    return result
