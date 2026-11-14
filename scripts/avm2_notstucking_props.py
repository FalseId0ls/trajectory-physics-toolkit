"""NotStuckingPhysicModel property accessors from recovered pcode.

Only four independent int property members (radius and moveLimit
getters/setters) are marked as source-ported. Collision management,
tries, point pooling, and inherited unit movement are NOT ported here.
"""
from __future__ import annotations
from physics_engine_core import as3_int


class NotStuckingProperties:
    def __init__(self, radius: int = 10, move_limit: int = 10):
        # Original constructor stores private _radius and _moveLimit;
        # it first calls super(PhysParams), which remains a separate
        # engine dependency and is deliberately not counted complete.
        self._radius = as3_int(radius)
        self._move_limit = as3_int(move_limit)

    @property
    def radius(self) -> int:
        return self._radius

    @radius.setter
    def radius(self, value: int) -> None:
        self._radius = as3_int(value)

    @property
    def move_limit(self) -> int:
        return self._move_limit

    @move_limit.setter
    def move_limit(self, value: int) -> None:
        self._move_limit = as3_int(value)
