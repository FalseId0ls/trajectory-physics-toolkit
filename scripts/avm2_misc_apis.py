"""Pure/observer-based constructors and list functions from scripts(2).zip.

Sources:
  physics/CollideType.pcode: constructor + constants
  physics/Joint.pcode: constructor
  physics/GameObjectUtils.pcode: constructor, spliceDisposedObjects,
                                 spliceDisposedUnits
  physics/model/RopePhysicModel.pcode: normalizeAngle, clear,
    setLength, reset, totalLength, angle getter, getJoints

Opaque Scene.removeElement and render-line disposal operations are
explicitly injected; no silent simulated side effects are fabricated.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable, Any

from physics_engine_core import as3_int


def as3_uint(value: float | int) -> int:
    """AVM2 uint cast of a Number, truncated toward zero then modulo 2^32."""
    if not math.isfinite(float(value)):
        return 0
    return math.trunc(value) % (1 << 32)


class CollideType:
    NONE = 0
    UNIT = 1
    AMMO = 2
    OTHER = 3

    def __init__(self):
        # Original constructor calls Object() without other side effects.
        pass


@dataclass
class Joint:
    x: int
    y: int
    dir: int
    angle: float
    length: float
    b: bool = False

    def __post_init__(self):
        self.x, self.y, self.dir = (as3_int(self.x),
                                   as3_int(self.y), as3_int(self.dir))
        self.angle, self.length = float(self.angle), float(self.length)


class GameObjectUtils:
    def __init__(self):
        pass

    @staticmethod
    def splice_disposed_objects(objects: list | None) -> None:
        # Source loops backwards from length-1, removing NULL or disposed.
        if objects:
            for i in range(len(objects) - 1, -1, -1):
                if objects[i] is None or objects[i].disposed:
                    objects.pop(i)

    @staticmethod
    def splice_disposed_units(units: list | None) -> None:
        if units:
            for i in range(len(units) - 1, -1, -1):
                if units[i] is None or units[i].disposed:
                    units.pop(i)


class RopeAPI:
    """Subset of RopePhysicModel methods that do not run the rope solver."""

    def __init__(self, x: int = 0, y: int = 0):
        self.x, self.y = as3_int(x), as3_int(y)
        self.joints: list[Joint] = []
        self.last_joint = 0
        self.length = 0
        self.max_length = 380
        self.delta_length = 0
        self.rope_line = None

    @staticmethod
    def normalize_angle(angle: float) -> float:
        # Decompiled normalizeAngle performs only ONE ±2π correction.
        # Repeated modulo normalization is not its behavior.
        if angle < -math.pi:
            return angle + 2 * math.pi
        if angle > math.pi:
            return angle - 2 * math.pi
        return angle

    def clear(self, remove_element: Callable[[Any], None] | None = None) -> None:
        if self.rope_line is not None:
            if remove_element is None:
                raise RuntimeError("AIR Scene.removeElement callback required")
            remove_element(self.rope_line)
            self.rope_line.dispose()
            self.rope_line = None
        self.delta_length = 0
        self.joints = []
        self.last_joint = 0

    def set_length(self, length: float) -> None:
        # maxLength is private uint in pcode, so Number assignment casts uint.
        self.max_length = as3_uint(length)

    def reset(self, point: Any) -> None:
        # Original reset uses Joint(point.x, point.y, 0, 0, 0).
        self.joints = [Joint(point.x, point.y, 0, 0.0, 0.0)]
        self.last_joint = 0
        self.length = as3_uint(math.hypot(self.x - point.x,
                                          self.y - point.y))

    def total_length(self) -> float:
        # Source sums base 'length' and joints[1..lastJoint].length.
        length = float(self.length)
        if self.last_joint:
            for i in range(1, self.last_joint + 1):
                length += self.joints[i].length
        return length

    @property
    def angle(self) -> float:
        joint = self.joints[self.last_joint]
        return math.atan2(self.y - joint.y, self.x - joint.x)

    def get_joints(self) -> list[Joint]:
        # Return ORIGINAL array object, not a copy.
        return self.joints
