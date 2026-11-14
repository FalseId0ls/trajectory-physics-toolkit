"""Actual AIR shots: input/observation invariants, never fake armor.

The three paired snapshot/shot-trace samples supplied in conversation
were captured before RPG damage-stat capture was added. Their projectile
initial velocities and outcomes are observations, not source-verified
level/armor values.
"""
import math
import unittest
from game_damage import adjust_physical_damage

REAL_SHOTS = (
    # snapshot ID, first observed vx/vy, wind_ax, gravity,
    # actual launch power, observed target HP before/after
    (3, 14.3653598, 11.9577062, .085, 1., 18., 500, 489),
    (1, 13.9472632, -7.5967936, .453, 1., 16., 540, 531),
    (8, 12.5904377, 11.8094429, .794, 1., 16., 500, 452),
)

class ActualGroundBreakerShots(unittest.TestCase):
    def test_measured_launch_power_is_source_consistent(self):
        for sid, vx, vy, wind, gravity, power, first_hp, final_hp in REAL_SHOTS:
            with self.subTest(snapshot_id=sid):
                inferred = math.hypot(vx - wind, vy - gravity)
                self.assertAlmostEqual(inferred, power, places=4)
                self.assertGreater(first_hp, final_hp)

    def test_old_shots_are_not_a_verification_of_armor(self):
        for sid, vx, vy, wind, gravity, power, hp0, hp1 in REAL_SHOTS:
            with self.subTest(snapshot_id=sid):
                result = adjust_physical_damage(float(hp0 - hp1), None, None)
                self.assertFalse(result.stats_verified)
                self.assertIn("defender_stats_missing", result.limitations)

if __name__ == "__main__":
    unittest.main()
