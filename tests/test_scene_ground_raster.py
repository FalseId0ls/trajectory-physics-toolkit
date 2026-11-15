"""Source-grounded regression for Siege crater raster and shot 3 damage.

The captured original scene draws ground damage via SceneGround's scaled
100x100 bitmap circle (50-px source radius), not an analytic integer disk.
The half-pixel Y mode is an approximation: the game has not been proven
renderer-identical. Keep legacy World behavior unchanged for other weapons.
"""
from __future__ import annotations

import unittest

from game_damage import adjust_physical_damage
from shards import PAD, World, falloff


class SceneGroundRasterTests(unittest.TestCase):
    @staticmethod
    def full_solid_world(half_pixel: bool) -> World:
        w = World.__new__(World)
        w.width = 200
        w.height = 200
        w.roi = None
        w.circle = None
        w.rows = [((1 << w.width) - 1) << PAD for _ in range(w.height)]
        w.perm = [0] * w.height
        w.scene_ground_half_pixel_y = half_pixel
        return w

    def test_legacy_integer_circle_is_preserved(self):
        w = self.full_solid_world(False)
        w.carve(100, 100, 65)
        self.assertFalse(w.solid(100 + 63, 100 + 16))
        self.assertTrue(w.solid(100 + 62, 100 - 20))

    def test_opt_in_half_pixel_raster_has_asymmetric_edge(self):
        w = self.full_solid_world(True)
        w.carve(100, 100, 65)
        # 63**2+16**2 == 65**2, but 16.5 increases lower radius.
        self.assertTrue(w.solid(100 + 63, 100 + 16))
        # 62**2+20**2 > 65**2, but -19.5 is inside the pixel-center disk.
        self.assertFalse(w.solid(100 + 62, 100 - 20))

    def test_real_shot3_two_shard_contacts_cross_one_hp_threshold(self):
        # Original AIR ledger: target 2 at (1250,1131), attack 60,
        # defense 45. Ground-only shard contacts: first x1212,y1119,
        # second x1224,y1152. Old analytic-crater replay instead
        # hits at (1213,1118) and (1223,1152).
        attacker = dict(valid=True, level=30, max_level=30, attack=60,
                        armor=10, penetration_percent=0,
                        offensive_buff_capture_valid=True)
        defender = dict(valid=True, level=30, max_level=30, attack=15,
                        armor=45, penetration_percent=0,
                        hp_dodge_capture_valid=True,
                        physical_block_capture_valid=True)
        def damage(x, y):
            raw = 35.0 * falloff(x, y, 1250, 1131, 50.0, True)
            result = adjust_physical_damage(raw, attacker, defender)
            self.assertTrue(result.stats_verified)
            return result.hp_loss

        self.assertEqual([damage(1213,1118), damage(1223,1152)],
                         [13,24])
        self.assertEqual([damage(1212,1119), damage(1224,1152)],
                         [13,25])
        self.assertEqual(48 + damage(1212,1119) + damage(1224,1152),
                         86)


if __name__ == "__main__":
    unittest.main()
