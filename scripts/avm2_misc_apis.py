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
from avm2_generic_api import GenericPhysicModelAPI
from avm2_phys_params import PhysParams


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
    def update_trace_points_position(
            points: list, x: int, y: int, angle: float, power: float,
            forces: list | None = None, segments: int = 10,
            samples_per_segment: int = 4) -> None:
        """Original GameObjectUtils.updateTracePointsPosition pcode.

        Per segment: velocity / samples_per_segment, update each
        existing point if non-null; then x/y advance with AVM2 int()
        coercion and sum all Force objects in REVERSE vector order.
        The original accepts zero samples-per-segment, but that
        would introduce NaN/Infinity in Number division; this pure
        source adapter requires the usable positive parameter range.
        """
        if segments < 0 or samples_per_segment < 1:
            raise ValueError("invalid trace segment count")
        vx, vy = float(power) * math.cos(angle), float(power) * math.sin(angle)
        forces = [] if forces is None else forces
        px, py = as3_int(x), as3_int(y)
        for segment in range(segments):
            step_x = vx / samples_per_segment
            step_y = vy / samples_per_segment
            for offset in range(samples_per_segment):
                item = points[offset + segment * samples_per_segment]
                if item is not None:
                    item.x = px + offset * step_x
                    item.y = py + offset * step_y
            px = as3_int(px + vx)
            py = as3_int(py + vy)
            for force in reversed(forces):
                vx += force.ax
                vy += force.ay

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


class RopeAPI(GenericPhysicModelAPI):
    """RopePhysicModel source methods and Generic inherited state."""

    def __init__(self, x: int = 0, y: int = 0,
                 params: PhysParams | None = None):
        # Rope constructor creates joints BEFORE Generic super(params),
        # then sets keepUnstable and the static MAX_LENGTH=380.
        self.joints: list[Joint] = []
        super().__init__(params if params is not None else PhysParams(0))
        self.keep_unstable = True
        self.x, self.y = as3_int(x), as3_int(y)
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

    def is_between(self, candidate: float, start: float,
                   end: float, tolerance: float) -> bool:
        """RopePhysicModel.isBetween from original AVM2 bytecode.

        When the interval is smaller than tolerance the source uses a
        2*tolerance distance check. Otherwise it samples from min(start,
        end) toward max using exactly tolerance-sized increments and
        normalizeAngle on both values, returning on the first hit.
        """
        if not math.isfinite(tolerance) or tolerance <= 0:
            raise ValueError("positive source angular tolerance required")
        if abs(end - start) < tolerance:
            return abs(candidate - end) < 2 * tolerance
        lo, hi = min(start, end), max(start, end)
        at = lo
        while at < hi:
            if abs(self.normalize_angle(at) -
                   self.normalize_angle(candidate)) < tolerance:
                return True
            at += tolerance
        return False

    def test_joint(self, joint: Joint, dx: float, dy: float,
                   scene_hit_test: Callable[[float, float], bool]) -> bool:
        """RopePhysicModel.testJoint: checks line samples before stepping.

        Source begins at the joint's exact float position, walks int(max
        (abs(joint.x-self.x), abs(joint.y-self.y))) samples with the
        rope physicParams current speed dx/dy (NOT normalized to the
        distance), and returns True on the first solid point.
        """
        count = as3_int(max(abs(joint.x - self.x), abs(joint.y - self.y)))
        px, py = float(joint.x), float(joint.y)
        for _ in range(max(0, count)):
            if scene_hit_test(px, py):
                return True
            px += dx
            py += dy
        return False

    def work(self) -> int:
        """RopePhysicModel.work exact vector projection and force order.

        Project predicted x+dx/y+dy onto current rope segment of
        fixed 'length', calculate residual velocity, add all named
        forces in insertion order, round PhysParams dx/dy/px/py and
        assign integer x/y from floor. Returns uint(max of the
        truncation-toward-zero displacements from old position).
        """
        joint = self.joints[self.last_joint]
        tx = self.x - joint.x + self.phys_params.dx
        ty = self.y - joint.y + self.phys_params.dy
        distance = math.hypot(tx, ty)
        scale = (self.length / distance if distance != 0 else
                 (math.inf if self.length > 0 else math.nan))
        nx = joint.x + tx * scale
        ny = joint.y + ty * scale
        vx = nx - self.x
        vy = ny - self.y
        for force in self.phys_params.forces.values():
            vx += force.ax
            vy += force.ay
        self.phys_params.dx = vx
        self.phys_params.dy = vy
        dx = abs(as3_int(nx - self.x))
        dy = abs(as3_int(ny - self.y))
        self.phys_params.px = nx
        self.phys_params.py = ny
        # The original assigns Math.floor() to int fields.
        self.phys_params._x = as3_int(math.floor(nx) if math.isfinite(nx) else nx)
        self.phys_params._y = as3_int(math.floor(ny) if math.isfinite(ny) else ny)
        return max(dx, dy)

    def render_rope(self, broken_line_factory=None,
                    add_to_ammo_layer=None) -> None:
        """RopePhysicModel.renderRope original BrokenLine drawing calls.

        AIR graphics resources are not fabricated. Caller supplies
        BrokenLine(width=4, color=16448250) constructor and Scene
        addElementToCertainSortingLayer(line, AMMO_LAYER).
        """
        if self.rope_line is None:
            if broken_line_factory is None or add_to_ammo_layer is None:
                raise RuntimeError("original BrokenLine factory and AIR Scene callback required")
            self.rope_line = broken_line_factory(4, 16448250)
            add_to_ammo_layer(self.rope_line)
        line = self.rope_line
        line.clear()
        joint = self.joints[0]
        line.begin_draw()
        line.move_to(joint.x, joint.y)
        for i in range(self.last_joint):
            joint = self.joints[i + 1]
            line.line_to(joint.x, joint.y)
        joint = self.joints[self.last_joint]
        angle = math.atan2(joint.y - self.y, joint.x - self.x)
        tip_x = as3_int(self.x + math.cos(angle) * 15)
        tip_y = as3_int(self.y + math.sin(angle) * 15)
        line.line_to(tip_x, tip_y)
        line.end_draw()

    def get_joints(self) -> list[Joint]:
        # Return ORIGINAL array object, not a copy.
        return self.joints
