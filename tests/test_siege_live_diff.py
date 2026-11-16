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
                # Exact source-conditional parity for THESE TWO originals,
                # not a general AIR game-engine guarantee.
                self.assertEqual(report["model"]["hp_loss"],
                                 expected_actual[name])
                real_hits = report["real_target_hits"]
                modeled_hits = report["modeled_target_hits"]
                self.assertEqual(len(modeled_hits), len(real_hits))
                for original, modeled_hit in zip(real_hits, modeled_hits):
                    self.assertEqual(modeled_hit["kind"], original["kind"])
                    self.assertEqual(modeled_hit["source"], original["source"])
                    self.assertEqual(
                        [modeled_hit["target_before"]["x"],
                         modeled_hit["target_before"]["y"]],
                        original["victim"])
                    self.assertEqual(modeled_hit["target_after"]["hp"],
                                     original["hp_after"])
                    self.assertEqual(len(modeled_hit["target_events"]), 1)
                    self.assertAlmostEqual(
                        modeled_hit["target_events"][0]["adjusted_power"],
                        original["power"], delta=1e-5)
                self.assertEqual(report["model"]["final_hp"],
                                 report["actual_target_final"]["hp"])
                actual_final = report["actual_target_final"]
                model_target = next(
                    d for d in report["all_unit_differences"]
                    if d["id"] == str(snap["target_id"]))
                self.assertEqual(model_target["status"], "compared")
                self.assertEqual(model_target["hp_delta_model_minus_game"], 0)
                self.assertEqual(model_target["x_delta_model_minus_game"], 0)
                self.assertEqual(model_target["y_delta_model_minus_game"], 0)
                # The final worm position may still diverge; retain the
                # comparison in CI instead of silently declaring parity.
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
                    "all_unit_differences": [
                        {"id": d["id"], "status": d["status"],
                         "hp": d.get("hp_delta_model_minus_game"),
                         "dx": d.get("x_delta_model_minus_game"),
                         "dy": d.get("y_delta_model_minus_game")}
                        for d in report["all_unit_differences"]],
                    "shard_launches": report["shard_launches"],
                    "far_projectile_steps": [
                        {"x": e["x"], "y": e["y"], "px": e["px"],
                         "py": e["py"], "vx": e["dx"], "vy": e["dy"],
                         "impact": e["impact"]}
                        for e in report["projectile_ticks"]
                        if e["kind"] == "shard" and e["x"] > 835
                        and e["x"] < 940],
                    "model_final_worm": (
                        report["target_movement_ticks"][-1]["after"]
                        if report["target_movement_ticks"]
                        else report["modeled_target_hits"][-1]["target_after"]
                        if report["modeled_target_hits"] else None),
                }, separators=(",",":")))

    def test_new_two_shots_model_vs_original_event_ledger(self):
        expected = {"shotC": (276, 276), "shotD": (174, 106)}
        for label, (actual, captured_seed_prediction) in expected.items():
            with self.subTest(label=label):
                snap = json.loads((FIXTURES / (label + "_snapshot.json")).read_text())
                trace = json.loads((FIXTURES / (label + "_trace.json")).read_text())
                self.assertEqual(snap["rng_state"], trace["rng_at_snapshot"])
                self.assertEqual(snap["id"], trace["snapshot_id"])
                self.assertEqual(trace["predicted_snapshot_seed_damage"],
                                 captured_seed_prediction)
                report = replay(snap, trace)
                self.assertEqual(report["actual_loss"], actual)
                craters = report["ordered_ground_damage_pairs"]
                print("SIEGE_NEW_LEDGER", label, json.dumps({
                    "actual": report["actual_loss"],
                    "captured_seed_original": captured_seed_prediction,
                    "modeled": report["model"],
                    "replay_error": report["replay_error"],
                    "real_target_hits": report["real_target_hits"],
                    "modeled_target_hits": [
                        {"tick": x["tick"], "kind": x["kind"],
                         "source": x["source"], "victim_before": x["target_before"],
                         "victim_after": x["target_after"],
                         "events": x["target_events"] }
                        for x in report["modeled_target_hits"]],
                    "ordered_craters": craters,
                    "all_unit_diffs": [
                        {"id":d["id"],"status":d["status"],
                         "hp":d.get("hp_delta_model_minus_game"),
                         "x":d.get("x_delta_model_minus_game"),
                         "y":d.get("y_delta_model_minus_game")}
                        for d in report["all_unit_differences"]],
                    "shard_spawns": report["shard_launches"],
                    "target_movement": [
                        {"tick":v["tick"],"before":[v["before"]["x"],
                         v["before"]["y"],round(v["before"]["dx"],3),
                         round(v["before"]["dy"],3),v["before"]["state"]],
                         "after":[v["after"]["x"],v["after"]["y"],
                         round(v["after"]["dx"],3),
                         round(v["after"]["dy"],3),
                         v["after"]["state"]]}
                        for v in report["target_movement_ticks"][:45]],
                    "late_projectile_positions": [
                        {"kind":v["kind"],"x":v["x"],"y":v["y"],
                         "dx":round(v["dx"],3),
                         "dy":round(v["dy"],3),
                         "impact":v["impact"]}
                        for v in report["projectile_ticks"]
                        if v["kind"] == "shard"
                        and 1750 <= v["x"] <= 1860
                    ][:65],

                }, separators=(",",":")))
                self.assertEqual(len(trace.get("terrain_damage_events", [])),6)
                self.assertEqual(len(trace["damage_events"]),5)
                self.assertEqual(report["verification"], "NOT_VERIFIED")

    def test_new_live_target_ground_snapshots_expose_pending_parity_gap(self):
        # Real D: ground settles at (1835,590) then the game moves the
        # worm to (1827,586) WITHOUT another HP damage event. Python
        # currently freezes it after the first position, so the two
        # late shards miss. Never convert this into a guessed hit bonus.
        snap = json.loads((FIXTURES / "shotD_snapshot.json").read_text())
        trace = json.loads((FIXTURES / "shotD_trace.json").read_text())
        report = replay(snap, trace)
        seen = []
        for frame in trace["samples"]:
            u = next((u for u in frame.get("units", [])
                      if str(u.get("id")) == "7"), None)
            if u is not None:
                seen.append((u["x"], u["y"]))
        self.assertIn((1835, 590), seen)
        self.assertIn((1827, 586), seen)
        # The recorded stable-version prediction was 106, regardless of
        # what future physics fixes predict when re-running this case.
        # Never lock a known-wrong model score into the regression suite.
        self.assertEqual(trace["predicted_snapshot_seed_damage"], 106)
        self.assertEqual(report["actual_loss"], 174)
        # Source UnitObject.rollable + UnitPhysicModel.nextState now makes
        # both late shards hit; the old post-impact model lost 68 HP.
        # Pin total HP and five observed hits for this fixed RNG seed,
        # but not a falsely exact final resting position or fifth crater.
        self.assertEqual(report["model"]["hp_loss"], 174)
        self.assertEqual(len(report["modeled_target_hits"]), 5)
        unexplained = report["observed_target_zero_dx_moves"]
        self.assertTrue(any(
            x["before"]["x"] == 1835 and x["before"]["y"] == 590
            and x["after"]["x"] == 1827 and x["after"]["y"] == 586
            for x in unexplained), unexplained)
        self.assertTrue(all(
            x["status"] == "observed_zero_dx_displacement"
            for x in unexplained))
        self.assertIsNone(report["replay_error"])
        self.assertEqual(report["verification"], "NOT_VERIFIED")
        # Preserve the exact original shell and first two shard contacts.
        self.assertEqual(
            [x["source"] for x in report["modeled_all_explosions"][:3]],
            [[1948,583],[1915,584],[1915,585]])

    def test_trace_records_unit_ground_and_model_flags(self):
        root = Path(__file__).parents[1]
        client = (root / "mod/v5/FugasAimMod.as").read_text()
        self.assertIn("sampleUnitPhysics(observed)", client)
        self.assertIn("sampleTargetGround(", client)
        self.assertIn("result.rolling = int(model.rolling)", client)
        self.assertIn("result.crawling = int(model.crawling)", client)
        self.assertIn("sample.scene_frame = int(", client)
        self.assertIn("unitEntry.ground_probe", client)
        self.assertIn("FROM SNAPSHOT: UP ", client)
        self.assertIn("(aim changed during analysis)", client)

    def test_new_trace_diagnostics_are_passive_and_autosaved(self):
        root = Path(__file__).parents[1]
        client = (root / "mod/v5/FugasAimMod.as").read_text()
        bridge = (root / "scripts/bridge.py").read_text()
        self.assertIn("source_trace_uid:traceInstanceId(source)", client)
        self.assertIn("physics:readOriginalPhysParams(gameObject)", client)
        self.assertIn("startWatchingTerrainDamage(shown.shotTrace)", client)
        self.assertIn("onSceneTerrainDamage", client)
        self.assertIn("terrain_damage_events:trace.terrain_damage_events", client)
        self.assertIn("siege-ledger-", bridge)
        # The raw snapshot remains untouched, but PR18 replay receives the
        # same occupancy-only view as the pre-shot scorer.
        self.assertIn("replay_siege(original_for_compare, snapshot)", bridge)
        self.assertIn("siege_pr18_occupancy_snapshot(", bridge)
        self.assertIn("different units=%s; first crater mismatch=%s", bridge)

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
