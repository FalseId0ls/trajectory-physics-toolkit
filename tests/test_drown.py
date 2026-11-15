import copy
import math
import unittest

from test_bridge import terrain, worm
from bridge import Impact
from drown_solver import Crater, Terrain, Worm, analyze_drown, clear_fall, foot_points, knockback, row_solid, side_points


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

    def test_fast_oblique_contact_bounces_instead_of_stopping(self):
        # Original UnitPhysicModel.processCollision tests
        # abs(dx / dy) < 0.1 || speed < 4 before its stopUnit branch.
        # This contact has support below but is fast and oblique.
        from drown_solver import worm_collide
        ground = lambda x, y: y >= 30
        result = worm_collide(ground, 10, 10, 11, 11, 15.0, 4.0)
        self.assertEqual(result, (10, 11, -4.5, 4.0, False))

    def test_slow_or_near_vertical_contact_still_lands(self):
        from drown_solver import worm_collide
        ground = lambda x, y: y >= 30
        slow = worm_collide(ground, 10, 10, 11, 11, 1.0, 2.0)
        self.assertEqual(slow, (11, 10, 0.0, 0.0, True))
        vertical = worm_collide(ground, 10, 10, 11, 11, 0.2, 5.0)
        self.assertEqual(vertical, (11, 10, 0.0, 0.0, True))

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
        # A different angle can miss with the main blast and allow a shard
        # to drown the still-living target. The invariant is that a
        # genuinely lethal main hit is never labeled as drowning.
        from bridge import expected_damage
        target = Worm.from_snapshot(s["worms"][1],
                                    Terrain.from_snapshot(s["terrain"]))
        result = analyze_drown(s)
        if result["status"] != "none":
            self.assertTrue(result.get("shard_assisted"))
            hit = Impact(*result["impact"])
            self.assertLess(math.ceil(expected_damage(
                hit, target, s["damage"], s["damage_radius"])), target.hp)

    def test_shot_that_drowns_an_ally_is_rejected(self):
        # Falling units never collide with other units, so a worm in the fall
        # path no longer blocks the target. An ALLY that would drown in the
        # same crater still rejects the shot.
        s = drowning_snapshot()
        s["worms"].append(worm("ally", 400, 215, False))
        self.assertNotEqual(analyze_drown(s)["status"], "predicted")

    def test_enemy_worm_in_the_fall_path_does_not_block(self):
        # Regression (false negative): the game has no unit-unit collision
        # while falling (SquadMember collidesWith = COLLIDES_WITH_GROUND),
        # so a second enemy standing next to the drop must not invalidate
        # the target's drowning fall.
        s = drowning_snapshot()
        s["worms"].append(worm("other", 425, 179, True))
        result = analyze_drown(s)
        self.assertEqual(result["status"], "predicted")
        self.assertEqual(result["target"], "target")

    def test_narrow_slot_fall_survives_walls_beside_the_body(self):
        # Regression (false negative): the game samples only a 9-px feet
        # triangle while falling (HitTest.gobjUpDown), so the target drops
        # through a 17-px slot that the old 34x36 box model called blocked.
        s = drowning_snapshot()
        data = terrain(900, 300, lambda x, y: (x <= 180 and y >= 168)
                       or (350 <= x <= 430 and 198 <= y <= 215)
                       or (383 <= x <= 391 and 198 <= y <= 260)
                       or (409 <= x <= 417 and 198 <= y <= 260))
        s["terrain"]["data"] = data["data"]
        s["terrain"]["permanent_data"] = terrain(900, 300, lambda x, y:
                                                   (383 <= x <= 391 and 198 <= y <= 260)
                                                   or (409 <= x <= 417 and 198 <= y <= 260))["data"]
        self.assertEqual(analyze_drown(s)["status"], "predicted")

    def test_ledge_beside_the_drop_line_survives(self):
        # Regression (false negative): a permanent ledge 10 px right of the
        # drop misses the game's 9-px feet triangle but used to clip the
        # body box and suppress every angle.
        s = drowning_snapshot()
        s["terrain"]["permanent_data"] = terrain(900, 300, lambda x, y:
                                                  410 <= x <= 418 and 216 <= y <= 260)["data"]
        self.assertEqual(analyze_drown(s)["status"], "predicted")

    def test_fall_survives_past_the_scene_edge(self):
        # Regression (false negative): the game only disposes a falling unit
        # past x < -width or x > 2*width; drifting beyond the visible scene
        # still drowns at the water line.
        s = drowning_snapshot()
        s["shooter"]["x"] = 780
        s["worms"][0]["x"] = 780
        s["worms"][1]["x"] = 886
        s["terrain"]["data"] = terrain(900, 300, lambda x, y: (700 <= x <= 800 and y >= 168)
                                         or (860 <= x <= 900 and 198 <= y <= 215))["data"]
        s["terrain"]["permanent_data"] = terrain(900, 300, lambda x, y: False)["data"]
        self.assertEqual(analyze_drown(s)["status"], "predicted")

    def test_game_hp_damage_rounds_fractional_hits_up(self):
        # AttributeHitPoint.onDamaged applies Math.ceil(power) before HP loss.
        s = drowning_snapshot()
        s["worms"][1]["hp"] = 1
        s["damage"] = 0.1
        self.assertEqual(analyze_drown(s)["status"], "none")

    def test_side_contact_tapers_at_both_ends_of_the_leading_edge(self):
        # scripts.zip: physics/HitTest.pcode gobjLeftRight (ofs002b-007a).
        # The horizontal offset advances from 0 to 4, remains at 4 around
        # the center, then reverses to 0 by y+18.
        for left, sign in ((False, 1), (True, -1)):
            points = side_points(100, 100, left)
            self.assertEqual(len(points), 37)
            for offset in (-18, -17, -14, -13, 0, 13, 14, 17, 18):
                self.assertIn((100 + sign * min(4, 18 - abs(offset)),
                               100 + offset), points)
            self.assertNotIn((100 + sign * 4, 118), points)

    def test_radial_impulse_is_not_replaced_by_fixed_drift(self):
        # Real cannon-edge snapshot: target (241,1063), impact (263,1060).
        # GameObject.defaultOnDamaged adds power/6 away from impact, then
        # the worm override clamps only the MINIMUM speed components.
        target = Worm("2", 241, 1063, 34, 36, 580, True)
        vx, vy = knockback(Impact(263, 1060), target, 50, 90)
        self.assertAlmostEqual(vx, -7.75, delta=0.1)
        self.assertEqual(vy, -2.0)
        self.assertLess(vx, -5.0)

    def test_directly_above_blast_retains_stronger_upward_impulse(self):
        target = Worm("2", 241, 1063, 34, 36, 580, True)
        vx, vy = knockback(Impact(241, 1047, "2"), target, 50, 90)
        self.assertAlmostEqual(vx, 0.2)
        self.assertAlmostEqual(vy, -50 / 6)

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
