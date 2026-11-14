"""Two real Fugas shot excerpts from user-supplied AIR telemetry.

These are observations, NOT fabricated test-world outcomes. Full terrain
snapshots were not included, so they cannot verify the projectile impact
or replay the complete crater/shard physics.
"""
import json
from pathlib import Path
import unittest

from shot_trace_report import report


HERE = Path(__file__).parent / "fixtures"


def read_shot(number: int):
    return json.loads(
        (HERE / f"real_fugas_shot_{number}_excerpt.json").read_text(
            encoding="utf-8"))


class RealAIRObservedShotTests(unittest.TestCase):
    def test_shot_three_survived_despite_seeded_drowning_prediction(self):
        trace = read_shot(3)
        result = report(trace)
        self.assertTrue(result["prediction_contradicted"])
        self.assertEqual(result["last_observed_target"]["hp"], 525)
        self.assertEqual(result["last_observed_target"]["x"], 819)
        self.assertEqual(result["last_observed_target"]["y"], 1171)
        self.assertEqual(trace["initial_worms"][0]["hp"], 540)
        self.assertLess(result["last_observed_target"]["y"], trace["water_y"])

    def test_shot_two_missing_unit_is_not_proof_of_drowning(self):
        trace = read_shot(2)
        result = report(trace)
        self.assertEqual(result["observed_assessment"],
                         "target_not_present_at_last_frame_unknown_cause")
        self.assertFalse(result["prediction_contradicted"])

    def test_real_rng_increments_at_initial_blast(self):
        # Although RNG parity isn't the main physics issue, this is a
        # useful cross-check of the actual recorded event ordering.
        for number, old_counter, next_counter in ((2, 6, 46), (3, 8, 48)):
            with self.subTest(shot=number):
                samples = read_shot(number)["samples"]
                self.assertEqual(samples[0]["rng"]["counter"], old_counter)
                self.assertEqual(samples[1]["rng"]["counter"], next_counter)
                self.assertEqual(next_counter - old_counter, 40)

    def test_live_knockback_sign_is_not_explained_by_old_predicted_impact(self):
        # Shot 3: predicted main impact x807 is to the LEFT of target x835,
        # while the live target's first observed horizontal kick was LEFT.
        # This contradicts the simple isolated radial-hit interpretation,
        # but does NOT prove which collision/secondary effect was responsible.
        trace = read_shot(3)
        self.assertLess(trace["predicted_impact"][0],
                        trace["initial_worms"][0]["x"])
        self.assertLess(trace["samples"][1]["units"][0]["speed_x"], 0)


if __name__ == "__main__":
    unittest.main()
