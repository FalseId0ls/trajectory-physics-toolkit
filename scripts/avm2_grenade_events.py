"""Source-specific GrenadePhysicModel stable/lifetime event behavior.

Source: scripts(2).zip / physics/model/GrenadePhysicModel.pcode:
stabilityCheck(), stabilize(), lifeTimeExpired(). Terrain collision and
bounce mechanics remain a separate partially ported subsystem.

Events are emitted through a lightweight observer at the original
dispatch positions; no AIR scene is modified.
"""
from __future__ import annotations

from physics_engine_core import HIT_BOTTOM, as3_int
from avm2_ammo_api import AmmoPhysicModelAPI
from avm2_phys_params import PhysParams


class GrenadeEventsAPI(AmmoPhysicModelAPI):
    def __init__(self, params: PhysParams, init_frame: int,
                 lifetime_frames: int, hit_test_object=None):
        # Original constructor records game frame BEFORE super(params).
        self.init_time = as3_int(init_frame)
        super().__init__(params, hit_test_object=hit_test_object)
        self.life_time = as3_int(lifetime_frames)
        self.hit_side = 0

    def life_time_expired(self, current_frame: int) -> bool:
        # lifetime=0 means never expire. The comparison is strict >.
        return (self.life_time != 0 and
                as3_int(current_frame - self.init_time) > self.life_time)

    def stabilize(self) -> None:
        if self.keep_unstable:
            self.set_speed_xy(0, 0)
            self.stop()
            self._emit("stop_moving")
        else:
            self.stable = True
            self._emit("stable")

    def stability_check(self, current_frame: int) -> bool:
        if (self.life_time_expired(current_frame) or
                (abs(self.speed_x) < 0.2 and self.speed < 3.0
                 and bool(self.hit_side & HIT_BOTTOM))):
            self.stabilize()
            return True
        return False
