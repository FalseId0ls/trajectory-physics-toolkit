"""Opt-in unit rolling adapter for deterministic Siege shot replays.

Source: UnitPhysicModel.nextState/processCollision/nextRollPos and
AnimalPhysicModel.tryWallCrawl/tryCrawlDown from the user's original pcode.
The exact method bodies already live in avm2_unit_* modules; this adapter
connects them to the mutable carved terrain and the production WormState.

Not a complete port of AIR Scene: UnitObject stable-event dispatch,
customDamage on pre-existing unit overlap, and every possible scene
object interaction still require independent verification.
"""
from __future__ import annotations

import math

from avm2_hit_test_api import HitTestAPI
from avm2_phys_params import PhysParams
from avm2_generic_collisions import SceneState
from avm2_unit_engine import UnitEngineAPI
from avm2_unit_motion import UnitStepState, UnitStepHooks, next_unit_state
from avm2_physics_queries import get_normal_in_point
from physics_engine_core import as3_int


def _engine(world, worm):
    params = PhysParams(65552)
    params.dx, params.dy = worm.dx, worm.dy
    # AIR HitTest.point chooses Scene.hitTestPermanent when requested.
    # Using the mutable ground union for both callbacks was wrong:
    # permanent terrain survives drawDamage, ordinary terrain does not.
    hit = HitTestAPI(world.solid,
                     getattr(world, "permanent_solid", world.solid))
    engine = UnitEngineAPI(params, hit, SceneState(world.width, world.height))
    engine.x, engine.y = worm.x, worm.y
    # PhysParams.x/y setters synchronize the fractional px/py with the
    # integer center. That is correct for an *actual* AIR x/y write,
    # but not when building this temporary Python source adapter.
    # For example, original GroundBreaker shot #4 stops at x=1698
    # while retaining px=1698.3430388 after the ground landing.
    # Throwing the fraction away moves it 1 px too far left at frame
    # 587, changing later knockback and whether it lands above water.
    engine.phys_params.px = worm.px
    engine.phys_params.py = worm.py
    engine.rolling = worm.rolling
    engine.rollable = worm.rollable
    engine.roll_distance = worm.roll_distance
    engine.walk_energy = worm.walk_energy
    return engine


def process_ground_contact(world, worm, state, previous_x, previous_y,
                           trace_out=None):
    """Connect the original fast-roll/normal/bounce branch to one contact.

    Returns the UnitEngineAPI state. Mark unimplemented scene customDamage
    instead of pretending its side effects have been reproduced.
    """
    engine = _engine(world, worm)
    engine.x, engine.y = state.x, state.y
    # The movement integrator's px/py are the source PhysParams state
    # immediately before processCollision. Only original collision
    # writes may quantize/reset one axis; adapter initialization must
    # not silently overwrite that axis' carried fractional position.
    engine.phys_params.px = state.px
    engine.phys_params.py = state.py
    engine.phys_params.dx, engine.phys_params.dy = state.dx, state.dy
    def custom_damage(old_x, old_y, radius):
        # UnitPhysicModel.processCollision calls
        # Damage.customDamage(null, oldX, oldY, null, 0, 0,
        #     UNIT_HALF_HEIGHT + 1, false).
        # customDamage immediately invokes inflictDamage, whose FIRST
        # action is drawGroundDamage before later collision responses.
        # With zero HP power this is a terrain-only 19px erase.
        # Raster edges remain approximate until Flash BEST ERASE is ported.
        if not callable(getattr(world, "carve", None)):
            raise RuntimeError(
                "UnitPhysicModel.customDamage requires mutable SceneGround")
        world.carve(old_x, old_y, radius)
        if trace_out is not None:
            trace_out.setdefault("unit_custom_damage", []).append({
                "x": old_x, "y": old_y, "radius": radius,
                "kind": "unit_ground_unstick",
                "raster_verified": False,
            })
            trace_out.setdefault("events", []).append({
                "type": "unit_ground_unstick",
                "x": old_x, "y": old_y, "radius": radius,
            })
            trace_out["flash_best_erase_verified"] = False
    engine.process_collision(
        None, previous_x, previous_y,
        custom_damage=custom_damage,
        ground_normal=lambda x, y: get_normal_in_point(
            x, y, world.solid))
    worm.rolling = engine.rolling
    worm.rollable = engine.rollable
    worm.roll_distance = engine.roll_distance
    state.x, state.y = engine.x, engine.y
    state.px, state.py = engine.phys_params.px, engine.phys_params.py
    state.dx, state.dy = engine.phys_params.dx, engine.phys_params.dy
    if engine.rolling != 0:
        worm.state = "rolling"
    elif engine.stable:
        worm.state = "standing"
        worm.rollable = False
    return engine


def step_source_rolling(world, worm, trace_out=None, frame_tick=-1):
    """Advance one game frame via UnitPhysicModel.nextState & nextRollPos."""
    engine = _engine(world, worm)
    # UnitPhysicModel.nextState owns BOTH rolling and crawling branches.
    # The original previous adapter only wired nextRollPos; any nonzero
    # crawling was silently treated as a stationary unit by step_worm.
    engine.crawling = worm.crawling
    state = UnitStepState(
        worm.x, worm.y, rolling=worm.rolling,
        roll_distance=worm.roll_distance, crawling=worm.crawling,
        walk_energy=worm.walk_energy,
        stable=worm.state == "standing",
        disposed=worm.state in ("dead", "drowned", "lost"))

    def unit_collisions(_engine):
        # Invoke the translated ORIGINAL Physics.processEachUnitCollidingUnits
        # and UnitPhysicModel.processUnit instead of the older ad-hoc
        # first-match approximation. The pcode iterates the entire cached
        # unit vector; processUnit ALWAYS returns false, so *multiple*
        # simultaneously overlapping units must each receive a transfer.
        # The active shooter is excluded from impulse, not enumeration.
        # Unit cache order is the captured snapshot's unit order.
        from types import SimpleNamespace
        from avm2_physics_queries import process_each_unit_colliding_units
        candidates = []
        for other in getattr(world, "siege_worms", ()):
            if other is worm:
                continue
            model = SimpleNamespace(
                x=other.x, y=other.y, stable=other.state == "standing",
                rollable=other.rollable, rolling=other.rolling)
            candidate = SimpleNamespace(
                disposed=other.state in ("dead", "drowned", "lost"),
                stable=other.state == "standing",
                _worm=other, _model=model,
                get_physic_model=lambda m=model: m)
            candidates.append(candidate)
        active_id = getattr(world, "active_shooter_id", None)
        active = next((c for c in candidates
                       if c._worm.ident == active_id), None)

        class _ProcessUnits:
            def process_unit(self, unit):
                # Source UnitPhysicModel.processUnit transfers 90% of
                # rolling to the other UnitPhysicModel, retains 40%,
                # and returns false even after an actual collision.
                keep_going = _engine.process_unit(unit, active_unit=active)
                if trace_out is not None:
                    trace_out.setdefault("unit_unit_contacts", []).append({
                        "frame": frame_tick, "source": worm.ident,
                        "target": unit._worm.ident,
                        "active_shooter_excluded": unit is active,
                        "source_rolling": _engine.rolling,
                        "transferred_rolling": unit._model.rolling,
                    })
                if unit is not active:
                    state = unit._worm
                    state.rollable = unit._model.rollable
                    state.rolling = unit._model.rolling
                    if not unit.stable:
                        unit._model.stable = False
                        state.state = ("rolling" if state.rolling
                                       else "falling")
                return keep_going

        process_each_unit_colliding_units(
            _engine, _ProcessUnits(), candidates)

    def move_roll(s, desired_x):
        # Do not assign x/y unchanged: the original PhysParams setters
        # overwrite fractional px/py, which the live AIR source preserves.
        if engine.x != s.x:
            engine.x = s.x
        if engine.y != s.y:
            engine.y = s.y
        engine.rolling = s.rolling
        result = engine.next_roll_pos(
            desired_x, process_collisions=unit_collisions,
            try_wall_crawl=engine.try_wall_crawl)
        s.x, s.y, s.rolling = engine.x, engine.y, engine.rolling
        s.stable = engine.stable
        return result

    crawl_fell = False

    def move_crawl(s, desired_x):
        nonlocal crawl_fell
        if engine.x != s.x:
            engine.x = s.x
        if engine.y != s.y:
            engine.y = s.y
        engine.crawling = s.crawling
        def dispatch(kind):
            nonlocal crawl_fell
            if kind == "_-2E":
                crawl_fell = True
            if trace_out is not None:
                # Game event receivers may stop an active walk; this
                # adapter records their notification without guessing
                # input-controller side effects.
                trace_out["source_crawl_event_unverified"] = True
                trace_out.setdefault("events", []).append({
                    "frame": frame_tick, "type": "unit_crawl_event",
                    "source_event": kind, "id": worm.ident,
                    "x": engine.x, "y": engine.y,
                })
        moved = engine.next_crawl_pos(
            desired_x, dispatch_event=dispatch)
        s.x, s.y = engine.x, engine.y
        s.stable = engine.stable
        return moved

    def stop_speed(_s):
        engine.set_speed_xy(0, 0)

    def check_bounds(s):
        if not world.covered(s.x, s.y, margin=18):
            worm.state = "lost"
            if trace_out is not None:
                trace_out["incomplete_roi"] = True
        elif s.y > world.water_y:
            worm.state = "drowned"
        elif (s.y < -1.2 * world.height or
              s.x < -world.width or s.x > 2 * world.width):
            worm.state = "lost"

    next_unit_state(state, UnitStepHooks(
        next_roll_pos=move_roll, next_crawl_pos=move_crawl,
        stop_speed=stop_speed, check_bounds=check_bounds))
    worm.x, worm.y = state.x, state.y
    # Source position fields can retain a fraction even after the integer
    # center stops changing. Do not overwrite them with float(state.x).
    worm.px, worm.py = engine.phys_params.px, engine.phys_params.py
    worm.rolling = state.rolling
    worm.roll_distance = state.roll_distance
    worm.walk_energy = state.walk_energy
    worm.dx, worm.dy = engine.phys_params.dx, engine.phys_params.dy
    if worm.state not in ("drowned", "lost", "dead"):
        if worm.rolling != 0:
            worm.state = "rolling"
        elif worm.crawling != 0 and not crawl_fell:
            worm.state = "crawling"
        elif state.stable:
            worm.state = "standing"
        else:
            worm.state = "falling"
    if not worm.path or worm.path[-1] != [worm.x, worm.y]:
        worm.path.append([worm.x, worm.y])
    if trace_out is not None:
        trace_out.setdefault("source_rolling_steps", []).append({
            "frame": frame_tick, "id": worm.ident,
            "x": worm.x, "y": worm.y,
            "rolling": worm.rolling,
            "crawling": worm.crawling,
            "walk_energy": worm.walk_energy,
            "roll_distance": worm.roll_distance,
            "px": worm.px, "py": worm.py,
        })
