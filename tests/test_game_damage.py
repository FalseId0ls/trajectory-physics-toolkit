"""Regression tests for decompiled GroundBreaker damage and shard eligibility."""
import math
import unittest

from bridge import Worm
from game_damage import (adjust_physical_damage, attack_multiplier,
                         armor_multiplier, effective_armor)
from shards import ShardState, World, explode, WormState
from test_shards import terrain
from bridge import Terrain


def stats(level=10, attack=30, armor=0, penetration_percent=0):
    return {"valid": True, "level": level, "max_level": 100,
            "attack": attack, "armor": armor,
            "penetration_percent": penetration_percent,
            "offensive_buff_active": False, "offensive_buff_capture_valid": True,
            "hp_dodge_mode": False, "hp_dodge_capture_valid": True,
            "physical_block_buff_active": False,
            "physical_block_capture_valid": True}


class SourcePhysicalDamageTests(unittest.TestCase):
    def test_attack_level_uses_exact_five_decimal_game_rounding(self):
        rate = math.floor((0.036 - 0.012 * math.log(1.3)) * 1e5 + 0.5) / 1e5
        self.assertAlmostEqual(attack_multiplier(10, 30, 100), 1 + 30 * rate)
        self.assertAlmostEqual(attack_multiplier(10, 35, 100),
                               1 + 30 * rate + .05)

    def test_armor_diminishing_returns_and_penetration(self):
        self.assertEqual(effective_armor(20, 25), 15)
        self.assertEqual(effective_armor(20, 100), 0)
        self.assertAlmostEqual(armor_multiplier(20), 1 - 1 / 2.34)
        self.assertGreater(armor_multiplier(15), armor_multiplier(20))
        self.assertGreater(armor_multiplier(50), 0)

    def test_adjusted_power_and_hp_rounding_are_separate(self):
        a, d = stats(), stats(armor=20)
        result = adjust_physical_damage(30, a, d)
        expected = 30 * attack_multiplier(10, 30, 100) * armor_multiplier(20)
        self.assertAlmostEqual(result.power, expected)
        self.assertEqual(result.hp_loss, math.ceil(expected))
        self.assertTrue(result.stats_verified)
        self.assertEqual(result.effective_armor, 20)
        a["penetration_percent"] = 25
        self.assertEqual(adjust_physical_damage(30, a, d).effective_armor, 15)

    def test_absent_stats_cannot_be_mistaken_for_armor_zero(self):
        value = adjust_physical_damage(9.1, None, None)
        self.assertEqual(value.hp_loss, 10)
        self.assertFalse(value.stats_verified)
        self.assertIn("attacker_stats_missing", value.limitations)
        self.assertIn("defender_stats_missing", value.limitations)

    def test_bouncing_shard_remains_undamaged_by_blast(self):
        empty = Terrain.from_snapshot(terrain(128, 100, lambda x, y: False))
        world = World(empty, empty)
        fragment = ShardState(62., 50., 62, 50, 5.25, -7.75, 80)
        explode(world, 60, 50, 0, 50., 90., [], [fragment])
        self.assertEqual((fragment.dx, fragment.dy), (5.25, -7.75))
        self.assertFalse(fragment.can_be_damaged)


if __name__ == "__main__":
    unittest.main()
