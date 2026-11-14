"""Pass-IV Generic, Ammo, Grenade and Physics source-method regressions.

These are source-based bytecode behavior tests. They do not certify
frame-perfect gameplay parity or the external AIR Scene implementations.
"""
from pathlib import Path
import math
import sys
import unittest
from types import SimpleNamespace as Obj

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from avm2_generic_api import GenericPhysicModelAPI
from avm2_ammo_api import AmmoPhysicModelAPI
from avm2_grenade_events import GrenadeEventsAPI
from avm2_phys_params import (
    PhysParams, COLLIDES_WITH_UNIT, COLLIDES_WITH_NOTHING)
from avm2_physics_queries import (
    PhysicsAPI, nearest_object, nearest_object_to_point,
    get_game_objects_in_circle, is_game_objects_in_circle)


class GenericHitAPITests(unittest.TestCase):
    def test_sink_level_uses_scene_height_minus_water_when_sinkable(self):
        params = PhysParams(0)
        m = GenericPhysicModelAPI(params)
        self.assertEqual(m.get_sink_level(1400, 1200), 1400)
        params.sinkable = True
        self.assertEqual(m.get_sink_level(1400, 1200), 200)
        self.assertEqual(m.get_sink_level(200, 250), -50)

    def test_hit_test_object_strict_half_extents_and_disposal(self):
        params = PhysParams(0)
        m = GenericPhysicModelAPI(params)
        m.x, m.y = 100, 100
        obj = Obj(x=116, y=100, width=34, height=36, disposed=False)
        self.assertTrue(m.hit_test_object(obj))
        obj.x = 117
        self.assertFalse(m.hit_test_object(obj))
        obj.x, obj.y = 100, 118
        self.assertFalse(m.hit_test_object(obj))
        obj.y, obj.disposed = 100, True
        self.assertFalse(m.hit_test_object(obj))

    def test_get_hit_objects_requires_unit_flag_and_skips_self_model(self):
        p = PhysParams(0)
        m = GenericPhysicModelAPI(p)
        m.x = m.y = 100
        self_unit = Obj(x=100, y=100, width=34, height=36,
                        disposed=False, physic_model=m)
        other = Obj(x=100, y=100, width=34, height=36,
                    disposed=False, physic_model=object())
        misses = Obj(x=400, y=100, width=34, height=36,
                     disposed=False, physic_model=object())
        hits = []
        m.get_hit_objects(hits, [self_unit, other, misses])
        self.assertEqual(hits, [])
        p.collides_with = COLLIDES_WITH_UNIT
        m.get_hit_objects(hits, [self_unit, other, misses])
        self.assertEqual(hits, [other])


class AmmoIgnoredSourceTests(unittest.TestCase):
    def test_check_hit_object_only_appends_nonignored_nonself_collision(self):
        p = PhysParams(0)
        candidates = set()
        m = AmmoPhysicModelAPI(
            p, hit_test_object=lambda u: id(u) in candidates)
        enemy = Obj(physic_model=object())
        own = Obj(physic_model=m)
        far = Obj(physic_model=object())
        candidates.add(id(enemy))
        candidates.add(id(own))
        out = []
        self.assertIs(m.check_hit_object(enemy, out), False)
        self.assertEqual(out, [enemy])
        self.assertTrue(m.is_object_ignored(enemy))
        m.check_hit_object(enemy, out)
        m.check_hit_object(own, out)
        m.check_hit_object(far, out)
        self.assertEqual(out, [enemy])

    def test_init_ignored_respects_spawn_ignore_flag(self):
        p = PhysParams(0)
        u1, u2 = Obj(), Obj()
        m = AmmoPhysicModelAPI(p, hit_test_object=lambda u: u is u1)
        m.init_ignored([u1, u2])
        self.assertEqual(m.ignored_units, [u1])
        m.set_default()
        m.check_enemies_on_start()
        m.init_ignored([u1, u2])
        self.assertEqual(m.ignored_units, [])

    def test_check_hit_object_requires_external_original_hit_function(self):
        m = AmmoPhysicModelAPI(PhysParams(0))
        with self.assertRaisesRegex(RuntimeError, "hitTestObject"):
            m.check_hit_object(Obj(physic_model=object()), [])


class GrenadeStabilitySourceTests(unittest.TestCase):
    def test_lifetime_zero_disables_expiry_and_positive_strict_threshold(self):
        g = GrenadeEventsAPI(PhysParams(0), init_frame=12, lifetime_frames=0)
        self.assertFalse(g.life_time_expired(100000))
        g.life_time = 3
        self.assertFalse(g.life_time_expired(15))
        self.assertTrue(g.life_time_expired(16))

    def test_stability_requires_bottom_contact_and_both_speed_bounds(self):
        g = GrenadeEventsAPI(PhysParams(0), 0, 0)
        g.hit_side = 8
        g.set_speed_xy(0.1, 1.0)
        self.assertTrue(g.stability_check(1))
        self.assertTrue(g.stable)
        g2 = GrenadeEventsAPI(PhysParams(0), 0, 0)
        g2.hit_side = 2
        g2.set_speed_xy(.1, 1)
        self.assertFalse(g2.stability_check(1))
        g3 = GrenadeEventsAPI(PhysParams(0), 0, 0)
        g3.hit_side = 8
        g3.set_speed_xy(.21, 0)
        self.assertFalse(g3.stability_check(1))

    def test_stabilize_keep_unstable_stops_instead_of_marking_stable(self):
        g = GrenadeEventsAPI(PhysParams(0), 0, 0)
        events = []
        g.add_listener(lambda kind, _: events.append(kind))
        g.keep_unstable = True
        g.set_speed_xy(4, -1)
        g.stabilize()
        self.assertEqual((g.speed_x, g.speed_y), (0, 0))
        self.assertTrue(g.is_stoped)
        self.assertFalse(g.stable)
        self.assertEqual(events[-1], "stop_moving")

    def test_stabilize_non_keep_unstable_sets_stable_then_dispatches_event(self):
        g = GrenadeEventsAPI(PhysParams(0), 0, 0)
        events = []
        g.add_listener(lambda kind, _: events.append(kind))
        g.stabilize()
        self.assertTrue(g.stable)
        self.assertEqual(events, ["stable", "stable"])

    def test_stability_can_expire_without_terrain_contact(self):
        g = GrenadeEventsAPI(PhysParams(0), 10, 2)
        g.hit_side = 0
        g.set_speed_xy(45, 20)
        self.assertFalse(g.stability_check(12))
        self.assertTrue(g.stability_check(13))


class PhysicsCircleAndNearestSourceTests(unittest.TestCase):
    def _obj(self, x, y, kind=1, disposed=False, shift=(0, 0)):
        return Obj(x=x, y=y, disposed=disposed,
                   phys_params=Obj(collide_type=kind),
                   has_physic_model=True,
                   ground_shift_x=shift[0],
                   ground_shift_y=shift[1])

    def test_physics_constructor_only_calls_object_super(self):
        self.assertIsInstance(PhysicsAPI(), PhysicsAPI)

    def test_nearest_object_to_point_uses_distance_squared_and_skips_disposed(self):
        x = self._obj(2, 0)
        y = self._obj(8, 0)
        deleted = self._obj(0, 0, disposed=True)
        self.assertIs(nearest_object_to_point(
            0, 0, [x, deleted, y]), x)
        self.assertIsNone(nearest_object_to_point(0, 0, [x], 1))

    def test_nearest_distance_tie_uses_reverse_scan_order(self):
        left = self._obj(-2, 0)
        right = self._obj(2, 0)
        self.assertIs(nearest_object_to_point(0, 0, [left, right]), right)

    def test_nearest_object_excludes_source_instance(self):
        source = self._obj(0, 0)
        closer = self._obj(2, 0)
        farther = self._obj(5, 0)
        self.assertIs(nearest_object(source, [source, farther, closer]),
                      closer)

    def test_get_game_objects_in_circle_can_select_inside_and_outside(self):
        center = self._obj(100, 100)
        near = self._obj(100, 121)
        far = self._obj(200, 100)
        # Unit kind uses a half-height of 18. When the requested
        # center is above the worm, y121 clamps to y103 (121-18),
        # so it IS within radius 8 despite the center being 21px away.
        objs = [center, near, far]
        self.assertEqual(get_game_objects_in_circle(
            100, 100, 8, objs), [center, near])
        self.assertEqual(get_game_objects_in_circle(
            100, 100, 8, objs, inside=False), [far])
        self.assertEqual(get_game_objects_in_circle(
            100, 100, 18, objs), [center, near])

    def test_is_game_objects_in_circle_matches_first_fast_hit_and_ground_shift(self):
        shifted = self._obj(130, 100, kind=2, shift=(-30, 0))
        self.assertFalse(is_game_objects_in_circle(
            100, 100, 10, [shifted]))
        self.assertTrue(is_game_objects_in_circle(
            100, 100, 10, [shifted], include_ground_shift=True))
        self.assertTrue(is_game_objects_in_circle(
            100, 100, 10, [shifted], inside=False))
        self.assertFalse(is_game_objects_in_circle(
            100, 100, 10, [], inside=False))


if __name__ == "__main__":
    unittest.main()
