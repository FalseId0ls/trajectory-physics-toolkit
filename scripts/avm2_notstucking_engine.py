"""NotStuckingPhysicModel constructor/collision recovery from original AVM2.

Original scripts(2).zip physics/model/NotStuckingPhysicModel.pcode.
The nearest-free-point algorithm and GenericPhysicModel collision
handler are called in source order. AIR terrain tests are supplied by
a caller rather than replaced with guessed bitmap behavior.
"""
from __future__ import annotations

from avm2_generic_collisions import GenericCollisionAPI, SceneState
from avm2_phys_params import PhysParams
from avm2_physics_queries import nearest_free_point
from avm2_hit_test_api import Point
from physics_engine_core import as3_int


class NotStuckingEngineAPI(GenericCollisionAPI):
    def __init__(self, params: PhysParams, scene_hit, scene: SceneState,
                 radius: int = 10, move_limit: int = 10,
                 unit_occupied=None, dispatch_bounds=None):
        super().__init__(params, scene_hit, scene, dispatch_bounds)
        self._radius = as3_int(radius)
        self._move_limit = as3_int(move_limit)
        self.tries = 0
        self._unit_occupied = unit_occupied

    @property
    def radius(self) -> int:
        return self._radius

    @radius.setter
    def radius(self, radius: int) -> None:
        self._radius = as3_int(radius)

    @property
    def move_limit(self) -> int:
        return self._move_limit

    @move_limit.setter
    def move_limit(self, value: int) -> None:
        self._move_limit = as3_int(value)

    def process_collision(self, other, previous_x: int, previous_y: int,
                          event=None) -> None:
        super().process_collision(other, previous_x, previous_y, event)
        if other is None:
            self.collide_with_ground(previous_x, previous_y)

    def collide_with_ground(self, previous_x: int, previous_y: int) -> None:
        if self.x == previous_x and self.y == previous_y:
            self.tries += 1
            if self.tries >= 10:
                if self._unit_occupied is None:
                    raise RuntimeError("original HitTest.unit callback required")
                found = Point(0, 0)
                if nearest_free_point(
                    previous_x, previous_y, self._unit_occupied,
                    self._move_limit, found
                ):
                    self.x, self.y = found.x, found.y
                self.stable = True
        else:
            self.tries = 0
