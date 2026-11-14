"""Two recovered physics world actions from original Wormix Physics.pcode.

The source order and thresholds are preserved, while AIR GameObject,
Application.scene cache, starling Pool and event dispatch are injected.
These are reference ports; no mocked scene is claimed to be live parity.

Source: scripts(2).zip
 ru/pragmatix/wormix/physics/Physics.pcode
   processEachUnitCollidingUnits(UnitPhysicModel, IUnitProcessObject)
   teleportUnit(GameObject, int, int, Function = null)
"""
from __future__ import annotations

from dataclasses import dataclass

from physics_engine_core import as3_int


@dataclass(frozen=True)
class TeleportEvent:
    """Decoded _-S18 (old Point, new Point) event information."""
    old: tuple[int, int]
    new: tuple[int, int]


def process_each_unit_colliding_units(source_model, processor,
                                       units) -> None:
    """Original unit-to-unit processing loop, early stopping on True.

    Physics.GOBJ_HALF_WIDTH = 4; GOBJ_HALF_QUATER = 4 << 1 = 8.
    The opcode shifts GOBJ_HALF_QUATER left once more, so strict X
    threshold is 16, while Y threshold is Physics.UNIT_HEIGHT = 36.
    """
    for unit in units:
        other = unit.get_physic_model()
        if other is source_model or unit.disposed or not other.stable:
            continue
        if (abs(other.x - source_model.x) < 16
                and abs(other.y - source_model.y) < 36):
            if processor.process_unit(unit):
                break


def teleport_unit(unit, new_x: int, new_y: int,
                  callback=None, point_pool=None) -> TeleportEvent:
    """Physics.teleportUnit's exact mutation/effect order.

    Original method obtains two pooled Points, reads old coordinates,
    changes x/y, calls user callback (without args) if supplied,
    calls unit.setSpeedXY(0,0), setClipPos(), dispatches teleport
    event, then sets unit.stable=false even if already false.

    The optional pool adapter is a function(x,y)->Point; if absent, a
    minimal immutable event value captures the equivalent coordinates.
    """
    x, y = as3_int(new_x), as3_int(new_y)
    old_xy = (as3_int(unit.x), as3_int(unit.y))
    if point_pool is not None:
        old_point = point_pool(*old_xy)
        new_point = point_pool(x, y)
    else:
        old_point = old_xy
        new_point = (x, y)
    unit.x = x
    unit.y = y
    if callback is not None:
        callback()
    unit.set_speed_xy(0, 0)
    unit.set_clip_pos()
    event = TeleportEvent(old_xy, (x, y))
    unit.dispatch_teleport(event, old_point, new_point)
    unit.stable = False
    return event
