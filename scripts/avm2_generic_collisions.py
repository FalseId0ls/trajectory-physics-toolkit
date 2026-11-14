"""GenericPhysicModel ground, bounds and collision event logic.

Original user scripts(2).zip:
  physics/model/GenericPhysicModel.pcode:
  GenericPhysicModel constructor, hitTestGround, checkBounds,
  processCollision. The larger nextState is separately partially ported.

AIR Scene and event emitter are explicit runtime dependencies. Passing a
test double only verifies source-level method control flow, not game
physics parity or all hidden scene side effects.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from avm2_generic_api import GenericPhysicModelAPI
from avm2_phys_params import PhysParams


@dataclass
class SceneState:
    width: int
    height: int
    water_height: int = 0
    processing_water_increase: bool = False


class GenericCollisionAPI(GenericPhysicModelAPI):
    def __init__(self, params: PhysParams, hit_test_point: Callable[[int, int], bool],
                 scene: SceneState,
                 dispatch_bounds: Callable[[bool, bool], None] | None = None):
        super().__init__(params)
        self._scene_hit = hit_test_point
        self.scene = scene
        self._dispatch_bounds = dispatch_bounds or (lambda *_: None)

    def hit_test_ground(self, old_x: int, old_y: int) -> bool:
        # The source method ignores old_x/old_y, uses CURRENT positions
        # plus PhysParams ground shift and requires collidesWithGround.
        return bool(self.phys_params.collides_with_ground and self._scene_hit(
            self.x + self.phys_params.ground_shift_x,
            self.y + self.phys_params.ground_shift_y))

    def check_bounds(self) -> None:
        # The AIR event data constructor takes two booleans:
        # (processingWaterIncrease, waterHeight==0) for water boundary;
        # (false,true) for the world outer bounding rectangle.
        if self.y > self.get_sink_level(
                self.scene.height, self.scene.water_height):
            self._dispatch_bounds(
                bool(self.scene.processing_water_increase),
                self.scene.water_height == 0)
        elif (self.y < -1.2 * self.scene.height or
              self.x < -self.scene.width or
              self.x > 2 * self.scene.width):
            self._dispatch_bounds(False, True)

    def process_collision(self, other, previous_x: int,
                          previous_y: int, payload=None) -> None:
        # A non-null object is intentionally ignored by this base class.
        if other is not None:
            return
        params = self.phys_params
        if abs(params.dy) < 0.000001:
            params.dy = 0
        point_above_is_free = not self._scene_hit(
            self.x + params.ground_shift_x,
            self.y + params.ground_shift_y - 1)
        if params.dy > 0 and point_above_is_free:
            self.y = self.y - 1
            params.dx = 0
            params.dy = 0
            if not self.keep_unstable:
                self.stable = True
        else:
            if params.dy < 0:
                params.dy = -params.dy
            params.dx = params.dx * -0.6
            self.x = previous_x
            self.y = previous_y
        params.stopped = True
