"""Pass-IV decompiled pcode tests: constructors, disposal, rope, raycasts.

Source: user scripts(2).zip verified against /physics/*.pcode bytecode.
These verify Python translations, not full AIR world execution.
"""
from pathlib import Path
import math
import sys
import unittest
from types import SimpleNamespace as Obj

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from avm2_misc_apis import (
    CollideType, Joint, GameObjectUtils, RopeAPI)
from avm2_hit_test_api import HitTestAPI, Point


class ConstructorAndListsTests(unittest.TestCase):
    def test_collide_type_constructor_and_engine_tag_constants(self):
        self.assertIsNotNone(CollideType())
        self.assertEqual([CollideType.NONE, CollideType.UNIT,
                          CollideType.AMMO, CollideType.OTHER],
                         [0, 1, 2, 3])

    def test_joint_constructor_field_order_default_b(self):
        j = Joint(12, -8, 3, math.pi / 2, 16.5)
        self.assertEqual((j.x, j.y, j.dir, j.angle, j.length, j.b),
                         (12, -8, 3, math.pi / 2, 16.5, False))
        self.assertEqual(Joint((1 << 32) + 7, 2, -1, 0, 5).x, 7)

    def test_disposal_utility_constructor_and_backward_splice(self):
        helper = GameObjectUtils()
        live1 = Obj(disposed=False)
        dead1 = Obj(disposed=True)
        dead2 = Obj(disposed=True)
        live2 = Obj(disposed=False)
        vector = [dead1, live1, None, dead2, live2]
        helper.splice_disposed_objects(vector)
        self.assertEqual(vector, [live1, live2])
        self.assertIs(vector[0], live1)
        helper.splice_disposed_objects(None)
        helper.splice_disposed_objects([])

    def test_unit_disposal_and_object_disposal_use_same_reverse_logic(self):
        vector = [None, Obj(disposed=True), Obj(disposed=False),
                  Obj(disposed=True), None]
        live = vector[2]
        GameObjectUtils.splice_disposed_units(vector)
        self.assertEqual(vector, [live])


class RopeSourceMethodsTests(unittest.TestCase):
    def test_normalize_angle_corrects_at_most_one_turn(self):
        self.assertAlmostEqual(
            RopeAPI.normalize_angle(-math.pi - 0.3), math.pi - 0.3)
        self.assertAlmostEqual(
            RopeAPI.normalize_angle(math.pi + 0.3), -math.pi + 0.3)
        self.assertAlmostEqual(RopeAPI.normalize_angle(5 * math.pi),
                               3 * math.pi)
        self.assertEqual(RopeAPI.normalize_angle(math.pi), math.pi)
        self.assertEqual(RopeAPI.normalize_angle(-math.pi), -math.pi)

    def test_set_length_uses_uint32_conversion(self):
        r = RopeAPI()
        self.assertEqual(r.max_length, 380)
        r.set_length(27.9)
        self.assertEqual(r.max_length, 27)
        r.set_length(-1)
        self.assertEqual(r.max_length, 4294967295)

    def test_reset_constructs_single_joint_and_uint_rope_length(self):
        r = RopeAPI(x=100, y=100)
        r.reset(Obj(x=97, y=96))
        self.assertEqual((r.last_joint, r.length), (0, 5))
        self.assertEqual(len(r.joints), 1)
        j = r.joints[0]
        self.assertEqual((j.x, j.y, j.dir, j.angle, j.length),
                         (97, 96, 0, 0, 0))

    def test_total_length_adds_joints_1_to_last_joint(self):
        r = RopeAPI()
        r.length = 12
        r.joints = [Joint(0, 0, 0, 0, 99),
                    Joint(1, 1, 0, 0, 4.5),
                    Joint(2, 2, 0, 0, 5.5)]
        r.last_joint = 0
        self.assertEqual(r.total_length(), 12)
        r.last_joint = 2
        self.assertEqual(r.total_length(), 22)

    def test_angle_uses_last_joint_to_current_pos_vector(self):
        r = RopeAPI(x=10, y=20)
        r.joints = [Joint(10, 10, 0, 0, 0)]
        self.assertAlmostEqual(r.angle, math.pi / 2)
        r.x = 0
        self.assertAlmostEqual(r.angle, math.atan2(10, -10))

    def test_get_joints_returns_actual_internal_array_not_copy(self):
        r = RopeAPI()
        r.reset(Obj(x=0, y=0))
        self.assertIs(r.get_joints(), r.joints)
        r.get_joints().append(Joint(1, 1, 0, 0, 3))
        self.assertEqual(len(r.joints), 2)

    def test_clear_removes_and_disposes_rope_line_then_resets_state(self):
        events = []
        class Line:
            def dispose(self):
                events.append("dispose")
        r = RopeAPI()
        r.rope_line = line = Line()
        r.delta_length = 10
        r.joints = [Joint(1, 2, 0, 0, 3)]
        r.last_joint = 1
        r.clear(lambda obj: events.append("remove") if obj is line else None)
        self.assertEqual(events, ["remove", "dispose"])
        self.assertIsNone(r.rope_line)
        self.assertEqual((r.delta_length, r.joints, r.last_joint), (0, [], 0))
        r.clear()

    def test_clear_requires_real_scene_remove_callback_when_line_exists(self):
        r = RopeAPI()
        r.rope_line = Obj(dispose=lambda: None)
        with self.assertRaisesRegex(RuntimeError, "Scene.removeElement"):
            r.clear()


class HitTestSourceMethodsTests(unittest.TestCase):
    def test_point_dispatches_to_original_scene_permanent_or_current(self):
        calls = []
        def current(x, y):
            calls.append(("current", x, y))
            return x == 3
        def permanent(x, y):
            calls.append(("permanent", x, y))
            return y == 4
        hit = HitTestAPI(current, permanent)
        self.assertIsInstance(hit, HitTestAPI)
        self.assertTrue(hit.point(3, 4))
        self.assertTrue(hit.point(2, 4, permanent=True))
        self.assertEqual(calls, [("current", 3, 4),
                                 ("permanent", 2, 4)])

    def test_unit_delegates_to_unported_gameobject_with_half_height_18(self):
        calls = []
        hit = HitTestAPI(lambda *_: False, lambda *_: False,
                         lambda x, y, extent, perm: (
                             calls.append((x, y, extent, perm)) or True))
        self.assertTrue(hit.unit(100, -20, True))
        self.assertEqual(calls, [(100, -20, 18, True)])
        # HitTest.gameObject is now ported, so unit() can delegate to
        # real source-defined pixel geometry without a test stub.
        source_hit = HitTestAPI(
            lambda x, y: (x, y) == (0, 0), lambda *_: False)
        self.assertTrue(source_hit.unit(0, 0))
        self.assertFalse(source_hit.unit(50, 50))

    def test_cast_ray_detects_first_occupied_pixel_after_step(self):
        hit = HitTestAPI(lambda x, y: x >= 4, lambda *_: False)
        self.assertEqual(hit.cast_ray(0, 0, 10, 0), Point(4, 0))
        self.assertIsNone(hit.cast_ray(0, 0, 3, 0))

    def test_cast_ray_uses_truncation_toward_zero_for_negative_coords(self):
        positions = []
        hit = HitTestAPI(lambda x, y: positions.append((x, y)) or False,
                         lambda *_: False)
        self.assertIsNone(hit.cast_ray(0, 0, -4, -2))
        self.assertEqual(positions, [(-1, 0), (-2, -1), (-3, -1), (-4, -2)])

    def test_cast_ray_vec_truncates_length_times_cos_sin_before_cast_ray(self):
        hits = []
        hit = HitTestAPI(lambda x, y: hits.append((x, y)) or (x == 5),
                         lambda *_: False)
        self.assertEqual(hit.cast_ray_vec(0, 0, 0.0, 9), Point(5, 0))
        self.assertTrue(all(y == 0 for _, y in hits))
        self.assertIsNone(hit.cast_ray(0, 0, 0, 0))

    def test_cast_ray_stops_after_abs_longest_axis_not_diagonal_norm(self):
        calls = []
        hit = HitTestAPI(lambda x, y: calls.append((x, y)) or False,
                         lambda *_: False)
        hit.cast_ray(0, 0, 3, 5)
        self.assertEqual(len(calls), 5)
        self.assertEqual(calls[-1], (3, 5))


if __name__ == "__main__":
    unittest.main()
