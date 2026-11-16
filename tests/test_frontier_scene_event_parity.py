"""Original AIR event order and UnitPhysicModel rolling/crawling integration.

The live fixtures contain ORIGINAL observed events, not synthetic expected
damage totals. Unit crawling is source-verified only until a live crawl
recording is supplied. Exact raster/other scene callbacks remain unverified.
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from avm2_generic_motion import MotionBody
from avm2_scene_schedule import GroundBreakerSceneScheduler
from bridge import Terrain, Worm, Impact
from game_rng import GameRNG
from shards import WormState, run_sample, step_worm
from siege_unit_roll import process_ground_contact, step_source_rolling

FIXTURES = Path(__file__).parent / "fixtures" / "groundbreaker_live"


class TestWorld:
    width = 250
    height = 250
    water_y = 230
    active_shooter_id = None

    def __init__(self, *, flat=True):
        self.flat = flat
        self.siege_worms = []
        self.carves = []

    def solid(self, x, y):
        return self.flat and y >= 30

    def permanent_solid(self, x, y):
        return False

    def covered(self, x, y, margin=0):
        # This is an uncropped synthetic world, not a limited terrain ROI.
        # Do not pretend 18px around x=10 was missing from the snapshot.
        return 0 <= x < self.width and 0 <= y < self.height

    def carve(self, x, y, radius):
        self.carves.append((x, y, radius))


class RecordedGamePhysicsEvents(unittest.TestCase):
    def test_source_scene_steps_cache_then_frame_listeners_immediately(self):
        calls = []
        class Unit:
            ident = "unit-1"
        class Shard:
            def __init__(self, index):
                self.index = index
                self.live = True
        units = [Unit()]
        shards = [Shard(0), Shard(1)]
        ground = {"carved": False}

        def next_unit(obj, frame):
            calls.append(("unit", frame))
        def next_shard(index, obj, frame):
            calls.append(("shard", index, frame, ground["carved"]))
        def on_frame(index, shard, frame):
            calls.append(("Scene.FRAME", index, frame))
            if frame == 0 and index == 0:
                ground["carved"] = True
                shard.live = False
        trace = {"include_event_order": True}
        scheduler = GroundBreakerSceneScheduler(
            units, shards, next_unit, next_shard, on_frame, trace)
        scheduler.main_collision_spawn_frame()
        self.assertEqual(calls, [
            ("Scene.FRAME", 0, -1), ("Scene.FRAME", 1, -1)])
        calls.clear()
        self.assertTrue(scheduler.advance_frame(0))
        self.assertEqual(calls, [
            ("unit", 0), ("shard", 0, 0, False),
            ("shard", 1, 0, False),
            ("Scene.FRAME", 0, 0), ("Scene.FRAME", 1, 0),
        ])
        calls.clear()
        scheduler.advance_frame(1)
        self.assertEqual(calls, [
            ("unit", 1), ("shard", 1, 1, True),
            ("Scene.FRAME", 1, 1),
        ])
        events = trace["source_event_order"]
        self.assertEqual(
            [(x["phase"], x["id"]) for x in events[:5]],
            [("scene.FRAME", 0), ("scene.FRAME", 1),
             ("GameObject.nextState", "unit-1"),
             ("GameObject.nextState", 0),
             ("GameObject.nextState", 1)])

    def test_original_air_shard_fuse_cadence_matches_source_scene_frames(self):
        # Recorded game shot 4 provides original-world crater/damage events;
        # the ten shard explosions follow the original 40+6*i listener
        # fuses (approximately six 33ms frames between each observation).
        snap = json.loads((FIXTURES / "shot4_snapshot.json").read_text())
        live = json.loads((FIXTURES / "shot4_trace_compact.json").read_text())
        events = live["terrain_damage_events"]
        self.assertEqual(len(events), 11)
        self.assertEqual([int(e["radius"]) for e in events],
                         [70] + [55] * 10)
        times = [int(e["elapsed_ms"]) for e in events]
        self.assertTrue(all(right > left for left, right in
                            zip(times, times[1:])))
        # Real AIR elapsed time varies with frame pacing; events must
        # be ordered, not assigned invented exact millisecond timestamps.
        self.assertTrue(all(t2 - t1 > 0 for t1, t2 in
                            zip(times[1:], times[2:])))

        terrain = Terrain.from_snapshot(snap["terrain"])
        permanent = Terrain.from_permanent_snapshot(snap["terrain"])
        worms = [Worm.from_snapshot(w, terrain) for w in snap["worms"]]
        target = next(w for w in worms if w.id == str(snap["target_id"]))
        shooter = next(w for w in worms if w.id == str(snap["shooter"]["id"]))
        main = events[0]
        impact = Impact(
            main["x"], main["y"], None,
            main.get("source_physics", {}).get("dx", 0),
            main.get("source_physics", {}).get("dy", -1))
        report = {"include_frames": False, "include_event_order": True}
        run_sample(terrain, permanent, impact, target, worms,
                   snap["gravity"], snap["explosion_radius"],
                   snap["damage"], snap["damage_radius"],
                   GameRNG.from_snapshot(snap), trace_out=report,
                   shooter=shooter)
        modeled = report["explosions"]
        self.assertEqual(len(modeled), 11)
        self.assertEqual([e["crater_radius"] for e in modeled],
                         [70] + [55] * 10)
        detonation_frames = [e["frame"] for e in modeled[1:]]
        self.assertEqual(detonation_frames,
                         list(range(38, 38 + 6 * 10, 6)))
        ordered = report["source_event_order"]
        self.assertEqual(
            [e["phase"] for e in ordered if
             e["phase"] == "inflictDamage"],
            ["inflictDamage"] * 10)
        for event in ordered:
            if event["phase"] != "inflictDamage":
                continue
            pos = ordered.index(event)
            self.assertEqual(ordered[pos - 1]["phase"], "scene.FRAME")
            self.assertEqual(ordered[pos - 1]["id"], event["id"])

    def test_original_air_shot6_has_rolling_transitions_after_damage(self):
        # Not a Python parity assertion: this is the observed AIR truth
        # we must eventually match at every unit state transition.
        live = json.loads((FIXTURES / "shot6_trace_compact.json").read_text())
        rows = []
        for sample in live["samples"]:
            unit = next((u for u in sample.get("units", []) if
                         str(u.get("id")) == str(live["target_id"])), None)
            if unit:
                model = unit.get("model_state") or {}
                if sample.get("scene_frame") in (1017, 1018, 1019, 1020):
                    rows.append((sample["scene_frame"], unit["x"], unit["y"],
                                 model.get("rolling", 0)))
        self.assertEqual(rows, [
            (1017, 1084, 1302, -7),
            (1018, 1084, 1302, -2),
            (1019, 1083, 1303, -1),
            (1020, 1083, 1303, 0),
        ])


    def test_frontier_oracle_reports_first_real_game_unit_divergence(self):
        from frontier_live_event_oracle import compare
        # AIR shot4 has dense frame observations: main explosion is
        # observed in scene frame 521 and model tick0 is scene frame522.
        snap = json.loads((FIXTURES / "shot4_snapshot.json").read_text())
        trace = json.loads((FIXTURES / "shot4_trace_compact.json").read_text())
        result = compare(snap, trace)
        self.assertEqual(result["game_main_frame_anchor"], 521)
        self.assertTrue(result["frame_alignment_available"])
        self.assertGreater(result["observed_unit_frame_pairs"], 0)
        self.assertEqual(result["observed_explosions"], 11)
        self.assertEqual(result["modeled_explosions"], 11)
        self.assertEqual(result["verification"], "NOT_VERIFIED")
        # The source radius70 still disagrees with real AIR terrain and
        # therefore some worm frames. Do not disguise this as success.
        self.assertIsNotNone(result["first_unit_state_mismatch"])
        self.assertFalse(result.get("game_physics_verified", False))

    def test_new_air_swf_records_exact_callback_frames_and_cache_order(self):
        source = (Path(__file__).resolve().parents[1] /
                  "mod" / "v5" / "FugasAimMod.as").read_text()
        self.assertIn("gameSceneFrameAtEvent():Object", source)
        self.assertGreaterEqual(
            source.count("scene_frame:gameSceneFrameAtEvent()"), 3)
        self.assertIn("sample.game_object_cache = []", source)
        self.assertIn("cache_slot:slot", source)
        self.assertIn("slot:slot, kind:name, id:cacheId", source)
        self.assertIn("object_cache_cap_exceeded:", source)
        # The recorder reads only: no nextState invocation or game setter.
        snippet = source.split(
            "private static function sampleGameObjects(", 1)[1].split(
            "private static function gameSceneFrameAtEvent(", 1)[0]
        self.assertNotIn("gameObject.nextState()", snippet)

    def test_live_oracle_prefers_exact_callback_frame_over_time_guess(self):
        from frontier_live_event_oracle import _game_frame_anchor
        trace = json.loads((FIXTURES / "shot4_trace_compact.json").read_text())
        trace["terrain_damage_events"][0]["scene_frame"] = 777
        self.assertEqual(_game_frame_anchor(trace), (777, 0))

    def test_frontier_oracle_refuses_mismatched_snapshot_ids(self):
        from frontier_live_event_oracle import compare
        snap = json.loads((FIXTURES / "shot4_snapshot.json").read_text())
        trace = json.loads((FIXTURES / "shot4_trace_compact.json").read_text())
        trace["snapshot_id"] = 12345678
        with self.assertRaisesRegex(ValueError, "IDs do not match"):
            compare(snap, trace)


class OriginalUnitMotionTransitions(unittest.TestCase):
    def test_worm_roll_fuse_stop_preserves_fractional_physparams(self):
        world = TestWorld()
        worm = WormState("2", True, 500, 10.3430388, 11.125,
                         10, 11, state="rolling",
                         use_source_rolling=True, rolling=1)
        step_source_rolling(world, worm)
        self.assertEqual(worm.rolling, 0)
        self.assertEqual((worm.x, worm.y), (10, 11))
        self.assertAlmostEqual(worm.px, 10.3430388, places=7)
        self.assertAlmostEqual(worm.py, 11.125, places=7)
        self.assertEqual((worm.dx, worm.dy), (0, 0))

    def test_source_crawling_executes_real_next_crawl_pos_each_tenth_energy(self):
        world = TestWorld()
        worm = WormState(
            "3", True, 500, 10, 11, 10, 11,
            state="crawling", use_source_rolling=True,
            crawling=11)
        report = {}
        step_worm(world, worm, 1.0, report, 0)
        self.assertEqual((worm.x, worm.y), (11, 11))
        self.assertEqual(worm.walk_energy, 1)
        self.assertEqual(worm.state, "crawling")
        step_worm(world, worm, 1.0, report, 1)
        self.assertEqual((worm.x, worm.y), (12, 11))
        self.assertEqual(worm.walk_energy, 2)
        self.assertEqual(worm.state, "crawling")
        self.assertFalse(report.get("source_crawl_event_unverified", False))

    def test_crawling_over_ledge_dispatches_original_event_and_falls(self):
        world = TestWorld(flat=False)
        worm = WormState(
            "3", True, 500, 10, 11, 10, 11,
            state="crawling", use_source_rolling=True, crawling=11)
        report = {}
        step_worm(world, worm, 1, report, 5)
        self.assertEqual((worm.x, worm.y), (11, 20))
        self.assertEqual(worm.walk_energy, 0)
        self.assertEqual(worm.state, "falling")
        self.assertEqual(report["events"][0]["source_event"], "_-2E")
        self.assertTrue(report["source_crawl_event_unverified"])

    def test_unit_ground_unstick_carves_synchronously_before_bounce(self):
        class FullySolid(TestWorld):
            def solid(self, x, y):
                return True
        world = FullySolid()
        worm = WormState(
            "2", True, 500, 10, 10, 10, 10, dx=0, dy=3,
            state="falling", use_source_rolling=True)
        body = MotionBody(11, 11, 0, 3)
        report = {}
        process_ground_contact(world, worm, body, 10, 10, report)
        self.assertEqual(world.carves, [(10, 10, 19)])
        self.assertEqual(report["unit_custom_damage"], [{
            "x": 10, "y": 10, "radius": 19,
            "kind": "unit_ground_unstick",
            "raster_verified": False,
        }])
        self.assertFalse(report["flash_best_erase_verified"])

    def test_original_unit_cache_enumerates_multiple_collisions_in_order(self):
        world = TestWorld()
        moving = WormState(
            "2", True, 500, 10, 11, 10, 11,
            state="rolling", use_source_rolling=True, rolling=-7)
        first = WormState("3", True, 500, 14, 11, 14, 11,
                          state="standing", use_source_rolling=True)
        second = WormState("4", True, 500, 6, 11, 6, 11,
                           state="standing", use_source_rolling=True)
        world.siege_worms = [moving, first, second]
        report = {}
        step_source_rolling(world, moving, report, 2)
        self.assertEqual(
            [e["target"] for e in report["unit_unit_contacts"]],
            ["3", "4"])
        self.assertTrue(first.rollable)
        self.assertTrue(second.rollable)
        self.assertEqual(first.state, "rolling")
        self.assertEqual(second.state, "rolling")
        self.assertEqual(moving.roll_distance, 1)

    def test_active_shooter_blocks_roll_without_inheriting_velocity(self):
        world = TestWorld()
        world.active_shooter_id = "3"
        moving = WormState(
            "2", True, 500, 10, 11, 10, 11,
            state="rolling", use_source_rolling=True, rolling=-7)
        shooter = WormState("3", False, 500, 14, 11, 14, 11,
                            state="standing", use_source_rolling=True)
        world.siege_worms = [moving, shooter]
        report = {}
        step_source_rolling(world, moving, report, 2)
        self.assertEqual(len(report["unit_unit_contacts"]), 1)
        self.assertTrue(report["unit_unit_contacts"][0]
                        ["active_shooter_excluded"])
        self.assertFalse(shooter.rollable)
        self.assertEqual(shooter.rolling, 0)
        self.assertEqual(moving.x, 10)


if __name__ == "__main__":
    unittest.main()
