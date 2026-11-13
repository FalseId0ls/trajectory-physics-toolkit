import copy
import math
import unittest

from test_bridge import terrain, worm
from drown_solver import Crater, Terrain, Worm, analyze_drown, clear_fall, row_solid


def drowning_snapshot():
    shooter = worm("shooter", 100, 150)
    target = worm("target", 400, 180, True)
    ground = terrain(900, 300, lambda x, y: (x <= 180 and y >= 168) or (350 <= x <= 430 and 198 <= y <= 215))
    ground["water_y"] = 230
    ground["permanent_data"] = terrain(900, 300, lambda x, y: False)["data"]
    return dict(version=2, mode="drown", id=42, turn=1, shooter=shooter,
                worms=[shooter, target], direction=1, current_angle=0,
                angle_step=math.pi / 72, weapon="GroundBreaker", power=45,
                charge=20, gravity=1, wind_power=0, wind_ax=0,
                damage=50, damage_radius=90, explosion_radius=70, terrain=ground)


class DrowningTests(unittest.TestCase):
    def test_open_fall_returns_projectile_and_worm_trajectories(self):
        s = drowning_snapshot()
        result = analyze_drown(s)
        self.assertEqual(result["status"], "predicted")
        self.assertEqual(result["id"], 42)
        self.assertEqual(result["target"], "target")
        self.assertEqual(result["trajectory"][0], [100, 150])
        self.assertEqual(result["fall_path"][0], [400, 180])
        self.assertGreater(result["fall_path"][-1][1], 230)
        self.assertEqual(result["taps_up"], 0)
        self.assertEqual(result["taps_down"], 0)

    def test_permanent_floor_cannot_be_carved(self):
        s = drowning_snapshot()
        s["terrain"]["permanent_data"] = terrain(900, 300, lambda x, y: y == 220)["data"]
        self.assertEqual(analyze_drown(s)["status"], "none")

    def test_left_facing_drowning_shot_uses_world_angle(self):
        s = drowning_snapshot()
        s["shooter"]["x"] = 799
        s["worms"][1]["x"] = 499
        s["direction"] = -1
        s["current_angle"] = math.pi
        s["terrain"]["data"] = terrain(900, 300, lambda x, y: (x >= 719 and y >= 168) or (469 <= x <= 549 and 198 <= y <= 215))["data"]
        result = analyze_drown(s)
        self.assertEqual(result["status"], "predicted")
        self.assertAlmostEqual(result["angle"], math.pi)
        self.assertEqual(result["taps_up"], 0)
        self.assertEqual(result["taps_down"], 0)

    def test_target_killed_by_main_blast_is_not_counted_as_drowned(self):
        s = drowning_snapshot()
        s["damage"] = 1e6
        self.assertEqual(analyze_drown(s)["status"], "none")

    def test_collision_with_another_worm_invalidates_open_fall(self):
        s = drowning_snapshot()
        s["worms"].append(worm("blocker", 400, 215, False))
        self.assertEqual(analyze_drown(s)["status"], "none")

    def test_moving_units_are_not_predicted(self):
        s = drowning_snapshot()
        s["worms"][1]["speed_x"] = 1
        self.assertEqual(analyze_drown(s)["status"], "unsupported")

    def test_no_terrain_mutation_and_no_enemy(self):
        s = drowning_snapshot()
        before = copy.deepcopy(s)
        analyze_drown(s)
        self.assertEqual(s, before)
        s["worms"][1]["enemy"] = False
        self.assertEqual(analyze_drown(s)["status"], "none")

    def test_row_bit_ranges_and_clearance_include_caves(self):
        t = Terrain.from_snapshot(terrain(13, 30, lambda x, y: x == 12 and y == 15))
        self.assertTrue(row_solid(t, 15, 11, 20))
        self.assertFalse(row_solid(t, 15, 0, 11))
        self.assertFalse(row_solid(t, 15, 5, 4))
        empty = Terrain.from_snapshot(terrain(13, 30, lambda x, y: False))
        cut = Crater(t, empty, 12, 15, 2)
        self.assertTrue(cut.rectangle_clear((11, 14, 12, 16)))
        permanent = Crater(t, t, 12, 15, 2)
        self.assertFalse(permanent.rectangle_clear((11, 14, 12, 16)))


if __name__ == "__main__":
    unittest.main()
