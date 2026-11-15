"""Regression: Siege HUD uses same snapshot-seed as deterministic replay.

Snapshot-seed is frame-sampled, NOT verified unchanged at time of fire.
The 2026-11-15 real 272 vs seeded 269 shot's 3 HP discrepancy is
entirely attributable to the late ground-contact position: shifting
the hit from AIR (1810,885) to model (1811,887) changes falloff 33 -> 30.
These assertions are *diagnostic*, not a hardcoded gameplay correction.
"""
from pathlib import Path
import unittest

from game_damage import adjust_physical_damage
from shards import falloff

ROOT = Path(__file__).resolve().parents[1]

STATS = {
    "valid": True, "level": 30, "max_level": 30, "attack": 60,
    "armor": 10, "penetration_percent": 0,
    "offensive_buff_active": False,
    "offensive_buff_capture_valid": True,
    "hp_dodge_mode": False,
    "hp_dodge_capture_valid": True,
    "physical_block_buff_active": False,
    "physical_block_capture_valid": True,
}


class SiegeSnapshotSeedStatusTests(unittest.TestCase):
    def test_swf_displays_both_pr18_mean_and_seed_deltas(self):
        source = (ROOT / "mod" / "v5" / "FugasAimMod.as").read_text()
        self.assertIn('result.predicted_expected_damage != null', source)
        self.assertIn('result.predicted_snapshot_seed_damage != null', source)
        self.assertIn('" | DELTA(actual-avg) "', source)
        self.assertIn('" | DELTA(actual-seed) "', source)
        self.assertIn('RNG at fire not verified', source)
        # Mean/seed and observed HP come from the current post-shot reply
        # even when --dump-snapshots is not enabled.
        self.assertIn('if (result.weapon == "Mortar") {', source)
        self.assertIn("siegeDamageSummary(result)", source)
        self.assertIn("SIEGE REAL HP LOSS", source)

    def test_bridge_propagates_seed_damage(self):
        source = (ROOT / "scripts" / "bridge.py").read_text()
        self.assertIn('result["predicted_snapshot_seed_damage"] = comparison.get(', source)

    def test_latest_shard_three_hp_difference_is_impact_geometry(self):
        # Genuine source hit coords, target coords and damage stats observed
        # in captured AIR event and independent seeded Python replay.
        true_raw = 35.0 * falloff(1810, 885, 1807, 836, 50.0, True)
        model_raw = 35.0 * falloff(1811, 887, 1808, 836, 50.0, True)
        self.assertAlmostEqual(true_raw, 21.42)
        self.assertAlmostEqual(model_raw, 19.628)
        actual = adjust_physical_damage(true_raw, STATS, STATS)
        modeled = adjust_physical_damage(model_raw, STATS, STATS)
        self.assertEqual(actual.hp_loss, 33)
        self.assertEqual(modeled.hp_loss, 30)
        self.assertEqual(actual.hp_loss - modeled.hp_loss, 3)

    def test_swf_sampled_shard_raster_has_permanent_and_ground(self):
        source = (ROOT / "mod" / "v5" / "FugasAimMod.as").read_text()
        self.assertIn("sampleShardGroundPixels(trace, sample)", source)
        self.assertIn("permanent_bits:permanentBits", source)
        self.assertIn("ground_bits:groundBits", source)


if __name__ == "__main__":
    unittest.main()
