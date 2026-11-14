"""Original AnimalPhysicModel constructor and three motion/terrain methods.

Source: physics/model/AnimalPhysicModel.pcode from user scripts(2).zip.
Delegates inherited full physics, scene terrain and nextCrawlPos to
explicit source-defined callbacks; no fake worm motion is substituted.
"""
from __future__ import annotations

from avm2_generic_collisions import GenericCollisionAPI, SceneState
from avm2_phys_params import PhysParams
from avm2_hit_test_api import HitTestAPI


class AnimalEngineAPI(GenericCollisionAPI):
    def __init__(self, params: PhysParams, hit: HitTestAPI,
                 scene: SceneState, crawl_height: int = 15,
                 half_height: int = 15, dispatch_bounds=None):
        super().__init__(params, hit._point, scene, dispatch_bounds)
        self.hit = hit
        self.crawling = 0
        self.crawl_height = int(crawl_height)
        self.half_height = int(half_height)

    def hit_test_ground(self, previous_x: int, previous_y: int) -> bool:
        # For a one-pixel substep, test ONLY the directional leading
        # edge; for a larger jump, check the entire game-object mask.
        dx, dy = self.x - previous_x, self.y - previous_y
        if abs(dx) <= 1 and abs(dy) <= 1:
            if dx != 0 and self.hit.gobj_left_right(
                    self.x, self.y, self.half_height, False, dx < 0):
                return True
            if dy != 0 and self.hit.gobj_up_down(
                    self.x, self.y, self.half_height, False, dy < 0):
                return True
            return False
        return self.hit.game_object(self.x, self.y, self.half_height)

    def next_state(self, next_crawl_pos, super_next_state) -> None:
        # Animal.nextState loops 1..abs(crawling), not speed-throttled
        # like UnitPhysicModel.nextState.
        if self.crawling != 0:
            direction = 1 if self.crawling > 0 else -1
            for _ in range(abs(self.crawling)):
                if not next_crawl_pos(self.x + direction):
                    break
        else:
            super_next_state()

    def try_wall_crawl(self, desired_x: int, initial_y: int,
                       upwards: bool, moving_left: bool) -> bool:
        """AnimalPhysicModel.tryWallCrawl source-shaped side-step loop.

        First reject blocked vertical terrain at the starting Y. Then
        step up/down up to crawlHeight pixels; abort at a blocked
        gobjUpDown probe, or move when side clearance exists AND the
        downward probe at y+1 finds footing. Both probes use original
        HitTest pixel shapes; no rectangle approximation.
        """
        if self.hit.gobj_up_down(
                desired_x, initial_y, self.half_height,
                False, upwards, False):
            return False
        y = initial_y
        for _ in range(1, self.crawl_height + 1):
            y += -1 if upwards else 1
            if self.hit.gobj_up_down(
                    desired_x, y, self.half_height,
                    False, upwards, False):
                return False
            side_free = not self.hit.gobj_left_right(
                desired_x, y, self.half_height, False, moving_left)
            # Source short-circuits: it does NOT sample the lower foot
            # if the side is blocked.
            if side_free and self.hit.gobj_up_down(
                    desired_x, y + 1, self.half_height, False, False):
                self.x = desired_x
                self.y = y
                return True
        return False

    def process_collision(self, other, previous_x: int, previous_y: int,
                          custom_damage=None) -> None:
        """AnimalPhysicModel.processCollision with source exact branch order.

        Obstructed previous position triggers original customDamage
        (explicit callback). Downward, near-vertical/slow impacts with
        ground below scan up to six pixels, then stop and stabilize or
        emit stop_moving if keepUnstable. Other hits restore old XY and
        damp X by -0.3 or -0.6; upward Y rebounds with coefficient -0.8.
        Finally epsilonSpeedCheck(.001) and stop() run on all ground
        contacts, not unit-object collisions.
        """
        if other is not None:
            return
        if self.hit.game_object(previous_x, previous_y,
                                self.half_height):
            if custom_damage is None:
                raise RuntimeError("AIR damage customDamage callback required")
            custom_damage(
                previous_x, previous_y, self.half_height + 3)
        landing = (
            self.speed_y > 0
            and (abs(self.speed_x / self.speed_y) < 0.2
                 or self.speed_x + self.speed_y < 20)
            and self.hit.game_object(self.x, self.y + 1,
                                     self.half_height))
        if landing:
            rise = 1
            while (rise <= 6 and
                   self.hit.game_object(self.x, self.y - rise,
                                        self.half_height)):
                rise += 1
            if 0 < rise < 6:
                self.y -= rise
                self.set_speed_xy(0, 0)
                self.stop()
                if self.keep_unstable:
                    self._emit("stop_moving")
                else:
                    self.stable = True
            else:
                self.x, self.y = previous_x, previous_y
                self.phys_params.dx *= -0.3
                if self.phys_params.dy < 0:
                    self.phys_params.dy *= -0.8
        else:
            self.x, self.y = previous_x, previous_y
            self.phys_params.dx *= -0.6
            if self.phys_params.dy < 0:
                self.phys_params.dy *= -0.8
        self.phys_params.epsilon_speed_check(0.001)
        self.stop()

    def next_crawl_pos(self, desired_x: int, dispatch_event=None) -> bool:
        """AnimalPhysicModel.nextCrawlPos with source event positions.

        The decompiled event class has obfuscated static keys '-ez'
        (blocked wall) and '-2E' (walked off support). The callback
        receives those exact pcode symbols; full AIR dispatch side
        effects cannot be invented from a source-only adapter.
        """
        left = self.crawling < 0
        if self.hit.gobj_left_right(
                desired_x, self.y, self.half_height, False, left):
            if (self.try_wall_crawl(desired_x, self.y, False, left)
                    or self.try_wall_crawl(desired_x, self.y, True, left)):
                return True
            if dispatch_event is None:
                raise RuntimeError("AIR wall collision event dispatcher required")
            dispatch_event("_-ez")
            return False
        if self.try_crawl_down(desired_x, self.y):
            return True
        self.stable = False
        self.x = desired_x
        self.y = self.y + self.crawl_height - 1
        if dispatch_event is None:
            raise RuntimeError("AIR ledge fall event dispatcher required")
        dispatch_event("_-2E")
        return False

    def try_crawl_down(self, desired_x: int, initial_y: int) -> bool:
        # Increments y BEFORE each test, limits traversal by
        # crawlHeight-1 and the water sink boundary.
        yy = initial_y
        for _ in range(1, self.crawl_height):
            yy += 1
            if yy > self.get_sink_level(
                    self.scene.height, self.scene.water_height):
                break
            if self.hit.gobj_up_down(
                    desired_x, yy, self.half_height, False, False):
                self.x = desired_x
                self.y = yy - 1
                return True
        return False
