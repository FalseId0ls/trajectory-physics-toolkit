"""CatPhysicModel constructor, stop, terrain hit and ground-search port.

Recovered from user scripts(2).zip physics/model/CatPhysicModel.pcode.
Cat.nextCrawlStep, processCollision, Unit superclass and motion event
queues are deliberately NOT marked complete. The original Unit
constructor/stopUnit operations are supplied by external callbacks.
"""
from __future__ import annotations
import math

from avm2_unit_engine import UnitEngineAPI
from avm2_hit_test_api import HitTestAPI, Point
from avm2_generic_collisions import SceneState
from avm2_phys_params import PhysParams
from physics_engine_core import as3_int


class CatEngineAPI(UnitEngineAPI):
    def __init__(self, params: PhysParams, hit: HitTestAPI,
                 scene: SceneState, play_hard_land=None):
        # Cat constructor calls UnitPhysicModel(params), which calls
        # Animal(params,10,18), then the Cat field initializers run.
        super().__init__(params, hit, scene, play_hard_land=play_hard_land)
        self.attach = 0  # GROUND
        self.slope_angle = math.pi / 2

    def stop_unit(self) -> None:
        super().stop_unit()
        self.attach = 0

    def next_crawl_step(self, direction: int, depth: int = 0) -> bool:
        """Exact four-way wall-following switch in Cat.nextCrawlStep.

        Cat attachment states are GROUND=0, CEIL=1, LEFT_WALL=2,
        RIGHT_WALL=3. Each transition may recursively try the next
        attachment up to depth=4. Source uses HitTest.circle with
        onlyEdge=false throughout, and intentionally changes attachment
        before some recursive calls even if the recursive move fails.
        """
        if depth > 4:
            self.stable = False
            return False
        x, y = self.x, self.y
        occupied = lambda px, py: self.hit.circle(px, py, False)
        if self.attach == 0:  # GROUND
            if not occupied(x, y + 1):
                self.stable = False
                return False
            if not occupied(x + direction, y):
                self.x = x + direction
                if occupied(self.x, y + 1):
                    return True
                self.attach = 2 if direction > 0 else 3
                return self.next_crawl_step(direction, depth + 1)
            self.attach = 3 if direction > 0 else 2
            return self.next_crawl_step(direction, depth + 1)
        if self.attach == 1:  # CEIL
            if not occupied(x - direction, y):
                self.x = x - direction
                if occupied(self.x, y - 1):
                    return True
                self.attach = 3 if direction > 0 else 2
                return self.next_crawl_step(direction, depth + 1)
            self.attach = 2 if direction > 0 else 3
            return self.next_crawl_step(direction, depth + 1)
        if self.attach == 2:  # LEFT_WALL
            if not occupied(x, y + direction):
                self.y = y + direction
                if not occupied(x - 1, self.y):
                    self.attach = 1 if direction > 0 else 0
                    self.x = x - 1
                return True
            self.attach = 0 if direction > 0 else 1
            return self.next_crawl_step(direction, depth + 1)
        if self.attach == 3:  # RIGHT_WALL
            if not occupied(x, y - direction):
                self.y = y - direction
                if not occupied(x + 1, self.y):
                    self.attach = 0 if direction > 0 else 1
                    self.x = x + 1
                return True
            self.attach = 1 if direction > 0 else 0
            return self.next_crawl_step(direction, depth + 1)
        return False

    def next_crawl_pos(self, desired_x: int, next_step=None,
                       get_normal=None) -> bool:
        """Original CatPhysicModel.nextCrawlPos source call order.

        It passes sign(desiredX - x) to the still-unported recursive
        nextCrawlStep, then rotates slopeAngle by at most PI/16 toward
        Physics.getNormal(desiredX,y,20,slopeAngle). To avoid silently
        inventing terrain behavior, both external operations must be
        supplied unless the actual Physics.getNormal is available.
        """
        if next_step is None:
            next_step = self.next_crawl_step
        from avm2_physics_queries import get_normal as physics_normal
        if get_normal is None:
            get_normal = lambda x, y, radius, default: physics_normal(
                x, y, self.hit._point, radius=radius, default_angle=default)
        direction = 1 if desired_x > self.x else (-1 if desired_x < self.x else 0)
        moved = bool(next_step(direction))
        desired_normal = float(get_normal(
            desired_x, self.y, 20, self.slope_angle))
        # Math2._-Lw(a,b,maxstep) compares direct vs wrapped angular
        # distances, and returns b if within step; otherwise approaches
        # b by maxstep along the shorter path.
        direct = abs(self.slope_angle - desired_normal)
        wrapped = 2 * math.pi - direct
        max_step = math.pi / 16
        if direct <= wrapped:
            if direct < max_step:
                self.slope_angle = desired_normal
            else:
                self.slope_angle += (
                    max_step if desired_normal > self.slope_angle
                    else -max_step)
        else:
            if wrapped < max_step:
                self.slope_angle = desired_normal
            else:
                self.slope_angle += (
                    -max_step if desired_normal > self.slope_angle
                    else max_step)
        return moved

    def process_collision(self, other, previous_x: int,
                          previous_y: int, custom_damage=None,
                          get_normal=None) -> None:
        """CatPhysicModel.processCollision original positional priority.

        If previous circle is solid, only source customDamage fires;
        otherwise test the eight foot/side/ceiling neighboring circles
        in original order. Position and next attachment are chosen,
        slopeAngle is replaced with Physics.getNormal(...,20,old),
        then Unit.stopUnit, Generic.stop, and finally attachment are
        applied, in that order. No guessed terrain contact behavior.
        """
        if other is not None:
            return
        self.phys_params.epsilon_speed_check()
        if self.hit.circle(previous_x, previous_y):
            if custom_damage is None:
                raise RuntimeError("original Cat customDamage callback required")
            custom_damage(self.x, self.y, 19)
            return
        # First matching terrain circle wins. The last four diagonal
        # tests adjust only the axis shown by the AVM2 opcodes.
        probes = (
            ((previous_x, previous_y + 1), (previous_x, previous_y, 0)),
            ((previous_x - 1, previous_y), (previous_x, previous_y, 2)),
            ((previous_x + 1, previous_y), (previous_x, previous_y, 3)),
            ((previous_x, previous_y - 1), (previous_x, previous_y, 1)),
            ((previous_x - 1, previous_y + 1), (previous_x - 1, previous_y, 0)),
            ((previous_x + 1, previous_y + 1), (previous_x + 1, previous_y, 0)),
            ((previous_x - 1, previous_y - 1), (previous_x, previous_y - 1, 2)),
            ((previous_x + 1, previous_y - 1), (previous_x, previous_y - 1, 3)),
        )
        pos_x, pos_y, attach = previous_x, previous_y, 0
        for (px, py), (nx, ny, side) in probes:
            if self.hit.circle(px, py, False):
                pos_x, pos_y, attach = nx, ny, side
                break
        self.x, self.y = pos_x, pos_y
        if get_normal is None:
            from avm2_physics_queries import get_normal as source_normal
            get_normal = lambda x, y, r, a: source_normal(
                x, y, self.hit._point, radius=r, default_angle=a)
        self.slope_angle = float(get_normal(
            self.x, self.y, 20, self.slope_angle))
        self.stop_unit()
        self.stop()
        self.attach = attach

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
