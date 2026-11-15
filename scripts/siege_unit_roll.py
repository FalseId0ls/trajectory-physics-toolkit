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
    hit = HitTestAPI(world.solid, world.solid)
    engine = UnitEngineAPI(params, hit, SceneState(world.width, world.height))
    engine.x, engine.y = worm.x, worm.y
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
    engine.phys_params.dx, engine.phys_params.dy = state.dx, state.dy
    def custom_damage(old_x, old_y, radius):
        if trace_out is not None:
            trace_out["unmodeled_unit_custom_damage"] = True
            trace_out.setdefault("unsupported_unit_contacts", []).append(
                {"x": old_x, "y": old_y, "radius": radius})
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
    state = UnitStepState(
        worm.x, worm.y, rolling=worm.rolling,
        roll_distance=worm.roll_distance, crawling=worm.crawling,
        walk_energy=worm.walk_energy)

    def unit_collisions(_engine):
        # Physics.processEachUnitCollidingUnits source: only stable,
        # nearby models, excluding self. Active shooter is exempt from
        # the transfer impulse in UnitPhysicModel.processUnit.
        for other in getattr(world, "siege_worms", ()):
            if (other is worm or other.state != "standing"
                    or other.state in ("dead", "drowned", "lost")):
                continue
            if (abs(other.x - _engine.x) < 16
                    and abs(other.y - _engine.y) < 36):
                _engine.has_unit_collision = True
                if other.ident != getattr(world, "active_shooter_id", None):
                    other.rollable = True
                    other.rolling = as3_int(_engine.rolling * .9)
                    other.state = "rolling"
                    _engine.rolling = as3_int(_engine.rolling * .4)
                return

    def move_roll(s, desired_x):
        engine.x, engine.y = s.x, s.y
        engine.rolling = s.rolling
        result = engine.next_roll_pos(
            desired_x, process_collisions=unit_collisions,
            try_wall_crawl=engine.try_wall_crawl)
        s.x, s.y, s.rolling = engine.x, engine.y, engine.rolling
        return result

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
        next_roll_pos=move_roll, stop_speed=stop_speed,
        check_bounds=check_bounds))
    worm.x, worm.y = state.x, state.y
    worm.px, worm.py = float(state.x), float(state.y)
    worm.rolling = state.rolling
    worm.roll_distance = state.roll_distance
    worm.walk_energy = state.walk_energy
    worm.dx, worm.dy = engine.phys_params.dx, engine.phys_params.dy
    if worm.state not in ("drowned", "lost", "dead"):
        if worm.rolling == 0:
            worm.state = "falling"
        else:
            worm.state = "rolling"
    if not worm.path or worm.path[-1] != [worm.x, worm.y]:
        worm.path.append([worm.x, worm.y])
    if trace_out is not None:
        trace_out.setdefault("source_rolling_steps", []).append({
            "frame": frame_tick, "id": worm.ident,
            "x": worm.x, "y": worm.y,
            "rolling": worm.rolling,
            "roll_distance": worm.roll_distance
        })
