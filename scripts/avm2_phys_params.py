"""PhysParams.pcode 32-member public API port from the supplied AIR game.

This reproduces the container's scalar, force, flags and offset methods.
Not a cloned scene, collision cache or full physics scheduler. The game
stores _stable through a protected secure wrapper; this local model uses
a plain bool and does not attempt to clone that wrapper/network state.

Source: ru/pragmatix/wormix/physics/model/PhysParams.pcode
"""
from __future__ import annotations
import math
from avm2_forces import Force
from physics_engine_core import as3_int, to_phys_precision

COLLIDES_WITH_NOTHING = 16
COLLIDES_WITH_GROUND = 65552
COLLIDES_WITH_UNIT = 1048592
COLLIDES_WITH_AMMO = 16777232
COLLIDES_WITH_ALL = 17891344


class PhysParams:
    def __init__(self, collide_type: int):
        self._forces: dict[str, Force] = {}
        self._collides_with = COLLIDES_WITH_NOTHING
        self._collide_type = as3_int(collide_type)
        self._sinkable = False
        self._ignores_terrain = False
        self.stable = False
        self._disposed = False
        self.stopped = False
        self._x = 0
        self._y = 0
        self._ground_shift_x = 0
        self._ground_shift_y = 0
        # AS3 Number without initializer defaults to NaN.
        self._px = math.nan
        self._py = math.nan
        self._dx = 0.0
        self._dy = 0.0
        self.optimized_movement = True

    def add_force(self, force: Force) -> None:
        self._forces[force.name] = force

    def has_force(self, name: str) -> bool:
        return self._forces.get(name) is not None

    def remove_force(self, name: str) -> None:
        self._forces.pop(name, None)

    def remove_all_forces(self) -> None:
        # Source replaces _forces with a fresh object.
        self._forces = {}

    @property
    def forces(self) -> dict[str, Force]:
        return self._forces

    def epsilon_speed_check(self, epsilon: float = math.nan) -> None:
        if math.isnan(epsilon):
            epsilon = 0.000001  # Physics.EPSILON
        if abs(self._dx) < epsilon:
            self._dx = 0.0
        if abs(self._dy) < epsilon:
            self._dy = 0.0

    @property
    def collides_with(self) -> int:
        return self._collides_with

    @collides_with.setter
    def collides_with(self, value: int) -> None:
        self._collides_with = as3_int(value)

    @property
    def collide_type(self) -> int:
        return self._collide_type

    @collide_type.setter
    def collide_type(self, value: int) -> None:
        self._collide_type = as3_int(value)

    @property
    def ignores_terrain(self) -> bool:
        return self._ignores_terrain

    @ignores_terrain.setter
    def ignores_terrain(self, value: bool) -> None:
        self._ignores_terrain = bool(value)

    @property
    def collides_with_ground(self) -> bool:
        return (self._collides_with & COLLIDES_WITH_GROUND) > COLLIDES_WITH_NOTHING

    @property
    def collides_with_unit(self) -> bool:
        return (self._collides_with & COLLIDES_WITH_UNIT) > COLLIDES_WITH_NOTHING

    @property
    def collides_with_ammo(self) -> bool:
        return (self._collides_with & COLLIDES_WITH_AMMO) > COLLIDES_WITH_NOTHING

    @property
    def sinkable(self) -> bool:
        return self._sinkable

    @sinkable.setter
    def sinkable(self, value: bool) -> None:
        self._sinkable = bool(value)

    @property
    def ground_shift_x(self) -> int:
        return self._ground_shift_x

    @property
    def ground_shift_y(self) -> int:
        return self._ground_shift_y

    def set_ground_shift(self, x: int, y: int) -> None:
        x = as3_int(x)
        y = as3_int(y)
        # Source explicitly adjusts _x/_y using the *difference* to
        # the previous shift, then assigns _px/_py DIRECTLY from _x/_y.
        self._x = as3_int(self._x - (x - self._ground_shift_x))
        self._y = as3_int(self._y - (y - self._ground_shift_y))
        self._px = float(self._x)
        self._py = float(self._y)
        self._ground_shift_x = x
        self._ground_shift_y = y

    @property
    def disposed(self) -> bool:
        return self._disposed

    @disposed.setter
    def disposed(self, value: bool) -> None:
        self._disposed = bool(value)

    @property
    def dx(self) -> float:
        return self._dx

    @dx.setter
    def dx(self, value: float) -> None:
        self._dx = to_phys_precision(float(value))

    @property
    def dy(self) -> float:
        return self._dy

    @dy.setter
    def dy(self, value: float) -> None:
        self._dy = to_phys_precision(float(value))

    @property
    def px(self) -> float:
        return self._px

    @px.setter
    def px(self, value: float) -> None:
        self._px = to_phys_precision(float(value))

    @property
    def py(self) -> float:
        return self._py

    @py.setter
    def py(self, value: float) -> None:
        self._py = to_phys_precision(float(value))

    def to_string(self) -> str:
        def as_str(value):
            if isinstance(value, bool):
                return "true" if value else "false"
            if isinstance(value, float):
                if math.isnan(value):
                    return "NaN"
                if value.is_integer():
                    return str(int(value))
            return str(value)
        return ("PhysParams{_stable=" + as_str(self.stable) +
                ",stopped=" + as_str(self.stopped) +
                ",_x=" + as_str(self._x) + ",_y=" + as_str(self._y) +
                ",px=" + as_str(self._px) + ",py=" + as_str(self._py) +
                ",dx=" + as_str(self._dx) + ",dy=" + as_str(self._dy) + "}")
