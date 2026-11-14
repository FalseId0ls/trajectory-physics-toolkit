"""Five bytecode-matched HitTest members from original scripts(2).zip.

Ports HitTest constructor, unit, point, castRayVec, castRay,
gameObject, gobjUpDown, gobjLeftRight and circle. Girder and its
subsystem remain unported. The original AIR Scene's hitTestPoint/hitTestPermanent and
HitTest.gameObject implementations are explicit callback dependencies.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from collections.abc import Callable
from typing import Any

from physics_engine_core import as3_int


@dataclass
class Point:
    x: int
    y: int


class HitTestAPI:
    def __init__(self, hit_test_point: Callable[[int, int], bool],
                 hit_test_permanent: Callable[[int, int], bool],
                 hit_test_game_object: Callable[[int, int, int, bool], bool] | None = None):
        self._point = hit_test_point
        self._permanent = hit_test_permanent
        self._game_object = hit_test_game_object

    def unit(self, x: int, y: int, permanent: bool = False) -> bool:
        # HitTest.unit is only a wrapper around gameObject(x,y,18,flag).
        if self._game_object is not None:
            return bool(self._game_object(as3_int(x), as3_int(y), 18,
                                          bool(permanent)))
        return self.game_object(x, y, 18, permanent)

    def point(self, x: int, y: int, permanent: bool = False) -> bool:
        # Calls IScene.hitTestPermanent if flag, otherwise hitTestPoint.
        method = self._permanent if permanent else self._point
        return bool(method(as3_int(x), as3_int(y)))

    def game_object(self, x: int, y: int, half_height: int,
                    permanent: bool = False) -> bool:
        # HitTest.pcode: x offsets -4..4; vertical range contracts by
        # abs(x_offset) on either side. Minimum half-height is 5.
        half_height = max(5, int(half_height))
        for dx in range(-4, 5):
            for yy in range(y - half_height + abs(dx),
                            y + half_height - abs(dx) + 1):
                if self.point(x + dx, yy, permanent):
                    return True
        return False

    def gobj_up_down(self, x: int, y: int, half_height: int,
                     permanent: bool, upward: bool,
                     full_sweep: bool = True) -> bool:
        # HitTest.gobjUpDown reads an S-shaped sweep: after checking the
        # center x, it switches the y direction. Exact offsets matter.
        direction = -1 if upward else 1
        yy = y + direction * (half_height - 4)
        radius = 4 if full_sweep else 3
        if not full_sweep:
            yy += direction
        for i in range(-radius, radius + 1):
            if self.point(x - i, yy, permanent):
                return True
            if i == 0:
                direction = -direction
            yy += direction
        return False

    def gobj_left_right(self, x: int, y: int, half_height: int,
                        permanent: bool, left: bool) -> bool:
        direction = -1 if left else 1
        test_x = x + direction * 4
        for dy in range(-half_height, half_height + 1):
            px = max(x, test_x) if left else min(x, test_x)
            if self.point(px, y + dy, permanent):
                return True
            if dy == 0:
                direction = -direction
            x += direction
        return False

    def circle(self, x: int, y: int, only_edge: bool = True,
               radius: int = 12, permanent: bool = False) -> bool:
        # Literal integer midpoint-circle scan from HitTest.pcode.
        radius = max(0, int(radius))
        px, py = 0, radius
        decision = 2 * (1 - radius)
        while py >= px:
            step = 1 if (only_edge or px == 0) else (px << 1)
            for xx in range(x - px, x + px + 1, step):
                if self.point(xx, y - py, permanent):
                    return True
                if self.point(xx, y + py, permanent):
                    return True
            advanced = False
            if decision < 0:
                d = 2 * (decision + py) - 1
                if d <= 0:
                    px += 1
                    decision += 2 * px + 1
                    advanced = True
            elif decision > 0:
                d = 2 * (decision - px) - 1
                if d > 0:
                    py -= 1
                    decision += 1 - 2 * py
                    advanced = True
            if not advanced:
                px += 1
                py -= 1
                decision += 2 * (px - py + 1)
        return False

    def cast_ray_vec(self, x: int, y: int, angle: float,
                     length: int) -> Point | None:
        dx = as3_int(length * math.cos(angle))
        dy = as3_int(length * math.sin(angle))
        return self.cast_ray(x, y, dx, dy)

    def cast_ray(self, x: int, y: int, dx: int, dy: int) -> Point | None:
        # Longest axis determines substep count, while each step is
        # normalized by the UNROUNDED longest component. Source uses
        # uint loop index and int() conversion of each test point.
        longest = max(abs(as3_int(dx)), abs(as3_int(dy)))
        if not longest:
            return None
        step_x, step_y = dx / longest, dy / longest
        px, py = float(x), float(y)
        for _ in range(longest):
            px += step_x
            py += step_y
            test_x, test_y = as3_int(px), as3_int(py)
            if self.point(test_x, test_y):
                return Point(test_x, test_y)
        return None
