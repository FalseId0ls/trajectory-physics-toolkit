"""CatPhysicModel constructor, stop, terrain hit and ground-search port.

Recovered from user scripts(2).zip physics/model/CatPhysicModel.pcode.
Cat.nextCrawlStep, processCollision, Unit superclass and motion event
queues are deliberately NOT marked complete. The original Unit
constructor/stopUnit operations are supplied by external callbacks.
"""
from __future__ import annotations
import math

from avm2_animal_engine import AnimalEngineAPI
from avm2_hit_test_api import HitTestAPI, Point
from avm2_generic_collisions import SceneState
from avm2_phys_params import PhysParams
from physics_engine_core import as3_int


class CatEngineAPI(AnimalEngineAPI):
    def __init__(self, params: PhysParams, hit: HitTestAPI,
                 scene: SceneState, construct_unit=None,
                 stop_unit=None):
        # CatPhysicModel constructor does only super(params). Unit's
        # superclass constructor and its full world side effects are
        # supplied as explicit callbacks until the engine is ported.
        super().__init__(params, hit, scene, crawl_height=10, half_height=18)
        self._unit_super_constructor = construct_unit
        if construct_unit is not None:
            construct_unit(params)
        self._unit_stop = stop_unit
        self.attach = 0  # GROUND
        self.slope_angle = math.pi / 2

    def stop_unit(self) -> None:
        if self._unit_stop is None:
            raise RuntimeError("original UnitPhysicModel.stopUnit callback required")
        self._unit_stop()
        self.attach = 0

    def hit_test_ground(self, previous_x: int, previous_y: int) -> bool:
        dx = self.x - previous_x
        dy = self.y - previous_y
        if abs(dx) <= 1 and abs(dy) <= 1:
            return self.hit.circle(self.x, self.y, False)
        return self.hit.circle(self.x, self.y)

    def nearest_ground_point(self) -> Point:
        # Source advances from current Cat coordinate in the SLOPE
        # direction, testing up to and including UNIT_HALF_HEIGHT.
        dx, dy = math.cos(self.slope_angle), math.sin(self.slope_angle)
        px, py = float(self.x), float(self.y)
        for _ in range(19):
            px += dx
            py += dy
            if self.hit.point(as3_int(px), as3_int(py)):
                break
        return Point(as3_int(px), as3_int(py))
