"""Regression cases from two actual AIR Siege Destroyer shots, unmodified.

The source-grounded replay must be compared at the CONTACT level; exact
HP totals can match coincidentally. The known event mismatch is kept as
a diagnostic, not mislabeled as complete physics parity.
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from siege_live_diff import replay
from mortar_oracle import compare_mortar
from physics_oracle import compare


FIXTURES = Path(__file__).parent / "fixtures" / "siege_live"


class SiegeLiveDifferentialTests(unittest.TestCase):
    def cases(self):
        for name in ("shotA", "shotB"):
            snap = json.loads((FIXTURES / (name + "_snapshot.json")).read_text())
            trace = json.loads((FIXTURES / (name + "_trace.json")).read_text())
            yield name, snap, trace

    def test_replay_full_snapshot_and_trace_with_real_game_rng(self):
        expected_actual = {"shotA": 49, "shotB": 89}
        for name, snap, trace in self.cases():
            with self.subTest(name=name):
                self.assertEqual(snap["rng_state"], trace["rng_at_snapshot"])
                report = replay(snap, trace)
                self.assertIsNone(report["replay_error"], report["replay_error"])
                self.assertEqual(report["actual_loss"], expected_actual[name])
                self.assertEqual(len(report["shard_launches"]), 5)
                self.assertEqual(report["verification"], "NOT_VERIFIED")
                # Regression: inspect actual stage where impact/damage
                # differs. We do not assert current modeled HP equals
                # actual HP while collision parity is unverified.
                print("SIEGE_LIVE_LEDGER", name, json.dumps({
                    "real_loss": report["actual_loss"],
                    "model_loss": report["model"]["hp_loss"],
                    "model_final_state": report["model"]["target_state"],
                    "seed_prediction_at_fire":
                        trace["predicted_snapshot_seed_damage"],
                    "real": report["real_target_hits"],
                    "model_target": [
                        {"tick":e["tick"], "kind":e["kind"],
                         "source":e["source"],
                         "target_before":e["target_before"],
                         "target_after":e["target_after"],
                         "events":e["target_events"]}
                        for e in report["modeled_target_hits"]],
                    "all_model_impacts": [
                        {"tick":e["tick"], "kind":e["kind"],
                         "source":e["source"], "hp_after":
                             e["target_after"]["hp"]}
                        for e in report["modeled_all_explosions"]],
                    "final":report["actual_target_final"],
                }, separators=(",",":")))

    def test_original_source_rng_shard_launch_parity(self):
        for name, snap, trace in self.cases():
            with self.subTest(name=name):
                report = compare_mortar(snap, trace)
                shards = report["subsystems"]["five_shards"]
                seed = report["subsystems"]["source_rng_shard_launch"]
                self.assertEqual(shards["max_simultaneous_objects"], 5)
                self.assertEqual(seed["status"],
                                 "five_original_launches_match_captured_rng")
                self.assertEqual(seed["matched_spawn_position_velocity_pairs"], 5)
                self.assertEqual(report["observed_target_hp_loss"],
                                 49 if name == "shotA" else 89)
                self.assertEqual(report["verification"], "NOT_VERIFIED")


if __name__ == "__main__":
    unittest.main()
