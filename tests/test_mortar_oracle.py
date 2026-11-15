"""Siege Destroyer live AIR shot-trace and damage differential regressions."""
from __future__ import annotations
import copy
from pathlib import Path
import unittest

from mortar_oracle import (compare_mortar, _projectile_series,
                          _peak_shard_sample, _seeded_shard_launch)
from physics_oracle import compare
from test_multi_weapon import MultiWeaponTests


def snapshot():
    data = MultiWeaponTests().mortar_snapshot()
    data.update(id=8, weapon_display="Siege Destroyer",
                mortar_variant="siege_destroyer",
                damage=50, damage_radius=90, explosion_radius=65,
                rng_state={"seed": 12345, "counter": 5})
    return data


def trace():
    rng = {"seed": 12345, "counter": 5}
    return {
        "version": 2, "type": "shot_trace",
        "snapshot_id": 8, "weapon": "Mortar", "target_id": "enemy",
        "rng_at_snapshot": rng,
        "predicted_status": "predicted", "predicted_angle": 0.0,
        "predicted_expected_damage": 80,
        "predicted_minimum_modeled_damage": 60,
        "predicted_maximum_modeled_damage": 100,
        "predicted_snapshot_seed_damage": 85,
        "predicted_source_weapon_id": 305,
        "trigger_elapsed_ms": 80,
        "event_reason": "crosshair_deactivated",
        "samples": [
            {"elapsed_ms": 20, "rng": rng,
             "units": [{"id":"enemy", "x": 230, "y": 150, "hp": 100}],
             "objects": []},
            {"elapsed_ms": 100, "rng": rng,
             "units": [{"id":"enemy", "x": 230, "y": 150, "hp": 100}],
             "objects": [
                 {"id": "40", "kind":
                  "ru.pragmatix.wormix.weapons.ammo::MortarMissile",
                  "x": 201, "y": 150, "vx": 30, "vy": 1},
                 {"id": "41", "kind":
                  "ru.pragmatix.wormix.weapons.ammo::Shard",
                  "x": 206, "y": 145, "vx": 10, "vy": -11}
             ]},
            {"elapsed_ms": 4100, "rng": {"seed": 12346, "counter": 6},
             "units": [{"id":"enemy", "x": 245, "y": 151, "hp": 20}],
             "objects": []}
        ],
        "physics_events": [{"type": "stop_moving", "object_id":"40"}],
        "damage_events": [
            {"victim_id":"enemy", "event_power":50,
             "source_kind":"ru.pragmatix.wormix.weapons.ammo::MortarMissile"},
            {"victim_id":"enemy", "event_power":30,
             "source_kind":"ru.pragmatix.wormix.weapons.ammo::Shard"}
        ]
    }


class MortarTraceTests(unittest.TestCase):
    def test_mortar_trace_dispatch_and_ground_truth_hp_loss(self):
        state = snapshot()
        # This fixture's target begins at 100 HP.
        state["worms"][1]["hp"] = 100
        result = compare(state, trace())
        self.assertEqual(result["snapshot_id"], 8)
        self.assertEqual(result["weapon"], "Mortar")
        self.assertEqual(result["source_weapon_id"], 305)
        self.assertEqual(result["verification"], "NOT_VERIFIED")
        self.assertFalse(result["prediction_contradicted"])
        self.assertEqual(result["observed_target_hp_loss"], 80)
        self.assertEqual(result["observed_target_final_hp"], 20)
        self.assertEqual(result["predicted_expected_damage"], 80)
        self.assertFalse(result["damage_outside_modeled_range"])
        self.assertEqual(
            result["subsystems"]["target_hp_damage"]["observed_target_dx"], 15)
        self.assertEqual(
            result["subsystems"]["target_hp_damage"]["observed_target_dy"], 1)
        self.assertEqual(
            result["subsystems"]["five_shards"]["observed_distinct_ids"], 1)
        self.assertEqual(
            result["subsystems"]["main_flight"]["observed_distinct_missiles"], 1)
        self.assertEqual(
            result["subsystems"]["damage_events"]["observed_target_event_count"], 2)
        self.assertEqual(
            result["subsystems"]["physics_and_terrain_events"]["real_event_counts"],
            {"stop_moving": 1})
        self.assertTrue(all(not c["engine_verified"]
                            for c in result["subsystems"].values()))

    def test_real_damage_outside_modeled_range_is_flagged_not_verified(self):
        state = snapshot()
        state["worms"][1]["hp"] = 100
        data = trace()
        data["samples"][-1]["units"][0]["hp"] = 5
        result = compare(state, data)
        self.assertEqual(result["observed_target_hp_loss"], 95)
        self.assertFalse(result["damage_outside_modeled_range"])
        data["samples"][-1]["units"][0]["hp"] = 0
        data["predicted_maximum_modeled_damage"] = 79
        result = compare(state, data)
        self.assertEqual(result["observed_target_hp_loss"], 100)
        self.assertTrue(result["damage_outside_modeled_range"])
        self.assertEqual(
            result["subsystems"]["target_hp_damage"]["status"],
            "target_hp_observed_and_outside_modeled_range")
        self.assertEqual(result["verification"], "NOT_VERIFIED")

    def test_missing_target_at_final_frame_does_not_imply_death(self):
        state = snapshot()
        data = trace()
        data["samples"][-1]["units"] = []
        result = compare(state, data)
        self.assertIsNone(result["observed_target_hp_loss"])
        self.assertIsNone(result["damage_outside_modeled_range"])
        self.assertEqual(result["observed_outcome"],
                         "selected_target_missing_after_attack")
        self.assertFalse(result["prediction_contradicted"])

    def test_trace_battle_binding_fails_closed(self):
        state = snapshot()
        data = trace()
        data["snapshot_id"] = 900
        with self.assertRaisesRegex(ValueError, "IDs do not match"):
            compare_mortar(state, data)
        data = trace()
        data["rng_at_snapshot"] = {"seed":12346, "counter":5}
        with self.assertRaisesRegex(ValueError, "RNG anchors disagree"):
            compare_mortar(state, data)
        data = trace()
        data["target_id"] = "other"
        with self.assertRaisesRegex(ValueError, "target IDs differ"):
            compare_mortar(state, data)

    def test_original_siege_shards_share_id_zero_but_are_five_real_objects(self):
        # Recorded original shot: snapshot 7, target 6, seed161430/8.
        # All five Shards coexisted at elapsed_ms 4106 yet getId()==0.
        # Original source RNG predicts each position and velocity to
        # <0.000001. The old differential wrongly said "1 shard".
        state = snapshot()
        state["rng_state"] = {"seed": 161430, "counter": 8}
        state["worms"][1]["x"], state["worms"][1]["y"] = 4250, 798
        data = trace()
        data["rng_at_snapshot"] = {"seed": 161430, "counter": 8}
        data["damage_events"] = [{
            "source_kind": "ru.pragmatix.wormix.weapons.ammo::MortarMissile",
            "source_position": [4261, 767],
            "victim_position": [4250, 798],
            "victim_id": "enemy",
            "event_power": 27.029298951462884,
        }]
        observed = [
            (4253, 773, -11.3240385, 9.8369788),
            (4252, 772, -12.2566204, 8.6472687),
            (4251, 770, -13.8030497, 5.8716112),
            (4256, 775, -7.2496733, 13.1317264),
            (4251, 770, -13.9873413, 5.4179595),
        ]
        data["samples"][1]["objects"] = data["samples"][1]["objects"][:1] + [
            {"id":"0", "kind":"ru.pragmatix.wormix.weapons.ammo::Shard",
             "x":x, "y":y, "vx":vx, "vy":vy}
            for x,y,vx,vy in observed
        ]
        peak_ms, peak = _peak_shard_sample(data["samples"])
        self.assertEqual((peak_ms, len(peak)), (100, 5))
        seeded = _seeded_shard_launch(state, data, peak_ms, peak)
        self.assertEqual(seeded["status"],
                         "five_original_launches_match_captured_rng")
        self.assertEqual(seeded["matched_spawn_position_velocity_pairs"], 5)
        self.assertEqual(seeded["predicted_rng_after_five_launches"],
                         {"seed": 190955.0, "counter": 18})
        self.assertLess(seeded["maximum_velocity_error"], 0.000001)
        report = compare_mortar(state, data)
        shards = report["subsystems"]["five_shards"]
        self.assertEqual(shards["status"], "five_simultaneous_shards_observed")
        self.assertEqual(shards["observed_distinct_ids"], 1)
        self.assertEqual(shards["max_simultaneous_objects"], 5)
        self.assertFalse(shards["ids_unique_within_peak_frame"])
        self.assertEqual(
            report["subsystems"]["source_rng_shard_launch"]["status"],
            "five_original_launches_match_captured_rng")
        self.assertEqual(report["verification"], "NOT_VERIFIED")
        # A wrong velocity must not be presented as an exact RNG match.
        altered = copy.deepcopy(peak)
        altered[3]["vx"] += 0.5
        check = _seeded_shard_launch(state, data, peak_ms, altered)
        self.assertEqual(check["status"], "captured_rng_launch_disagrees")
        self.assertEqual(check["matched_spawn_position_velocity_pairs"], 4)

    def test_seeded_shard_match_requires_unambiguous_worm(self):
        state = snapshot()
        state["rng_state"] = {"seed": 161430, "counter": 8}
        state["worms"][1]["x"], state["worms"][1]["y"] = 4250, 798
        data = trace()
        data["damage_events"] = [{
            "source_kind": "ru.pragmatix.wormix.weapons.ammo::MortarMissile",
            "source_position": [4261, 767],
            "victim_position": [4250, 798],
            "victim_id": "enemy",
        }]
        peak = [{"id": "0"}] * 5
        # Another worm inside the radius could be the first unit
        # selected by original getUnitsInCircle() instead.
        state["worms"][0]["x"], state["worms"][0]["y"] = 4265, 767
        result = _seeded_shard_launch(state, data, 4106, peak)
        self.assertEqual(result["status"], "reference_worm_ambiguous")

    def test_new_trace_uses_stable_instance_uid_for_duplicate_shard_ids(self):
        data = trace()["samples"]
        data[1]["objects"] = [
            {"kind": "ru.pragmatix.wormix.weapons.ammo::Shard",
             "id": "0", "trace_uid": i+1, "x": 100+i,
             "y": 150, "vx": 15, "vy": 0}
            for i in range(5)
        ]
        grouped = _projectile_series(data, "Shard")
        self.assertEqual(len(grouped), 5)
        self.assertEqual(sorted(grouped), [
            "instance:1", "instance:2", "instance:3",
            "instance:4", "instance:5"])

    def test_mortar_physics_events_support_actual_swf_events_key(self):
        s = snapshot()
        t = trace()
        t["events"] = [{"type": "bounce", "object_id": "0"}]
        r = compare_mortar(s, t)
        self.assertEqual(
            r["subsystems"]["physics_and_terrain_events"]["real_event_counts"],
            {"bounce": 1})

    def test_scene_ground_damage_events_captured_even_without_hp_events(self):
        state = snapshot()
        data = trace()
        data["terrain_damage_events"] = [
            {"source_kind":
             "ru.pragmatix.wormix.weapons.ammo::MortarMissile",
             "x": 873, "y": 935, "radius": 65},
            {"source_kind": "ru.pragmatix.wormix.weapons.ammo::Shard",
             "x": 938, "y": 934, "radius": 30}
        ]
        out = compare_mortar(state, data)
        evidence = out["subsystems"]["all_ground_damage_explosions"]
        self.assertEqual(evidence["status"], "craters_recorded")
        self.assertEqual(evidence["observed_events"], 2)
        self.assertEqual(evidence["original_events"][1]["x"], 938)
        self.assertFalse(evidence["engine_verified"])

    def test_shard_name_filter_does_not_count_groundbreaker(self):
        data = trace()["samples"]
        data[1]["objects"].append({
            "id": "42", "kind": "ru.pragmatix.wormix.weapons.ammo::BouncingShard",
            "x": 100, "y": 150, "vx": 1, "vy": 2})
        pieces = _projectile_series(data, "Shard")
        self.assertEqual(list(pieces.keys()), ["41"])

    def test_trace_capture_payload_and_bridge_limit_support_mortar(self):
        root = Path(__file__).parents[1]
        client = (root / "mod/v5/FugasAimMod.as").read_text()
        bridge = (root / "scripts/bridge.py").read_text()
        oracle = (root / "scripts/physics_oracle.py").read_text()
        self.assertIn("predicted_expected_damage:previous.result.expected_damage", client)
        self.assertIn("predicted_maximum_modeled_damage:", client)
        self.assertIn("predicted_snapshot_seed_damage:", client)
        self.assertIn("if (trace.samples.length > 540)", client)
        self.assertIn("len(samples) > 540", bridge)
        self.assertIn("from mortar_oracle import compare_mortar", oracle)
        self.assertIn('result["observed_target_hp_loss"] = comparison.get(', bridge)
        self.assertIn('result["weapon"] = snapshot.get("weapon")', bridge)


if __name__ == "__main__":
    unittest.main()
