"""Fail-closed differential tests for original game observation."""
import copy
import math
import unittest

from bridge import Impact, Terrain, Worm, simulate
from game_rng import GameRNG
from physics_oracle import compare
from shards import run_sample
from test_drown import drowning_snapshot
from test_shot_validation import shot_trace


EXPECTED = {
    "main_flight", "terrain_collision", "main_explosion_and_crater",
    "worm_movement_and_knockback", "ten_shards",
    "shard_collisions_and_explosions", "game_rng", "other_game_events",
}


def compatible_trace():
    trace = shot_trace()
    trace["target_id"] = "target"
    trace["weapon"] = "GroundBreaker"
    trace["initial_worms"] = [
        {"id": "shooter", "hp": 580},
        {"id": "target", "hp": 580},
    ]
    for frame in trace["samples"]:
        for unit in frame.get("units", []):
            if unit["id"] == "enemy":
                unit["id"] = "target"
    return trace


class PhysicsOracleTests(unittest.TestCase):
    def test_fractional_shard_drift_can_precede_integer_xy_divergence(self):
        from physics_oracle import _compare_shard_sampled_paths
        modeled = {
            "shard_spawns": [{"x": 100, "y": 200,
                              "vx": 3.0, "vy": -4.0}],
            "frames": [{"tick": 0, "shards": [
                {"index": 0, "x": 103, "y": 196,
                 "px": 103.1, "py": 196.05,
                 "vx": 3.0, "vy": -3.0, "live": True}]}],
        }
        observed = {"47": [
            (500, {"trace_uid": 10, "x": 100, "y": 200,
                   "px": 100.0, "py": 200.0,
                   "vx": 3.0, "vy": -4.0}),
            (517, {"trace_uid": 10, "x": 103, "y": 196,
                   "px": 103.2, "py": 196.05,
                   "vx": 3.0, "vy": -3.0}),
        ]}
        diff = _compare_shard_sampled_paths(
            {"terrain_damage_events": []}, observed, modeled)
        self.assertEqual(diff["shard_paths_compared"], 1)
        self.assertEqual(diff["shard_subpixel_states_compared"], 2)
        self.assertIsNone(diff["shard_path_first_mismatch"])
        first = diff["shard_subpixel_first_mismatch"]
        self.assertEqual(first["model_shard_index"], 0)
        self.assertEqual(
            first["first_subpixel_difference"]["elapsed_ms"], 517)
        self.assertAlmostEqual(
            first["first_subpixel_difference"]["error_px"], .1)
        self.assertFalse(diff["shard_path_engine_verified"])

    def test_shard_sampled_paths_match_spawn_identity_and_report_first_gap(self):
        from physics_oracle import _compare_shard_sampled_paths
        model = {
            "shard_spawns": [{"x": 100, "y": 200,
                              "vx": 3.0, "vy": -4.0}],
            "frames": [
                {"tick": 0, "shards": [
                    {"x": 103, "y": 196, "vx": 3.0, "vy": -3.0,
                     "live": True}]},
                {"tick": 1, "shards": [
                    {"x": 106, "y": 193, "vx": 3.0, "vy": -2.0,
                     "live": True}]},
            ],
        }
        pieces = {"17": [
            (500, {"trace_uid": 10, "x": 100, "y": 200,
                   "vx": 3.0, "vy": -4.0}),
            (517, {"trace_uid": 10, "x": 103, "y": 196,
                   "vx": 3.0, "vy": -3.0}),
            (530, {"trace_uid": 10, "x": 103, "y": 196,
                   "vx": 3.0, "vy": -3.0}),
            (550, {"trace_uid": 10, "x": 106, "y": 193,
                   "vx": 3.0, "vy": -2.0}),
        ]}
        real = {"terrain_damage_events": [{
            "source_trace_uid": 10, "source_kind": "BouncingShard",
            "elapsed_ms": 600}]}
        result = _compare_shard_sampled_paths(real, pieces, model)
        self.assertEqual(result["shard_paths_compared"], 1)
        self.assertEqual(result["shard_path_details"][0]["compared_unique_states"], 3)
        self.assertIsNone(result["shard_path_first_mismatch"])
        self.assertFalse(result["shard_path_engine_verified"])
        pieces["17"][-1] = (550, {
            "trace_uid": 10, "x": 112, "y": 190,
            "vx": 3.0, "vy": -2.0})
        diff = _compare_shard_sampled_paths(real, pieces, model)
        self.assertEqual(diff["shard_path_status"], "sampled_path_disagrees")
        self.assertEqual(diff["shard_path_first_mismatch"][
            "first_difference"]["elapsed_ms"], 550)

    def test_shard_detonations_compare_actual_coordinates_not_event_counts(self):
        from physics_oracle import _compare_shard_detonations
        observed = {"terrain_damage_events": [
            {"source_kind": "ru.pragmatix.wormix.weapons.ammo::GroundBreakerMissile",
             "x": 100, "y": 200, "elapsed_ms": 500},
            *[{"source_kind": "ru.pragmatix.wormix.weapons.ammo::BouncingShard",
               "x": 100 + i, "y": 200 + i, "elapsed_ms": 600 + 50 * i,
               "source_trace_uid": i + 2} for i in range(10)]]}
        model = {"explosions": [
            {"x": 100, "y": 200, "frame": -1},
            *[{"x": 100 + i, "y": 200 + i, "frame": 39 + 6 * i}
              for i in range(10)]]}
        exact = _compare_shard_detonations(observed, model)
        self.assertEqual(exact["detonation_position_status"],
                         "observed_detonation_positions_agree")
        self.assertEqual(exact["real_shard_detonations"], 10)
        self.assertFalse(exact["detonation_positions_engine_verified"])
        # Same 10 events, but one actual detonation is 2 pixels away.
        observed["terrain_damage_events"][5]["x"] += 2
        diff = _compare_shard_detonations(observed, model)
        self.assertEqual(diff["detonation_position_status"],
                         "detonation_position_diverges")
        self.assertEqual(diff["first_detonation_mismatch"]["shard_ordinal"], 5)
        self.assertEqual(diff["first_detonation_mismatch"]["error_px"], 2.0)

    def test_detonation_oracle_does_not_invent_unobserved_explosions(self):
        from physics_oracle import _compare_shard_detonations
        empty = _compare_shard_detonations({"terrain_damage_events": []},
                                           {"explosions": [{"frame": -1}]})
        self.assertEqual(empty["detonation_position_status"],
                         "incomplete_detonation_comparison")
        self.assertEqual(empty["real_shard_detonations"], 0)

    def test_all_eight_subsystems_default_to_unverified(self):
        snapshot = drowning_snapshot()
        trace = compatible_trace()
        result = compare(snapshot, trace)
        self.assertEqual(result["verification"], "NOT_VERIFIED")
        self.assertEqual(set(result["subsystems"]), EXPECTED)
        self.assertTrue(all(not item["engine_verified"]
                            for item in result["subsystems"].values()))
        self.assertEqual(result["subsystems"]["main_flight"]["status"],
                         "main_missile_not_observed")
        self.assertEqual(result["subsystems"]["main_explosion_and_crater"]["status"],
                         "no_terrain_probes")

    def test_actual_damage_events_are_diagnostic_not_fabricated(self):
        snapshot = drowning_snapshot()
        trace = compatible_trace()
        trace["damage_events"] = [{
            "victim_id": "target", "event_power": 12.5,
            "source_kind": "GroundBreakerMissile"}]
        report = compare(snapshot, trace)
        movement = report["subsystems"]["worm_movement_and_knockback"]
        self.assertEqual(movement["real_damage_event_count"], 1)
        self.assertFalse(movement["damage_comparison_verified"])
        self.assertEqual(report["verification"], "NOT_VERIFIED")

    def test_real_groundbreaker_shards_confirm_correct_aim_impact(self):
        from physics_oracle import _recommended_impact_confirmed_by_shards
        # Original AIR battle: snapshot 2, seed/counter 6326/8.
        # These launch positions and velocities are from the actual SWF.
        state = {"rng_state": {"seed": 6326, "counter": 8}}
        trace = {"predicted_impact": [1497, 915]}
        flight = [(7770, {"vx": 19.2984331, "vy": 2.8227775})]
        originals = [
            (1488, 910, -7.7198829, 15.1460691),
            (1488, 919, -9.1996196, 17.7585753),
            (1495, 905, -12.7990373, 2.2769811),
            (1487, 914, 0.494965, 17.9931934),
            (1487, 913, -1.9942705, 16.8826208),
            (1488, 920, -6.6607737, 9.9816879),
            (1491, 906, -16.6990413, 11.0064536),
            (1496, 905, 14.9954864, 0.3679507),
            (1488, 920, 6.7351678, 9.9316421),
            (1497, 905, 15.9626453, -1.0926831),
        ]
        parts = {
            str(12 + i): [(7796, dict(zip(("x", "y", "vx", "vy"), v)))]
            for i, v in enumerate(originals)
        }
        got = _recommended_impact_confirmed_by_shards(
            state, trace, parts, flight)
        self.assertIsNotNone(got)
        self.assertEqual((got.x, got.y), (1497, 915))
        # The oracle's older rounded-sample impact (1496, 914) must NOT
        # be misidentified as the original explosion point.
        trace["predicted_impact"] = [1496, 914]
        self.assertIsNone(_recommended_impact_confirmed_by_shards(
            state, trace, parts, flight))
        trace["predicted_impact"] = [1497, 915]
        parts["12"][0][1]["vx"] += 0.01
        self.assertIsNone(_recommended_impact_confirmed_by_shards(
            state, trace, parts, flight))

    def test_trace_mismatch_ids_fail_closed(self):
        snapshot = drowning_snapshot()
        trace = compatible_trace()
        trace["snapshot_id"] = 999
        with self.assertRaisesRegex(ValueError, "IDs do not match"):
            compare(snapshot, trace)

    def test_wrong_battle_with_same_snapshot_id_is_rejected_by_rng(self):
        snapshot = drowning_snapshot()
        snapshot["rng_state"] = {"seed": 15, "counter": 20}
        trace = compatible_trace()
        trace["rng_at_snapshot"] = {"seed": 16, "counter": 20}
        with self.assertRaisesRegex(ValueError, "RNG anchors disagree"):
            compare(snapshot, trace)

    def test_trace_actual_projectile_motion_is_separately_compared(self):
        snapshot = drowning_snapshot()
        trace = compatible_trace()
        trace["samples"][0]["objects"] = [{
            "id": "84", "kind": "ru.pragmatix.wormix.weapons.ammo::GroundBreakerMissile",
            "x": 100, "y": 150, "vx": 45, "vy": 0
        }]
        trace["samples"][1]["objects"] = [{
            "id": "84", "kind": "ru.pragmatix.wormix.weapons.ammo::GroundBreakerMissile",
            "x": 146, "y": 150, "vx": 45, "vy": 1
        }]
        result = compare(snapshot, trace)
        self.assertEqual(result["subsystems"]["main_flight"]["observed_frames"], 2)
        self.assertFalse(result["subsystems"]["main_flight"]["engine_verified"])

    def test_object_truncation_does_not_become_verified(self):
        snapshot = drowning_snapshot()
        trace = compatible_trace()
        trace["object_cap_exceeded"] = True
        trace["events_truncated"] = True
        result = compare(snapshot, trace)
        self.assertTrue(result["subsystems"]["other_game_events"]["object_cap_exceeded"])
        self.assertTrue(result["subsystems"]["other_game_events"]["events_truncated"])
        self.assertEqual(result["verification"], "NOT_VERIFIED")

    def test_simulator_exposes_main_terrain_collision_for_differential(self):
        snapshot = drowning_snapshot()
        t = Terrain.from_snapshot(snapshot["terrain"])
        shooter = Worm.from_snapshot(snapshot["shooter"], t)
        units = [Worm.from_snapshot(w, t) for w in snapshot["worms"]]
        frames = []
        hit = simulate(t, shooter, units, 0, 45, 1, 0,
                       frame_states=frames)
        self.assertIsNotNone(hit)
        self.assertTrue(frames)
        self.assertEqual(frames[0]["phase"], "pre_move")
        self.assertTrue(any(x["phase"] in ("terrain_collision", "worm_collision")
                            for x in frames))

    def test_one_seeded_post_explosion_records_all_modeled_components(self):
        snapshot = drowning_snapshot()
        terrain = Terrain.from_snapshot(snapshot["terrain"])
        permanent_data = dict(snapshot["terrain"])
        permanent_data["data"] = snapshot["terrain"]["permanent_data"]
        permanent = Terrain.from_snapshot(permanent_data)
        units = [Worm.from_snapshot(w, terrain) for w in snapshot["worms"]]
        rng = GameRNG(1, 0)
        detail = {"probe_points": [(400, 200), (400, 210)]}
        run_sample(terrain, permanent, Impact(400, 190, None, 2, 8),
                   units[1], units, 1, 69, 50, 90, rng, trace_out=detail)
        self.assertEqual(len(detail["shard_spawns"]), 10)
        self.assertEqual(detail["rng_after_spawns"]["counter"], 40)
        self.assertTrue(detail["frames"])
        self.assertTrue(detail["explosions"])
        self.assertIn("events", detail)
        self.assertEqual(len(detail["final_terrain_probe"]), 2)
        self.assertTrue(any("worms" in f and "shards" in f
                            for f in detail["frames"]))


if __name__ == "__main__":
    unittest.main()
