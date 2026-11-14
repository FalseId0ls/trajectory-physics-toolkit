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
from physics_engine_core import as3_int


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

    def next_roll_pos(self, desired_x: int, process_collisions,
                      try_wall_crawl) -> bool:
        """Source UnitPhysicModel.nextRollPos with explicit dependencies.

        First process unit-unit collisions; an observed contact blocks
        rolling. Next test the directional wall. Try climbing with
        tryWallCrawl(up=False), then up=True, and apply the game's
        int(rolling * 0.9) or int(rolling * 0.5). With no wall, attempt
        tryCrawlDown; on failure transfer rolling/2 into PhysParams.dx,
        clear rolling, destabilize and advance X. The base game's
        Physics.processEachUnitCollidingUnits and Animal.tryWallCrawl
        are supplied as callbacks until their implementations are
        ported, not guessed.
        """
        if process_collisions is None:
            raise RuntimeError("original unit-collision callback required")
        if try_wall_crawl is None:
            try_wall_crawl = self.try_wall_crawl
        self.has_unit_collision = False
        process_collisions(self)
        if self.has_unit_collision:
            return False
        left = self.rolling < 0
        if self.hit.gobj_left_right(
                desired_x, self.y, self.half_height, False, left):
            if (try_wall_crawl(desired_x, self.y, False, left)
                    or try_wall_crawl(desired_x, self.y, True, left)):
                self.rolling = as3_int(self.rolling * 0.9)
                return True
            self.rolling = as3_int(self.rolling * 0.5)
            return False
        if self.try_crawl_down(desired_x, self.y):
            return True
        self.phys_params.dx = self.rolling / 2.0
        self.rolling = 0
        self.stable = False
        self.x = desired_x
        return False

    def process_unit(self, other, active_unit=None) -> bool:
        """UnitPhysicModel.processUnit from original AVM2.

        Sets hasUnitCollision; skips impulse if other IS active shooter.
        Otherwise destabilizes the other unit, marks its physics model
        rollable, transfers 90% of own rolling speed (AS3 int), retains
        40% in this model, and always returns false.
        """
        self.has_unit_collision = True
        if active_unit is other:
            return False
        other.stable = False
        target_model = other.get_physic_model()
        if target_model is None:
            raise RuntimeError("unit missing original physic model")
        target_model.rollable = True
        target_model.rolling = as3_int(self.rolling * 9 / 10)
        self.rolling = as3_int(self.rolling * .4)
        return False

    def stop_unit(self) -> None:
        if self.speed > 8:
            self._play_hard_land()
        self.set_speed_xy(0, 0)
        if self.keep_unstable:
            self._emit("stop_moving")
        else:
            self.stable = True
