"""Source-specific GrenadePhysicModel stable/lifetime event behavior.

Source: scripts(2).zip / physics/model/GrenadePhysicModel.pcode:
stabilityCheck(), stabilize(), lifeTimeExpired(). Terrain collision and
bounce mechanics remain a separate partially ported subsystem.

Events are emitted through a lightweight observer at the original
dispatch positions; no AIR scene is modified.
"""
from __future__ import annotations

from physics_engine_core import (
    HIT_BOTTOM, as3_int, grenade_ground_bounce, grenade_perimeter_hit,
)
from avm2_ammo_api import AmmoPhysicModelAPI
from avm2_phys_params import PhysParams


class GrenadeEventsAPI(AmmoPhysicModelAPI):
    def __init__(self, params: PhysParams, init_frame: int,
                 lifetime_frames: int, hit_test_object=None,
                 bounce_coeff: float = 0.5,
                 half_width: int = 2, half_height: int = 2):
        # Original GrenadePhysicModel constructor captures scene's
        # frame counter, calls Ammo super, then stores bounceCoeff and
        # lifeTime; its default box is 5x5 pixels.
        self.init_time = as3_int(init_frame)
        super().__init__(params, hit_test_object=hit_test_object)
        self.bounce_coeff = float(bounce_coeff)
        self.life_time = as3_int(lifetime_frames)
        self.half_width = as3_int(half_width)
        self.half_height = as3_int(half_height)
        self.hit_side = 0

    def hit_test_ground(self, previous_x: int, previous_y: int,
                        scene_hit_test) -> bool:
        """GrenadePhysicModel.hitTestGround's exact two perimeter loops.

        It clears hitSide first, then probes left/right vertical edges
        and top/bottom horizontal edges when collidesWithGround is true.
        """
        self.hit_side = 0
        if self.phys_params.collides_with_ground:
            self.hit_side = grenade_perimeter_hit(
                scene_hit_test, self.x, self.y,
                self.half_width, self.half_height)
        return bool(self.hit_side)

    def process_collision(self, other, old_x: int, old_y: int,
                          current_frame: int) -> None:
        """Original GrenadePhysicModel.processCollision event ordering.

        On terrain impact: epsilonSpeedCheck; try stabilization (which
        restores previous coords and returns WITHOUT bounce event).
        Otherwise accumulate opposing side directions first, apply
        bounce coefficient to both components, restore prior coords,
        stop substeps, then emit bounce. Nonterrain collisions still
        dispatch 'bounce' with no positional change.
        """
        if other is None:
            self.phys_params.epsilon_speed_check()
            if self.stability_check(current_frame):
                self.x = old_x
                self.y = old_y
                return
            if self.hit_side:
                dx, dy = grenade_ground_bounce(
                    self.speed_x, self.speed_y, self.hit_side,
                    self.bounce_coeff)
                # Assignment passes through PhysParams.dx/dy 1e-7
                # precision at EACH step in the original opcode list.
                self.phys_params.dx = dx
                self.phys_params.dy = dy
                self.x = old_x
                self.y = old_y
                self.stop()
        self._emit("bounce")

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
