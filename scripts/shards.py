"""Monte Carlo model of the GroundBreaker's post-explosion BouncingShards.

The v5.1 solver only modeled the GroundBreaker's main warhead. Every real
GroundBreaker explosion also spawns ten BouncingShards
(GroundBreakerMissile's `_-xj` listener, download/scripts.zip), and those
shards routinely finish drowning shots that the main crater alone cannot -
especially against enemies standing at the water's edge. Everything below is
ported from the decompiled game:

- SHARDS_COUNT = 10 shards spawn inside the explosion listener, before the
  warhead's own inflictDamage. Shard i is created at
  ``impact + 10 px along shardAngle`` where
  ``shardAngle = PI + getNumInRange(a - PI/4, a + PI/4)`` and ``a`` is the
  missile's current flight direction (GenericPhysicModel.angle = atan2 of
  this tick's dx/dy at the impact pixel). Note _-W1P.getNumInRange has the
  span quirk ``lo + (hi - lo + 1) * random()``: the spread is actually
  PI/2 + 1 radians (~147.3 degrees), wider than the +/-PI/4 the call
  suggests. The initial speed is getIntInRange(9, 20) (integers 9..20) at
  angle ``-PI/2 + shardAngle * (i even ? 1 : -1)`` and the fuse is
  ``40 + 6*i`` scene frames.
- The warhead's inflictDamage runs after shard creation. However the
  original GameObject.canBeDamaged defaults FALSE and BouncingShard does
  not enable it: its initial velocities remain their RNG launch values,
  not an additional fictitious radial blast. Damageable shard-like
  objects would use BouncingShard.powerReduceFactor=4.
- Shard physics are GrenadePhysicModel(bounceCoeff = 0.5, lifeTime = 0):
  5x5 px ground box test per substep, bounce with speed halved and
  reflected away from the hit side, rest when |dx| < 0.2, speed < 3 and
  hitting the ground below, gravity 1/tick, no wind (BouncingShard only
  adds Force.GRAVITY), no unit collision (collidesWith =
  COLLIDES_WITH_GROUND).
- Shards are NOT sinkable (PhysParams._sinkable defaults to false; nothing
  in the shard code sets it), so they do not fizzle at the water line:
  they keep flying/bouncing underwater and explode at their fuse frame
  wherever they are - including underwater beside the shore.
- A shard explosion is inflictDamage(null, 10, 75, 55): a crater of radius
  55 and 10 damage with falloff inside 75 px (§_-Z1C§/drawGroundDamage).
  Each damaged unit receives a radial impulse first, then §_-219§ enforces
  speedY <= -2 and |speedX| >= 0.2; standing worms are re-launched
  whose footing the blast carved (the damage radius always exceeds the
  crater radius, so ground loss implies a damage event), and every damaged
  shard is popped away again (chain reaction).
- Scene order: all physics states advance first (worms were registered
  before ammo, so they move first), then the scene FRAME event decrements
  the fuses (GameObjectProcessor.onEnterFrame dispatches FRAME inside the
  physics gate, once per physics frame).

The shard launch angles and speeds are battle RNG, so a shard-assisted
drowning shot cannot be predicted deterministically. This module simulates
the full post-blast world with seeded RNG samples and reports the drowning
probability; the caller only surfaces results that drown in at least half of
the samples. Captured level/attack/penetration/armor are now applied to
physical damage when available. Source-driven UnitPhysicModel rolling is shared with the Siege simulator.
Some dynamic buffs and unstick self-carve remain unmodeled.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
import math
import random

from bridge import EPSILON, Terrain, Worm
from drown_solver import foot_points, side_points, worm_collide
from game_damage import adjust_physical_damage

SHARDS_COUNT = 10
SHARD_DAMAGE = 10.0
SHARD_DAMAGE_RADIUS = 75.0
# Original BouncingShard inflictDamage(..., 10, 75, 55).
# Flash BEST-quality ERASE is modeled separately; never alter source radius.
SHARD_CRATER = 55
BOUNCE_COEFF = 0.5
SHARD_HALF = 2
SPAWN_OFFSET = 10.0
FUSE_BASE = 40
FUSE_STEP = 6
PHYS_PRECISION = 10000000.0

REPORT_THRESHOLD = 0.5
ALLY_DROWN_LIMIT = 0.25
MIN_SAMPLES = 16
MAX_SAMPLES = 48
MAX_FRAMES = 250
SHARD_REACH = 420  # same 420px modeled-area radius; never infer a hard physical range
MAX_CANDIDATES = 0  # 0 = no silent impact cap; callers may request a speed limit

HIT_LEFT, HIT_TOP, HIT_RIGHT, HIT_BOTTOM = 1, 2, 4, 8

PAD = 8


def to_phys_precision(value: float) -> float:
    """MathUtil.toPhysPrecision: round to 7 decimals (AS3 rounds half up)."""
    return math.floor(value * PHYS_PRECISION + 0.5) / PHYS_PRECISION


class World:
    """Mutable carved terrain: per-row bit masks, bit (x + PAD) set = solid.

    The destructible layer starts as the snapshot terrain and is carved by
    explosions; the permanent layer can never be carved (row_clear in
    drown_solver.Crater uses the same rule).
    """

    def __init__(self, terrain: Terrain, permanent: Terrain, *,
                 scene_ground_half_pixel_y: bool = False,
                 scene_ground_opaque_pixels: bool = False):
        # Original SceneGround.drawDamage -> GroundTile.drawObjectInBitmapData
        # calls BitmapData.drawWithQuality(..., BlendMode.ERASE, quality=BEST).
        # The source's antialiased circle is not an analytic center-sampled
        # hole: partially erased edge pixels can remain ground hit-test
        # positive. In observed Siege shot 8, center/half-pixel sampling
        # removes support at (882,1036) and (884,1035), but AIR retains it,
        # causing a 2-px rolling mismatch. The fully-covered-pixel mode
        # conservatively erases only where all four pixel corners lie in
        # the circle; this yields the observed 6->3 first roll (877,1019)
        # to (882,1017), and protects default GroundBreaker behavior.
        # It remains an approximation to Flash BEST antialiasing.
        self.scene_ground_half_pixel_y = scene_ground_half_pixel_y
        self.scene_ground_opaque_pixels = scene_ground_opaque_pixels
        self.width = terrain.width
        self.height = terrain.height
        self.water_y = terrain.water_y
        self.roi = terrain.roi
        self.circle = terrain.circle
        # Decode each terrain snapshot only once per worker, rather than
        # reversing millions of bits for every one of 48+ Monte Carlo trials.
        # Each explosion changes only self.rows, which is a fresh shallow
        # copy; cached immutable rows and permanent ground are never edited.
        rows, permanent_rows = self._decode_rows(
            terrain.width, terrain.height, terrain.bits, permanent.bits)
        self.rows = list(rows)
        self.perm = permanent_rows

    @staticmethod
    @lru_cache(maxsize=8)
    def _decode_rows(width: int, height: int, terrain_bits: bytes,
                     permanent_bits: bytes) -> tuple[tuple[int, ...], tuple[int, ...]]:
        stride = (width + 7) // 8
        width_bits = stride * 8
        rows = []
        perm = []
        for y in range(height):
            a = int.from_bytes(terrain_bits[y * stride:(y + 1) * stride], "big")
            b = int.from_bytes(permanent_bits[y * stride:(y + 1) * stride], "big")
            rows.append(World._flip(a, width_bits) << PAD)
            perm.append(World._flip(b, width_bits) << PAD)
        return tuple(rows), tuple(perm)

    @staticmethod
    def _flip(mask: int, bits: int) -> int:
        if mask == 0:
            return 0
        # Reverse the bit order (MSB-first pixel x -> LSB-first) at C speed.
        return int(f"{mask:0{bits}b}"[::-1], 2)

    def covered(self, x: int, y: int, margin: int = 0) -> bool:
        if self.roi is None:
            return True
        left, top, right, bottom = self.roi
        inside = left <= x - margin and x + margin <= right and top <= y - margin and y + margin <= bottom
        if not inside or self.circle is None:
            return inside
        cx, cy, radius = self.circle
        r = radius - margin
        return r >= 0 and (x - cx) ** 2 + (y - cy) ** 2 <= r * r

    def solid(self, x: int, y: int) -> bool:
        if y < 0 or y >= self.height or x < 0 or x >= self.width:
            return False
        if not self.covered(x, y):
            return True  # unknown terrain cannot be assumed empty
        return bool((self.rows[y] | self.perm[y]) >> (x + PAD) & 1)

    def permanent_solid(self, x: int, y: int) -> bool:
        """Scene.hitTestPermanent, distinct from Scene.hitTestPoint.

        AIR HitTest.point(..., permanent=True) must query the immutable
        ground image, not the union of mutable + permanent terrain.
        Missing ROI pixels are UNKNOWN, conservatively treated solid.
        This is a read-only adapter; explosions cannot modify self.perm.
        """
        if y < 0 or y >= self.height or x < 0 or x >= self.width:
            return False
        if not self.covered(x, y):
            return True
        return bool(self.perm[y] >> (x + PAD) & 1)

    def row_or(self, y: int) -> int:
        if y < 0 or y >= self.height:
            return 0
        return self.rows[y] | self.perm[y]

    def carve(self, cx: int, cy: int, radius: int) -> None:
        if radius <= 0:
            return
        r2 = radius * radius
        for dy in range(-radius, radius + 1):
            y = cy + dy
            if y < 0 or y >= self.height:
                continue
            if (getattr(self, "scene_ground_opaque_pixels", False)
                    and radius >= 50):
                # Source main Mortar craters are 50/65 px; shards are
                # 20/30 px. Only the large main crater's boundary is
                # supported by original worm-foot pixel observations.
                # Keep the old half-pixel shard raster: its recorded
                # shard-side pixels disagree with a full-coverage erase.
                # BitmapData pixel (x,y) covers [x,x+1] x [y,y+1].
                # A completely opaque erase requires the farthest pixel
                # CORNER in the circular stamp, not merely its center.
                # Signed bounds are intentionally asymmetric: the game's
                # shard probe near x=718,y=1052 would be wrong if abs(dx)+1
                # were used symmetrically on both sides of the circle.
                farthest_y2 = max(dy * dy, (dy + 1) ** 2)
                # AIR drawWithQuality(BEST) rasterizes a Shape, so the
                # fully-opaque edge is not a perfect mathematical disk.
                # A 0.1-px allowance is supported by the AIR replay
                # sweep (0.05 through 0.38 px all preserve shots A/7/8;
                # 0.0 px changes shot A by 1 HP). It retains shot 8's
                # ground-foot probes and 2-pixel roll correction.
                # Integer tenths avoid nondeterministic FP boundary ties.
                scaled_radius = radius * 10 + 1
                remaining100 = (scaled_radius * scaled_radius
                                - 100 * farthest_y2)
                if remaining100 < 0:
                    continue
                half = math.isqrt(remaining100) // 10
                left = max(0, cx - half)
                right = min(self.width - 1, cx + half - 1)
            elif self.scene_ground_half_pixel_y:
                # Circle sampled at (integer x, integer y + 0.5).
                remaining4 = 4 * r2 - (2 * dy + 1) ** 2
                if remaining4 < 0:
                    continue
                half = math.isqrt(remaining4) // 2
                left = max(0, cx - half)
                right = min(self.width - 1, cx + half)
            else:
                remaining = r2 - dy * dy
                if remaining < 0:
                    continue
                half = math.isqrt(remaining)
                left = max(0, cx - half)
                right = min(self.width - 1, cx + half)
            if right < left:
                continue
            self.rows[y] &= ~(((1 << (right - left + 1)) - 1) << (left + PAD))


@dataclass
class WormState:
    ident: str
    enemy: bool
    hp: float
    px: float
    py: float
    x: int
    y: int
    dx: float = 0.0
    dy: float = 0.0
    state: str = "standing"  # standing|falling|drowned|dead|lost
    path: list = field(default_factory=list)
    damage_stats: dict | None = None
    sink_level: float | None = None
    # Production Siege can opt into the original UnitPhysicModel rolling
    # path. GroundBreaker remains on its previously validated fall model.
    use_source_rolling: bool = False
    rollable: bool = False
    rolling: int = 0
    roll_distance: int = 0
    crawling: int = 0
    walk_energy: int = 0

    @classmethod
    def from_worm(cls, worm: Worm) -> "WormState":
        px, py = worm.x, worm.y
        state = cls(worm.id, worm.enemy, worm.hp, px, py, math.floor(px), math.floor(py),
                    damage_stats=worm.damage_stats, sink_level=worm.sink_level)
        state.path.append([state.x, state.y])
        return state

    @property
    def resolved(self) -> bool:
        # After the LAST shard explodes there are no future impulse
        # sources. Standing units are fully resolved, not an excuse
        # to run all 250 frame slots. A falling unit must continue.
        return self.state not in ("falling", "rolling", "crawling")


@dataclass
class ShardState:
    px: float
    py: float
    x: int
    y: int
    dx: float
    dy: float
    fuse: int
    live: bool = True
    # GameObject.canBeDamaged defaults false. BouncingShard's constructor
    # does NOT enable damageability; radial blasts cannot push it.
    can_be_damaged: bool = False


def knockback_pop(worm: WormState, bx: int, by: int, power: float) -> None:
    """Base radial impulse, then §_-219§'s minimum speed clamps."""
    if getattr(worm, "source_unit_model", None) is not None:
        # Production GroundBreaker now uses the uploaded original
        # UnitModel.on_damaged, including phys precision, rollable
        # rotation and all speed clamps. Never double-apply the impulse.
        from groundbreaker_unit_adapter import apply_source_knockback
        apply_source_knockback(worm, bx, by, power)
        return
    ix, iy = int(worm.x - bx), int(worm.y - by)
    angle = math.atan2(iy, ix) if ix else -math.pi / 2
    angle = to_phys_precision(angle)
    push = max(2.0, power / 6.0)  # GameObject.DEFAULT_POWER_REDUCE_FACTOR
    worm.dx += math.cos(angle) * push
    worm.dy += math.sin(angle) * push
    if worm.dy > -2.0 + EPSILON:
        worm.dy = -2.0
    if abs(worm.dx) < 0.2 + EPSILON:
        worm.dx = -0.2 if worm.dx < 0 else 0.2
    if worm.use_source_rolling and math.hypot(worm.dx, worm.dy) > 3.0:
        # Original UnitObject.onDamaged: speed > 3 => rotateUntilStable,
        # which sets UnitPhysicModel.rollable until its stable event.
        worm.rollable = True
    if worm.state in ("standing", "rolling"):
        worm.state = "falling"


def falloff(bx: int, by: int, wx: int, wy: int, radius: float, unit: bool) -> float:
    """§_-Z1C§.getDamagePowerOnObject (damage falloff, unit y band)."""
    edge_y = wy
    if unit:
        if by > wy + 18:
            edge_y = wy + 18
        elif by < wy - 18:
            edge_y = wy - 18
    dx_ = abs(int(wx - bx))
    dy_ = abs(int(edge_y - by))
    if dx_ <= radius and dy_ <= radius:
        d2 = dx_ * dx_ + dy_ * dy_
        r2 = radius * radius
        if r2 - d2 > EPSILON:
            return 1.0 - d2 / r2
    return 0.0


def explode(world: World, bx: int, by: int, crater: int, damage: float,
            damage_radius: float, worms: list[WormState], shards: list[ShardState],
            victim: str | None = None, trace_out: dict | None = None,
            frame_tick: int = -1, attacker_stats: dict | None = None) -> None:
    """§_-Z1C§.inflictDamage: carve, adjusted damage, and impulses."""
    if trace_out is not None:
        trace_out.setdefault("explosions", []).append({
            "frame": frame_tick, "x": bx, "y": by, "crater_radius": crater,
            "damage": damage, "damage_radius": damage_radius
        })
    world.carve(bx, by, crater)
    for worm in worms:
        if worm.state in ("drowned", "dead", "lost"):
            continue
        if victim is not None and worm.ident == victim:
            power = damage
        else:
            power = damage * falloff(bx, by, worm.x, worm.y, damage_radius, True)
        if power > EPSILON:
            # §_-Z1C§.adjustDamage uses owner attack/level and victim armor.
            # The physics event uses the adjusted (pre-ceil) POWER.
            dmg = adjust_physical_damage(
                power, attacker_stats, worm.damage_stats)
            worm.hp -= dmg.hp_loss
            if trace_out is not None:
                trace_out.setdefault("damage_events", []).append({
                    "frame": frame_tick, "worm": worm.ident,
                    "source_x": bx, "source_y": by,
                    "raw": round(power, 7), "adjusted_power": round(dmg.power, 7),
                    "hp_loss": dmg.hp_loss, "stats_verified": dmg.stats_verified,
                    "limitations": list(dmg.limitations),
                    "effective_armor": dmg.effective_armor
                })
            if worm.hp <= 0:
                worm.state = "dead"
                if getattr(worm, "source_unit_model", None) is not None:
                    worm.source_unit_model.disposed = True
                continue
            knockback_pop(worm, bx, by, dmg.power)
    for shard in shards:
        if not shard.live or not shard.can_be_damaged:
            continue
        power = damage * falloff(bx, by, shard.x, shard.y, damage_radius, False)
        if power > EPSILON:
            # GameObject.defaultOnDamaged + BouncingShard.defaultOnDamaged.
            angle = -math.pi / 2 if shard.x == bx else math.atan2(shard.y - by, shard.x - bx)
            # BouncingShard.powerReduceFactor is 4, not the GameObject
            # default 6. Ordinarily unreachable: BouncingShard has
            # canBeDamaged=false unless another game mechanic changes it.
            push = max(2.0, power / 4.0)
            angle = to_phys_precision(angle)
            shard.dx += math.cos(angle) * push
            shard.dy += math.sin(angle) * push
            if shard.dy > -3.0:
                shard.dy = -3.0


def step_worm(world: World, worm: WormState, gravity: float,
              trace_out: dict | None = None, frame_tick: int = -1) -> None:
    """Advance worm state via the validated kit's UnitModel when attached.

    Legacy path remains below for existing Siege/Mortar tests and callers.
    """
    if getattr(worm, "source_unit_model", None) is not None:
        from groundbreaker_unit_adapter import advance_source_unit
        advance_source_unit(world, worm, gravity, trace_out, frame_tick)
        return
    if worm.use_source_rolling and (worm.rolling != 0 or (
            worm.crawling != 0 and worm.state in ("standing", "crawling"))):
        # After a source ledge-drop event, the AIR controller may cancel
        # crawling; don't re-enter walking while the unit is already falling.
        # The event receiver is marked unverified in the replay report.
        from siege_unit_roll import step_source_rolling
        step_source_rolling(world, worm, trace_out, frame_tick)
        return
    if worm.state != "falling":
        return
    from avm2_generic_motion import MotionBody, MotionHooks, next_state

    body = MotionBody(worm.px, worm.py, worm.dx, worm.dy,
                      forces=[(0.0, gravity)])
    body.x, body.y = worm.x, worm.y

    class _Resolved(Exception):
        pass

    def bounds(state: MotionBody) -> None:
        if not world.covered(state.x, state.y, margin=18):
            worm.state = "lost"  # unknown world outside sampled ROI
            if trace_out is not None:
                trace_out["incomplete_roi"] = True
            raise _Resolved
        if state.y > (worm.sink_level if worm.sink_level is not None else world.water_y):
            worm.state = "drowned"
            raise _Resolved
        if (state.y < -1.2 * world.height or state.x < -world.width
                or state.x > 2 * world.width):
            worm.state = "lost"
            raise _Resolved

    def ground(state: MotionBody, old_x: int, old_y: int) -> bool:
        dx_step = state.x - old_x
        dy_step = state.y - old_y
        hit = False
        if dy_step:
            hit = any(world.solid(col, row)
                      for col, row in foot_points(
                          state.x, state.y, dy_step < 0))
        if dx_step and not hit:
            hit = any(world.solid(col, row)
                      for col, row in side_points(
                          state.x, state.y, dx_step < 0))
        if not hit and worm.path[-1] != [state.x, state.y]:
            worm.path.append([state.x, state.y])
        return hit

    def collision(state: MotionBody, other, old_x: int, old_y: int,
                  _stop_object: bool) -> None:
        if trace_out is not None:
            trace_out.setdefault("events", []).append({
                "frame": frame_tick, "type": "worm_collision",
                "id": worm.ident, "x": state.x, "y": state.y,
            })
        if worm.use_source_rolling:
            from siege_unit_roll import process_ground_contact
            process_ground_contact(world, worm, state, old_x, old_y,
                                   trace_out)
            state.stopped = True  # original processCollision calls stop()
            if worm.state == "standing":
                state.stable = True
        else:
            px, py, dx, dy, stopped = worm_collide(
                world.solid, old_x, old_y, state.x, state.y,
                state.dx, state.dy)
            state.x, state.y = px, py
            state.px, state.py = float(px), float(py)
            state.dx, state.dy = dx, dy
            state.stopped = True  # ends this frame's remaining substeps
            if stopped:
                state.stable = True
                worm.state = "standing"

    hooks = MotionHooks(
        check_bounds=bounds, hit_ground=ground,
        get_hit_objects=lambda state: (), process_collision=collision)
    try:
        next_state(body, hooks, epsilon=EPSILON)
    except _Resolved:
        pass
    worm.x, worm.y = body.x, body.y
    worm.px, worm.py = body.px, body.py
    worm.dx, worm.dy = body.dx, body.dy
    if worm.path[-1] != [worm.x, worm.y]:
        worm.path.append([worm.x, worm.y])


def shard_box_hit(world: World, x: int, y: int) -> int:
    """GrenadePhysicModel.hitTestGround: the 5x5 px box around the shard."""
    # Bits are stored for pixel columns [0, width); anything else is empty.
    # The guard also keeps the (x - 2 + PAD) shifts non-negative.
    if x < SHARD_HALF - PAD or x - SHARD_HALF >= world.width:
        return 0
    hit = 0
    for row in (y - SHARD_HALF, y - 1, y, y + 1, y + SHARD_HALF):
        bits = world.row_or(row)
        if bits:
            if bits >> (x - SHARD_HALF + PAD) & 1:
                hit |= HIT_LEFT
            if bits >> (x + SHARD_HALF + PAD) & 1:
                hit |= HIT_RIGHT
    top, bottom = world.row_or(y - SHARD_HALF), world.row_or(y + SHARD_HALF)
    if top and top >> (x - SHARD_HALF + PAD) & 31:
        hit |= HIT_TOP
    if bottom and bottom >> (x - SHARD_HALF + PAD) & 31:
        hit |= HIT_BOTTOM
    return hit


def step_shard(world: World, shard: ShardState, gravity: float,
               trace_out: dict | None = None, frame_tick: int = -1,
               shard_index: int = -1) -> None:
    """Advance one grenade fragment through original AVM2 frame order.

    Shared GenericPhysicModel.nextState handles 1e-7 per-substep
    precision, terrain check order and force application after movement.
    GrenadePhysicModel's 5x5 hit sides, bounce sign accumulation and
    keepUnstable stability rule remain the per-object callbacks.
    """
    if not shard.live:
        return
    from avm2_generic_motion import MotionBody, MotionHooks, next_state
    from physics_engine_core import grenade_ground_bounce

    body = MotionBody(shard.px, shard.py, shard.dx, shard.dy,
                      forces=[(0.0, gravity)])
    body.x, body.y = shard.x, shard.y

    class _Gone(Exception):
        pass

    hit_side = 0

    def bounds(state: MotionBody) -> None:
        if not world.covered(state.x, state.y, margin=SHARD_HALF):
            shard.live = False
            if trace_out is not None:
                trace_out["incomplete_roi"] = True
            raise _Gone
        if (state.y > world.height
                or state.y < -1.2 * world.height
                or state.x < -world.width
                or state.x > 2 * world.width):
            shard.live = False
            raise _Gone

    def ground(state: MotionBody, old_x: int, old_y: int) -> bool:
        nonlocal hit_side
        hit_side = shard_box_hit(world, state.x, state.y)
        return bool(hit_side)

    def collision(state: MotionBody, other, old_x: int,
                  old_y: int, _stop_object: bool) -> None:
        if not hit_side:
            return
        if trace_out is not None:
            trace_out.setdefault("events", []).append({
                "frame": frame_tick, "type": "shard_ground_contact",
                "index": shard_index, "x": state.x, "y": state.y,
                "hit_sides": hit_side, "vx": state.dx, "vy": state.dy
            })
        # The original grenade handler first calls
        # PhysParams.epsilonSpeedCheck, then stabilityCheck.
        if abs(state.dx) < EPSILON:
            state.dx = 0.0
        if abs(state.dy) < EPSILON:
            state.dy = 0.0
        stable_contact = (
            abs(state.dx) < 0.2
            and math.hypot(state.dx, state.dy) < 3.0
            and bool(hit_side & HIT_BOTTOM))
        if stable_contact:
            # BouncingShard.keepUnstable=True: stop_moving without
            # making the PhysParams stable; gravity still applies.
            state.dx = state.dy = 0.0
            state.x, state.y = old_x, old_y
            state.px, state.py = float(old_x), float(old_y)
            state.stopped = True
            return
        new_dx, new_dy = grenade_ground_bounce(
            state.dx, state.dy, hit_side, BOUNCE_COEFF)
        state.dx, state.dy = new_dx, new_dy
        state.x, state.y = old_x, old_y
        state.px, state.py = float(old_x), float(old_y)
        state.stopped = True

    hooks = MotionHooks(
        check_bounds=bounds, hit_ground=ground,
        get_hit_objects=lambda _: (), process_collision=collision)
    try:
        next_state(body, hooks, epsilon=EPSILON)
    except _Gone:
        pass
    shard.px, shard.py = body.px, body.py
    shard.x, shard.y = body.x, body.y
    shard.dx, shard.dy = body.dx, body.dy


def spawn_shards(impact, flight_angle: float, rng: random.Random) -> list[ShardState]:
    """Spawn 10 modeled fragments, optionally using the game's real LCG.

    GameRNG implements getNumInRange/getIntInRange with their exact
    two-counter-tick behavior. random.Random is intentionally retained
    for legacy Monte Carlo snapshots that have no captured RNG state.
    """
    shards: list[ShardState] = []
    from game_rng import GameRNG
    for i in range(SHARDS_COUNT):
        spread = flight_angle - math.pi / 4
        if isinstance(rng, GameRNG):
            # GroundBreakerMissile's collision listener:
            # PI + randomSeed.getNumInRange(a - PI/4, a + PI/4)
            shard_angle = math.pi + rng.get_num_in_range(
                spread, flight_angle + math.pi / 4)
            power = rng.get_int_in_range(9, 20)
        else:
            # Legacy Monte Carlo path; not the captured game stream.
            shard_angle = math.pi + spread + (math.pi / 2 + 1.0) * rng.random()
            power = math.floor(9 + 12 * rng.random())
        x = int(impact.x + math.cos(shard_angle) * SPAWN_OFFSET)
        y = int(impact.y + math.sin(shard_angle) * SPAWN_OFFSET)
        angle = to_phys_precision(
            -math.pi / 2 + shard_angle * (1.0 if i % 2 == 0 else -1.0))
        shards.append(ShardState(float(x), float(y), x, y,
                                 math.cos(angle) * power, math.sin(angle) * power,
                                 FUSE_BASE + FUSE_STEP * i))
    return shards


def replay_snapshot_seed(terrain: Terrain, permanent: Terrain, impact, target: Worm,
                         worms: list[Worm], gravity: float, main_crater: int,
                         main_damage: float, main_damage_radius: float,
                         seed_state: dict,
                         shooter: Worm | None = None) -> tuple[bool, bool, list, int]:
    """One conditional replay from the RNG observed when snapshot was sent.

    The RNG is cloned afresh for each hypothetical shot, so testing one
    angle cannot change another angle's random stream. This is NOT a
    proven fire-time replay: the live game may make additional seeded
    RNG calls after the snapshot, and the Python physics has omissions.
    """
    from game_rng import GameRNG
    rng = GameRNG.from_snapshot({"rng_state": seed_state})
    before_counter = rng.counter
    enemy_drowned, ally_drowned, path = run_sample(
        terrain, permanent, impact, target, worms, gravity,
        main_crater, main_damage, main_damage_radius, rng,
        shooter=shooter)
    delta = (rng.counter - before_counter) % (1 << 32)
    return enemy_drowned, ally_drowned, path, delta


def run_sample(terrain: Terrain, permanent: Terrain, impact, target: Worm,
               worms: list[Worm], gravity: float, main_crater: int,
               main_damage: float, main_damage_radius: float,
               rng: random.Random, trace_out: dict | None = None,
               shooter: Worm | None = None, *,
               raster_policy: str = "half_pixel_y"):
    """Simulate the whole post-blast world once. Returns
    (enemy_drowned, any_ally_drowned, enemy_path)."""
    # AIR SceneGround.drawDamage uses an antialiased raster rather than a
    # center-sampled mathematical disk. Two independent original AIR
    # GroundBreaker recordings reject the old center sampling:
    #   shot #1 (user trace): old drowned (1667,1272), 473 HP vs
    #   game alive (1679,1232), 470 HP. Vertical half-pixel sampling
    #   restores the observed final (1679,1232), 470 HP and sixth hit.
    #   real snapshot #2: old false drown, while half-pixel sampling
    #   yields a survivor near game's (1494,1139).
    # This is an OBSERVATION-CONSTRAINED raster approximation, not a
    # byte-exact port of Flash BEST antialiasing. Individual shard
    # contacts/explosions must still be checked against live AIR.
    # The original engine draws a vector circle into source BitmapData with
    # BlendMode.ERASE at BEST quality. Neither candidate analytic raster is
    # byte-for-byte Flash. Run both in the prediction audit and fail closed
    # if modeled drowning depends on which crater edge survived.
    if raster_policy not in ("half_pixel_y", "full_pixel_erase"):
        raise ValueError("unsupported GroundBreaker raster policy")
    world = World(
        terrain, permanent, scene_ground_half_pixel_y=True,
        scene_ground_opaque_pixels=(raster_policy == "full_pixel_erase"))
    states = [WormState.from_worm(w) for w in worms]
    # All Wormix units use UnitObject/UnitPhysicModel regardless of
    # which weapon caused the knockback. GroundBreaker's legacy
    # worm_collide ignored rollable fast ground contacts. Original
    # shot #6 switches rollable on at the x=868,y=1142 shard hit;
    # the old code then drove the target into water. Use the same
    # source-driven rolling adapter as the validated Mortar replay.
    for state in states:
        state.use_source_rolling = True
    world.siege_worms = states
    world.active_shooter_id = shooter.id if shooter is not None else None
    # This is the bridge's default GroundBreaker path. The original game
    # steps worms before shards and Scene.FRAME; scheduler below is unchanged.
    # The uploaded UnitModel supersedes reconstructed worm_collide and
    # siege_unit_roll for these GroundBreaker replay instances only.
    from groundbreaker_unit_adapter import attach_source_units
    attach_source_units(world, states, world.active_shooter_id, gravity)
    if trace_out is not None:
        trace_out["worm_physics_model"] = "uploaded_air_validated_unit_model_v1"
        trace_out["worm_frame_order"] = "units_then_shards_then_scene_frame_listeners"
        trace_out["worm_validation_scope"] = (
            "recorded shots 1 and 4; drown, ledge fall and unit pushing unverified")
    attacker_stats = shooter.damage_stats if shooter is not None else None
    if trace_out is not None:
        trace_out["damage_inputs_captured"] = bool(
            attacker_stats and attacker_stats.get("valid") is True and
            all(s.damage_stats and s.damage_stats.get("valid") is True
                for s in states))
    enemy = next(s for s in states if s.ident == target.id)
    shards = spawn_shards(impact, math.atan2(impact.vy, impact.vx), rng)
    if trace_out is not None:
        trace_out["shard_spawns"] = [
            {"index": i, "x": a.x, "y": a.y, "vx": a.dx, "vy": a.dy,
             "fuse": a.fuse} for i, a in enumerate(shards)
        ]
        if hasattr(rng, "state"):
            trace_out["rng_after_spawns"] = rng.state()
    # The warhead's inflictDamage runs after the shards are spawned, so its
    # blast pops every shard in addition to damaging the units.
    explode(world, impact.x, impact.y, main_crater, main_damage, main_damage_radius,
            states, shards, victim=impact.victim, trace_out=trace_out,
            frame_tick=-1, attacker_stats=attacker_stats)
    # The original GameObjectProcessor iterates each GameObject.nextState
    # in cache order and only THEN fires SceneEvent.FRAME. BouncingShard
    # listeners registered during the GroundBreaker collision run on that
    # SAME spawn frame, before any of their later movement calls. Use the
    # shared source scheduler instead of duplicating event semantics here.
    from avm2_shard_events import shard_frame_tick
    from avm2_scene_schedule import GroundBreakerSceneScheduler

    def advance_unit(unit, frame):
        step_worm(world, unit, gravity, trace_out, frame)

    def advance_shard(index, shard, frame):
        step_shard(world, shard, gravity, trace_out, frame, index)

    def on_scene_frame(index, shard, frame):
        shard.fuse, expired = shard_frame_tick(shard.fuse)
        if expired:
            if trace_out is not None and trace_out.get("include_event_order"):
                trace_out.setdefault("source_event_order", []).append({
                    "frame": frame, "phase": "inflictDamage",
                    "kind": "BouncingShard", "id": index,
                })
            # Source BouncingShard.onFrame calls inflictDamage BEFORE
            # setting disposed=true and removing its FRAME listener.
            explode(world, shard.x, shard.y, SHARD_CRATER, SHARD_DAMAGE,
                    SHARD_DAMAGE_RADIUS, states, shards,
                    trace_out=trace_out, frame_tick=frame,
                    attacker_stats=attacker_stats)
            shard.live = False

    scheduler = GroundBreakerSceneScheduler(
        states, shards, advance_unit, advance_shard,
        on_scene_frame, trace_out)
    scheduler.main_collision_spawn_frame()
    for _frame in range(MAX_FRAMES):
        live_shards = scheduler.advance_frame(_frame)
        if trace_out is not None and trace_out.get("include_frames", True):
            trace_out.setdefault("frames", []).append({
                "tick": _frame,
                "shards": [
                    {"index": i, "x": p.x, "y": p.y,
                     "px": p.px, "py": p.py, "vx": p.dx,
                     "vy": p.dy, "live": p.live}
                    for i, p in enumerate(shards)
                ],
                "worms": [
                    {"id": p.ident, "x": p.x, "y": p.y,
                     "px": p.px, "py": p.py,
                     "vx": p.dx, "vy": p.dy, "hp": p.hp,
                     "rolling": p.rolling, "rollable": p.rollable,
                     "state": p.state}
                    for p in states
                ]
            })
        if not live_shards and all(state.resolved for state in states):
            break
    if trace_out is not None:
        # A compact deterministic shot summary is returned without
        # allocating 250 frames × ten shard dictionaries per angle.
        # The full per-frame oracle format is still the default.
        trace_out["simulation_frames"] = _frame + 1
        trace_out["explosion_count"] = len(trace_out.get("explosions", ()))
        trace_out["final_worms"] = [
            {"id": p.ident, "x": p.x, "y": p.y,
             "vx": p.dx, "vy": p.dy, "hp": p.hp, "state": p.state}
            for p in states
        ]
    if trace_out is not None and trace_out.get("probe_points") is not None:
        trace_out["final_terrain_probe"] = [
            world.solid(int(point[0]), int(point[1]))
            for point in trace_out["probe_points"]
        ]
    ally_drowned = any(s.state == "drowned" and not s.enemy for s in states)
    return enemy.state == "drowned", ally_drowned, list(enemy.path)


def sample_impact(terrain: Terrain, permanent: Terrain, impact, target: Worm,
                  worms: list[Worm], gravity: float, main_crater: int,
                  main_damage: float, main_damage_radius: float,
                  samples: int, seed_tag,
                  shooter: Worm | None = None) -> tuple[float, float, int, list | None]:
    """Use every requested sample, never stop early because of a bad streak.

    The game's shard RNG is random. A fixed number of seeded trials reduces
    Monte Carlo bias, but is NOT a proof of a 100% real-game probability.
    """
    if not 1 <= samples <= 1024:
        raise ValueError("samples must be 1..1024")
    drowns = ally = 0
    first_path = None
    for n in range(samples):
        rng = random.Random(f"{seed_tag}|{impact.x}|{impact.y}|{n}")
        drowned, ally_drowned, path = run_sample(
            terrain, permanent, impact, target, worms, gravity,
            main_crater, main_damage, main_damage_radius, rng,
            shooter=shooter)
        if drowned:
            drowns += 1
            if first_path is None:
                first_path = path
        if ally_drowned:
            ally += 1
    return drowns / samples, ally / samples, samples, first_path
