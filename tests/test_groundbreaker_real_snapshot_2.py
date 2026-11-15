"""GroundBreaker real AIR snapshot 2: preserve a known false-positive.

The captured game fired a real charge1/power16 shot. Main impact and all
ten fragment launch velocities match the ported engine. The original worm
remained on the pit edge at (1494,1139), HP486; the current simulation
incorrectly predicted drowning. Never assert the Python output is truth.
"""
import json
import math
from pathlib import Path
from unittest import TestCase

from deterministic_replay import ReplayPlan

FIXTURE = Path(__file__).parent / "fixtures" / "groundbreaker_real_snapshot_2.json"
REAL_TARGET = (1494, 1139, 486)
REAL_SHARD_DAMAGE = (5, 1, 4, 2, 2)
REAL_DAMAGE_EVENT_POWER = (
    4.325279366476022, 0.9395582930048394, 3.5523167619885614,
    1.9825921689397272, 1.349321601407831)
REAL_IMPACT = (1497, 915)


class GroundBreakerRealObservationTests(TestCase):
    def test_original_game_observation_is_not_reclassified_as_verified(self):
        captured = json.loads(FIXTURE.read_text())
        self.assertEqual(captured["shot_profiles"], [
            {"charge": 1, "power": 16}, {"charge": 20, "power": 45}])
        self.assertEqual(captured["rng_state"], {"seed": 6326, "counter": 8})
        self.assertEqual(captured["worms"][3]["damage_stats"]["armor"], 19)
        self.assertEqual(sum(REAL_SHARD_DAMAGE), 14)
        self.assertEqual(500 - sum(REAL_SHARD_DAMAGE), REAL_TARGET[2])

        # Check the shot the Aim menu actually recommended, not the
        # physics-oracle's restart from a rounded sampled missile pixel.
        model = ReplayPlan.from_snapshot(captured).replay(
            math.radians(-35), 1, 16, include_frames=True)
        self.assertEqual(tuple(model["impact"]), REAL_IMPACT)
        # Source onFrame runs on the spawning scene frame. The first
        # shard's 40-frame fuse ends after 39 movement updates.
        self.assertEqual(model["explosions"][1]["frame"], 38)
        self.assertEqual((model["explosions"][1]["x"],
                          model["explosions"][1]["y"]), (1460, 1096))
        self.assertEqual(model["rng_shard_counter_delta"], 40)
        self.assertFalse(model["game_physics_verified"])
        self.assertTrue(model["damage_inputs_captured"])

        first_shard_positions = [
            (f["tick"], f["shards"][0]["x"], f["shards"][0]["y"],
             f["shards"][0]["vx"], f["shards"][0]["vy"])
            for f in model["shot_frames"] if f["tick"] <= 40]
        first_shard_contacts = [
            e for e in model["physics_events"]
            if e["type"] == "shard_ground_contact" and e["index"] == 0]
        print("REAL_CASE_2_SHARD0_MODELED_FRAMES", first_shard_positions,
              "contacts", first_shard_contacts, flush=True)

        target = next(w for w in model["final_worms"] if w["id"] == "4")
        # Half-pixel SceneGround drawDamage sampling removes the old false
        # drowning prediction on this independent original AIR capture.
        # Actual AIR: alive (1494, 1139), 486 HP. Model still differs by
        # a few pixels / HP, so explicitly retain NOT_VERIFIED status.
        self.assertEqual(target["state"], "standing")
        self.assertEqual(model["model_outcome"], "modeled_survived")
        self.assertLessEqual(abs(target["x"] - REAL_TARGET[0]), 4)
        self.assertLessEqual(abs(target["y"] - REAL_TARGET[1]), 5)
        self.assertLessEqual(abs(target["hp"] - REAL_TARGET[2]), 2)
        self.assertFalse(model["game_physics_verified"])

        print("REAL_GROUNDBREAKER_CASE_2 model_outcome=", model["model_outcome"],
              "model_final=", target, "original_final=", REAL_TARGET,
              "model_explosions=", model.get("explosions"),
              "model_target_frames=",
              [(f["tick"], next(w for w in f["worms"] if w["id"] == "4"))
               for f in model["shot_frames"] if f["tick"] in
               (39, 40, 44, 45, 46, 57, 63, 69, 75, 81, 93, 96, 100)],
              flush=True)


if __name__ == "__main__":
    import unittest
    unittest.main()
