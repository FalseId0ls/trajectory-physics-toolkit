"""Target-centered ROI and shard-result diagnostics regressions."""
import math
import unittest
from unittest.mock import patch

from test_bridge import terrain, worm
from bridge import Impact, Terrain, Worm, simulate
from drown_solver import Crater, analyze_drown, clear_fall, shard_assisted_result
import shards


class RegionTests(unittest.TestCase):
    def setUp(self):
        self.data = terrain(128, 100, lambda x, y: x == 50 and y == 60)
        self.data["roi"] = dict(left=32, right=95, top=20, bottom=90)
        self.ground = Terrain.from_snapshot(self.data)

    def test_unknown_pixels_are_not_clear_ground(self):
        self.assertTrue(self.ground.covered(50, 60))
        self.assertFalse(self.ground.covered(31, 60))
        self.assertFalse(self.ground.covered(50, 19))
        self.assertFalse(self.ground.covered(50, 90, margin=18))
        self.assertTrue(self.ground.solid(50, 60))
        self.assertTrue(self.ground.solid(31, 60))
        self.assertTrue(self.ground.solid(50, 19))
        self.assertFalse(self.ground.solid(45, 60))

    def test_circle_rejects_unscanned_corners_inside_bounding_rectangle(self):
        data = dict(self.data)
        data["roi"] = dict(left=32, right=95, top=20, bottom=90,
                           cx=64, cy=55, radius=30)
        clipped = Terrain.from_snapshot(data)
        self.assertTrue(clipped.covered(64, 55))
        self.assertTrue(clipped.covered(64, 84))
        self.assertFalse(clipped.covered(64, 85, margin=1))
        self.assertFalse(clipped.covered(32, 20))
        self.assertTrue(clipped.solid(32, 20))  # not falsely treated as empty
        world = shards.World(clipped, clipped)
        self.assertFalse(world.covered(32, 20))
        self.assertTrue(world.solid(32, 20))

    def test_legacy_complete_snapshot_still_supports_full_map(self):
        t = Terrain.from_snapshot(terrain(128, 100, lambda x, y: False))
        self.assertIsNone(t.roi)
        self.assertTrue(t.covered(0, 0))
        self.assertFalse(t.solid(0, 0))

    def test_projectile_from_outside_region_is_not_simulated(self):
        shooter = Worm("s", 12, 50, 34, 36, 100, False)
        self.assertIsNone(simulate(self.ground, shooter, [shooter], 0, 45, 1, 0))

    def test_crater_and_fall_cannot_assume_unknown_is_clear(self):
        empty = Terrain.from_snapshot({**self.data, "data": terrain(128, 100, lambda x, y: False)["data"]})
        crater = Crater(self.ground, empty, 50, 60, 30)
        self.assertFalse(crater.row_clear(15, 40, 60))
        self.assertFalse(crater.row_clear(60, 30, 60))
        outside_worm = Worm("e", 20, 50, 34, 36, 100, True)
        self.assertIsNone(clear_fall(crater, outside_worm, [outside_worm], 1))

    def test_distant_shooter_is_reported_as_unscannable(self):
        from test_drown import drowning_snapshot
        snapshot = drowning_snapshot()
        # Shooter x=100, enemy x=400. A region around the enemy does not
        # cover the flight origin, so the bridge must not guess.
        snapshot["terrain"]["roi"] = dict(left=280, right=520, top=0, bottom=299)
        result = analyze_drown(snapshot)
        self.assertEqual(result["status"], "unsupported")
        self.assertIn("Shooter is outside", result["message"])

    def test_2800_map_uses_exact_420px_target_radius(self):
        width, height, target_x, target_y, radius = 2800, 1400, 1488, 1180, 420
        left = max(0, target_x - radius) & ~7
        right = min(width - 1, (target_x + radius) | 7)
        top = max(0, target_y - radius)
        bottom = min(height - 1, target_y + radius)
        self.assertEqual((left, top, right, bottom), (1064, 760, 1911, 1399))
        self.assertEqual((right - left + 1) * (bottom - top + 1), 542720)

    def test_shards_do_not_continue_after_leaving_scan(self):
        empty = Terrain.from_snapshot({**self.data, "data": terrain(128, 100, lambda x, y: False)["data"]})
        world = shards.World(empty, empty)
        self.assertTrue(world.solid(20, 60))
        particle = shards.ShardState(33.0, 50.0, 33, 50, -10.0, 0.0, fuse=30)
        shards.step_shard(world, particle, 1)
        self.assertFalse(particle.live)


class ShardExplanationTests(unittest.TestCase):
    def setUp(self):
        data = terrain(900, 300, lambda x, y: False)
        self.t = Terrain.from_snapshot(data)
        self.worms = [Worm("ally", 200, 180, 34, 36, 593, False),
                      Worm("enemy", 186, 180, 34, 36, 593, True)]
        self.candidates = [(Impact(200, 190, None, 12, 7), 0.0,
                            [[200, 150], [200, 190]], self.worms[1], 20, 45)]

    def run_case(self, enemy, ally):
        with patch("shards.sample_impact", return_value=(enemy, ally, 16,
                                                         [[186, 180], [186, 231]])):
            return shard_assisted_result(dict(id=7), self.t, self.t, self.worms,
                                         1, 50, 90, 70, 0, 1, math.pi / 72,
                                         45, self.candidates)

    def test_unsafe_shard_outcome_explains_ally_risk(self):
        result = self.run_case(.875, .75)
        self.assertEqual(result["status"], "unsafe")
        self.assertIn("ally drown chance 75%", result["message"])

    def test_low_probability_shard_outcome_is_not_called_impossible(self):
        result = self.run_case(.25, .0)
        self.assertEqual(result["status"], "low_confidence")
        self.assertIn("Below the 50% reporting threshold", result["message"])

    def test_safe_shard_outcome_retains_predicted_trajectory(self):
        result = self.run_case(.875, .125)
        self.assertEqual(result["status"], "predicted")
        self.assertTrue(result["shard_assisted"])


if __name__ == "__main__":
    unittest.main()
