"""Regression checks for sacrificial shots, full shard sampling and CPU batches."""
import math
import os
import unittest
from unittest.mock import patch

from bridge import Impact, Terrain, Worm
from drown_solver import analyze_drown, shard_assisted_result
from test_bridge import terrain, worm
from test_drown import drowning_snapshot
import shards


class SacrificeShotTests(unittest.TestCase):
    def test_main_blast_ally_drown_still_shows_full_aim(self):
        data = drowning_snapshot()
        data["target_id"] = "target"
        data["worms"].append(worm("ally", 401, 180, False))
        path = [[401, 180], [401, 232]]
        with patch("drown_solver.simulate", return_value=Impact(401, 190)), \
             patch("drown_solver.clear_fall", side_effect=lambda crater, target, worms, gravity, *velocity:
                   path if target.id in ("target", "ally") else None), \
             patch("drown_solver.shard_assisted_result", return_value=None):
            result = analyze_drown(data)
        self.assertEqual(result["status"], "unsafe")
        self.assertEqual(result["target"], "target")
        self.assertIn("ally", result["ally_drown_ids"])
        self.assertEqual(result["trajectory"], [])  # fake projectile has no path
        self.assertEqual(result["fall_path"], path)
        self.assertEqual(result["charge"], 20)
        self.assertIn("taps_up", result)
        self.assertIn("taps_down", result)
        self.assertIn("angle", result)
        self.assertIn("impact", result)
        self.assertEqual(result["ally_drown_probability"], 1)

    def test_unsafe_shard_angle_remains_visible_even_if_ally_always_drowns(self):
        data = drowning_snapshot()
        surface = Terrain.from_snapshot(data["terrain"])
        candidates = [(Impact(400, 190, None, 10, 1), 0.0,
                       [[100, 150], [400, 190]],
                       Worm("target", 400, 180, 34, 36, 580, True),
                       20, 45)]
        units = [Worm.from_snapshot(w, surface) for w in data["worms"]]
        with patch("shards.sample_impact", return_value=(1.0, 1.0, 48, [[400, 180], [400, 240]])):
            result = shard_assisted_result(data, surface, surface, units, 1, 50, 90,
                                          70, 0.0, 1, math.pi / 72, 45, candidates)
        self.assertEqual(result["status"], "unsafe")
        self.assertEqual(result["drown_probability"], 1)
        self.assertEqual(result["ally_drown_probability"], 1)
        self.assertEqual(result["impact"], [400, 190])
        self.assertEqual(result["shard_samples"], 48)
        self.assertEqual(result["shard_impacts_checked"], 1)
        self.assertIn("taps_down", result)
        self.assertTrue(result["trajectory"])

    def test_no_early_stopping_for_zero_successes(self):
        surface = Terrain.from_snapshot(terrain(30, 30, lambda x, y: False))
        unit = Worm("target", 10, 10, 34, 36, 100, True)
        with patch("shards.run_sample", return_value=(False, False, [])) as run:
            probability, ally, count, path = shards.sample_impact(
                surface, surface, Impact(5, 5), unit, [unit],
                1.0, 10, 20, 30, 48, 3)
        self.assertEqual(count, 48)
        self.assertEqual(run.call_count, 48)
        self.assertEqual(probability, 0)


class CachedTerrainTests(unittest.TestCase):
    def test_repeated_trials_reuse_decode_but_cannot_share_carvings(self):
        data = terrain(80, 80, lambda x, y: y >= 30)
        solid = Terrain.from_snapshot(data)
        empty = Terrain.from_snapshot(terrain(80, 80, lambda x, y: False))
        shards.World._decode_rows.cache_clear()
        world_a = shards.World(solid, empty)
        world_b = shards.World(solid, empty)
        self.assertGreater(shards.World._decode_rows.cache_info().hits, 0)
        self.assertIsNot(world_a.rows, world_b.rows)
        self.assertTrue(world_a.solid(40, 40))
        self.assertTrue(world_b.solid(40, 40))
        world_a.carve(40, 40, 15)
        self.assertFalse(world_a.solid(40, 40))
        self.assertTrue(world_b.solid(40, 40))
        world_c = shards.World(solid, empty)
        self.assertTrue(world_c.solid(40, 40))


class CapturedSeedTests(unittest.TestCase):
    def test_shard_spawning_uses_game_lcg_and_preserves_live_snapshot(self):
        from game_rng import GameRNG
        rng = GameRNG(1, 17)
        original_seed = rng.copy()
        projected = shards.spawn_shards(Impact(200, 120), 0.5, rng)
        self.assertEqual(len(projected), 10)
        # Each of 10 shards draws two range values and each helper increments
        # the original game's counter twice (40 ticks total).
        self.assertEqual(rng.counter, 57)
        self.assertEqual(original_seed.counter, 17)
        self.assertNotEqual(rng.seed, original_seed.seed)

    def test_seeded_shot_replays_only_one_conditional_outcome(self):
        data = drowning_snapshot()
        data["rng_state"] = {"seed": 1, "counter": 17}
        solid = Terrain.from_snapshot(data["terrain"])
        target = Worm("target", 400, 180, 34, 36, 580, True)
        worms = [Worm.from_snapshot(w, solid) for w in data["worms"]]
        candidates = [(Impact(400, 190, None, 10, 1), 0.0,
                       [[100, 150], [400, 190]], target, 20, 45)]
        with patch("shards.replay_snapshot_seed",
                   return_value=(True, False, [[400, 180], [400, 240]], 40)) as actual, \\
             patch("shards.sample_impact") as monte_carlo:
            result = shard_assisted_result(
                data, solid, solid, worms, 1, 50, 90, 70,
                0, 1, math.pi / 72, 45, candidates)
        self.assertEqual(actual.call_count, 1)
        monte_carlo.assert_not_called()
        self.assertEqual(result["status"], "conditional")
        self.assertEqual(result["rng_replay"], "snapshot_conditioned")
        self.assertFalse(result["rng_verified_at_fire"])
        self.assertTrue(result["seeded_enemy_drowned"])
        self.assertFalse(result["seeded_ally_drowned"])
        self.assertNotIn("drown_probability", result)
        self.assertEqual(result["shard_samples"], 1)
        self.assertEqual(result["rng_shard_counter_delta"], 40)
        self.assertIn("NO RNG fire-time lock", result["message"])
        self.assertIn("angle", result)
        self.assertIn("taps_up", result)

    def test_seeded_ally_sacrifice_shot_is_still_visible(self):
        data = drowning_snapshot()
        data["rng_state"] = {"seed": 8, "counter": 29}
        solid = Terrain.from_snapshot(data["terrain"])
        target = Worm("target", 400, 180, 34, 36, 580, True)
        worms = [Worm.from_snapshot(w, solid) for w in data["worms"]]
        candidates = [(Impact(400, 190, None, 10, 1), 0.0,
                       [[100, 150], [400, 190]], target, 20, 45)]
        with patch("shards.replay_snapshot_seed",
                   return_value=(True, True, [[400, 180], [400, 240]], 40)):
            result = shard_assisted_result(data, solid, solid, worms, 1, 50, 90,
                                          70, 0, 1, math.pi / 72, 45, candidates)
        self.assertEqual(result["status"], "unsafe")
        self.assertTrue(result["seeded_ally_drowned"])
        self.assertIn("taps_down", result)

    def test_snapshot_seed_without_modelled_drowning_is_incomplete(self):
        data = drowning_snapshot()
        data["rng_state"] = {"seed": 1, "counter": 0}
        solid = Terrain.from_snapshot(data["terrain"])
        target = Worm("target", 400, 180, 34, 36, 580, True)
        worms = [Worm.from_snapshot(w, solid) for w in data["worms"]]
        candidates = [(Impact(400, 190, None, 10, 1), 0.0, [], target, 20, 45)]
        with patch("shards.replay_snapshot_seed", return_value=(False, False, [], 40)):
            result = shard_assisted_result(data, solid, solid, worms, 1, 50, 90,
                                          70, 0, 1, math.pi / 72, 45, candidates)
        self.assertEqual(result["status"], "incomplete")
        self.assertFalse(result["rng_verified_at_fire"])
        self.assertIn("NOT a no-shot proof", result["message"])

class BatchTests(unittest.TestCase):
    def test_all_five_impacts_processed_in_parallel_batches(self):
        surface = Terrain.from_snapshot(terrain(512, 240, lambda x, y: False))
        enemy = Worm("target", 210, 190, 34, 36, 580, True)
        shooter = Worm("shooter", 100, 150, 34, 36, 580, False)
        candidates = [(Impact(210 + n, 190, None, 10, 1),
                       n * math.pi / 72, [[100, 150], [210+n, 190]],
                       enemy, 20, 45) for n in range(5)]

        class InlinePool:
            def __init__(self, max_workers):
                self.max_workers = max_workers
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def map(self, fn, jobs):
                return [fn(job) for job in jobs]

        with patch.dict(os.environ, {"WORMIX_WORKERS": "3",
                                      "WORMIX_SHARD_SAMPLES": "16",
                                      "WORMIX_SHARD_IMPACTS": "0"}), \
             patch("drown_solver.ProcessPoolExecutor", side_effect=lambda max_workers: InlinePool(max_workers)) as pool, \
             patch("shards.sample_impact", return_value=(.75, .0, 16, [[210,190],[210,230]])) as samples:
            result = shard_assisted_result({}, surface, surface, [shooter, enemy], 1,
                                          50, 90, 70, 0, 1, math.pi / 72, 45,
                                          candidates)
        self.assertEqual(samples.call_count, 5)
        self.assertEqual(result["shard_impacts_checked"], 5)
        self.assertEqual(result["status"], "predicted")
        self.assertEqual(pool.call_args.kwargs["max_workers"], 3)


if __name__ == "__main__":
    unittest.main()
