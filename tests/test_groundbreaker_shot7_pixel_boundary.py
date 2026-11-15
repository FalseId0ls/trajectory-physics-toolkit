"""Reproduce the source-verified AIR shard #2 bounce-mask discrepancy.

At scene frame 871 in the uploaded real shot 7, the original raster's
5x5 collision sample (x1625..1629,y1027..1031) is four rows of zeros
plus 00011. This synthetic all-solid starting surface isolates ONLY the
circular crater mask at (1615,963) without inventing surrounding map
pixels. It is a diagnostic, NOT proof of an exact AIR compositor.
"""
import unittest

from bridge import Terrain
from physics_engine_core import grenade_ground_bounce
from shards import World, shard_box_hit
from test_bridge import terrain as terrain_fixture


class RealAIRCircularCraterBorderTests(unittest.TestCase):
    def test_original_shard2_reversal_needs_missing_left_face(self):
        ground = Terrain.from_snapshot(terrain_fixture(
            200, 200, lambda x, y: True))
        permanent = Terrain.from_snapshot(terrain_fixture(
            200, 200, lambda x, y: False))
        # Translate original game center (1615,963) to (100,50).
        # Shard2 original attempted collision is at (1627,1029)
        # relative (12,66); mask includes 5x5 around (112,116).
        wrong = World(ground, permanent, scene_ground_half_pixel_y=True)
        wrong.carve(100, 50, 69)
        observed_sign = World(
            ground, permanent, scene_ground_half_pixel_y=True,
            scene_ground_opaque_pixels=True)
        observed_sign.carve(100, 50, 70)
        self.assertEqual(shard_box_hit(wrong, 112, 116), 13)
        self.assertEqual(shard_box_hit(observed_sign, 112, 116), 12)
        wrong_dx, _ = grenade_ground_bounce(
            3.164005, 8.5128518, 13, 0.5)
        real_dx, real_dy = grenade_ground_bounce(
            3.164005, 8.5128518, 12, 0.5)
        self.assertAlmostEqual(wrong_dx, +1.5820025)
        self.assertAlmostEqual(real_dx, -1.5820025)
        self.assertAlmostEqual(real_dy, -4.2564259)

    def test_neither_current_analytic_stamp_is_exact_original_air_pixels(self):
        ground = Terrain.from_snapshot(terrain_fixture(
            200, 200, lambda x, y: True))
        permanent = Terrain.from_snapshot(terrain_fixture(
            200, 200, lambda x, y: False))
        # AIR's real 5x5 pre-bounce sampled ground bitmap:
        original_air = ["00000"] * 4 + ["00011"]
        for radius, opaque in ((69, False), (70, True)):
            with self.subTest(radius=radius, opaque=opaque):
                world = World(
                    ground, permanent, scene_ground_half_pixel_y=True,
                    scene_ground_opaque_pixels=opaque)
                world.carve(100, 50, radius)
                modeled = [
                    "".join("1" if world.solid(x, y) else "0"
                            for x in range(110, 115))
                    for y in range(114, 119)]
                self.assertNotEqual(modeled, original_air,
                                    "Do not declare exact AIR raster parity")
                self.assertEqual(len(modeled), 5)


if __name__ == "__main__":
    unittest.main()
