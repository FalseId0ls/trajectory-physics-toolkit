"""Game-faithful open-fall drowning search for the v5 analysis button.

Only reports shots whose post-crater fall drowns the target under the unit
physics read from the decompiled game (download/scripts.zip). The movement
order and projectile side live in bridge.simulate; this module owns the
post-explosion worm fall:

- Knockback (GameObject.defaultOnDamaged followed by §_-219§ override):
  a damaged worm first receives an impulse directed away from the explosion
  (speed max(2, damage/6)). The worm then enforces only minimum vertical
  speed -2 and horizontal speed magnitude 0.2, preserving stronger radial
  velocities. This matters on slopes: the impulse can push a worm off a
  ledge while the old fixed (+0.2,-2) model falsely predicted a landing. A worm that only loses ground is merely destabilized and falls
  from rest. The snapshot validation guarantees every worm is stationary,
  so both cases are deterministic; no nudge fan-out is needed. (In practice
  the from-rest case barely exists for the GroundBreaker: the damage radius
  (90) exceeds the crater radius (70), so any worm that loses its footing
  to the crater is always inside the damage circle and takes the knockback
  instead.)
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
- A fall contact is NOT fatal (UnitPhysicModel.processCollision): the worm
  only stops when it lands with solid ground inside the +/-4 px diamond
  below it (HitTest.unit -> pop up by at most 9 px and stand). Every other
  contact - a wall beside the drop, a ledge the 9-px leading edge clips, a
  ceiling hit during the -2 pop - bounces it (dx *= -0.3, dy *= -0.5, back
  to the previous pixel, drop one more row if free) and the fall continues.
  The pre-v5.2 solver rejected all of these.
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
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
import logging
import math
import os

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
        # The cropped client leaves zero bits outside this rectangle.
        # Never interpret those unknown bits as cleared terrain.
        if (not self.terrain.covered(left, y) or
                not self.terrain.covered(right, y)):
            return False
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
    # HitTest.gobjLeftRight walks from y-18 to y+18 and reverses its
    # horizontal sweep at y (p-code ofs0062). Both ends taper to x:
    # omitting the lower diagonal misses real wall/floor contacts.
    direction = -1 if left else 1
    return [(x + direction * min(4, 18 - abs(offset)), y + offset)
            for offset in range(-18, 19)]


def diamond_solid(solid, x: int, y: int) -> bool:
    """HitTest.unit / HitTest.gameObject(x, y, 18): the +/-4 px diamond."""
    for dx in range(-4, 5):
        span = abs(dx)
        for row in range(y - 18 + span, y + 19 - span):
            if solid(x + dx, row):
                return True
    return False


def worm_collide(solid, old_x: int, old_y: int, x: int, y: int,
                 dx: float, dy: float):
    """UnitPhysicModel.processCollision for a ground hit (param1 == null).

    Returns (x, y, dx, dy, stopped): ``stopped`` means the worm landed and
    stands (stopUnit). A fast oblique ground hit must NOT settle: original
    UnitPhysicModel only enters the landing scan when
    ``abs(dx / dy) < 0.1 || speed < 4`` (strict inequalities).
    The rollable-fast-contact branch and self-carving from customDamage
    remain unmodeled; callers must not interpret this helper as complete
    game physics.
    """
    if abs(dx) < 0.001:
        dx = 0.0
    if abs(dy) < 0.001:
        dy = 0.0
    if dy > 0 and diamond_solid(solid, x, y + 1):
        # UnitPhysicModel.processCollision, ofsets 0x64..0xd5:
        # contact with support does NOT by itself justify stopUnit().
        # The source requires a near-vertical trajectory OR total speed
        # strictly below 4. Fast oblique impacts continue to the -0.3
        # horizontal bounce tail (unless rollable, modeled separately).
        if abs(dx / dy) < 0.1 or math.hypot(dx, dy) < 4.0:
            pop = 0
            for i in range(1, 11):
                if not diamond_solid(solid, x, y - i):
                    pop = i
                    break
            if pop and pop < 10:
                # Landing: stand at the first free diamond row (<= 9 px up).
                return (x, y - pop, 0.0, 0.0, True)
    else:
        dy *= -0.5
    # Bounce tail: restore x, settle one row lower if the feet are free,
    # otherwise stand still; bounce dx away from the wall.
    x = old_x
    if not any(solid(col, row) for col, row in foot_points(old_x, old_y + 1, False)):
        y = old_y + 1
        stopped = False
    else:
        y = old_y
        stopped = True
        # Original UnitPhysicModel.stopUnit() calls setSpeedXY(0, 0)
        # BEFORE the common -0.3 horizontal bounce tail. A standing
        # worm cannot carry residual impulse velocity into later blasts.
        dx = dy = 0.0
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
    never collide with other units in the game.
    """
    solid = crater.point_solid
    px, py = target.x, target.y
    x, y = math.floor(px), math.floor(py)
    dx, dy = float(vx), float(vy)
    if not crater.terrain.covered(x, y, margin=18):
        return None
    path = [[x, y]]
    for _tick in range(1200):
        longest = max(abs(dx), abs(dy))
        if longest:
            sx, sy = dx / longest, dy / longest
            for _substep in range(int(longest)):
                old_x, old_y = x, y
                px, py = px + sx, py + sy
                x, y = math.floor(px), math.floor(py)
                if not crater.terrain.covered(x, y, margin=18):
                    return None  # outside captured area, not a proven drown
                if y > (target.sink_level if target.sink_level is not None
                        else crater.terrain.water_y):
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
                    x, y, dx, dy, stopped = worm_collide(solid, old_x, old_y, x, y, dx, dy)
                    px, py = float(x), float(y)
                    if stopped:
                        return None
                    break  # physParams.stopped ends this tick's substeps
                if path[-1] != [x, y]:
                    path.append([x, y])
        dy += gravity
    return None


def knockback(impact, worm: Worm, damage: float, damage_radius: float) -> tuple[float, float]:
    """Base radial explosion impulse, followed by worm-specific minimum speeds."""
    power = expected_damage(impact, worm, damage, damage_radius)
    if power <= EPSILON:
        return (0.0, 0.0)
    # GameObject.defaultOnDamaged adds a radial impulse BEFORE the
    # worm-specific override. Default powerReduceFactor is 6, not 4.
    ix, iy = int(worm.x - impact.x), int(worm.y - impact.y)
    angle = math.atan2(iy, ix) if ix else -math.pi / 2
    angle = math.floor(angle * 1e7 + 0.5) / 1e7  # MathUtil.toPhysPrecision
    impulse = max(2.0, power / 6.0)
    vx, vy = math.cos(angle) * impulse, math.sin(angle) * impulse
    # §_-219§.defaultOnDamaged preserves larger radial velocities.
    if vy > -2.0 + EPSILON:
        vy = -2.0
    if abs(vx) < 0.2 + EPSILON:
        vx = -0.2 if vx < 0 else 0.2
    return (vx, vy)



def _run_shard_batch(job):
    """One worker handles a batch of distinct aim-angle impacts.

    Batching sends the terrain only once per worker rather than 48 times
    per impact, and is picklable with Python 3.14's macOS spawn mode.
    """
    import shards
    (indexed, terrain, permanent, worms, gravity,
     main_crater, damage, damage_radius, samples, snapshot_id,
     seed_state, shooter) = job
    output = []
    for index, item in indexed:
        _distance, (impact, _angle, _trajectory, target, _charge, _power) = item
        if seed_state is not None:
            drowned, ally_drowned, path, counter_delta = shards.replay_snapshot_seed(
                terrain, permanent, impact, target, worms, gravity,
                main_crater, damage, damage_radius, seed_state,
                shooter=shooter)
            output.append((index, float(drowned), float(ally_drowned), 1,
                           path, counter_delta))
        else:
            probability, ally_probability, n, fall = shards.sample_impact(
                terrain, permanent, impact, target, worms, gravity,
                main_crater, damage, damage_radius, samples,
                (snapshot_id, target.id), shooter=shooter)
            output.append((index, probability, ally_probability, n, fall, None))
    return output


def shard_assisted_result(snapshot, terrain, permanent, worms, gravity, damage,
                          damage_radius, radius, current, direction, step, power,
                          candidates) -> dict | None:
    """Evaluate every reachable modeled shard impact using fixed Monte Carlo.

    All launch angles have already been searched for main-explosion
    drowning. Each candidate gets the same number of RNG samples; the work
    is distributed in batches across processes (not GIL-bound threads).
    Random shard outcomes, ROI exclusions and unmodeled engine behavior
    still prevent mathematically certain real-game predictions.
    """
    import shards

    ranked = []
    for entry in candidates:
        impact, angle, trajectory, target, charge, launch_power = entry
        distance = math.hypot(target.x - impact.x, target.y - impact.y)
        # All distinct impact angles reaching known terrain are eligible.
        # The old 420px shard reach was an unverified heuristic that silently
        # hid far-away fragment outcomes. Physical reach is tested in the
        # actual trial simulation instead.
        ranked.append((distance, entry))
    ranked.sort(key=lambda item: item[0])

    requested_cap = int(os.environ.get("WORMIX_SHARD_IMPACTS", "0"))
    if requested_cap > 0:
        ranked = ranked[:requested_cap]
    if not ranked:
        return None

    samples = min(1024, max(1, int(os.environ.get(
        "WORMIX_SHARD_SAMPLES", str(shards.MAX_SAMPLES)))))
    cpu_count = os.cpu_count() or 1
    default_workers = min(8, max(1, cpu_count - 2))
    workers = max(1, min(16, int(os.environ.get(
        "WORMIX_WORKERS", str(default_workers))), len(ranked)))
    # Tiny jobs are faster without process creation, and tests that patch
    # the simulator should not require mocked functions in other processes.
    if len(ranked) < 5:
        workers = 1

    indexed = list(enumerate(ranked))
    batch_groups = [indexed[i::workers] for i in range(workers)]
    # Every candidate starts from the same observed snapshot RNG state,
    # but this is only conditional on no additional game RNG consumption
    # between snapshot SEND and actual projectile/shard spawn.
    seed_state = snapshot.get("rng_state")
    if not isinstance(seed_state, dict):
        seed_state = None
    # The old pre-fire worker silently omitted the original shooter's
    # attack/level stats even though the post-fire oracle supplied them.
    # Both knockback and HP loss must use adjusted game-event power.
    shooter_info = snapshot.get("shooter") or {}
    shooter = next((w for w in worms
                    if w.id == str(shooter_info.get("id"))), None)
    jobs = [
        (batch, terrain, permanent, worms, gravity,
         math.floor(radius), damage, damage_radius,
         samples, snapshot.get("id"), seed_state, shooter)
        for batch in batch_groups if batch
    ]
    if workers == 1:
        batch_results = [_run_shard_batch(jobs[0])]
    else:
        # ProcessPoolExecutor releases the GIL; output is indexed so
        # results and ranking stay stable regardless of completion order.
        try:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                batch_results = list(pool.map(_run_shard_batch, jobs))
        except (OSError, RuntimeError, BrokenPipeError) as exc:
            logging.getLogger(__name__).warning(
                "Shard process pool failed (%s); falling back to one core", exc)
            batch_results = [_run_shard_batch(job) for job in jobs]

    outcomes = {}
    for batch in batch_results:
        for index, probability, ally_probability, n, fall, counter_delta in batch:
            outcomes[index] = (probability, ally_probability, n, fall, counter_delta)

    best_safe = best_unsafe = best_low = None
    for index, (distance, entry) in enumerate(ranked):
        impact, angle, trajectory, target, charge, launch_power = entry
        probability, ally_probability, n, fall, counter_delta = outcomes[index]
        if probability <= 0:
            continue
        taps = int(round((angle - current) / (direction * step)))
        if seed_state is not None:
            # A single real-LCG replay has a binary outcome, not a
            # statistical probability. Never call it 100% accurate.
            status = "unsafe" if ally_probability > 0 else "conditional"
        elif probability >= shards.REPORT_THRESHOLD and ally_probability <= shards.ALLY_DROWN_LIMIT:
            status = "predicted"
        elif ally_probability > shards.ALLY_DROWN_LIMIT:
            status = "unsafe"
        else:
            status = "low_confidence"
        details = {
            "version": 2, "id": snapshot.get("id"), "status": status,
            "target": target.id, "charge": charge, "power": launch_power,
            "angle": angle, "angle_degrees": math.degrees(angle),
            "taps_up": max(0, -taps), "taps_down": max(0, taps),
            "impact": [impact.x, impact.y], "explosion_radius": radius,
            "trajectory": trajectory, "fall_path": fall or [],
            "shard_assisted": True, "drown_probability": probability,
            "ally_drown_probability": ally_probability,
            "shard_samples": n, "shard_count": shards.SHARDS_COUNT,
            "shard_impacts_checked": len(ranked),
            "rng_replay": "snapshot_conditioned" if seed_state is not None else "monte_carlo",
            "rng_verified_at_fire": False,
            "rng_shard_counter_delta": counter_delta,
            "message": (
                ("EXPERIMENTAL SNAPSHOT-SEED MODEL predicts target drowning%s "
                 "(%d modeled impacts checked). NOT VERIFIED: "
                 "a fixed RNG does not fix incomplete collision or explosion physics, "
                 "and firing may advance RNG before shards spawn." %
                 (" plus allied drowning" if ally_probability else "",
                  len(ranked)))
                if seed_state is not None else
                ("Shard Monte Carlo: enemy drown chance %.0f%%, ally drown chance %.0f%% "
                 "over %d outcomes per impact (%d impacts checked). %s" %
                 (probability * 100, ally_probability * 100, n,
                  len(ranked),
                  "ALLY RISK: shot may sacrifice a teammate."
                  if status == "unsafe" else
                  "Below the 50% reporting threshold." if status == "low_confidence"
                  else "Modeled shot meets the probability threshold."))
            ),
            "limitations": (
                ("RNG state was observed at snapshot send, not at firing. "
                 "Only ten initial shard RNG draws are modeled; intervening "
                 "RNG consumption, collisions and buffs can alter the outcome."
                 if seed_state is not None else
                 "Shards use Monte Carlo; finite trials cannot prove the real RNG outcome.")
                + " Armor, rolling and terrain-unstick effects remain approximate."
            ),
        }
        if seed_state is not None:
            # A single replay produces a yes/no result, not a statistical
            # estimate. Do not put 100% into probability-like JSON fields.
            details.pop("drown_probability", None)
            details.pop("ally_drown_probability", None)
            details["seeded_enemy_drowned"] = True
            details["seeded_ally_drowned"] = bool(ally_probability)
        rank = (charge, probability, -abs(taps), -ally_probability)
        item = (rank, details)
        if status in ("predicted", "conditional"):
            if best_safe is None or rank > best_safe[0]:
                best_safe = item
        elif status == "unsafe":
            if best_unsafe is None or rank > best_unsafe[0]:
                best_unsafe = item
        else:
            if best_low is None or rank > best_low[0]:
                best_low = item
    result = best_safe or best_unsafe or best_low
    if result is not None:
        return result[1]
    if seed_state is not None:
        return {
            "version": 2, "id": snapshot.get("id"), "status": "incomplete",
            "target": snapshot.get("target_id"),
            "rng_replay": "snapshot_conditioned", "rng_verified_at_fire": False,
            "shard_impacts_checked": len(ranked),
            "message": (
                "No candidate drowns the selected enemy in the SNAPSHOT-SEED "
                "replay across %d modeled impacts. NOT a no-shot proof: "
                "fire-time RNG and full physics have not been verified." %
                len(ranked)),
        }
    return None


def _analyze_drown_once(snapshot: dict, water_shift_pixels: int = 0) -> dict:
    result = {"version": 2, "id": snapshot.get("id"), "status": "none",
              "message": "No modeled drowning shot found at the available launch powers."}
    weapon = snapshot.get("weapon")
    if weapon == "WatermelonBomb":
        result["message"] = (
            "No main-explosion drowning shot was modeled for Hellmelon. "
            "Its six secondary fragment explosions are not yet simulated, "
            "so a shard-assisted drowning shot may still exist."
        )
    if weapon not in ("GroundBreaker", "WatermelonBomb") or snapshot.get("mode") != "drown":
        raise ValueError("unsupported analysis mode/weapon")
    terrain_data = snapshot["terrain"]
    original_terrain = Terrain.from_snapshot(terrain_data)
    terrain = (replace(original_terrain, water_y=original_terrain.water_y - water_shift_pixels)
               if water_shift_pixels else original_terrain)
    permanent = Terrain.from_permanent_snapshot(terrain_data)
    if not isinstance(snapshot["worms"], list) or not 1 <= len(snapshot["worms"]) <= 256:
        raise ValueError("invalid worm list")
    worms = [Worm.from_snapshot(w, original_terrain) for w in snapshot["worms"]]
    if water_shift_pixels:
        worms = [replace(w, sink_level=w.sink_level - water_shift_pixels) for w in worms]
    if len({w.id for w in worms}) != len(worms):
        raise ValueError("duplicate worm id")
    shooter = Worm.from_snapshot(snapshot["shooter"], original_terrain)
    if water_shift_pixels:
        shooter = replace(shooter, sink_level=shooter.sink_level - water_shift_pixels)
    if shooter.enemy or shooter not in worms:
        raise ValueError("invalid shooter")
    if terrain.roi is not None:
        result["message"] = (
            "No MAIN-EXPLOSION-only drowning shot inside the 420px region; "
            "Hellmelon's six secondary fragments are NOT modeled."
            if weapon == "WatermelonBomb" else
            "No modeled drowning shot inside the captured 420px target region."
        )
        if not terrain.covered(math.floor(shooter.x), math.floor(shooter.y)):
            return {**result, "status": "unsupported",
                    "message": "Shooter is outside the 420px captured target region; projectile path cannot be checked."}
    direction = integer(snapshot["direction"], "direction", -1, 1)
    if direction == 0:
        raise ValueError("invalid direction")
    current = number(snapshot["current_angle"], "current_angle", -math.pi / 2, 3 * math.pi / 2)
    if abs(current if direction == 1 else math.pi - current) > math.pi / 2 + EPSILON:
        raise ValueError("current angle/facing mismatch")
    step = number(snapshot["angle_step"], "angle_step", math.pi / 180, math.pi / 4)
    # Old v5 snapshots have only charge 20 / power 45. New snapshots
    # explicitly list both one-tap and charged profiles where applicable.
    raw_profiles = snapshot.get("shot_profiles")
    if raw_profiles is None:
        raw_profiles = [{"charge": snapshot["charge"], "power": snapshot["power"]}]
    if not isinstance(raw_profiles, list) or not 1 <= len(raw_profiles) <= 2:
        raise ValueError("invalid shot profile list")
    profiles = []
    seen_charges = set()
    for profile in raw_profiles:
        charge = integer(profile["charge"], "charge", 0, 20)
        power = number(profile["power"], "power", 1, 45)
        if weapon == "GroundBreaker":
            # ChargingCrosshair starts at charge 1. Interpret previous
            # SWF one-tap profiles (0,15) and (2,18) as (1,16).
            if (charge, power) in ((0, 15), (2, 18)):
                charge, power = 1, 16
            if (charge, power) not in ((1, 16), (20, 45)):
                raise ValueError("GroundBreaker supports only one-tap "
                                 "(1,16) or full charge (20,45)")
        else:
            expected = 5 + 30 * charge / 20
            # Weapon._-U1W returns uint (truncates fractional power).
            if power != math.floor(expected):
                raise ValueError("shot profile does not match equipped weapon")
        if charge in seen_charges:
            raise ValueError("duplicate shot profile")
        seen_charges.add(charge)
        profiles.append((charge, power))
    if weapon == "WatermelonBomb" and any(charge != 0 for charge, _ in profiles):
        raise ValueError("Hellmelon is analyzed at one-tap power only")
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
    unsafe_main = None
    unsafe_rank = None
    angles_checked = len(aim_candidates(current, direction, step)) * len(profiles)

    def add_candidate(impact, angle, trajectory, target, charge, launch_power):
        # The deterministic fall failed (or the blast never reached the
        # target), but the shard burst covers far more ground than the
        # main crater: shards land up to ~250 px back from the impact.
        import shards
        key = (impact.x, impact.y, target.id, charge, round(impact.vx, 1), round(impact.vy, 1))
        if key not in seen_impacts:
            seen_impacts.add(key)
            candidates.append((impact, angle, trajectory, target, charge, launch_power))

    selected = str(snapshot.get("target_id", ""))
    if selected and not any(w.id == selected and w.enemy and w.hp > 0 for w in worms):
        raise ValueError("invalid target_id (must be a living enemy)")
    for charge, power in profiles:
        for angle in aim_candidates(current, direction, step):
            trajectory = []
            taps = int(round((angle - current) / (direction * step)))
            origins = snapshot.get("launch_origins", {})
            origin = origins.get(str(taps)) if isinstance(origins, dict) else None
            start = tuple(origin) if isinstance(origin, list) and len(origin) == 2 else None
            if weapon == "WatermelonBomb":
                from weapon_analysis import hellmelon_impact
                impact = hellmelon_impact(terrain, shooter, angle, power, gravity,
                                         trajectory, start=start)
            else:
                impact = simulate(terrain, shooter, worms, angle, power, gravity,
                                  wind_ax, trajectory, start=start)
            if impact is None:
                continue
            # Use the original GroundBreaker radius in every solver path.
            # Crater's circle mask is an approximation of Flash BEST ERASE;
            # reduce raster uncertainty in the renderer, NOT by modifying
            # the original game's weapon constant.
            crater_radius = (math.floor(radius) if weapon == "GroundBreaker"
                             else max(0, math.floor(radius) - 1))
            crater = Crater(terrain, permanent, impact.x, impact.y,
                            crater_radius)
            for target in worms:
                if selected and target.id != selected:
                    continue
                if (not target.enemy or
                        not terrain.covered(math.floor(target.x),
                                            math.floor(target.y), margin=18) or
                        target.y >= (target.sink_level if target.sink_level is not None
                                     else terrain.water_y) or
                        target.hp <= math.ceil(expected_damage(
                            impact, target, damage, damage_radius))):
                    continue
                if math.hypot(target.x - impact.x, target.y - impact.y) > radius + 18:
                    if weapon == "GroundBreaker":
                        add_candidate(impact, angle, trajectory, target, charge, power)
                    continue
                fall = clear_fall(crater, target, worms, gravity,
                                  *knockback(impact, target, damage, damage_radius))
                if fall is None:
                    if weapon == "GroundBreaker":
                        add_candidate(impact, angle, trajectory, target, charge, power)
                    continue
                falling_allies = [
                    w.id for w in worms
                    if not w.enemy and
                    w.hp > math.ceil(expected_damage(
                        impact, w, damage, damage_radius)) and
                    clear_fall(crater, w, worms, gravity,
                               *knockback(impact, w, damage, damage_radius)) is not None
                ]
                if falling_allies:
                    if weapon == "GroundBreaker":
                        add_candidate(impact, angle, trajectory, target, charge, power)
                    candidate_rank = (charge, -abs(taps), target.hp, -abs(angle))
                    if unsafe_rank is None or candidate_rank > unsafe_rank:
                        unsafe_rank = candidate_rank
                        unsafe_main = {
                            "version": 2, "id": snapshot.get("id"),
                            "status": "unsafe", "target": target.id,
                            "charge": charge, "power": power,
                            "angle": angle,
                            "angle_degrees": math.degrees(angle),
                            "taps_up": max(0, -taps),
                            "taps_down": max(0, taps),
                            "impact": [impact.x, impact.y],
                            "explosion_radius": radius,
                            "trajectory": trajectory, "fall_path": fall,
                            "ally_drown_ids": falling_allies,
                            "ally_drown_probability": 1.0,
                            "angles_checked": angles_checked,
                            "message": (
                                "Main blast drowns target %s AND teammate(s) %s "
                                "in this model. Sacrifice shot; angle and "
                                "charge are shown (not guaranteed in game)." %
                                (target.id, ", ".join(falling_allies))
                            ),
                            "limitations": "Main-blast fall is deterministic only in the approximate model."
                        }
                    continue
                rank = (charge, -abs(taps), target.hp, -abs(angle))
                if best_rank is None or rank > best_rank:
                    best_rank = rank
                    result = {
                        "version": 2, "id": snapshot.get("id"), "status": "predicted",
                        "message": "Predicted main-blast drowning shot; charge %d, power %g." %
                                   (charge, power),
                        "angle": angle, "angle_degrees": math.degrees(angle),
                        "power": power, "charge": charge, "target": target.id,
                        "taps_up": max(0, -taps), "taps_down": max(0, taps),
                        "impact": [impact.x, impact.y],
                        "explosion_radius": radius, "trajectory": trajectory,
                        "fall_path": fall,
                        "angles_checked": angles_checked,
                        "limitations": ("Only initial Hellmelon explosion modeled; subsequent "
                                        "fragments and their damage are not simulated. " if
                                        weapon == "WatermelonBomb" else "") +
                                       "Rolling, buffs, armor/dodge and non-worm dynamic collisions omitted."
                    }
    if best_rank is not None:
        return result  # Always favor a modeled ally-safe direct shot.
    if weapon == "GroundBreaker":
        shard_result = shard_assisted_result(
            snapshot, terrain, permanent, worms, gravity, damage, damage_radius,
            radius, current, direction, step, profiles[0][1], candidates)
        if shard_result is not None:
            if unsafe_main is not None and shard_result["status"] not in ("predicted", "conditional"):
                return unsafe_main
            shard_result["angles_checked"] = angles_checked
            return shard_result
    if unsafe_main is not None:
        return unsafe_main
    if weapon == "WatermelonBomb" and result["status"] == "none":
        result["status"] = "incomplete"
        if "fragments" not in result["message"]:
            result["message"] += (
                " Hellmelon's six secondary fragments are not simulated; "
                "the real weapon may still drown the target."
            )
    return result


def analyze_drown(snapshot: dict) -> dict:
    """Original-source sink levels plus optional next-turn ground submersion.

    SOURCE PVP settings._-Mf.PVP = (20 pixels, starts turn 7, end -1).
    Scene.increaseWaterHeight actually shifts ground AND units down, leaving
    absolute water.y fixed: on pre-shift snapshot coordinates this equals
    testing each unit's getSinkLevel() minus 20. This is a counterfactual
    terminal water shift, not a guarantee the current shot will land.
    """
    baseline = _analyze_drown_once(snapshot)
    target_id = str(snapshot.get("target_id", ""))
    target_data = next((w for w in snapshot.get("worms", ())
                        if str(w.get("id")) == target_id), {})
    special = bool(target_data.get("water_protection") is True or
                   target_data.get("sinkable") is False)
    baseline["water_dependence"] = "without_turn_shift" if baseline.get("status") in (
        "predicted", "conditional", "unsafe", "low_confidence") else "unknown"
    baseline["target_special_sink_threshold"] = special
    if baseline["water_dependence"] == "without_turn_shift":
        baseline["message"] += (
            " MODELED DROWN WITHOUT next-turn water change" +
            (" (demon/underwater protection: scene-bottom threshold)." if special else "."))
        return baseline
    delta = snapshot.get("water_rise_next_turn_px")
    if not isinstance(delta, int) or isinstance(delta, bool) or delta <= 0:
        baseline["water_rise_next_turn_px"] = 0
        return baseline
    if delta > 300:
        baseline["water_rise_next_turn_unverified"] = True
        return baseline
    after = _analyze_drown_once(snapshot, delta)
    if after.get("status") not in ("predicted", "conditional", "unsafe", "low_confidence"):
        baseline["water_rise_next_turn_px"] = delta
        return baseline
    after["water_rise_next_turn_px"] = delta
    after["water_dependence"] = "requires_next_turn_ground_shift"
    after["target_special_sink_threshold"] = special
    after["status"] = "conditional" if after["status"] == "predicted" else after["status"]
    after["message"] = (
        "WATER-SHIFT-ONLY: target is NOT modeled to drown before the next turn; "
        "drowns only IF the game applies its %dpx ground/worm submersion "
        "after this move. " % delta +
        ("DEMON/UNDERWATER PROTECTION: only conditional crossing of the "
         "scene-bottom sink threshold. " if special else "") +
        after["message"])
    return after
