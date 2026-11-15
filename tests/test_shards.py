import math
import unittest

from test_bridge import terrain, worm
from bridge import Impact, Terrain, Worm, simulate
from drown_solver import Crater, analyze_drown, clear_fall, foot_points, side_points, worm_collide
import shards as shards_mod


def snapshot(width, height, water_y, ground, permanent=None, worms=None,
             current=0.0, step=math.pi / 72, direction=1):
    data = terrain(width, height, ground)
    data["water_y"] = water_y
    data["permanent_data"] = terrain(width, height, permanent or (lambda x, y: False))["data"]
    shooter = worm("shooter", 100, 150)
    return dict(version=2, mode="drown", id=7, turn=1, shooter=shooter,
                worms=worms or [shooter, worm("target", 400, 180, True)],
                direction=direction, current_angle=current, angle_step=step,
                weapon="GroundBreaker", power=45, charge=20, gravity=1,
                wind_power=0, wind_ax=0, damage=50, damage_radius=90,
                explosion_radius=70, terrain=data)


class UnderwaterFlightTests(unittest.TestCase):
    """Ammo is not sinkable (PhysParams._sinkable = false; only §_-219§ sets
    it): the missile flies through water and explodes on the underwater
    slope. The v5.1 bridge killed the trajectory at the water line, so every
    shot that splashed beside a shore enemy was invisible to the solver -
    the reported false negative for enemies at the very brink of water."""

    def test_simulate_continues_below_the_water_line(self):
        # Underwater plateau beside the shooter island: only reachable
        # after crossing open water above the water line.
        s = snapshot(900, 300, 230,
                     lambda x, y: (x <= 180 and y >= 168) or (400 <= x <= 800 and y >= 250))
        impact = simulate(Terrain.from_snapshot(s["terrain"]),
                          Worm.from_snapshot(s["shooter"], Terrain.from_snapshot(s["terrain"])),
                          [], 0.1, 45, 1, 0)
        self.assertIsNotNone(impact)
        self.assertGreater(impact.y, 230)

    def test_brink_enemy_drowns_from_an_underwater_impact(self):
        # Enemy on a shore pillar whose face extends below the water line.
        # The only impact on the angle grid is on the pillar's underwater
        # face; v5.1 disposed the missile at the water line and answered none.
        s = snapshot(900, 300, 230,
                     lambda x, y: (x <= 140 and y >= 170) or (430 <= x <= 470 and y >= 200),
                     current=0.22, step=math.pi / 4,
                     worms=[worm("shooter", 100, 150),
                            worm("target", 450, 181, True)])
        result = analyze_drown(s)
        self.assertEqual(result["status"], "predicted")
        self.assertGreater(result["impact"][1], s["terrain"]["water_y"])
        self.assertGreater(result["fall_path"][-1][1], s["terrain"]["water_y"])


class WallBounceTests(unittest.TestCase):
    """UnitPhysicModel.processCollision bounces a falling worm off walls and
    ledges (dx *= -0.3, dy *= -0.5, keep falling) instead of stopping it;
    only a landing with ground inside the diamond below ends the fall."""

    def test_fast_oblique_supported_collision_must_not_land(self):
        # Source UnitPhysicModel.processCollision ofs0064..ofs00d5:
        # with dy>0, ground beneath, speed>4, |dx/dy|>=.1 and
        # rollable=false, the game takes the bounce branch rather than
        # climbing up and stopping. The old Python helper always landed.
        # A pixel on the low center diamond edge but not on the\n        # previous foot sweep exercises the bounce-vs-land source gate.\n        solid = lambda x, y: x == 100 and y == 201
        landed = worm_collide(solid, 100, 181, 100, 182, 3.0, 6.0)
        self.assertFalse(landed[4])
        self.assertEqual(landed[:2], (100, 182))
        self.assertAlmostEqual(landed[2], -0.9)
        self.assertEqual(landed[3], 6.0)

    def test_supported_shallow_contact_at_low_speed_can_land(self):
        # The original OR gate allows the climb at speed < 4 even if
        # the horizontal-to-vertical ratio exceeds .1.
        solid = lambda x, y: x == 100 and y == 201
        landed = worm_collide(solid, 100, 181, 100, 182, 3.0, 1.0)
        self.assertTrue(landed[4])
        self.assertEqual(landed[2:4], (0.0, 0.0))

    def test_landing_with_ground_below_stops_the_fall(self):
        solid = lambda x, y: y == 200
        # Falling at (100, 182): feet V touches row 200, diamond below solid.
        out = worm_collide(solid, 100, 182, 100, 182, 0.2, 3.0)
        self.assertTrue(out[4])

    def test_stopped_worm_velocity_is_zeroed_before_bounce_tail(self):
        # Original UnitPhysicModel.processCollision calls stopUnit when
        # downward support is present and the bounce cannot move below.
        def solid(x, y):
            return y >= 195
        out = worm_collide(solid, 100, 180, 101, 180, 2.0, -2.0)
        self.assertTrue(out[4])
        self.assertEqual(out[2:4], (0.0, 0.0))

    def test_side_contact_bounces_and_keeps_falling(self):
        solid = lambda x, y: (x >= 300 and 150 <= y <= 190)
        # Clipping the ledge's left column while falling past it.
        out = worm_collide(solid, 296, 185, 296, 185, 0.2, 3.0)
        self.assertFalse(out[4])
        self.assertEqual(out[0], 296)

    def test_fall_bounces_off_a_ledge_and_drowns(self):
        # Permanent ledge over the drop: the old solver rejected the fall as
        # soon as the 9-px leading edge clipped it; the game bounces and the
        # worm still drops into the water.
        s = snapshot(900, 300, 230,
                     lambda x, y: (x <= 180 and y >= 168) or (350 <= x <= 430 and 198 <= y <= 215),
                     permanent=lambda x, y: 405 <= x <= 420 and 150 <= y <= 190)
        result = analyze_drown(s)
        self.assertEqual(result["status"], "predicted")

    def test_worm_lands_on_a_dry_crater_floor(self):
        # Unit-level: a crater 60 px beside the enemy carves the support but
        # its floor stays above the water line, so the pop lands - the fall
        # ends standing on the crater floor (no drowning).
        s = snapshot(900, 300, 230,
                     lambda x, y: (x <= 180 and y >= 168) or (330 <= x <= 430 and 198 <= y <= 300),
                     worms=[worm("shooter", 100, 150),
                            worm("target", 400, 180, True)])
        terrain_obj = Terrain.from_snapshot(s["terrain"])
        permanent = Terrain.from_snapshot({**s["terrain"], "data": s["terrain"]["permanent_data"]})
        crater = Crater(terrain_obj, permanent, 340, 198, 69)
        target = Worm.from_snapshot(s["worms"][1], terrain_obj)
        self.assertIsNone(clear_fall(crater, target, [target], 1, 0.2, -2.0))

    def test_worm_falls_through_when_the_carve_reaches_water(self):
        # The same fall with the impact under the enemy carves past the water
        # line and the worm drops through.
        s = snapshot(900, 300, 230,
                     lambda x, y: (x <= 180 and y >= 168) or (330 <= x <= 430 and 198 <= y <= 300),
                     worms=[worm("shooter", 100, 150),
                            worm("target", 400, 180, True)])
        terrain_obj = Terrain.from_snapshot(s["terrain"])
        permanent = Terrain.from_snapshot({**s["terrain"], "data": s["terrain"]["permanent_data"]})
        crater = Crater(terrain_obj, permanent, 400, 195, 69)
        target = Worm.from_snapshot(s["worms"][1], terrain_obj)
        fall = clear_fall(crater, target, [target], 1, 0.2, -2.0)
        self.assertIsNotNone(fall)
        self.assertGreater(fall[-1][1], 230)


class ShardMechanicsTests(unittest.TestCase):
    """The 10 BouncingShards every GroundBreaker explosion spawns."""

    def test_shard_world_applies_radial_impulse_and_ceiled_hp_damage(self):
        # GameObject.defaultOnDamaged uses divisor 6, while HP rounds up
        # fractional damage (AttributeHitPoint.onDamaged).
        empty = Terrain.from_snapshot(terrain(128, 100, lambda x, y: False))
        world = shards_mod.World(empty, empty)
        target = Worm("t", 45, 50, 34, 36, 10, True)
        state = shards_mod.WormState.from_worm(target)
        shards_mod.explode(world, 60, 50, 0, 0.1, 90, [state], [])
        self.assertEqual(state.hp, 9)
        self.assertLess(state.dx, -1.9)
        self.assertEqual(state.dy, -2.0)
        self.assertEqual(state.state, "falling")

    def test_shard_keeps_flying_underwater(self):
        # Shards are not sinkable either: below the water line they keep
        # moving (the fuse, not the water, ends them).
        world = shards_mod.World(
            Terrain.from_snapshot(terrain(900, 300, lambda x, y: False)),
            Terrain.from_snapshot(terrain(900, 300, lambda x, y: False)))
        world.water_y = 230
        shard = shards_mod.ShardState(450.0, 240.0, 450, 240, 0.0, 2.0, fuse=5)
        for _ in range(3):
            shards_mod.step_shard(world, shard, 1)
        self.assertTrue(shard.live)
        self.assertGreater(shard.y, 240)

    def test_shard_bounces_on_ground(self):
        world = shards_mod.World(
            Terrain.from_snapshot(terrain(900, 300, lambda x, y: y >= 250)),
            Terrain.from_snapshot(terrain(900, 300, lambda x, y: False)))
        world.water_y = 230
        shard = shards_mod.ShardState(450.0, 200.0, 450, 200, 3.0, 0.0, fuse=90)
        bounced = False
        for _ in range(12):
            shards_mod.step_shard(world, shard, 1)
            if shard.dy < 0:
                bounced = True
                break
        self.assertTrue(bounced)
        self.assertTrue(shard.live)

    def test_spawn_matches_the_game_listener(self):
        impact = Impact(400, 200, None, 10.0, 30.0)
        rng = __import__("random").Random("x")
        spawned = shards_mod.spawn_shards(impact, math.atan2(30.0, 10.0), rng)
        self.assertEqual(len(spawned), 10)
        for i, shard in enumerate(spawned):
            self.assertEqual(shard.fuse, 40 + 6 * i)
            self.assertLessEqual(math.hypot(shard.x - 400, shard.y - 200), 12)
            # getIntInRange(9, 20) keeps integer launch speeds in 9..20.
            speed = math.hypot(shard.dx, shard.dy)
            self.assertGreaterEqual(speed, 8.9)
            self.assertLessEqual(speed, 20.1)


class ShardTierTests(unittest.TestCase):
    """Second-tier reporting: shards finish shots the main crater cannot."""

    def shoreline(self):
        # Enemy on a wide platform in front of a tall wall. The only useful
        # impact is on the wall face 208 px behind/above the enemy: far
        # outside the damage band, so nothing deterministic can happen, but
        # the shard burst sprays back over the platform and shreds the
        # ground under the enemy. This is the geometry the v5.1 solver
        # called "no shot" while the game drowns the enemy.
        return snapshot(900, 300, 230,
                       lambda x, y: (x <= 140 and y >= 168)
                       or (181 <= x <= 360 and 200 <= y <= 260)
                       or (455 <= x <= 475 and 140 <= y <= 300),
                       current=-0.087, step=math.pi / 4,
                       worms=[worm("shooter", 100, 150),
                              worm("target", 220, 181, True)])

    def test_shard_assisted_shot_reports_probability_and_ally_risk(self):
        # Source-correct GrenadePhysicModel bounce can change which worm
        # falls on this synthetic map. Do not require an ally-safe prediction
        # if the updated simulated shards endanger the shooter.
        result = analyze_drown(self.shoreline())
        self.assertIn(result["status"], ("predicted", "unsafe", "low_confidence"))
        self.assertTrue(result["shard_assisted"])
        self.assertGreater(result["drown_probability"], 0)
        if result["status"] == "predicted":
            self.assertGreaterEqual(result["drown_probability"], 0.5)
            self.assertLessEqual(result["ally_drown_probability"], 0.25)
        elif result["status"] == "unsafe":
            self.assertGreater(result["ally_drown_probability"], 0.25)
        else:
            self.assertLess(result["drown_probability"], 0.5)
        self.assertEqual(result["shard_count"], 10)
        self.assertGreater(result["fall_path"][-1][1], 230)
        self.assertGreaterEqual(result["shard_samples"], shards_mod.MIN_SAMPLES)
        self.assertIn("angle", result)  # never hide risky shot aim

    def test_shard_shot_that_risks_an_ally_is_rejected(self):
        s = self.shoreline()
        s["worms"].append(worm("ally", 225, 180, False))
        result = analyze_drown(s)
        self.assertNotEqual(result["status"], "predicted")

    def test_no_shard_suggestion_when_the_floor_is_permanent(self):
        s = self.shoreline()
        s["terrain"]["permanent_data"] = terrain(
            900, 300, lambda x, y: 181 <= x <= 360 and 200 <= y <= 260)["data"]
        self.assertEqual(analyze_drown(s)["status"], "none")


if __name__ == "__main__":
    unittest.main()
