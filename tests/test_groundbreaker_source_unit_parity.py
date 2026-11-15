"""AIR GroundBreaker #6 false-drowning regression with source UnitPhysicModel.

Unlike the original pre-shot scorer, the actual game turned the victim's
UnitPhysicModel.rollable on after a fast shard hit. It then rolled onto
a supporting ledge at x1083, y1303, above water y1330.
This fixture pins the original full-power impact, RNG and game observations
without pretending the remaining minor shard/terrain errors are exact.
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest
from unittest.mock import patch

from bridge import Impact, Terrain, Worm
from drown_solver import _run_shard_batch, shard_assisted_result
from game_rng import GameRNG
from shards import replay_snapshot_seed, run_sample


FIXTURES = Path(__file__).parent / "fixtures" / "groundbreaker_live"


def load_original():
    snap = json.loads((FIXTURES / "shot6_snapshot.json").read_text())
    trace = json.loads((FIXTURES / "shot6_trace_compact.json").read_text())
    return snap, trace


def inputs():
    snap, trace = load_original()
    terrain = Terrain.from_snapshot(snap["terrain"])
    permanent_info = dict(snap["terrain"])
    permanent_info["data"] = snap["terrain"]["permanent_data"]
    permanent = Terrain.from_snapshot(permanent_info)
    worms = [Worm.from_snapshot(w, terrain) for w in snap["worms"]]
    shooter = next(w for w in worms if w.id == str(snap["shooter"]["id"]))
    target = next(w for w in worms if w.id == str(snap["target_id"]))
    first = next(e for e in trace["damage_events"]
                 if str(e["source_kind"]).endswith("::GroundBreakerMissile"))
    impact = Impact(first["source_position"][0], first["source_position"][1],
                    None, first["source_physics"]["dx"],
                    first["source_physics"]["dy"])
    return snap, trace, terrain, permanent, worms, shooter, target, impact


class GroundBreakerSourceUnitParityTests(unittest.TestCase):
    def test_true_fire_power_and_original_impact_are_preserved(self):
        snap, trace, _, _, _, _, _, impact = inputs()
        self.assertEqual((snap["id"], snap["charge"], snap["power"]), (6, 1, 16))
        self.assertEqual((trace["predicted_charge"], trace["predicted_power"]),
                         (20, 45))
        self.assertEqual((impact.x, impact.y), (935, 1210))
        self.assertEqual(trace["predicted_impact"], [935, 1210])
        self.assertEqual(snap["rng_state"], trace["rng_at_snapshot"])

    def test_real_original_rollable_switch_is_observed(self):
        _, trace, *_ = inputs()
        victim = [f["units"][0] for f in trace["samples"]]
        self.assertFalse(victim[0]["model_state"]["rollable"])
        self.assertTrue(any(w["model_state"]["rollable"] and
                            w["hp"] <= 526 for w in victim))
        last = victim[-1]
        self.assertEqual((last["x"], last["y"], last["hp"]), (1083, 1303, 506))

    def test_captured_seed_no_longer_predicts_target_drowning(self):
        snap, _, terrain, permanent, worms, shooter, target, impact = inputs()
        report = {"include_frames": False}
        drowned, ally_drowned, path = run_sample(
            terrain, permanent, impact, target, worms,
            snap["gravity"], 69, snap["damage"],
            snap["damage_radius"], GameRNG.from_snapshot(snap),
            trace_out=report, shooter=shooter)
        self.assertFalse(drowned, report.get("final_worms"))
        predicted_target = next(w for w in report["final_worms"]
                                if w["id"] == target.id)
        self.assertEqual(predicted_target["state"], "standing")
        self.assertLess(predicted_target["y"], snap["terrain"]["water_y"])
        self.assertGreater(predicted_target["x"], 1000)
        self.assertLess(abs(predicted_target["x"] - 1083), 45)
        self.assertLess(abs(predicted_target["hp"] - 506), 4)
        self.assertTrue(any(e["id"] == target.id
                            for e in report.get("source_rolling_steps", [])))
        self.assertTrue(report["damage_inputs_captured"])
        self.assertTrue(all(e["stats_verified"] for e in report["damage_events"]))
        self.assertEqual(len(report["explosions"]), 11)
        self.assertFalse(ally_drowned)
        self.assertTrue(path)
        seeded, _, _, counter = replay_snapshot_seed(
            terrain, permanent, impact, target, worms, snap["gravity"],
            69, snap["damage"], snap["damage_radius"], snap["rng_state"],
            shooter=shooter)
        self.assertFalse(seeded)
        self.assertEqual(counter, 40)  # Ten shards * two RNG calls * two ticks

    def test_original_full_charge_is_no_longer_a_drowning_recommendation(self):
        snap, trace, terrain, permanent, worms, shooter, target, impact = inputs()
        # Exercise the actual pre-fire candidate scorer, including its
        # single-worker seed replay and shooter-stat propagation. The old
        # scorer returned a conditional drown recommendation for precisely
        # this 20/20 charge and 157.5 degree impact.
        selected = (
            impact, trace["predicted_angle"], [[impact.x, impact.y]],
            target, trace["predicted_charge"], trace["predicted_power"])
        result = shard_assisted_result(
            snap, terrain, permanent, worms, snap["gravity"],
            snap["damage"], snap["damage_radius"],
            snap["explosion_radius"], snap["current_angle"],
            snap["direction"], snap["angle_step"],
            trace["predicted_power"], [selected])
        # The scorer deliberately returns an explicit incomplete record
        # instead of None when NO tested snapshot-seed candidate drowns.
        # That is the correct no-recommendation contract, not a guarantee.
        self.assertEqual(result["status"], "incomplete")
        self.assertIn("No candidate drowns", result["message"])
        self.assertEqual(result["rng_verified_at_fire"], False)

    def test_prediction_worker_forwards_shooter_damage_stats(self):
        snap, _, terrain, permanent, worms, shooter, target, impact = inputs()
        job = (
            [(0, (0.0, (impact, 2.74889, [], target, 20, 45)))],
            terrain, permanent, worms, snap["gravity"],
            69, snap["damage"], snap["damage_radius"],
            1, snap["id"], snap["rng_state"], shooter)
        with patch("shards.replay_snapshot_seed", return_value=(
                False, False, [], 40)) as mocked:
            results = _run_shard_batch(job)
        self.assertFalse(bool(results[0][1]))
        self.assertIs(mocked.call_args.kwargs["shooter"], shooter)


if __name__ == "__main__":
    unittest.main()
