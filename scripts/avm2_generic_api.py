"""Source-matched GenericPhysicModel scalar and state API.

Source: original scripts(2).zip / physics/model/GenericPhysicModel.pcode.
This ports 20 named members that are independent of Scene collision
callbacks. NOT a port of nextState, checkBounds or processCollision.
All relevant PhysParams assignment setters round to 1e-7 in AVM2.
"""
from __future__ import annotations

import math
from collections.abc import Callable

from avm2_phys_params import PhysParams
from physics_engine_core import as3_int, to_phys_precision

EPSILON = 0.000001


class GenericPhysicModelAPI:
    def __init__(self, phys_params: PhysParams):
        self.phys_params = phys_params
        self._keep_unstable = False
        self._last_travelled_distance = 0
        self._listeners: list[Callable[[str, "GenericPhysicModelAPI"], None]] = []

    def add_listener(self, callback: Callable[[str, "GenericPhysicModelAPI"], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[str, "GenericPhysicModelAPI"], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _emit(self, kind: str) -> None:
        # GenericPhysicModel.stable setter emits on EVERY assignment,
        # even if the secure _stable.value already holds that Boolean.
        for listener in tuple(self._listeners):
            listener(kind, self)

    def get_sink_level(self, scene_height: int,
                       water_height: int) -> int:
        # GenericPhysicModel.WATER_LEVEL_OFFSET == 0 in pcode.
        return as3_int(scene_height - water_height) if self.phys_params.sinkable \
            else as3_int(scene_height)

    def hit_test_object(self, obj) -> bool:
        # Original checks disposed first and compares INT-displaced
        # centers against HALF FULL OBJECT width/height with strict <.
        if obj.disposed:
            return False
        delta_x = abs(as3_int(self.x - obj.x))
        delta_y = abs(as3_int(self.y - obj.y))
        return delta_x < obj.width / 2 and delta_y < obj.height / 2

    def get_hit_objects(self, hit_list: list,
                        units: list) -> None:
        # The game reads cache.getUnits() only when collidesWithUnit.
        # It skips the unit whose physicModel IS this model.
        if not self.phys_params.collides_with_unit:
            return
        for unit in units:
            if getattr(unit, "physic_model", None) is not self \
                    and self.hit_test_object(unit):
                hit_list.append(unit)

    def set_speed_vector(self, angle: float, power: float) -> None:
        if power != 0:
            self.stable = False
        angle = to_phys_precision(float(angle))
        self.phys_params.dx = math.cos(angle) * power
        self.phys_params.dy = math.sin(angle) * power

    def add_speed_vector(self, angle: float, power: float) -> None:
        if power != 0:
            self.stable = False
        angle = to_phys_precision(float(angle))
        self.phys_params.dx = self.phys_params.dx + math.cos(angle) * power
        self.phys_params.dy = self.phys_params.dy + math.sin(angle) * power

    def set_speed_xy(self, dx: float, dy: float) -> None:
        if self.stable and (abs(dx) > EPSILON or abs(dy) > EPSILON):
            self.stable = False
        self.phys_params.dx = dx
        self.phys_params.dy = dy

    def add_speed_xy(self, dx: float, dy: float) -> None:
        if self.stable and (abs(dx) > EPSILON or abs(dy) > EPSILON):
            self.stable = False
        self.phys_params.dx = self.phys_params.dx + dx
        self.phys_params.dy = self.phys_params.dy + dy

    def clear(self) -> None:
        # Original GenericPhysicModel.clear() is an empty method.
        return

    def stop(self) -> None:
        self.phys_params.stopped = True

    @property
    def last_travelled_distance(self) -> int:
        return self._last_travelled_distance % (1 << 32)

    @property
    def is_stoped(self) -> bool:
        # Source typo isStoped (one 'p') preserved in Python adapter.
        return bool(self.phys_params.stopped)

    @property
    def speed(self) -> float:
        # Math2.distance() is sqrt(dx*dx + dy*dy).
        dx, dy = self.phys_params.dx, self.phys_params.dy
        return to_phys_precision(math.sqrt(dx * dx + dy * dy))

    @property
    def speed_x(self) -> float:
        return self.phys_params.dx

    @property
    def speed_y(self) -> float:
        return self.phys_params.dy

    @property
    def angle(self) -> float:
        return to_phys_precision(math.atan2(
            self.phys_params.dy, self.phys_params.dx))

    @property
    def x(self) -> int:
        return self.phys_params._x

    @x.setter
    def x(self, value: int) -> None:
        value = as3_int(value)
        self.phys_params._x = value
        self.phys_params.px = float(value)

    @property
    def y(self) -> int:
        return self.phys_params._y

    @y.setter
    def y(self, value: int) -> None:
        value = as3_int(value)
        self.phys_params._y = value
        self.phys_params.py = float(value)

    @property
    def keep_unstable(self) -> bool:
        return self._keep_unstable

    @keep_unstable.setter
    def keep_unstable(self, value: bool) -> None:
        self._keep_unstable = bool(value)
        if self.stable:
            self.stable = False

    @property
    def stable(self) -> bool:
        # Actual PhysParams wraps this with a secure value object. The
        # scalar access here is source-equivalent, not network security.
        return bool(self.phys_params.stable)

    @stable.setter
    def stable(self, value: bool) -> None:
        self.phys_params.stable = bool(value)
        self._emit("stable" if value else "unstable")
