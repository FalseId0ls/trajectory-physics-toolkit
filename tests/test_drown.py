import copy
import math
import unittest

from test_bridge import terrain, worm
from bridge import Impact
from drown_solver import (Crater, Terrain, Worm, analyze_drown, clear_fall, diamond_clear,
                          foot_points, post_blast_state as drown_post_blast, row_solid,
                          side_points)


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

    def test_shot_that_drowns_an_ally_is_rejected(self):
        # Falling units never collide with other units, so a worm in the fall
        # path no longer blocks the target. An ALLY that would drown in the
        # same crater still rejects the shot.
        s = drowning_snapshot()
        s["worms"].append(worm("ally", 400, 215, False))
        self.assertEqual(analyze_drown(s)["status"], "none")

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


class FrozenTargetTests(unittest.TestCase):
    """IMMOBILITY cancels the damage knockback (setSpeedXY(0,0) at priority
    -10, after defaultOnDamaged); frozen worms only fall from rest."""

    def test_damaged_survivor_states(self):
        # Unfrozen survivor: the deterministic (+0.2, -2) knockback.
        # Frozen survivor: no knockback at all, only the rest fall.
        t = Terrain.from_snapshot(terrain(900, 300, lambda x, y: y >= 240))
        target = Worm.from_snapshot(worm("target", 400, 180, True), t)
        impact = Impact(400, 190, target.id)
        self.assertEqual(drown_post_blast(impact, target, 50, 90, 70, False), (0.2, -2.0))
        self.assertEqual(drown_post_blast(impact, target, 50, 90, 70, True), (0.0, 0.0))

    def test_frozen_rest_fall_clears_what_the_drift_hits(self):
        # A small permanent ledge right of the fall line: the (+0.2, -2)
        # drift walks the worm onto it (crawl-up landing: it stands), while
        # the frozen rest fall at x=400 sails past it (feet V ends at 404)
        # and drowns.
        ground = terrain(900, 300, lambda x, y: False)
        ground["water_y"] = 230
        t = Terrain.from_snapshot(ground)
        wall = terrain(900, 300, lambda x, y: 405 <= x <= 410 and 210 <= y <= 214)
        wall["water_y"] = 230
        p = Terrain.from_snapshot(wall)
        target = Worm.from_snapshot(worm("target", 400, 180, True), t)
        crater = Crater(t, p, 400, 198, 69)   # ground under the target carved
        self.assertIsNone(clear_fall(crater, target, [], 1, 0.2, -2.0))
        fall = clear_fall(crater, target, [], 1, 0.0, 0.0)
        self.assertIsNotNone(fall)
        self.assertTrue(all(point[0] == 400 for point in fall))
        self.assertGreater(fall[-1][1], 230)

    def test_frozen_target_drowns_in_full_analysis(self):
        s = drowning_snapshot()
        s["worms"][1]["frozen"] = True
        s["terrain"]["permanent_data"] = terrain(900, 300, lambda x, y:
                                                 (405 <= x <= 412 and 199 <= y <= 260))["data"]
        result = analyze_drown(s)
        self.assertEqual(result["status"], "predicted")
        self.assertEqual(result["target"], "target")
        self.assertIn("frozen", result["message"])


class LandingStateMachineTests(unittest.TestCase):
    """UnitPhysicModel.processCollision: unstick carve, ceiling bounce,
    stopped-branch continuation."""

    def fall_terrain(self, solid, permanent=lambda x, y: False):
        ground = terrain(900, 300, solid)
        ground["water_y"] = 230
        rock = terrain(900, 300, permanent)
        rock["water_y"] = 230
        return Terrain.from_snapshot(ground), Terrain.from_snapshot(rock)

    def test_unstick_carve_opens_a_blocked_shaft(self):
        # The fall drifts right into a destructible spur; the game carves a
        # radius-19 hole at the stuck pixel and keeps falling.
        t, p = self.fall_terrain(lambda x, y: (404 <= x <= 430 and 236 <= y <= 260))
        target = Worm.from_snapshot(worm("target", 400, 180, True), t)
        crater = Crater(t, p, 400, 210, 60)   # ground under the target carved
        self.assertIsNotNone(clear_fall(crater, target, [], 1, 0.2, -2.0))

    def test_ceiling_bounce_continues_the_fall(self):
        # Rising into a permanent ceiling flips dy (x -0.5) and the fall
        # continues; the old model aborted on the first rising contact.
        t, p = self.fall_terrain(lambda x, y: False,
                                 permanent=lambda x, y: (392 <= x <= 408 and 160 <= y <= 166))
        target = Worm.from_snapshot(worm("target", 400, 180, True), t)
        crater = Crater(t, p, 400, 210, 60)
        fall = clear_fall(crater, target, [], 1, 0.2, -2.0)
        self.assertIsNotNone(fall)
        self.assertGreater(fall[-1][1], 230)

    def test_clean_landing_stands_and_does_not_drown(self):
        # Landing on intact ground pops up to 10 px and stands: no drown.
        t, p = self.fall_terrain(lambda x, y: y >= 240)
        target = Worm.from_snapshot(worm("target", 400, 222, True), t)
        crater = Crater(t, p, 500, 100, 1)
        self.assertIsNone(clear_fall(crater, target, [], 1, 0.2, -2.0))

    def test_diamond_geometry(self):
        t = Terrain.from_snapshot(terrain(50, 60, lambda x, y: y >= 30))
        empty = Terrain.from_snapshot(terrain(50, 60, lambda x, y: False))
        crater = Crater(t, empty, 0, 0, 0)
        self.assertFalse(diamond_clear(crater, 25, 30))   # feet inside ground
        self.assertTrue(diamond_clear(crater, 25, 10))    # open air


class ShardSprayTests(unittest.TestCase):
    """The 10-shard RNG spray (BouncingShard 10/75/55, fuse 40+6i)."""

    def snapshot(self):
        s = drowning_snapshot()
        # A permanent wall blocks every flat shot and the big island sits in
        # open water; the enemy has low HP so any direct main blast (50)
        # kills it, and only a shard (10 damage, crater 55) can open its
        # ground and knock it into the water.
        s["shooter"] = worm("shooter", 100, 100)
        s["worms"][0] = s["shooter"]
        s["worms"][1]["hp"] = 30
        s["terrain"] = terrain(900, 300, lambda x, y:
                               (x <= 180 and y >= 118)
                               or (280 <= x <= 300 and 122 <= y <= 300)
                               or (305 <= x <= 500 and 198 <= y <= 229))
        s["terrain"]["water_y"] = 230
        s["terrain"]["permanent_data"] = terrain(900, 300, lambda x, y:
                                                 (280 <= x <= 300 and 122 <= y <= 300))["data"]
        s["angle_step"] = math.pi / 36
        return s

    def test_shard_spray_finds_the_blocked_enemy(self):
        result = analyze_drown(self.snapshot())
        self.assertEqual(result["status"], "predicted")
        self.assertIn("Shard", result["message"])
        self.assertEqual(result["explosion_radius"], 55)
        self.assertGreater(result["fall_path"][-1][1], 230)


if __name__ == "__main__":
    unittest.main()
