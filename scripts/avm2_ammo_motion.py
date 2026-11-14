"""Opcode-guided AmmoPhysicModel collision preparation.

Recovered pcode:
  AmmoPhysicModel.nextState:
    initIgnored once -> remove ignored units no longer overlapped ->
    setCollisionPretenders -> GenericPhysicModel.nextState.
  setCollisionPretenders:
    swept integer bounding box from current x/y to x+dx/y+dy,
    expanded by 17x18 for unit collision candidates.
  getHitObjects / checkHitObject:
    skip ignored units; retain matching hit as ignored for rest of frame.
This is a portable reference for UNIT collisions. OTHER/AMMO types
still require the full game object cache, which is not cloned.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from physics_engine_core import as3_int
from avm2_physics_queries import get_game_objects_in_zone


UNIT_HALF_WIDTH = 17
UNIT_HALF_HEIGHT = 18


def ammo_swept_unit_zone(x: int, y: int, dx: float,
                         dy: float) -> tuple[int, int, int, int]:
    """Exact bounds math before _-Za.getGameObjectsInZone().

    The zone query itself is a separate engine dependency. Bounds are
    inclusive as returned here, but specific cache intersection edge
    semantics must still be validated against the engine.
    """
    end_x, end_y = as3_int(x + dx), as3_int(y + dy)
    left, right = min(x, end_x), max(x, end_x)
    top, bottom = min(y, end_y), max(y, end_y)
    return (left - UNIT_HALF_WIDTH, top - UNIT_HALF_HEIGHT,
            right + UNIT_HALF_WIDTH, bottom + UNIT_HALF_HEIGHT)


@dataclass
class AmmoUnitTracker:
    ignored_ids: set[str] = field(default_factory=set)
    initialized: bool = False
    ignore_units_on_spawn: bool = True
    candidates: list[object] = field(default_factory=list)

    def prepare(self, x: int, y: int, dx: float, dy: float,
                units: Iterable[object]) -> None:
        """Called once per AmmoPhysicModel.nextState before parent tick."""
        units = list(units)
        if not self.initialized:
            if self.ignore_units_on_spawn:
                self.ignored_ids.update(
                    str(w.id) for w in units if w.contains(x, y))
            self.initialized = True
        # The original iterates ignoredUnits backwards and removes entries
        # when hitTestObject returns false, not when a timer expires.
        self.ignored_ids.intersection_update(
            str(w.id) for w in units if w.contains(x, y))
        left, top, right, bottom = ammo_swept_unit_zone(x, y, dx, dy)
        # Physics.getGameObjectsInZone expands query bounds by each
        # object's own int(width/2), int(height/2) with STRICT edges.
        # The previous approximation checked only its center against
        # inclusive bounds, silently losing near-edge unit candidates.
        self.candidates = get_game_objects_in_zone(
            left, top, right, bottom,
            (w for w in units if not getattr(w, "disposed", False)))

    def get_hits(self, x: int, y: int) -> list[object]:
        """AmmoPhysicModel.checkHitObject applied to preselected units."""
        hits = []
        for unit in self.candidates:
            if (str(unit.id) not in self.ignored_ids
                    and unit.contains(x, y)):
                hits.append(unit)
                self.ignored_ids.add(str(unit.id))
        return hits
