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


def get_units_in_circle(cx: int, cy: int, radius: float,
                        units: list | None = None, inside: bool = True,
                        get_scene_units=None) -> list:
    """Physics.getUnitsInCircle: mutate supplied units in reverse order.

    An omitted list is copied from the real scene cache. Units are
    checked with the vertical edge clamp and optional inversion.
    """
    if units is None:
        if get_scene_units is None:
            raise RuntimeError("AIR Scene.cache.getUnits callback required")
        units = list(get_scene_units())
    # The recovered AVM2 decrements index BEFORE testing its nonzero
    # loop condition. It filters length-1..1 and NEVER checks index 0.
    # This looks like a source bug, but must be preserved for parity.
    for i in range(len(units) - 1, 0, -1):
        if bool(is_gobj_in_radius(units[i], cx, cy, radius, True)) != bool(inside):
            units.pop(i)
    return units


def get_game_objects_in_cone(cx: int, cy: int, radius: float,
                             angle: float, half_angle: float,
                             objects: Iterable) -> list:
    """Physics.getGameObjectsInCone: preselect radius then strict angle.

    Source compares abs(deltaAngle) against threshold and 2*pi wraps,
    avoiding a modulo that changes ±pi edge inclusion.
    """
    selected = get_game_objects_in_circle(cx, cy, radius, objects)
    output = []
    for obj in selected:
        delta = abs(math.atan2(obj.y - cy, obj.x - cx) - angle)
        if delta < half_angle or (
                delta > 2 * math.pi - half_angle
                and delta < 2 * math.pi + half_angle):
            output.append(obj)
    return output


def girder_check_game_objects_in_circle(cx: int, cy: int, radius: float,
                                        objects: list,
                                        has_ignore_tag) -> bool:
    """Original Physics.girderCheckGameObjectsInCircle, reverse scan.

    The skip-tag identity is an engine resource; caller must supply the
    real tag predicate, not infer it from GameObject class.
    """
    radius_sq = radius * radius
    for obj in reversed(objects):
        if has_ignore_tag(obj):
            continue
        is_unit = obj.phys_params.collide_type == 1
        if is_gobj_in_radius_fast(
                obj, cx, cy, radius, radius_sq, is_unit, True):
            return True
    return False


def get_ground_diff(x: int, y: int, hit_test_point,
                    max_search: int = 20) -> int:
    """Original Physics.getGroundDiff, preserving source fallback y-10."""
    ground_y = int(y)
    if hit_test_point(x, y):
        ground_y = y - 10
        for offset in range(1, max_search + 1):
            if not hit_test_point(x, y - offset):
                ground_y = y - offset
                break
    else:
        for offset in range(1, max_search + 2):
            if hit_test_point(x, y + offset):
                ground_y = y + offset - 1
                break
    return int(y - ground_y)


def get_normal_in_point(x: int, y: int, hit_test_point) -> float:
    """Physics.getNormalInPoint using two ±3px ground samples."""
    left = get_ground_diff(x - 3, y, hit_test_point)
    right = get_ground_diff(x + 3, y, hit_test_point)
    normal = math.atan2(left - right, 4)
    if normal < 0:
        normal += math.pi
    return (normal + math.pi / 2 if normal < math.pi / 2
            else normal - math.pi / 2)


def get_normal(x: int, y: int, hit_test_point,
               radius: int = 20, default_angle: float = math.pi / 2) -> float:
    """Physics.getNormal: 128 evenly spaced offsets, mean hit direction.

    The game samples int(radius*cos(i*pi/64)) etc for i=-64..63.
    """
    sx = sy = 0.0
    count = 0
    for i in range(-64, 64):
        dx = as3_int(math.cos(i * math.pi / 64) * radius)
        dy = as3_int(math.sin(i * math.pi / 64) * radius)
        if hit_test_point(x + dx, y + dy):
            sx += dx
            sy += dy
            count += 1
    return math.atan2(sy, sx) if count else default_angle


def nearest_free_point(x: int, y: int, occupied,
                       max_search: int = 100, point=None) -> bool:
    """Physics.nearestFreePoint: exact square-perimeter spiral order.

    The third argument is the original arbitrary hitTest callback;
    FALSE means free. The fifth argument receives the first free pixel.
    This preserves the pcode return-Boolean plus mutated Point contract.
    """
    if point is None:
        from avm2_hit_test_api import Point
        point = Point(0, 0)
    if not occupied(x, y):
        point.x, point.y = x, y
        return True
    max_search = max(1, int(max_search))
    for d in range(1, max_search + 1):
        for px in range(x - d, x + d):
            if not occupied(px, y - d):
                point.x, point.y = px, y - d
                return True
        for py in range(y - d, y + d):
            if not occupied(x + d, py):
                point.x, point.y = x + d, py
                return True
        for px in range(x + d, x - d, -1):
            if not occupied(px, y + d):
                point.x, point.y = px, y + d
                return True
        for py in range(y + d, y - d, -1):
            if not occupied(x - d, py):
                point.x, point.y = x - d, py
                return True
    return False

def teleport_unit(unit, x: int, y: int,
                  callback=None, make_event=None) -> None:
    """Physics.teleportUnit original opcode and event dispatch order.

    Reads old/new pooled points, writes x/y, invokes optional callback,
    zeroes velocity, synchronizes the rendered clip, dispatches movement
    event(oldPoint,newPoint), then marks stable=False. The caller supplies
    the original AIR event factory; no fake event object is silently used.
    """
    from avm2_hit_test_api import Point
    from physics_engine_core import as3_int
    if make_event is None:
        raise RuntimeError("original teleport event factory required")
    old_point = Point(as3_int(unit.x), as3_int(unit.y))
    new_point = Point(as3_int(x), as3_int(y))
    unit.x = new_point.x
    unit.y = new_point.y
    if callback is not None:
        callback()
    unit.set_speed_xy(0, 0)
    unit.set_clip_pos()
    unit.dispatch_event(make_event(old_point, new_point))
    unit.stable = False


def process_each_unit_colliding_units(model, handler, units) -> None:
    """Physics.processEachUnitCollidingUnits from original AVM2.

    Enumerates Scene.cache.getUnits in vector order, skipping the
    self model, disposed units and unstable unit physics. Only units
    within abs(xdiff)<16 and abs(ydiff)<UNIT_HEIGHT=36 qualify.
    processUnit(unit) returning true stops enumeration immediately.
    Model, handler, and unit cache are explicit original-world adapters.
    """
    for unit in units:
        other_model = unit.get_physic_model()
        if (other_model is not model
                and not unit.disposed
                and other_model.stable
                and abs(other_model.x - model.x) < 16
                and abs(other_model.y - model.y) < 36):
            if handler.process_unit(unit):
                break
