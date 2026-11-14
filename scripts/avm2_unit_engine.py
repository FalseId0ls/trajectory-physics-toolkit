"""UnitPhysicModel constructor and stopUnit superclass behavior.

Source: physics/model/UnitPhysicModel.pcode. The constructor calls
AnimalPhysicModel(params, UNIT_CRAWL_HEIGHT=10, UNIT_HALF_HEIGHT=18).
The stopUnit source orders optional hard-land sound, zero velocity,
then stop_moving or stable event. Other unit movement/collision methods
are not implied to be ported.
"""
from __future__ import annotations

from avm2_animal_engine import AnimalEngineAPI
from avm2_hit_test_api import HitTestAPI
from avm2_generic_collisions import SceneState
from avm2_phys_params import PhysParams


class UnitEngineAPI(AnimalEngineAPI):
    def __init__(self, params: PhysParams, hit: HitTestAPI,
                 scene: SceneState, play_hard_land=None,
                 dispatch_bounds=None):
        super().__init__(params, hit, scene, crawl_height=10,
                         half_height=18, dispatch_bounds=dispatch_bounds)
        self.rolling = 0
        self.rollable = False
        self.roll_distance = 0
        self.walk_energy = 0
        self.has_unit_collision = False
        self._play_hard_land = play_hard_land or (lambda: None)

    def stop_unit(self) -> None:
        if self.speed > 8:
            self._play_hard_land()
        self.set_speed_xy(0, 0)
        if self.keep_unstable:
            self._emit("stop_moving")
        else:
            self.stable = True
