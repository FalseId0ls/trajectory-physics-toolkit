"""Source-derived primitives from the supplied Wormix AS3 physics engine.

Unlike speculative shot scoring, these helpers correspond to individual
instructions in the recovered pcode. The port is NOT yet the complete
engine; see PHYSICS_SOURCE_PORT.md for method-level coverage.

Sources:
- ru/pragmatix/wormix/physics/model/GrenadePhysicModel.pcode
  processCollision(): combines opposite contact-side directions first,
  then applies bounceCoeff to BOTH velocity components.
- ru/pragmatix/wormix/physics/Force.pcode
  setWind(): WIND.ax = wind_power / 1000.
- ru/pragmatix/wormix/physics/model/GenericPhysicModel.pcode
  nextState(): int(max(abs(dx),abs(dy))) substeps, then forces.
"""
from __future__ import annotations

import math


HIT_LEFT = 1
HIT_TOP = 2
HIT_RIGHT = 4
HIT_BOTTOM = 8


def as3_int(value: float) -> int:
    """ECMAScript ToInt32 (AVM2 int conversion) for finite values."""
    if not math.isfinite(value) or value == 0:
        return 0
    unsigned = math.trunc(value) % (1 << 32)
    return unsigned if unsigned < (1 << 31) else unsigned - (1 << 32)


def source_wind_acceleration(wind_power: int) -> float:
    """Force.setWind() uses windPower / 1000 (not SI wind)."""
    return float(wind_power) / 1000.0


def to_phys_precision(angle: float) -> float:
    """MathUtil.toPhysPrecision from the user's decompiled game.

    AVM2 Math.round(x) ties toward +infinity, so floor(x+0.5) is the
    correct translation (Python round() uses ties-to-even).
    """
    if not math.isfinite(angle):
        return float(angle)  # AVM2 Math.round(NaN/Infinity) preserves it
    if angle == 0:
        return float(angle)  # Preserve signed zero from AVM2 Number
    return math.floor(angle * 10_000_000.0 + 0.5) / 10_000_000.0


def source_set_speed_vector(angle: float, power: float) -> tuple[float, float]:
    """GenericPhysicModel.setSpeedVector rounds ANGLE before cos/sin."""
    a = to_phys_precision(angle)
    return math.cos(a) * power, math.sin(a) * power


def generic_substep_count(dx: float, dy: float) -> int:
    """Exact cast in GenericPhysicModel.nextState for finite velocities."""
    longest = max(abs(dx), abs(dy))
    return as3_int(longest)


def grenade_ground_bounce(dx: float, dy: float, hit_sides: int,
                          bounce_coeff: float) -> tuple[float, float]:
    """GrenadePhysicModel.processCollision ground branch.

    The original pcode accumulates a *single* direction for each axis:
        vy_sign = +(TOP != 0) - (BOTTOM != 0)
        vx_sign = +(LEFT != 0) - (RIGHT != 0)
    If both opposite faces are touched, the sign becomes zero and
    that axis retains its incoming direction. It does NOT process TOP,
    BOTTOM, LEFT, RIGHT as successive independent reflections.
    The bounce coefficient is applied to BOTH axes regardless of which
    faces actually collided.
    """
    if hit_sides < 0 or hit_sides > 15:
        raise ValueError("invalid grenade collision-side mask")
    if not math.isfinite(bounce_coeff) or bounce_coeff < 0:
        raise ValueError("invalid bounce coefficient")
    sx = int(bool(hit_sides & HIT_LEFT)) - int(bool(hit_sides & HIT_RIGHT))
    sy = int(bool(hit_sides & HIT_TOP)) - int(bool(hit_sides & HIT_BOTTOM))
    if sx:
        dx = math.copysign(abs(dx), sx)
    if sy:
        dy = math.copysign(abs(dy), sy)
    return dx * bounce_coeff, dy * bounce_coeff


def grenade_perimeter_hit(solid, x: int, y: int,
                          half_width: int = 2,
                          half_height: int = 2) -> int:
    """Literal reference port of GrenadePhysicModel.hitTestGround().

    Tests left and right edges for every row (inclusive), then top and
    bottom edges for every column (inclusive), setting hit-side bits.
    This slower reference implementation is for exact cross-checking
    the fast per-row bitmap algorithm used inside shards.py.
    """
    sides = 0
    for row in range(y - half_height, y + half_height + 1):
        if solid(x - half_width, row):
            sides |= HIT_LEFT
        if solid(x + half_width, row):
            sides |= HIT_RIGHT
    for col in range(x - half_width, x + half_width + 1):
        if solid(col, y - half_height):
            sides |= HIT_TOP
        if solid(col, y + half_height):
            sides |= HIT_BOTTOM
    return sides
