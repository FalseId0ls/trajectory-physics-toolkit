"""Source-based Wormix Physics.pcode spatial/circle query regressions."""
from pathlib import Path
import math
import sys
import unittest
from types import SimpleNamespace as Obj

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avm2_physics_queries import (
    is_game_object_in_zone, is_game_object_in_rect_zone,
    get_game_objects_in_zone, is_point_in_circle,
    is_gobj_in_radius, is_gobj_in_radius_fast, game_object_distance)
from avm2_ammo_motion import AmmoUnitTracker


class PhysicsQueryTests(unittest.TestCase):
    def test_zone_uses_strict_edges_and_integer_half_width(self):
        left, top, right, bottom = 100, 100, 200, 200
        # Width 35 => int(17.5) = 17. Exact x=left-17 is OUTSIDE.
        outside = Obj(x=83, y=150, width=35, height=35)
        inside = Obj(x=84, y=150, width=35, height=35)
        self.assertFalse(is_game_object_in_zone(
            left, top, right, bottom, outside))
        self.assertTrue(is_game_object_in_zone(
            left, top, right, bottom, inside))
        self.assertFalse(is_game_object_in_zone(
            left, top, right, bottom,
            Obj(x=217, y=150, width=35, height=35)))
        self.assertTrue(is_game_object_in_zone(
            left, top, right, bottom,
            Obj(x=216, y=150, width=35, height=35)))

    def test_rect_zone_delegates_using_edges_not_width(self):
        rect = Obj(left=100, top=200, right=105, bottom=210)
        o = Obj(x=100, y=205, width=6, height=6)
        self.assertTrue(is_game_object_in_rect_zone(rect, o))
        self.assertFalse(is_game_object_in_rect_zone(
            rect, Obj(x=109, y=205, width=6, height=6)))

    def test_get_objects_in_zone_preserves_source_vector_order(self):
        arr = [
            Obj(x=500, y=500, width=10, height=10),
            Obj(x=102, y=105, width=10, height=10),
            Obj(x=110, y=108, width=10, height=10),
            Obj(x=10, y=10, width=10, height=10),
        ]
        self.assertEqual(get_game_objects_in_zone(
            100, 100, 120, 120, arr), arr[1:3])

    def test_point_in_circle_source_uses_separate_box_and_sq_radius(self):
        self.assertTrue(is_point_in_circle(3, 4, 0, 0, 5, 25))
        self.assertTrue(is_point_in_circle(0, 0, 0, 0, 5, 0))
        self.assertFalse(is_point_in_circle(5, 5, 0, 0, 5, 25))
        self.assertFalse(is_point_in_circle(6, 0, 0, 0, 5, 999))
        self.assertTrue(is_point_in_circle(5, 5, 0, 0, 5, 50))

    def test_circle_query_clamps_vertical_worm_body_edge(self):
        worm = Obj(x=100, y=100, width=34, height=36,
                   has_physic_model=True)
        self.assertFalse(is_gobj_in_radius(
            worm, 100, 150, 40, use_vertical_edge=False))
        self.assertTrue(is_gobj_in_radius(
            worm, 100, 150, 40, use_vertical_edge=True))
        worm.has_physic_model = False
        self.assertFalse(is_gobj_in_radius(
            worm, 100, 150, 60, use_vertical_edge=True))

    def test_fast_radius_can_include_ground_shift_after_clamping(self):
        worm = Obj(x=100, y=100, width=34, height=36,
                   ground_shift_x=20, ground_shift_y=0)
        self.assertFalse(is_gobj_in_radius_fast(
            worm, 120, 100, 5, 25, False))
        self.assertTrue(is_gobj_in_radius_fast(
            worm, 120, 100, 5, 25, False, True))
        self.assertFalse(is_gobj_in_radius_fast(
            worm, 120, 100, 5, 25, False, False))

    def test_fast_radius_matches_regular_using_r_squared_without_shift(self):
        obj = Obj(x=100, y=100)
        for cx, cy in ((100, 118), (100, 119), (120, 120), (111, 101)):
            self.assertEqual(
                is_gobj_in_radius(obj, cx, cy, 18, True),
                is_gobj_in_radius_fast(obj, cx, cy, 18, 324, True))

    def test_distance_uses_euclidean_gameobject_centers(self):
        self.assertEqual(game_object_distance(
            Obj(x=3, y=4), Obj(x=0, y=0)), 5)

    def test_ammo_hit_candidates_include_partial_body_overlap_outside_rect(self):
        # A unit centered just outside the swept AABB is STILL a broadphase
        # candidate if its collision body overlaps that zone.
        t = AmmoUnitTracker(ignore_units_on_spawn=False)
        partly = Obj(
            id="edge", x=125, y=100, width=34, height=36,
            contains=lambda x, y: abs(x - 125) < 17 and abs(y-100) < 18)
        far = Obj(
            id="far", x=160, y=100, width=34, height=36,
            contains=lambda x, y: False)
        t.prepare(100, 100, 0, 0, [partly, far])
        # Swept unit zone [83..117] (with y [82..118]); edge 125 is
        # less than right+halfwidth=134, so include.
        self.assertEqual([o.id for o in t.candidates], ["edge"])
        self.assertEqual(t.get_hits(112, 100), [partly])
        self.assertEqual(t.get_hits(112, 100), [])  # ignored until exit


if __name__ == "__main__":
    unittest.main()
