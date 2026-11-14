"""Original Wormix Physics.pcode spatial query methods.

Source: scripts/ru/pragmatix/wormix/physics/Physics.pcode
Methods: isGameObjectInZone, isGameObjectInRectZone,
getGameObjectsInZone, isPointInCircle (private method 1026),
isGobjInRadius, isGobjInRadiusFast, distance.

These are pure query operations on caller-supplied object coordinates.
Full GameObject.cache and event loop remain independent dependencies.
"""
from __future__ import annotations

import math
from collections.abc import Iterable

from physics_engine_core import as3_int


def is_game_object_in_zone(left: int, top: int, right: int, bottom: int,
                           obj) -> bool:
    """Physics.isGameObjectInZone uses strict bounds and truncates halfsize."""
    half_w = as3_int(obj.width * .5)
    half_h = as3_int(obj.height * .5)
    return (obj.x > left - half_w and obj.x < right + half_w
            and obj.y > top - half_h and obj.y < bottom + half_h)


def is_game_object_in_rect_zone(rect, obj) -> bool:
    """Physics.isGameObjectInRectZone delegates to isGameObjectInZone."""
    return is_game_object_in_zone(
        rect.left, rect.top, rect.right, rect.bottom, obj)


def get_game_objects_in_zone(left: int, top: int, right: int, bottom: int,
                             objects: Iterable) -> list:
    """Physics.getGameObjectsInZone keeps source-order matching objects."""
    return [obj for obj in objects
            if is_game_object_in_zone(left, top, right, bottom, obj)]


def is_point_in_circle(x: int, y: int, cx: int, cy: int,
                       radius: float, radius_sq: float) -> bool:
    """Exact Physics private 1026 isPointInCircle, including early box test."""
    dx = as3_int(x - cx)
    dy = as3_int(y - cy)
    if abs(dx) > radius or abs(dy) > radius:
        return False
    return radius_sq >= dx * dx + dy * dy


def is_gobj_in_radius(obj, cx: int, cy: int, radius: float,
                      use_vertical_edge: bool,
                      half_unit_height: int = 18) -> bool:
    """Physics.isGobjInRadius (requires a game physics model)."""
    if not getattr(obj, "has_physic_model", True):
        return False
    x = as3_int(obj.x)
    y = as3_int(obj.y)
    if use_vertical_edge:
        if cy > obj.y + half_unit_height:
            y = as3_int(obj.y + half_unit_height)
        elif cy < obj.y - half_unit_height:
            y = as3_int(obj.y - half_unit_height)
    return is_point_in_circle(x, y, cx, cy, radius, radius * radius)


def is_gobj_in_radius_fast(obj, cx: int, cy: int,
                           radius: float, radius_sq: float,
                           use_vertical_edge: bool,
                           include_ground_shift: bool = False,
                           half_unit_height: int = 18) -> bool:
    """Physics.isGobjInRadiusFast with optional ground-shift test.

    GroundShift is tested at (x + shiftX, [possibly edge-clamped y]
    + shiftY). The source ORs the base-point hit with shifted-point hit.
    """
    if not getattr(obj, "has_physic_model", True):
        return False
    x = as3_int(obj.x)
    y = as3_int(obj.y)
    if use_vertical_edge:
        if cy > obj.y + half_unit_height:
            y = as3_int(obj.y + half_unit_height)
        elif cy < obj.y - half_unit_height:
            y = as3_int(obj.y - half_unit_height)
    original = is_point_in_circle(x, y, cx, cy, radius, radius_sq)
    if not include_ground_shift:
        return original
    shifted = is_point_in_circle(
        as3_int(x + getattr(obj, "ground_shift_x", 0)),
        as3_int(y + getattr(obj, "ground_shift_y", 0)),
        cx, cy, radius, radius_sq)
    return original or shifted


def game_object_distance(a, b) -> float:
    """Physics.distance delegates to Math2.distance(dx, dy)."""
    return math.hypot(a.x - b.x, a.y - b.y)


class PhysicsAPI:
    def __init__(self):
        # Decompiled public Physics() only calls Object.constructor.
        pass


def nearest_object_to_point(x: int, y: int, objects: Iterable,
                            max_distance: int = -1,
                            exclude=None):
    """Physics.nearestObjectToPoint: reverse index order and strictly <."""
    best, best_squared = None, float.fromhex("0x1.fffffffffffffp+1023")
    for obj in reversed(list(objects)):
        if obj is None or obj.disposed or obj is exclude:
            continue
        dx = as3_int(obj.x - x)
        dy = as3_int(obj.y - y)
        squared = float(dx * dx + dy * dy)
        if squared < best_squared:
            best, best_squared = obj, squared
    if max_distance > 0 and best_squared > max_distance * max_distance:
        return None
    return best


def nearest_object(source, objects: Iterable, max_distance: int = -1):
    """Physics.nearestObject delegates to nearestObjectToPoint, excluding self."""
    return nearest_object_to_point(
        source.x, source.y, objects, max_distance, source)


def get_game_objects_in_circle(cx: int, cy: int, radius: float,
                               objects: Iterable, inside: bool = True) -> list:
    """Physics.getGameObjectsInCircle selects normal or inverted radius hits.

    Unit objects use their vertical half-height for radius checking.
    Other object types use their center point.
    """
    out = []
    for obj in objects:
        unit = obj.phys_params.collide_type == 1  # CollideType.UNIT
        collided = is_gobj_in_radius(obj, cx, cy, radius, unit)
        if bool(collided) == bool(inside):
            out.append(obj)
    return out


def is_game_objects_in_circle(cx: int, cy: int, radius: float,
                              objects: Iterable, inside: bool = True,
                              include_ground_shift: bool = False) -> bool:
    """Physics.isGameObjectsInCircle short-circuits on first matching item."""
    radius_sq = radius * radius
    for obj in objects:
        unit = obj.phys_params.collide_type == 1
        collided = is_gobj_in_radius_fast(
            obj, cx, cy, radius, radius_sq, unit, include_ground_shift)
        if bool(collided) == bool(inside):
            return True
    return False
