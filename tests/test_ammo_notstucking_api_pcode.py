"""Source tests for 8 AmmoPhysicModel members and 4 NotStucking accessors."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from avm2_phys_params import PhysParams
from avm2_ammo_api import AmmoPhysicModelAPI
from avm2_notstucking_props import NotStuckingProperties


class AmmoSourceMethodsTests(unittest.TestCase):
    def setUp(self):
        self.params = PhysParams(0)
        self.active = set()
        self.model = AmmoPhysicModelAPI(
            self.params, hit_test_object=lambda obj: id(obj) in self.active)

    def test_constructor_allocates_two_empty_vectors_before_parent(self):
        self.assertEqual(self.model.ignored_units, [])
        self.assertEqual(self.model.collision_pretenders, [])
        self.assertIs(self.model.phys_params, self.params)
        self.assertFalse(self.model.ignored_initialized)
        self.assertTrue(self.model.ignore_enemies_on_spawn)
        self.assertTrue(self.model.stop_on_collision)

    def test_stop_on_collision_setter_and_check_enemies_on_start(self):
        self.model.stop_on_collision = False
        self.model.check_enemies_on_start()
        self.assertFalse(self.model.stop_on_collision_process)
        self.assertFalse(self.model.ignore_enemies_on_spawn)

    def test_add_to_ignored_preserves_duplicate_identity_not_id(self):
        first = object()
        same_database_id_but_different_instance = object()
        self.model.add_to_ignored(first)
        self.model.add_to_ignored(first)
        self.assertEqual(len(self.model.ignored_units), 2)
        self.assertIs(self.model.ignored_units[1], first)
        self.assertTrue(self.model.is_object_ignored(first))
        self.assertFalse(self.model.is_object_ignored(
            same_database_id_but_different_instance))

    def test_check_and_add_to_ignored_only_appends_if_hit_but_returns_false(self):
        good, far = object(), object()
        self.active.add(id(good))
        self.assertIs(self.model.check_and_add_to_ignored(good), False)
        self.assertIs(self.model.check_and_add_to_ignored(far), False)
        self.assertEqual(self.model.ignored_units, [good])
        self.assertTrue(self.model.is_object_ignored(good))
        self.assertFalse(self.model.is_object_ignored(far))

    def test_hit_callback_dependency_is_not_faked_as_collision(self):
        no_scene = AmmoPhysicModelAPI(self.params)
        with self.assertRaisesRegex(RuntimeError, "hitTestObject"):
            no_scene.check_and_add_to_ignored(object())

    def test_clear_nulls_both_vectors_without_resetting_boolean_flags(self):
        o = object()
        self.model.add_to_ignored(o)
        self.model.collision_pretenders.append(o)
        self.model.check_enemies_on_start()
        self.model.stop_on_collision = False
        self.model.clear()
        self.assertIsNone(self.model.ignored_units)
        self.assertIsNone(self.model.collision_pretenders)
        self.assertFalse(self.model.ignore_enemies_on_spawn)
        self.assertFalse(self.model.stop_on_collision_process)

    def test_set_default_splices_existing_vectors_and_restores_flags(self):
        ignored, collision = [object()], [object()]
        self.model.ignored_units.extend(ignored)
        self.model.collision_pretenders.extend(collision)
        old_ignored, old_collision = self.model.ignored_units, self.model.collision_pretenders
        self.model.ignored_initialized = True
        self.model.check_enemies_on_start()
        self.model.stop_on_collision = False
        self.model.set_default()
        self.assertIs(self.model.ignored_units, old_ignored)
        self.assertIs(self.model.collision_pretenders, old_collision)
        self.assertEqual(self.model.ignored_units, [])
        self.assertEqual(self.model.collision_pretenders, [])
        self.assertFalse(self.model.ignored_initialized)
        self.assertTrue(self.model.ignore_enemies_on_spawn)
        self.assertTrue(self.model.stop_on_collision_process)

    def test_set_default_after_clear_does_not_hide_original_null_vector_error(self):
        self.model.clear()
        with self.assertRaises(AttributeError):
            self.model.set_default()


class NotStuckingSourcePropertiesTests(unittest.TestCase):
    def test_default_private_int_values_from_constructor(self):
        p = NotStuckingProperties()
        self.assertEqual((p.radius, p.move_limit), (10, 10))

    def test_radius_getter_and_setter_truncate_to_actionscript_int32(self):
        p = NotStuckingProperties()
        p.radius = 42
        self.assertEqual(p.radius, 42)
        p.radius = (1 << 32) + 12
        self.assertEqual(p.radius, 12)
        p.radius = -9
        self.assertEqual(p.radius, -9)

    def test_move_limit_getter_and_setter_are_independent_from_radius(self):
        p = NotStuckingProperties(radius=12, move_limit=91)
        p.move_limit = -3
        self.assertEqual((p.radius, p.move_limit), (12, -3))
        p.radius = 20
        self.assertEqual(p.move_limit, -3)


if __name__ == "__main__":
    unittest.main()
