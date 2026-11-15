"""Deterministic Siege Destroyer TOTAL-HP-loss scorer.

Original AIR source:
  Mortar.shoot/onFrame: first power-30 missile now, extra shots with
  10-frame secure timer and RNG.getBoolean() choosing +/-5 degrees;
  MortarMissile collision closure (original AVM2 function 29993):
  inflictDamage; spawn FIVE Shards with aim +/- PI/48 if cleverShards,
  or +/- PI/4 otherwise. Each Shard uses protected paramSetEx,
  getNumInRange (whose span is hi-lo+1), spawn offset 10, power 15/5,
  and explodes on FIRST ground/unit contact.

Mortar upgrades ID 304 (clever shards) and ID 305 (large-radius
clever shards) have DIFFERENT main and secondary ammo parameters.
All values are extracted from the original config/weapon/WeaponsConfig
and config/craft/weapon/WeaponUpgradeConfig pcode. The SWF captures
only the public primary ammo triple to disambiguate the equipped upgrade;
the secondary ammo parameters remain source-defined static constants.

All scenarios are reproducible. The fixed-seed ensemble is a numerical
EXPECTATION ESTIMATE, not an exact mathematical expectation or a promise
that snapshot-seed RNG still equals the actual RNG when the user fires.
Terrain deformation, worm collision listeners, and event frame order
are modeled from existing source-based Python code, not validated as
100% equivalent to the complete AIR runtime.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from concurrent.futures import ProcessPoolExecutor
import math
import os
import logging

from avm2_ammo_motion import AmmoUnitTracker
from avm2_generic_motion import MotionBody, MotionHooks, next_state
from bridge import EPSILON, Impact, Terrain, Worm, aim_candidates, integer, number
from game_damage import damage_stats
from game_rng import GameRNG
from physics_engine_core import source_set_speed_vector, as3_int
from shards import World, WormState, explode, step_worm

SHELL_POWER = 30
SHARDS_PER_SHELL = 5
CLEVER_SHARD_POWER = 15
NORMAL_SHARD_POWER = 5
CLEVER_SPREAD = math.pi / 48
NORMAL_SPREAD = math.pi / 4
EXTRA_ANGLE = math.pi / 36          # 5 degrees
EXTRA_FRAME_INTERVAL = 11          # frames.value > 10, then reset to 0
ENSEMBLE_SIZE = 8
MAX_FRAMES = 320

# ORIGINAL GAME DATA, not inferred from damage readings:
# config/weapon/WeaponsConfig.pcode, Weapons.MORTAR (ID 9):
#   params: damage=35, damageRadius=80, explosionRadius=50
#   secondaryParams: damage=25, damageRadius=40, explosionRadius=20
#   property: additionalMissile=0, cleverShards=false.
# config/craft/weapon/WeaponUpgradeConfig.pcode (ID 304,
#   MORTAR.NAME.U1 / MortarUpg1 / AmMortarUpg1):
#   params.damage=45, property.cleverShards=true, with no extra missile
#   count or secondaryParams override.
# model/items/_-V1l.initFromConfig() updates individual params keys in the
# existing parameter sets, leaving unspecified base fields intact.
SIEGE_DESTROYER_CONFIG = {
    "source_weapon_id": 304,
    "main_damage": 45.0,
    "main_damage_radius": 80.0,
    "main_explosion_radius": 50.0,
    "shard_damage": 25.0,
    "shard_damage_radius": 40.0,
    "shard_explosion_radius": 20.0,
    "clever_shards": True,
    "extra_missiles": 0,
}

# ORIGINAL config/craft/weapon/WeaponUpgradeConfig.pcode ID 305:
# "MORTAR.NAME.U2A" / "MortarRadius" / "AmMortarRadius"
# params: damage=50, damageRadius=90, explosionRadius=65;
# secondaryParams: damage=35, damageRadius=50, explosionRadius=30.
# It is the next upgrade after ID 304, retaining cleverShards=true.
# User's real live snapshot: 50 / 90 / 65, verifying this precise profile.
SIEGE_DESTROYER_RADIUS_CONFIG = {
    "source_weapon_id": 305,
    "main_damage": 50.0,
    "main_damage_radius": 90.0,
    "main_explosion_radius": 65.0,
    "shard_damage": 35.0,
    "shard_damage_radius": 50.0,
    "shard_explosion_radius": 30.0,
    "clever_shards": True,
    "extra_missiles": 0,
}
SIEGE_DESTROYER_PROFILES = (SIEGE_DESTROYER_CONFIG,
                            SIEGE_DESTROYER_RADIUS_CONFIG)

@dataclass
class _Actor:
    state: WormState
    width: float
    height: float

    @property
    def id(self) -> str:
        return self.state.ident

    @property
    def disposed(self) -> bool:
        return self.state.state in ("dead", "drowned", "lost")

    @property
    def x(self) -> int:
        """Live worm center required by Physics.isGameObjectInZone.

        AmmoUnitTracker passes _Actor to the exact spatial-query helper,
        which reads obj.x/obj.y rather than obj.state.x/state.y.
        These MUST be properties: the blast and movement engine mutates
        the wrapped WormState every frame.
        """
        return self.state.x

    @property
    def y(self) -> int:
        return self.state.y

    def contains(self, x: int, y: int) -> bool:
        return (abs(int(x - self.state.x)) < self.width / 2
                and abs(int(y - self.state.y)) < self.height / 2)

@dataclass
class _Ammo:
    kind: str
    angle: float
    body: MotionBody
    spawned_at: int
    tracker: AmmoUnitTracker = field(default_factory=AmmoUnitTracker)
    live: bool = True

class _Stop(Exception):
    def __init__(self, impact: Impact | None):
        self.impact = impact

class _Unknown(Exception):
    pass

def _barrel(angle: float, profile: dict, direction: int) -> tuple[float, float]:
    """Weapon.getBarrelPoint literal sin/cos transform for off-grid extra shots."""
    cx, cy = profile["barrel_center"]
    bx, by = profile["barrel_x"], profile["barrel_y"]
    return (cx + bx * math.cos(angle) - direction * by * math.sin(angle),
            cy + bx * math.sin(angle) + direction * by * math.cos(angle))

def _check_profile(snapshot: dict) -> dict:
    """Select source-extracted Mortar 304/305 configuration safely.

    The game keeps cleverShards=true through later upgrades. This means
    its label alone identifies the clever-shard FAMILY, not the precise
    upgraded ammo. Both ID 304 and ID 305 are valid source-backed variants.
    Only the main ammo's 3 public values are needed to select between
    them; protected secondary ammo and legacy mortar_upgrade JSON are
    never consulted or trusted.
    """
    if snapshot.get("weapon") != "Mortar":
        raise ValueError("Siege Destroyer requires Mortar class")
    variant = snapshot.get("mortar_variant")
    display = snapshot.get("weapon_display")
    if variant is None and display == "Siege Destroyer":
        variant = "siege_destroyer"  # previous SWF compatibility
    if variant != "siege_destroyer":
        raise ValueError("unsupported Mortar upgrade; requires clever-shard variant")
    if display not in (None, "", "Siege Destroyer"):
        raise ValueError("Mortar variant conflicts with equipped weapon display")
    fields = ("damage", "damage_radius", "explosion_radius")
    captured = tuple(number(snapshot[field], field, 0, 100000)
                     for field in fields)
    for profile in SIEGE_DESTROYER_PROFILES:
        expected = (profile["main_damage"],
                    profile["main_damage_radius"],
                    profile["main_explosion_radius"])
        if all(abs(actual - value) <= 0.00001
               for actual, value in zip(captured, expected)):
            return dict(profile)
    raise ValueError(
        "equipped Mortar primary (damage %.6g, damage radius %.6g, "
        "explosion radius %.6g) matches neither source upgrade ID 304 "
        "(45, 80, 50) nor ID 305 (50, 90, 65); cannot infer static "
        "secondary damage parameters" % captured)

def _stats_complete(worms: list[Worm]) -> bool:
    for worm in worms:
        s = damage_stats(worm.damage_stats)
        if s is None:
            return False
        if any(s.get(k) is not True for k in
               ("offensive_buff_capture_valid", "hp_dodge_capture_valid",
                "physical_block_capture_valid")):
            return False
        if (s.get("offensive_buff_active") or s.get("hp_dodge_mode")
                or s.get("physical_block_buff_active")):
            # Their state at the moment of each later missile is unknown.
            return False
    return True

def _permanent(snapshot: dict, terrain: Terrain) -> Terrain:
    data = snapshot["terrain"]
    encoded = data.get("permanent_data")
    if encoded is None:
        raise ValueError("permanent terrain bitset is missing")
    return Terrain.from_permanent_snapshot(data)

def _seed_variants(snapshot: dict) -> list[GameRNG]:
    source = GameRNG.from_snapshot(snapshot)
    # Deterministic stratified starts across the game's finite 233280
    # LCG states. Index 0 is the exact snapshot-time state.
    return [source.copy()] + [
        GameRNG((source.seed + i * 29161) % 233280, source.counter)
        for i in range(1, ENSEMBLE_SIZE)
    ]

def _spawn(kind: str, angle: float, origin: tuple[float, float],
           power: float, tick: int) -> _Ammo:
    vx, vy = source_set_speed_vector(angle, power)
    # ORIGINAL AIR (§_-SU§.pcode): constructor x/y are int; then
    # initialize(Point) assigns both through GameObject.x/y setters,
    # which coerce to int and set BOTH the discrete coordinate and the
    # PhysParams.px/py coordinate. Python used a fractional barrel point,
    # introducing subpixel offsets in missile flight and shard impacts.
    # Shards already have integer launch coordinates from as3_int().
    sx, sy = as3_int(origin[0]), as3_int(origin[1])
    return _Ammo(kind, angle, MotionBody(float(sx), float(sy), vx, vy,
                                       forces=[(0.0, 1.0)]), tick)

def _step_ammo(ammo: _Ammo, world: World, units: list[_Actor]) -> Impact | None:
    """Original GenericPhysicModel + AmmoPhysicModel unit tracking.

    Null return means no collision this tick; an uncaptured world region
    raises _Unknown rather than being treated as empty or damageable.
    """
    body = ammo.body
    live = [u for u in units if not u.disposed]
    ammo.tracker.prepare(body.x, body.y, body.dx, body.dy, live)

    def bounds(s: MotionBody) -> None:
        # The AIR engine allows ballistic flight above/outside the
        # terrain bitmap; only much larger scene-limit excursions
        # terminate a projectile. Never treat the sky as solid ground.
        if (s.y > world.height or s.y < -1.2 * world.height
                or s.x < -world.width or s.x > 2 * world.width):
            ammo.live = False
            raise _Stop(None)
        inside_bitmap = (0 <= s.x < world.width
                         and 0 <= s.y < world.height)
        if inside_bitmap:
            if not world.covered(s.x, s.y):
                raise _Unknown("projectile entered uncaptured terrain")
        else:
            # Outside the bitmap is known empty only if the complete
            # battlefield was sampled; partial-ROI traces are UNKNOWN.
            r = world.roi
            full = r is None or r == (0, 0, world.width - 1,
                                     world.height - 1)
            if not full:
                raise _Unknown("projectile exited partial terrain scan")

    def ground(s: MotionBody, _x: int, _y: int) -> bool:
        if world.solid(s.x, s.y):
            raise _Stop(Impact(s.x, s.y, None, s.dx, s.dy))
        return False

    def collide(s: MotionBody, unit: _Actor | None, _x: int,
                _y: int, _stop: bool) -> None:
        if unit is not None:
            raise _Stop(Impact(s.x, s.y, unit.id, s.dx, s.dy))

    hooks = MotionHooks(
        check_bounds=bounds, hit_ground=ground,
        get_hit_objects=lambda s: ammo.tracker.get_hits(s.x, s.y),
        process_collision=collide)
    try:
        next_state(body, hooks, epsilon=EPSILON)
    except _Stop as stop:
        ammo.live = False
        return stop.impact
    return None

def _clever_shards(impact: Impact, incoming_angle: float, clever: bool,
                   units: list[_Actor], radius: float,
                   rng: GameRNG, tick: int) -> list[_Ammo]:
    """MortarMissile's original first-hit callback: first in-circle unit."""
    spread = CLEVER_SPREAD if clever else NORMAL_SPREAD
    if clever:
        nearby = next((u for u in units if not u.disposed
                       and math.hypot(u.state.x - impact.x,
                                      u.state.y - impact.y) <= radius), None)
        center = (math.atan2(nearby.state.y - impact.y,
                             nearby.state.x - impact.x)
                  if nearby is not None else math.pi + incoming_angle)
    else:
        center = math.pi + incoming_angle
    power = CLEVER_SHARD_POWER if clever else NORMAL_SHARD_POWER
    out = []
    for _ in range(SHARDS_PER_SHELL):
        a = rng.get_num_in_range(center - spread, center + spread)
        sx = as3_int(impact.x + math.cos(a) * 10)
        sy = as3_int(impact.y + math.sin(a) * 10)
        out.append(_spawn("shard", a, (float(sx), float(sy)), power, tick))
    return out

def _shot(snapshot: dict, angle: float, taps: int, rng: GameRNG) -> dict:
    terrain = Terrain.from_snapshot(snapshot["terrain"])
    profile = _check_profile(snapshot)
    source = [Worm.from_snapshot(u, terrain) for u in snapshot["worms"]]
    if not _stats_complete(source):
        raise ValueError("damage stats or dynamic buffs are not fully captured")
    shooter = next(w for w in source if w.id == str(snapshot["shooter"]["id"]))
    target_id = str(snapshot["target_id"])
    if not any(w.id == target_id and w.enemy for w in source):
        raise ValueError("target not found")
    target_initial = next(w.hp for w in source if w.id == target_id)
    states = [WormState.from_worm(u) for u in source]
    for state, captured in zip(states, snapshot["worms"]):
        # Original UnitObject.onDamaged/UnitPhysicModel.nextState; do not
        # infer a rolling value when the snapshot lacks a source capture.
        state.use_source_rolling = True
        state.rollable = bool(captured.get("rollable", False))
        state.rolling = int(captured.get("rolling", 0))
        state.crawling = int(captured.get("crawling", 0))
        if state.rolling:
            state.state = "rolling"
    units = [_Actor(s, u.width, u.height) for s, u in zip(states, source)]
    # AIR SceneGround.drawDamage uses a scaled bitmap stamp and Flash's
    # antialiased ERASE blend. Recorded shot 8 retains support at two
    # pixel-edge probes that the prior half-pixel carve deleted, producing
    # a two-pixel rolling drift. Full-coverage pixel erasure matches those
    # support probes and its first rolling transition (6->3) without
    # changing GroundBreaker's original terrain model.
    world = World(terrain, _permanent(snapshot, terrain),
                  scene_ground_half_pixel_y=True,
                  scene_ground_opaque_pixels=True)
    world.siege_worms = states
    world.active_shooter_id = shooter.id
    origins = snapshot["launch_origins"]
    origin = origins.get(str(taps))
    if not isinstance(origin, list) or len(origin) != 2:
        raise ValueError("missing exact barrel point for chosen angle")
    direction = int(snapshot["direction"])
    main = _spawn("shell", angle, tuple(origin), SHELL_POWER, -1)
    ammo = [main]
    active_angle = angle
    extra_count = int(profile["extra_missiles"])
    shots_fired = 1
    frames_since_extra = 0
    main_damage = profile["main_damage"]
    main_radius = profile["main_damage_radius"]
    # §_-Z1C§.drawGroundDamage passes int(Math.round(radius))
    # UNMODIFIED to Scene.drawDamage. The old -1 excluded valid edge
    # pixels, e.g. shot A (937,934), creating a false Shard collision
    # one pixel earlier. Use the exact integer radius of the game.
    main_crater = max(0, int(math.floor(profile["main_explosion_radius"] + 0.5)))
    shard_damage = profile["shard_damage"]
    shard_radius = profile["shard_damage_radius"]
    shard_crater = max(0, int(math.floor(profile["shard_explosion_radius"] + 0.5)))
    details = {"damage_events": [], "explosions": [], "include_frames": False}
    for tick in range(MAX_FRAMES):
        # Original registry orders existing worms before spawned ammo.
        for unit_state in states:
            step_worm(world, unit_state, float(snapshot["gravity"]), None, tick)
            if unit_state.state == "lost":
                raise _Unknown("worm moved outside modeled terrain")
        # Newly created ammunition begins stepping on the NEXT tick.
        for projectile in tuple(ammo):
            if not projectile.live or projectile.spawned_at >= tick:
                continue
            impact = _step_ammo(projectile, world, units)
            if impact is None:
                continue
            if projectile.kind == "shell":
                # MortarMissile: main damage FIRST, then spawn 5 shards.
                explode(world, impact.x, impact.y, main_crater,
                        main_damage, main_radius, states, [],
                        victim=impact.victim, trace_out=details,
                        frame_tick=tick, attacker_stats=shooter.damage_stats)
                ammo.extend(_clever_shards(impact, projectile.angle,
                            bool(profile["clever_shards"]), units,
                            main_radius, rng, tick))
            else:
                # Shard.onCollision invokes inherited explode exactly once.
                explode(world, impact.x, impact.y, shard_crater,
                        shard_damage, shard_radius, states, [],
                        victim=impact.victim, trace_out=details,
                        frame_tick=tick, attacker_stats=shooter.damage_stats)
        # Mortar.onFrame: frames.value++ and if >10 fire another missile,
        # advancing RNG with getBoolean BEFORE creating the extra.
        if shots_fired <= extra_count:
            frames_since_extra += 1
            if frames_since_extra > 10:
                active_angle += (1 if rng.get_boolean() else -1) * EXTRA_ANGLE
                p = _barrel(active_angle, profile, direction)
                if not world.covered(int(p[0]), int(p[1])):
                    raise _Unknown("extra Mortar barrel outside captured ROI")
                ammo.append(_spawn("shell", active_angle, p, SHELL_POWER, tick))
                shots_fired += 1
                frames_since_extra = 0
        if (shots_fired > extra_count and all(not p.live for p in ammo)
                and all(s.state not in ("falling", "rolling") for s in states)):
            break
    else:
        raise _Unknown("full attack did not settle inside MAX_FRAMES")
    target = next(s for s in states if s.ident == target_id)
    if target.state == "lost":
        raise _Unknown("target left sampled terrain")
    events = [e for e in details["damage_events"] if e["worm"] == target_id]
    if any(not e["stats_verified"] for e in details["damage_events"]):
        raise _Unknown("damage event includes uncaptured buffs")
    return {
        "hp_loss": max(0.0, min(target_initial, target_initial - target.hp)),
        "main_hp_loss": sum(e["hp_loss"] for e in events if e["frame"] in
                            {ex["frame"] for ex in details["explosions"]
                             if ex["damage"] == main_damage
                             and ex["damage_radius"] == main_radius}),
        "events": len(events),
        "shells": sum(p.kind == "shell" for p in ammo),
        "shards": sum(p.kind == "shard" for p in ammo),
        "final_hp": target.hp,
        "target_state": target.state,
        "explosions": len(details["explosions"]),
        "rng_after": rng.state(),
    }

def _evaluate(args: tuple[dict, float, int]) -> dict:
    snapshot, angle, taps = args
    runs = []
    incomplete = []
    for rng in _seed_variants(snapshot):
        try:
            runs.append(_shot(snapshot, angle, taps, rng))
        except _Unknown as exc:
            incomplete.append(str(exc))
    if incomplete or len(runs) != ENSEMBLE_SIZE:
        return {"taps": taps, "angle": angle, "complete": False,
                "limitation": incomplete[0] if incomplete else "unknown"}
    losses = [r["hp_loss"] for r in runs]
    return {
        "taps": taps, "angle": angle, "complete": True,
        "mean_damage": sum(losses) / len(losses),
        "minimum_damage": min(losses), "maximum_damage": max(losses),
        "snapshot_seed_damage": losses[0],
        "expected_shots": runs[0]["shells"],
        "expected_shards": runs[0]["shards"],
        "scenarios": len(runs)
    }

def _evaluate_angle_batch(args: tuple[dict, list[tuple[float, int]]]) -> list[dict]:
    """Picklable process entry point: one terrain snapshot, multiple angles.

    Preserve the existing eight source-seeded simulations per angle. Never
    share RNG, mutable terrain or game actors across candidate angles.
    Output order stays the input order, so parallel/serial tie-breaking is
    identical even if workers finish out of order. Batching reduces
    macOS-spawn interprocess transfers of large RGB terrain snapshots.
    """
    snapshot, angles = args
    return [_evaluate((snapshot, angle, taps)) for angle, taps in angles]


def maximize_mortar_damage(snapshot: dict) -> dict:
    """Exhaustive LEGAL tap angles, seeded deterministic multi-hit scoring.

    A failed or unknown scenario disqualifies that angle, rather than
    pretending a projectile outside the ROI caused zero damage.
    """
    base = {"version": 2, "id": snapshot.get("id"),
            "target": str(snapshot.get("target_id")),
            "physics_verified": False, "fire_time_rng_verified": False,
            "model_deterministic": True, "power": SHELL_POWER, "charge": 0}
    if snapshot.get("weapon") != "Mortar":
        raise ValueError("requires Mortar")
    try:
        profile = _check_profile(snapshot)
        _seed_variants(snapshot)
        terrain = Terrain.from_snapshot(snapshot["terrain"])
        units = [Worm.from_snapshot(u, terrain) for u in snapshot["worms"]]
        if not _stats_complete(units):
            raise ValueError("unit damage stats or dynamic buffs not captured")
        target = next(w for w in units if w.id == base["target"] and w.enemy)
        if target.hp <= 0:
            raise ValueError("target already dead")
        current = number(snapshot["current_angle"], "angle", -math.pi / 2, 3*math.pi/2)
        direction = integer(snapshot["direction"], "direction", -1, 1)
        if direction not in (-1, 1):
            raise ValueError("invalid shooter direction")
        step = number(snapshot["angle_step"], "angle_step", .001, 1)
        candidates = aim_candidates(current, direction, step)
        origins = snapshot.get("launch_origins")
        if not isinstance(origins, dict):
            raise ValueError("per-angle barrel points not captured")
        _permanent(snapshot, terrain)
    except (KeyError, ValueError, StopIteration, TypeError) as exc:
        return {**base, "status": "incomplete",
                "message": "Siege Destroyer total-damage model unavailable: "+str(exc)}
    jobs = [(snapshot, angle, int(round((angle-current)/(direction*step))))
            for angle in candidates]
    # Standalone invocations can use the bridge's existing worker setting;
    # an explicit deterministic override takes precedence. Apple Silicon
    # M2 Pro variants support up to 12 CPU cores, and bridge --workers
    # allows 1..16 processes. Do not silently clamp this search to eight.
    worker_setting = os.environ.get(
        "WORMIX_DETERMINISTIC_WORKERS",
        os.environ.get("WORMIX_WORKERS", "1"))
    workers = max(1, min(16, int(worker_setting), len(jobs)))
    if workers > 1 and len(jobs) > 3:
        # Use ~3 independently scheduled batches per worker, each with a
        # few ADJACENT aiming angles. This reduces large terrain-snapshot
        # IPC compared with one process task per angle, while allowing
        # faster workers to acquire additional batches when one angle
        # requires more shard/ground simulation than another.
        batch_size = max(1, (len(jobs) + workers * 3 - 1) // (workers * 3))
        angle_batches = [
            (snapshot, [(angle, taps)
                        for _, angle, taps in jobs[i:i + batch_size]])
            for i in range(0, len(jobs), batch_size)
        ]
        logging.getLogger(__name__).info(
            "Siege Destroyer: %d angles x %d RNG scenarios, %d processes, "
            "%d independent angle batches (%d max angles/batch)",
            len(jobs), ENSEMBLE_SIZE, workers, len(angle_batches), batch_size)
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = [result for batch in pool.map(
                _evaluate_angle_batch, angle_batches) for result in batch]
    else:
        logging.getLogger(__name__).info(
            "Siege Destroyer: %d angles x %d RNG scenarios, serial",
            len(jobs), ENSEMBLE_SIZE)
        results = [_evaluate(job) for job in jobs]
    complete = [r for r in results if r["complete"]]
    if not complete:
        return {**base, "status": "incomplete",
                "angles_checked": len(jobs),
                "message": "No fully covered Siege Destroyer trajectory. "
                           "Expand the captured terrain or correct missing ammo data."}
    if all(r["mean_damage"] <= 0 for r in complete):
        return {**base, "status": "unreachable",
                "angles_checked": len(jobs),
                "angles_fully_modeled": len(complete),
                "message": "No positive modeled enemy HP damage across "
                           "the fully captured Siege Destroyer trajectories."}
    chosen = max(complete, key=lambda r: (
        round(r["mean_damage"], 6), r["minimum_damage"], -abs(r["taps"]),
        -r["taps"]))
    taps = chosen["taps"]
    incomplete_count = len(jobs) - len(complete)
    # All possible aim angles must be covered before global optimality
    # is claimed. Deterministic search can still return one best-known
    # recommendation with incomplete search marked explicitly.
    from bridge import simulate
    barrel = snapshot["launch_origins"][str(taps)]
    path = []
    preview_impact = simulate(
        terrain,
        next(w for w in units if w.id == str(snapshot["shooter"]["id"])),
        units, chosen["angle"], SHELL_POWER, snapshot["gravity"], 0.0,
        path, start=(float(as3_int(barrel[0])),
                     float(as3_int(barrel[1]))))
    # The SWF's shared overlay expects a main-shell impact and crater
    # radius. The main-shell path may exit the known ROI without a
    # validated hit; represent that as null, NOT a fabricated pixel.
    impact_point = ([preview_impact.x, preview_impact.y]
                    if preview_impact is not None else None)
    result = {**base, "status": "predicted",
              "angle": chosen["angle"], "angle_degrees": math.degrees(chosen["angle"]),
              "taps_up": max(0, -taps), "taps_down": max(0, taps),
              "trajectory": path, "fall_path": [],
              "impact": impact_point,
              "explosion_radius": profile["main_explosion_radius"],
              "impact_preview_source": ("single_main_shell_static_terrain"
                                        if impact_point is not None else
                                        "not_observed_in_captured_terrain"),
              "expected_damage": round(chosen["mean_damage"], 3),
              "minimum_modeled_damage": round(chosen["minimum_damage"], 3),
              "maximum_modeled_damage": round(chosen["maximum_damage"], 3),
              "snapshot_seed_damage": round(chosen["snapshot_seed_damage"], 3),
              "total_damage_scenarios": ENSEMBLE_SIZE,
              "additional_missiles": profile["extra_missiles"],
              "clever_shards": profile["clever_shards"],
              "source_weapon_id": profile["source_weapon_id"],
              "weapon_config_source": "static_original_pcode",
              "angles_checked": len(jobs),
              "angles_fully_modeled": len(complete),
              "complete_angle_search": incomplete_count == 0,
              "simulation_mode": "deterministic_siege_multihit_ensemble",
              "limitations": ("Reproducible fixed-seed scenario mean, NOT an exact "
                              "probability expectation or verified AIR engine replay. "
                              "Original game may advance RNG before firing."),
              "message": ("Siege Destroyer modeled TOTAL HP damage %.1f "
                          "(range %.0f–%.0f across %d reproducible RNG scenarios; "
                          "captured-seed run %.0f). %s" %
                          (chosen["mean_damage"], chosen["minimum_damage"],
                           chosen["maximum_damage"], ENSEMBLE_SIZE,
                           chosen["snapshot_seed_damage"],
                           "All legal angles modeled."
                           if incomplete_count == 0 else
                           str(incomplete_count)+" legal angles left unverified."))}
    return result
