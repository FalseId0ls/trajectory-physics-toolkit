"""End-to-end deterministic Python GroundBreaker pipeline regressions.

These tests verify repeatability and isolation, NOT that the approximate
ported engine is identical to original live AIR game. No Monte Carlo,
unseeded RNG or hidden mutable shared state is permitted in this route.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import unittest

from deterministic_replay import ReplayPlan, search_snapshot, assess_raster_sensitivity
from unittest.mock import patch
from types import SimpleNamespace
from game_rng import GameRNG
from weapon_analysis import analyze_weapon
from test_drown import drowning_snapshot


def seeded_snapshot():
    snapshot = drowning_snapshot()
    snapshot["rng_state"] = {"seed": 132451.0, "counter": 24}
    snapshot["target_id"] = "target"
    return snapshot


class DeterministicReplayTests(unittest.TestCase):
    def test_single_shot_is_byte_identical_and_does_not_mutate_snapshot(self):
        payload = seeded_snapshot()
        original = copy.deepcopy(payload)
        plan = ReplayPlan.from_snapshot(payload)
        angle, charge, power = next(iter(plan.candidate_inputs()))
        first = plan.replay(angle, charge, power)
        second = plan.replay(angle, charge, power)
        self.assertEqual(first, second)
        self.assertEqual(payload, original)
        self.assertEqual(first["replay_sha256"], second["replay_sha256"])
        self.assertFalse(first["fire_time_rng_verified"])
        self.assertFalse(first["game_physics_verified"])
        self.assertTrue(first["seeded_model_deterministic"])

    def test_rgb_raster_model_disagreement_rejects_false_drown(self):
        class FakePlan:
            crater = 69
            def replay(self, angle, charge, power, *,
                       raster_policy, crater_radius_override):
                if (raster_policy == "full_pixel_erase"
                        and crater_radius_override == 69):
                    outcome = "modeled_survived"
                else:
                    outcome = "modeled_drowned"
                return {"model_outcome": outcome,
                        "seeded_enemy_drowned": outcome == "modeled_drowned",
                        "seeded_ally_drowned": False,
                        "impact": [1615, 963]}
        nominal = {"angle": 1.832595714594046, "charge": 1,
                   "power": 16, "model_outcome": "modeled_drowned",
                   "seeded_enemy_drowned": True,
                   "seeded_ally_drowned": False,
                   "impact": [1615, 963]}
        report = assess_raster_sensitivity(FakePlan(), nominal)
        self.assertFalse(report["model_agreement"])
        self.assertEqual(report["interpretations_tested"], 4)
        self.assertFalse(report["original_air_raster_verified"])
        self.assertIn("modeled_survived",
                      [c["model_outcome"] for c in report["cases"]])

    def test_rgb_search_does_not_recommend_raster_sensitive_false_positive(self):
        class FakePlan:
            terrain = SimpleNamespace(rgb24=b"real rgb")
            crater = 69
            unit_motion_state_captured = True
            def candidate_inputs(self):
                yield (1.832595714594046, 1, 16)
            def replay(self, angle, charge, power, *,
                       raster_policy="half_pixel_y",
                       crater_radius_override=None):
                survives = (raster_policy == "full_pixel_erase"
                            and crater_radius_override == 69)
                return {"angle": angle, "charge": charge, "power": power,
                        "model_outcome": ("modeled_survived" if survives
                                          else "modeled_drowned"),
                        "seeded_enemy_drowned": not survives,
                        "seeded_ally_drowned": False,
                        "impact": [1615, 963]}
        with patch("deterministic_replay.ReplayPlan.from_snapshot",
                   return_value=FakePlan()):
            outcome = search_snapshot({"id": 7})
        self.assertEqual(outcome["status"], "incomplete")
        self.assertNotIn("angle", outcome)
        self.assertEqual(outcome["raster_candidates_checked"], 1)
        self.assertEqual(outcome["raster_sensitive_candidates_rejected"], 1)
        self.assertEqual(outcome["raster_consensus_safe_shots"], 0)
        self.assertFalse(outcome["physics_verified"])

    def test_rgb_search_reports_four_variant_consensus_as_unverified(self):
        class FakePlan:
            terrain = SimpleNamespace(rgb24=b"real rgb")
            crater = 69
            unit_motion_state_captured = True
            def candidate_inputs(self):
                yield (2.792526803190927, 1, 16)
            def replay(self, angle, charge, power, *,
                       raster_policy="half_pixel_y",
                       crater_radius_override=None):
                return {"angle": angle, "charge": charge, "power": power,
                        "model_outcome": "modeled_drowned",
                        "seeded_enemy_drowned": True,
                        "seeded_ally_drowned": False,
                        "impact": [1554, 809]}
        with patch("deterministic_replay.ReplayPlan.from_snapshot",
                   return_value=FakePlan()):
            outcome = search_snapshot({"id": 7})
        self.assertEqual(outcome["status"], "conditional")
        self.assertEqual(outcome["raster_consensus_safe_shots"], 1)
        self.assertTrue(outcome["raster_sensitivity"]["model_agreement"])
        self.assertFalse(outcome["flash_best_erase_verified"])

    def test_invalid_raster_variant_and_crater_override_are_rejected(self):
        p = ReplayPlan.from_snapshot(seeded_snapshot())
        with self.assertRaisesRegex(ValueError, "raster policy"):
            p.replay(0, 1, 16, raster_policy="invented")
        with self.assertRaisesRegex(ValueError, "crater radius override"):
            p.replay(0, 1, 16, crater_radius_override=-1)

    def test_only_two_physical_groundbreaker_charge_profiles(self):
        payload = seeded_snapshot()
        payload["shot_profiles"] = [{"charge": 0, "power": 15},
                                    {"charge": 20, "power": 45}]
        plan = ReplayPlan.from_snapshot(payload)
        self.assertEqual(plan.profiles, ((1, 16), (20, 45)))
        self.assertEqual({charge for _, charge, power in plan.candidate_inputs()},
                         {1, 20})
        payload["shot_profiles"][0] = {"charge": 2, "power": 18}
        self.assertEqual(ReplayPlan.from_snapshot(payload).profiles,
                         ((1, 16), (20, 45)))
        payload["shot_profiles"][0] = {"charge": 1, "power": 16}
        self.assertEqual(ReplayPlan.from_snapshot(payload).profiles,
                         ((1, 16), (20, 45)))
        payload["shot_profiles"][0] = {"charge": 3, "power": 19}
        with self.assertRaisesRegex(ValueError, "only one-tap"):
            ReplayPlan.from_snapshot(payload)

    def test_one_shot_models_ten_shards_and_exact_forty_counter_steps(self):
        payload = seeded_snapshot()
        plan = ReplayPlan.from_snapshot(payload)
        result = plan.replay(0, 20, 45)
        self.assertEqual(result["shard_count"], 10)
        if result["impact"] is None:
            self.fail("fixture is expected to hit captured terrain")
        self.assertEqual(result["rng_shard_counter_delta"], 40)
        self.assertEqual(len(result["shard_spawns"]), 10)
        expected = GameRNG.from_snapshot(payload)
        for _ in range(20):
            expected.get_num_in_range(-1.0, 1.0)
            # Single get_num_in_range consumes two RNG counter steps.
        self.assertEqual(expected.counter, 64)
        self.assertEqual(result["rng_after_replay"]["counter"], 64)
        self.assertTrue(result["final_worms"])

    def test_include_frames_does_not_change_physics_or_rng(self):
        plan = ReplayPlan.from_snapshot(seeded_snapshot())
        compact = plan.replay(0, 20, 45)
        verbose = plan.replay(0, 20, 45, include_frames=True)
        for field in ("model_outcome", "impact", "rng_after_replay",
                      "seeded_enemy_drowned", "seeded_ally_drowned",
                      "final_worms", "shard_spawns", "explosion_count"):
            self.assertEqual(compact[field], verbose[field], field)
        self.assertIn("shot_frames", verbose)
        self.assertNotIn("shot_frames", compact)
        self.assertTrue(verbose["main_frames"])
        self.assertEqual(compact["rng_shard_counter_delta"], 40)

    def test_worker_count_does_not_change_seeded_search(self):
        payload = seeded_snapshot()
        one = search_snapshot(payload, workers=1, max_candidates=4)
        two = search_snapshot(payload, workers=2, max_candidates=4)
        self.assertEqual(one, two)
        self.assertFalse(one["complete_angle_search"])
        self.assertEqual(one["angles_checked"], 4)
        self.assertGreater(one["candidate_count_full"], 4)

    def test_bridge_production_dispatches_seeded_fugas_without_monte_carlo(self):
        payload = seeded_snapshot()
        plan = ReplayPlan.from_snapshot(payload)
        # A large aim step bounds the exhaustive candidate count for
        # this production-route contract test without altering the code
        # under test or introducing an unreported candidate cap.
        payload["angle_step"] = math.pi / 4
        # It is okay if no shot hits: we are testing the actual bridge
        # dispatch, response contract and deterministic request bytes.
        a = analyze_weapon(payload)
        b = analyze_weapon(payload)
        self.assertEqual(a, b)
        self.assertEqual(a["simulation_mode"],
                         "deterministic_python_full_shard_model")
        self.assertTrue(a["model_deterministic"])
        self.assertFalse(a["physics_verified"])
        self.assertFalse(a["fire_time_rng_verified"])
        self.assertNotIn("analysis_ms", a)

    def test_unseeded_snapshots_rejected_without_random_fallback(self):
        payload = seeded_snapshot()
        del payload["rng_state"]
        with self.assertRaisesRegex(KeyError, "rng_state"):
            ReplayPlan.from_snapshot(payload)

    def test_unsupported_hellmelon_secondary_physics_fails_closed(self):
        payload = seeded_snapshot()
        payload["weapon"] = "WatermelonBomb"
        with self.assertRaisesRegex(ValueError, "not implemented"):
            ReplayPlan.from_snapshot(payload)

    def test_moving_worm_is_not_silently_reset_to_stationary(self):
        payload = seeded_snapshot()
        payload["worms"][1]["speed_x"] = 3.5
        with self.assertRaisesRegex(ValueError, "moving worms"):
            ReplayPlan.from_snapshot(payload)

    def test_invalid_aim_profile_or_off_grid_angle_does_not_simulate(self):
        plan = ReplayPlan.from_snapshot(seeded_snapshot())
        with self.assertRaisesRegex(ValueError, "aim controls"):
            plan.replay(0.0003, 20, 45)
        with self.assertRaisesRegex(ValueError, "invalid shot profile"):
            plan.replay(0, 0, 15)

    def test_legacy_snapshot_is_deterministic_but_not_recommended(self):
        payload = seeded_snapshot()
        result = search_snapshot(payload, workers=1, max_candidates=1)
        self.assertFalse(result["unit_motion_state_captured"])
        self.assertEqual(result["status"], "incomplete")
        self.assertTrue(result["model_deterministic"])
        self.assertFalse(result["physics_verified"])

    def test_swf_unit_motion_capture_rejects_rolling_and_crawling(self):
        payload = seeded_snapshot()
        for entry in payload["worms"]:
            entry.update({
                "physics_state_valid": True, "stable": True,
                "physics_stable": True, "rolling": 0, "crawling": 0,
                "rollable": False
            })
        payload["scene_frame"] = 450
        plan = ReplayPlan.from_snapshot(payload)
        self.assertTrue(plan.unit_motion_state_captured)
        self.assertEqual(plan.scene_frame, 450)
        self.assertTrue(plan.replay(0, 20, 45)["unit_motion_state_captured"])
        payload["worms"][1]["rolling"] = 1
        with self.assertRaisesRegex(ValueError, "nonzero rolling"):
            ReplayPlan.from_snapshot(payload)
        payload["worms"][1]["rolling"] = 0
        payload["worms"][1]["crawling"] = -1
        with self.assertRaisesRegex(ValueError, "nonzero crawling"):
            ReplayPlan.from_snapshot(payload)

    def test_explicit_swf_state_read_failure_is_not_silently_ignored(self):
        payload = seeded_snapshot()
        payload["worms"][0]["physics_state_valid"] = False
        with self.assertRaisesRegex(ValueError, "incomplete AIR"):
            ReplayPlan.from_snapshot(payload)
        payload["worms"][0]["physics_state_valid"] = True
        payload["worms"][0].update({
            "rolling": 0, "crawling": 0, "stable": False,
            "physics_stable": True
        })
        with self.assertRaisesRegex(ValueError, "unstable worm"):
            ReplayPlan.from_snapshot(payload)

    def test_different_seed_changes_secondary_spawns_and_not_main_flight(self):
        a = seeded_snapshot()
        b = seeded_snapshot()
        b["rng_state"] = {"seed": 777.0, "counter": 24}
        ra = ReplayPlan.from_snapshot(a).replay(0, 20, 45)
        rb = ReplayPlan.from_snapshot(b).replay(0, 20, 45)
        self.assertEqual(ra["impact"], rb["impact"])
        self.assertNotEqual(ra["shard_spawns"], rb["shard_spawns"])


if __name__ == "__main__":
    unittest.main()
