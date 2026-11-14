"""Five bytecode-matched HitTest members from original scripts(2).zip.

Ported: HitTest constructor, unit, point, castRayVec, castRay.
The much larger HitTest.gameObject/girder/circle/side probes remain
unported. The original AIR Scene's hitTestPoint/hitTestPermanent and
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
        if self._game_object is None:
            raise RuntimeError("HitTest.gameObject from AIR source is not yet ported")
        return bool(self._game_object(as3_int(x), as3_int(y), 18,
                                      bool(permanent)))

    def point(self, x: int, y: int, permanent: bool = False) -> bool:
        # Calls IScene.hitTestPermanent if flag, otherwise hitTestPoint.
        method = self._permanent if permanent else self._point
        return bool(method(as3_int(x), as3_int(y)))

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
