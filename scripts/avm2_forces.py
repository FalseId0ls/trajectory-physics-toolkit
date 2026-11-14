"""Literal observable behavior of Wormix Force and ComponentForce.

Extracted from scripts(2).zip:
  ru/pragmatix/wormix/physics/Force.pcode (12 named members)
  ru/pragmatix/wormix/physics/ComponentForce.pcode (6 named members)

Key pcode subtlety: setting ax/ay/angle/module emits FORCE_CHANGED even
when the value is unchanged. Setting angle or module does NOT recompute
ax/ay. ComponentForce clamps x and y separately, and recalc invokes
the inherited setters in x-then-y order, emitting two events.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from avm2_number_string import as3_string

FORCE_CHANGED = "force_changed"


class Force:
    """Game Force constructor and 8 property accessors/setters."""

    def __init__(self, name: str, angle: float, module: float):
        self.name = str(name)
        self._angle = float(angle)
        self._module = float(module)
        self._ax = math.cos(angle) * module
        self._ay = math.sin(angle) * module
        self._listeners: list[Callable[[str, "Force"], None]] = []

    def add_listener(self, listener: Callable[[str, "Force"], None]) -> None:
        if listener not in self._listeners:
            self._listeners.append(listener)

    def remove_listener(self, listener: Callable[[str, "Force"], None]) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def _changed(self) -> None:
        for listener in tuple(self._listeners):
            listener(FORCE_CHANGED, self)

    @property
    def ax(self) -> float:
        return self._ax

    @ax.setter
    def ax(self, value: float) -> None:
        self._ax = float(value)
        self._changed()

    @property
    def ay(self) -> float:
        return self._ay

    @ay.setter
    def ay(self, value: float) -> None:
        self._ay = float(value)
        self._changed()

    @property
    def angle(self) -> float:
        return self._angle

    @angle.setter
    def angle(self, value: float) -> None:
        self._angle = float(value)
        self._changed()

    @property
    def module(self) -> float:
        return self._module

    @module.setter
    def module(self, value: float) -> None:
        self._module = float(value)
        self._changed()

    def to_string(self) -> str:
        return (
            "Force{name=" + as3_string(self.name) +
            ",_ax=" + as3_string(self._ax) +
            ",_ay=" + as3_string(self._ay) +
            ",_angle=" + as3_string(self._angle) +
            ",_module=" + as3_string(self._module) + "}")


class GameForces:
    """Static Force.GRAVITY/WIND objects from Force static initializer."""

    def __init__(self):
        # Force.pcode constructs GRAVITY("gravity", PI/2, 1)
        # and WIND("wind", 0, 0) with windPower initialized to 0.
        self.gravity = Force("gravity", math.pi / 2, 1.0)
        self.wind = Force("wind", 0.0, 0.0)
        self._wind_power: int = 0

    def set_wind(self, power: int) -> None:
        # AVM2 accepts int32 in Force.setWind, and dispatches change
        # through the WIND.ax setter even on equal values.
        self._wind_power = ((int(power) + 2 ** 31) % 2 ** 32) - 2 ** 31
        self.wind.ax = self._wind_power / 1000.0

    def get_wind_power(self) -> int:
        return self._wind_power


class ComponentForce(Force):
    """Exact component storage/recalc setter order in ComponentForce.pcode."""

    def __init__(self, name: str, x: float = 0.0, y: float = 0.0,
                 x_limit: float = math.nan, y_limit: float = math.nan):
        # Source constructs super(name, atan2(y,x), sqrt(x²+y²)).
        super().__init__(name, math.atan2(y, x), math.sqrt(x * x + y * y))
        self._x0 = float(x)
        self._y0 = float(y)
        self._xpos = self._ypos = self._xneg = self._yneg = 0.0
        self._xlimit = float(x_limit)
        self._ylimit = float(y_limit)

    def recalc(self) -> None:
        # In AS3, setting property ax and ay emits two FORCE_CHANGED events
        # before optional clamping can emit one or two more.
        self.ax = self._x0 + self._xpos - self._xneg
        self.ay = self._y0 + self._ypos - self._yneg
        if not math.isnan(self._xlimit):
            if self.ax < -self._xlimit:
                self.ax = -self._xlimit
            elif self.ax > self._xlimit:
                self.ax = self._xlimit
        if not math.isnan(self._ylimit):
            if self.ay < -self._ylimit:
                self.ay = -self._ylimit
            elif self.ay > self._ylimit:
                self.ay = self._ylimit

    @property
    def x_pos(self) -> float:
        return self._xpos

    @x_pos.setter
    def x_pos(self, value: float) -> None:
        self._xpos = float(value)
        self.recalc()

    @property
    def y_pos(self) -> float:
        return self._ypos

    @y_pos.setter
    def y_pos(self, value: float) -> None:
        self._ypos = float(value)
        self.recalc()

    @property
    def x_neg(self) -> float:
        return self._xneg

    @x_neg.setter
    def x_neg(self, value: float) -> None:
        self._xneg = float(value)
        self.recalc()

    @property
    def y_neg(self) -> float:
        return self._yneg

    @y_neg.setter
    def y_neg(self, value: float) -> None:
        self._yneg = float(value)
        self.recalc()
