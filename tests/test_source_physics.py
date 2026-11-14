"""Source-grounded tests from scripts(2).zip physics pcode.

These tests check individual opcode translations. They do NOT establish
complete AIR-game parity; that requires recorded live event comparison.
"""
import math
import random
import unittest
from unittest.mock import patch

from bridge import Terrain
from physics_engine_core import (
    HIT_BOTTOM, HIT_LEFT, HIT_RIGHT, HIT_TOP, as3_int,
    generic_substep_count, grenade_ground_bounce,
    source_wind_acceleration, grenade_perimeter_hit,
    source_set_speed_vector, to_phys_precision,
)
import shards
from test_bridge import terrain


class ExactGrenadeOpcodeTests(unittest.TestCase):
    def test_top_contact_reflects_downward_then_applies_coefficient_to_both_axes(self):
        vx, vy = grenade_ground_bounce(8, -7, HIT_TOP, 0.5)
        self.assertEqual((vx, vy), (4, 3.5))

    def test_bottom_contact_reflects_upward(self):
        self.assertEqual(grenade_ground_bounce(-8, 7, HIT_BOTTOM, 0.5),
                         (-4, -3.5))

    def test_left_contact_reflects_to_right(self):
        self.assertEqual(grenade_ground_bounce(-8, 7, HIT_LEFT, 0.5),
                         (4, 3.5))

    def test_right_contact_reflects_to_left(self):
        self.assertEqual(grenade_ground_bounce(8, -7, HIT_RIGHT, 0.5),
                         (-4, -3.5))

    def test_simultaneous_opposite_faces_cancel_the_axis(self):
        # GrenadePhysicModel.pcode computes TOP-BOTTOM and LEFT-RIGHT
        # as signed sums. Previous port applied successive reflections.
        self.assertEqual(grenade_ground_bounce(8, -7, HIT_TOP | HIT_BOTTOM, 0.5),
                         (4, -3.5))
        self.assertEqual(grenade_ground_bounce(8, -7, HIT_LEFT | HIT_RIGHT, 0.5),
                         (4, -3.5))
        self.assertEqual(grenade_ground_bounce(8, -7, 15, 0.5),
                         (4, -3.5))

    def test_all_four_hit_sides_match_decompiled_perimeter(self):
        # This is a literal loop from GrenadePhysicModel.hitTestGround,
        # compared to the production optimized 5x5 row-mask routine.
        rng = random.Random(20261114)
        filled = {(x, y) for y in range(80) for x in range(80)
                  if rng.random() < 0.28}
        surface = Terrain.from_snapshot(
            terrain(80, 80, lambda x, y: (x, y) in filled))
        empty = Terrain.from_snapshot(
            terrain(80, 80, lambda x, y: False))
        world = shards.World(surface, empty)
        for y in range(3, 77, 3):
            for x in range(3, 77, 3):
                expected = grenade_perimeter_hit(world.solid, x, y)
                self.assertEqual(shards.shard_box_hit(world, x, y),
                                 expected, (x, y))

    def test_invalid_masks_fail(self):
        with self.assertRaises(ValueError):
            grenade_ground_bounce(1, 2, 16, 0.5)

    def test_shard_integrates_pcode_bounce_in_real_solver(self):
        surface = Terrain.from_snapshot(terrain(80, 80, lambda x, y: False))
        world = shards.World(surface, surface)
        state = shards.ShardState(35., 35., 35, 35, 8, -7, 12)
        with patch("shards.shard_box_hit",
                   return_value=shards.HIT_TOP | shards.HIT_BOTTOM):
            shards.step_shard(world, state, 1.0)
        self.assertGreater(state.dx, 0)
        self.assertLess(state.dy, 0)  # both faces cancel; dy retains negative direction


class DecompiledScalarTests(unittest.TestCase):
    def test_generic_model_rounds_launch_angle_before_cos_sin(self):
        angle = 0.123456789
        expected_angle = 0.1234568
        self.assertAlmostEqual(to_phys_precision(angle), expected_angle, places=12)
        vx, vy = source_set_speed_vector(angle, 45)
        self.assertAlmostEqual(vx, 45 * math.cos(expected_angle), places=13)
        self.assertAlmostEqual(vy, 45 * math.sin(expected_angle), places=13)
        self.assertNotEqual(vx, 45 * math.cos(angle))

    def test_negative_half_tie_uses_as3_math_round_not_python_round(self):
        self.assertEqual(to_phys_precision(-0.00000005), 0.0)
        self.assertEqual(to_phys_precision(0.00000005), 0.0000001)

    def test_force_setwind_divides_by_1000(self):
        self.assertEqual(source_wind_acceleration(-392), -0.392)
        self.assertEqual(source_wind_acceleration(250), 0.25)

    def test_generic_substep_count_uses_as3_int_conversion(self):
        self.assertEqual(generic_substep_count(3.99, -2), 3)
        self.assertEqual(generic_substep_count(-4.01, 0), 4)
        self.assertEqual(as3_int(-0.9), 0)
        self.assertEqual(as3_int(-2.7), -2)
        self.assertEqual(as3_int(2**32 + 3), 3)


if __name__ == "__main__":
    unittest.main()
