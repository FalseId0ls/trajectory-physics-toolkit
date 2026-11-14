"""Outer control-flow of UnitPhysicModel.nextState from original AVM2.

This implements the *scheduler* of rolling, crawling and ordinary
AnimalPhysicModel stepping. The actual geometric nextRollPos,
nextCrawlPos, impact and contact mechanics must be ported separately.
This does NOT claim a complete worm-movement engine.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from physics_engine_core import as3_int


MAX_ROLL_DISTANCE = 250
ROLLING_REDUCE = 9.0 / 10.0
WALK_ENERGY_TEN = 10


def math2_sign(value: float) -> int:
    """Math2.sign: signed direction for nonzero movement values."""
    return 1 if value > 0 else (-1 if value < 0 else 0)


@dataclass
class UnitStepState:
    x: int
    y: int
    rolling: int = 0
    roll_distance: int = 0
    crawling: int = 0
    walk_energy: int = 0
    stable: bool = False
    disposed: bool = False


@dataclass
class UnitStepHooks:
    next_roll_pos: Callable[[UnitStepState, int], bool] = (
        lambda state, target_x: False)
    next_crawl_pos: Callable[[UnitStepState, int], bool] = (
        lambda state, target_x: False)
    super_next_state: Callable[[UnitStepState], None] = (
        lambda state: None)
    stop_speed: Callable[[UnitStepState], None] = (
        lambda state: None)
    spawn_roll_trail: Callable[[UnitStepState], None] = (
        lambda state: None)
    check_bounds: Callable[[UnitStepState], None] = (
        lambda state: None)


def next_unit_state(state: UnitStepState, hooks: UnitStepHooks) -> UnitStepState:
    """Port UnitPhysicModel.nextState offsets 0x00..0x15a.

    * Rolling > 0: stop when magnitude <=1 or rollDistance >250.
      Otherwise emit trail, truncate rolling*0.9 to AS3 int and try
      abs(rolling) one-pixel nextRollPos moves, counting attempts.
    * Crawling: integrate signed movement energy; execute one
      nextCrawlPos per 10 accumulated energy (strict >10).
    * Otherwise delegate to AnimalPhysicModel.nextState.
    * Independently reset rollDistance when stable and check bounds
      when not disposed.
    """
    if state.rolling != 0:
        if abs(state.rolling) <= 1 or state.roll_distance > MAX_ROLL_DISTANCE:
            hooks.stop_speed(state)
            state.rolling = 0
        else:
            hooks.spawn_roll_trail(state)
            state.rolling = as3_int(state.rolling * ROLLING_REDUCE)
            step = math2_sign(state.rolling)
            for _ in range(abs(state.rolling)):
                state.roll_distance += 1
                if not hooks.next_roll_pos(state, state.x + step):
                    break
    elif state.crawling != 0:
        state.walk_energy += state.crawling
        direction = math2_sign(state.walk_energy)
        while abs(state.walk_energy) > WALK_ENERGY_TEN:
            state.walk_energy = (
                direction * (abs(state.walk_energy) - WALK_ENERGY_TEN))
            if not hooks.next_crawl_pos(state, state.x + direction):
                state.walk_energy = 0
                break
    else:
        hooks.super_next_state(state)

    if state.stable:
        state.roll_distance = 0
    if not state.disposed:
        hooks.check_bounds(state)
    return state
