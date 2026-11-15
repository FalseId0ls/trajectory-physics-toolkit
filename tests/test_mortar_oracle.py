"""Siege Destroyer live AIR shot-trace and damage differential regressions."""
from __future__ import annotations
import copy
from pathlib import Path
import unittest

from mortar_oracle import compare_mortar, _projectile_series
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
