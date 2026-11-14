"""Eight AmmoPhysicModel methods sourced from original Wormix pcode.

Source: scripts(2).zip / physics/model/AmmoPhysicModel.pcode.
Ported here: constructor, stopOnCollision setter, checkEnemiesOnStart,
addToIgnored, checkAndAddToIgnored, isObjectIgnored, clear, setDefault.
Original hitTestObject requires the scene and object hierarchy; it is
supplied as a callback, not assumed equivalent to a bounding box.
Full nextState, setCollisionPretenders, processCollision remain partial.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from avm2_generic_api import GenericPhysicModelAPI
from avm2_phys_params import PhysParams


class AmmoPhysicModelAPI(GenericPhysicModelAPI):
    def __init__(self, phys_params: PhysParams,
                 hit_test_object: Callable[[Any], bool] | None = None):
        # Original constructs two empty Vector.<GameObject> BEFORE calling
        # super(params); no collision candidates are preloaded at launch.
        self.ignored_units: list[Any] | None = []
        self.collision_pretenders: list[Any] | None = []
        self.ignored_initialized = False
        self.ignore_enemies_on_spawn = True
        self.stop_on_collision_process = True
        self._hit_test_object = hit_test_object
        super().__init__(phys_params)

    @property
    def stop_on_collision(self) -> bool:
        return self.stop_on_collision_process

    @stop_on_collision.setter
    def stop_on_collision(self, value: bool) -> None:
        self.stop_on_collision_process = bool(value)

    def check_enemies_on_start(self) -> None:
        # Counterintuitive name in the original: disable ignoring units
        # at projectile spawn, allowing immediate unit contact.
        self.ignore_enemies_on_spawn = False

    def add_to_ignored(self, obj: Any) -> None:
        # Vector.push() permits duplicate references in original pcode.
        self.ignored_units.append(obj)

    def check_and_add_to_ignored(self, obj: Any) -> bool:
        # ArrayUtil callback always returns false; appends the object if
        # the inherited hitTestObject call detects a current collision.
        if self._hit_test_object is None:
            raise RuntimeError("original hitTestObject callback not supplied")
        if self._hit_test_object(obj):
            self.ignored_units.append(obj)
        return False

    def is_object_ignored(self, obj: Any) -> bool:
        # AS3 Vector.indexOf checks GameObject identity, not a database ID.
        return any(existing is obj for existing in self.ignored_units)

    def check_hit_object(self, obj: Any, hit_list: list[Any]) -> bool:
        # Original ArrayUtil callback ALWAYS returns false. When a new,
        # non-self model collides, it adds the object to BOTH outputs.
        # Equality in Vector.indexOf is reference identity for GameObject.
        if (not self.is_object_ignored(obj)
                and getattr(obj, "physic_model", None) is not self):
            if self._hit_test_object is None:
                raise RuntimeError("AIR hitTestObject callback missing")
            if self._hit_test_object(obj):
                hit_list.append(obj)
                self.ignored_units.append(obj)
        return False

    def init_ignored(self, all_units: list[Any]) -> None:
        # Calls ArrayUtil._-fD(allUnits, checkAndAddToIgnored)
        # only when ignoreEnemiesOnSpawn is true. The flags themselves
        # are set by AmmoPhysicModel.nextState (still partial).
        if self.ignore_enemies_on_spawn:
            for unit in all_units:
                self.check_and_add_to_ignored(unit)

    def hit_test_ground(self, old_x: int, old_y: int,
                        scene_hit_test) -> bool:
        """AmmoPhysicModel.hitTestGround from original AVM2.

        The decompiled method sets local3:uint = 0, tests local3 != 0,
        and therefore always takes the immediate path:
            scene.hitTestPoint(this.x, this.y).
        The apparent directional search in the unreachable alternate
        branch must not be invented as live behavior.
        """
        return bool(scene_hit_test(self.x, self.y))

    def get_hit_objects(self, hit_list: list) -> None:
        # ArrayUtil._-fD iterates the cached broadphase vector.
        # checkHitObject is the game's identity-aware callback.
        for obj in self.collision_pretenders:
            self.check_hit_object(obj, hit_list)

    def set_collision_pretenders(self, objects_by_type) -> None:
        # Original AmmoPhysicModel.setCollisionPretenders clears the
        # EXISTING Vector then makes three scoped cache queries.
        from avm2_physics_queries import get_game_objects_in_zone
        from physics_engine_core import as3_int
        self.collision_pretenders.clear()
        mask = self.phys_params.collides_with
        if mask in (16, 65552):  # COLLIDES_WITH_NOTHING/GROUND
            return
        end_x = as3_int(self.x + self.speed_x)
        end_y = as3_int(self.y + self.speed_y)
        left, right = sorted((self.x, end_x))
        top, bottom = sorted((self.y, end_y))
        candidates = []
        if self.phys_params.collides_with_unit:
            candidates += get_game_objects_in_zone(
                left - 17, top - 18, right + 17, bottom + 18,
                objects_by_type(1))  # CollideType.UNIT
        if self.phys_params.collides_with_ammo:
            candidates += get_game_objects_in_zone(
                left, top, right, bottom, objects_by_type(2))
        candidates += get_game_objects_in_zone(
            left, top, right, bottom, objects_by_type(3))
        self.collision_pretenders = candidates

    def next_state(self, get_units, objects_by_type, generic_next_state) -> None:
        # Original call order: initialize ignored units exactly once,
        # purge exited ignored objects backwards, set candidates,
        # then GenericPhysicModel.nextState.
        if not self.ignored_initialized:
            self.init_ignored(get_units())
            self.ignored_initialized = True
        for i in range(len(self.ignored_units) - 1, -1, -1):
            if not self._hit_test_object(self.ignored_units[i]):
                self.ignored_units.pop(i)
        self.set_collision_pretenders(objects_by_type)
        generic_next_state()

    def process_collision(self, other, old_x: int,
                          old_y: int, event) -> None:
        # AmmoPhysicModel.processCollision doesn't inspect other:
        # restoring the previous coordinates and optional stop are
        # conditional only on ignoresTerrain and stopObject.
        if not self.phys_params.ignores_terrain:
            self.x = old_x
            self.y = old_y
            stop_object = (event.get("stopObject", False)
                           if isinstance(event, dict) else event.stopObject)
            if self.stop_on_collision_process and stop_object:
                self.stop()

    def clear(self) -> None:
        # AmmoPhysicModel.clear() overrides Generic.clear(): both vectors
        # become null (not empty vectors).
        self.ignored_units = None
        self.collision_pretenders = None

    def set_default(self) -> None:
        # Source clears the existing vectors through splice(0, length);
        # it does not reconstruct vectors if clear() set them to null.
        self.ignored_units.clear()
        self.collision_pretenders.clear()
        self.ignored_initialized = False
        self.ignore_enemies_on_spawn = True
        self.stop_on_collision_process = True
