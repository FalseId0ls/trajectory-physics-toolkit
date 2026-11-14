"""Tests for the game's decompiled §_-W1P§ RNG implementation."""
import json
import math
import unittest

from game_rng import GameRNG


class DecompiledGameRNGTests(unittest.TestCase):
    def test_sequential_raw_draws_match_lcg(self):
        rng = GameRNG(seed=1, counter=0)
        expected = [
            (58598, 0.2511917009602195),
            (127215, 0.5453317901234568),
            (79852, 0.34230109739368997),
            (222509, 0.9538280178326475),
        ]
        for count, (seed, value) in enumerate(expected, 1):
            self.assertAlmostEqual(rng.get_random(), value, places=14)
            self.assertEqual(rng.seed, seed)
            self.assertEqual(rng.counter, count)

    def test_get_int_in_range_uses_inclusive_upper_and_two_counter_ticks(self):
        rng = GameRNG(1, 50)
        # 1st draw after the range wrapper tick = 58598/233280
        self.assertEqual(rng.get_int_in_range(3, 7), 4)
        self.assertEqual(rng.counter, 52)
        self.assertEqual(rng.seed, 58598)

    def test_float_range_has_plus_one_and_two_ticks(self):
        rng = GameRNG(1, 0)
        self.assertAlmostEqual(rng.get_num_in_range(-3, 2),
                               -3 + 6 * (58598 / 233280), places=14)
        self.assertEqual(rng.counter, 2)

    def test_boolean_has_two_counter_ticks(self):
        rng = GameRNG(1, 0)
        self.assertTrue(rng.get_boolean())
        self.assertFalse(rng.get_boolean())
        self.assertEqual(rng.counter, 4)
        self.assertEqual(rng.seed, 127215)

    def test_peek_does_not_advance_live_rng(self):
        rng = GameRNG(12345, 23)
        before = rng.state()
        self.assertEqual(len(rng.peek(10)), 10)
        self.assertEqual(rng.state(), before)
        clone = rng.copy()
        self.assertEqual(rng.get_random(), clone.get_random())
        self.assertEqual(rng.counter, 24)

    def test_snapshots_can_resume_at_exact_seed_and_counter(self):
        snap = {"rng_state": {"seed": 127215, "counter": 42}}
        rng = GameRNG.from_snapshot(json.loads(json.dumps(snap)))
        self.assertAlmostEqual(rng.get_random(), 79852 / 233280)
        self.assertEqual(rng.counter, 43)

    def test_invalid_rng_state_is_rejected(self):
        for v in [math.nan, math.inf, "not a number", True]:
            with self.assertRaises(ValueError):
                GameRNG(v, 0)
        with self.assertRaises(ValueError):
            GameRNG(1, 0.5)

    def test_counter_wraps_like_actionscript_int(self):
        rng = GameRNG(1, 2147483647)
        rng.get_random()
        self.assertEqual(rng.counter, -2147483648)


if __name__ == "__main__":
    unittest.main()
