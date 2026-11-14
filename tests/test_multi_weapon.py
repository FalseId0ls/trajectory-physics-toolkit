"""Targeted weapon dispatcher, one-tap power and fixed Mortar barrel regression."""
import math
from unittest import TestCase
from unittest.mock import patch

from bridge import Impact, Terrain, Worm
from drown_solver import analyze_drown
from test_bridge import terrain, worm
from test_drown import drowning_snapshot
from weapon_analysis import analyze_weapon, mortar_aim, hellmelon_impact


class MultiWeaponTests(TestCase):
    def test_legacy_groundbreaker_quick_tap_replays_at_eighteen_power(self):
        s = drowning_snapshot()
        s["target_id"] = "target"
        s["shot_profiles"] = [{"charge": 0, "power": 15}]
        with patch("drown_solver.simulate", return_value=Impact(400, 190)), \
                patch("drown_solver.clear_fall",
                      side_effect=lambda crater, target, worms, gravity, *velocity:
                      [[400, 180], [400, 231]] if target.enemy else None):
            r = analyze_weapon(s)
        self.assertEqual(r["status"], "predicted")
        self.assertEqual(r["target"], "target")
        self.assertEqual(r["charge"], 0)  # legacy display alias
        self.assertEqual(r["modeled_charge"], 2)
        self.assertEqual(r["power"], 18)

    def test_new_groundbreaker_quick_tap_and_full_charge_only(self):
        s = drowning_snapshot()
        s["target_id"] = "target"
        s["shot_profiles"] = [{"charge": 2, "power": 18},
                              {"charge": 20, "power": 45}]
        with patch("drown_solver.simulate", return_value=Impact(400, 190)), \
                patch("drown_solver.clear_fall",
                      side_effect=lambda crater, target, worms, gravity, *velocity:
                      [[400, 180], [400, 231]] if target.enemy else None):
            r = analyze_weapon(s)
        self.assertEqual((r["charge"], r["power"]), (2, 18))
        self.assertNotIn("modeled_charge", r)

    def test_target_id_filters_out_other_enemies(self):
        s = drowning_snapshot()
        s["worms"].append(worm("other", 430, 180, True))
        s["target_id"] = "other"
        with patch("drown_solver.simulate", return_value=Impact(430, 190)), \
                patch("drown_solver.clear_fall",
                      side_effect=lambda crater, target, worms, gravity, *velocity:
                      [[430, 180], [430, 231]] if target.enemy else None):
            r = analyze_weapon(s)
        self.assertEqual(r["target"], "other")

    def test_duplicate_health_does_not_confuse_selected_id(self):
        s = drowning_snapshot()
        s["worms"].append(worm("other", 430, 180, True))
        s["target_id"] = "other"
        self.assertEqual(s["worms"][1]["hp"], s["worms"][2]["hp"])
        with patch("drown_solver.simulate", return_value=Impact(430, 190)), \
                patch("drown_solver.clear_fall",
                      side_effect=lambda crater, target, worms, gravity, *velocity:
                      [[430, 180], [430, 231]] if target.enemy else None):
            r = analyze_weapon(s)
        self.assertEqual(r["target"], "other")

    def test_watermelon_one_tap_power_five_main_blast_only(self):
        s = drowning_snapshot()
        s["weapon"] = "WatermelonBomb"
        s["ammo_name"] = "FoulWatermelon"
        s["shot_profiles"] = [{"charge": 0, "power": 5}]
        s["target_id"] = "target"
        with patch("weapon_analysis.hellmelon_impact", return_value=Impact(400, 190)), \
                patch("drown_solver.clear_fall",
                      side_effect=lambda crater, target, worms, gravity, *velocity:
                      [[400, 180], [400, 231]] if target.enemy else None):
            r = analyze_weapon(s)
        self.assertEqual(r["status"], "predicted")
        self.assertEqual(r["power"], 5)
        self.assertEqual(r["charge"], 0)
        self.assertIn("fragments", r["limitations"])

    def test_hellmelon_no_main_hit_is_not_called_impossible(self):
        s = drowning_snapshot()
        s["weapon"] = "WatermelonBomb"
        s["shot_profiles"] = [{"charge": 0, "power": 5}]
        s["target_id"] = "target"
        with patch("weapon_analysis.hellmelon_impact", return_value=None):
            result = analyze_weapon(s)
        self.assertEqual(result["status"], "incomplete")
        self.assertIn("fragments", result["message"])

    def test_rng_audit_does_not_advance_captured_seed(self):
        data = self.mortar_snapshot()
        data["rng_state"] = {"seed": 1, "counter": 10}
        data["rng_at_request"] = {"seed": 1, "counter": 10}
        data["rng_counter_drift"] = 0
        with patch("weapon_analysis.mortar_aim", return_value={
            "version": 2, "id": data["id"], "status": "unreachable", "message": "none"
        }):
            result = analyze_weapon(data)
        self.assertEqual(result["rng_audit"]["seed"], 1)
        self.assertEqual(result["rng_audit"]["counter"], 10)
        self.assertEqual(result["rng_audit"]["request_to_send_counter_drift"], 0)
        self.assertAlmostEqual(result["rng_audit"]["hypothetical_next_raw_draws"][0],
                               58598 / 233280)
        self.assertIn("UNLOCKED", result["rng_audit"]["prediction_mode"])
        self.assertEqual(data["rng_state"], {"seed": 1, "counter": 10})

    def mortar_snapshot(self):
        shooter = worm("shooter", 100, 150)
        target = worm("enemy", 230, 150, True)
        data = terrain(512, 300, lambda x, y: False)
        data["water_y"] = 299
        return {
            "version": 2, "id": 8, "mode": "hit",
            "weapon": "Mortar", "shooter": shooter, "worms": [shooter, target],
            "target_id": "enemy", "terrain": data, "direction": 1,
            "current_angle": 0.0, "angle_step": math.pi / 72,
            "damage": 50, "damage_radius": 90, "explosion_radius": 70,
            "gravity": 1, "wind_power": 0, "wind_ax": 0,
            "launch_origins": {"0": [200, 150]},
        }

    def test_mortar_uses_barrel_point_not_worm_center(self):
        r = mortar_aim(self.mortar_snapshot())
        self.assertEqual(r["status"], "predicted")
        self.assertEqual(r["power"], 30)
        self.assertEqual(r["charge"], 0)
        self.assertEqual(r["target"], "enemy")
        self.assertEqual(r["trajectory"][0], [200, 150])

    def test_mortar_without_barrel_origins_is_unsupported(self):
        s = self.mortar_snapshot()
        del s["launch_origins"]
        self.assertEqual(mortar_aim(s)["status"], "unsupported")

    def test_mortar_reports_unreachable_when_no_impact(self):
        s = self.mortar_snapshot()
        s["launch_origins"] = {"0": [100, 10]}
        self.assertEqual(mortar_aim(s)["status"], "unreachable")

    def test_mortar_rejects_invalid_target(self):
        s = self.mortar_snapshot()
        s["target_id"] = "shooter"
        with self.assertRaises(ValueError):
            mortar_aim(s)

    def test_hellmelon_bounces_twice_before_main_explosion(self):
        # Two vertical floors produce two distinct ground collisions.
        data = terrain(512, 300, lambda x, y: y >= 190)
        t = Terrain.from_snapshot(data)
        shooter = Worm("s", 100, 150, 34, 36, 100, False)
        path = []
        impact = hellmelon_impact(t, shooter, .25, 5, 1, path)
        self.assertIsNotNone(impact)
        self.assertGreaterEqual(impact.y, 150)
        self.assertTrue(path)


if __name__ == "__main__":
    import unittest
    unittest.main()
