"""Captured AIR shot 7/8 end-to-end regressions for SceneGround ERASE edges.

Fixtures are the exact user's source snapshots and trimmed AIR traces:
all recorded damage and crater events plus final target states. Shot 8
proves a two-pixel terrain-following correction; no per-shot HP fudge.
"""
import json
from pathlib import Path
import unittest

from bridge import Terrain
from shards import World, WormState, step_worm
from siege_destroyer import _permanent
from siege_live_diff import replay


BASE = Path(__file__).parent / "fixtures" / "siege_live"


def evidence(shot):
    snap = json.loads((BASE / f"shot{shot}_snapshot.json").read_text())
    trace = json.loads((BASE / f"shot{shot}_trace_compact.json").read_text())
    return snap, trace


class CapturedSiegeRasterReplayTests(unittest.TestCase):
    def test_source_bitmap_edge_maintains_rolling_support(self):
        snap, trace = evidence(8)
        ground = Terrain.from_snapshot(snap["terrain"])
        world = World(ground, _permanent(snap, ground),
                      scene_ground_half_pixel_y=True,
                      scene_ground_opaque_pixels=True)
        for e in trace["terrain_damage_events"]:
            world.carve(e["x"], e["y"], e["radius"])
        # The actual AIR ground_probe at scene frames 593 and 594
        # observed these two support pixels as SOLID after every crater.
        self.assertTrue(world.solid(882, 1036))
        self.assertTrue(world.solid(884, 1035))
        # AIR shard_ground_probes at scene frame 591: left flank of
        # radius-30 shard crater (746,1045) is erased. A conservative
        # full-pixel model for the SMALL crater incorrectly keeps it.
        self.assertFalse(world.solid(718, 1052))
        self.assertFalse(world.solid(718, 1055))
        # The older half-pixel hole removed the same two pixels.
        old = World(ground, _permanent(snap, ground),
                    scene_ground_half_pixel_y=True)
        for e in trace["terrain_damage_events"]:
            old.carve(e["x"], e["y"], e["radius"])
        self.assertFalse(old.solid(882, 1036))
        self.assertFalse(old.solid(884, 1035))

    def test_source_unit_roll_matches_recorded_two_tick_transition(self):
        snap, trace = evidence(8)
        ground = Terrain.from_snapshot(snap["terrain"])
        world = World(ground, _permanent(snap, ground),
                      scene_ground_half_pixel_y=True,
                      scene_ground_opaque_pixels=True)
        for e in trace["terrain_damage_events"]:
            world.carve(e["x"], e["y"], e["radius"])
        target = WormState(
            ident="7", enemy=True, hp=378.0,
            px=877.0, py=1019.0, x=877, y=1019,
            dx=0.0, dy=1.0, state="rolling",
            use_source_rolling=True, rollable=True, rolling=6)
        world.siege_worms = [target]
        world.active_shooter_id = "4"
        step_worm(world, target, 1.0)
        self.assertEqual((target.x, target.y, target.rolling), (882, 1017, 3))
        step_worm(world, target, 1.0)
        self.assertEqual((target.x, target.y, target.rolling), (884, 1016, 1))

    def test_air_projectile_and_target_parity_in_two_shots(self):
        for shot in (7, 8):
            with self.subTest(shot=shot):
                snap, trace = evidence(shot)
                result = replay(snap, trace)
                self.assertIsNone(result["replay_error"])
                self.assertEqual(result["model"]["hp_loss"], result["actual_loss"])
                impacts = result["ordered_ground_damage_pairs"]
                self.assertEqual(len(impacts), 6)
                self.assertTrue(all(x["match"] for x in impacts),
                                f"shot {shot}: {impacts}")
                target = next(
                    row for row in result["all_unit_differences"]
                    if row["id"] == str(snap["target_id"]))
                self.assertEqual(
                    (target["hp_delta_model_minus_game"],
                     target["x_delta_model_minus_game"],
                     target["y_delta_model_minus_game"]),
                    (0, 0, 0), f"shot {shot}: {target}")


if __name__ == "__main__":
    unittest.main()
