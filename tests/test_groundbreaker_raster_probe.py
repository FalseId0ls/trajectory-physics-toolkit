"""GroundBreaker terrain probes from the original AIR game, not model output."""
import json
from pathlib import Path
from unittest import TestCase

from groundbreaker_raster_probe import compare_raster

FIXTURE = Path(__file__).parent / "fixtures" / "groundbreaker_live"


class GroundBreakerOriginalRasterTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snapshot = json.loads(
            (FIXTURE / "shot1_snapshot.json").read_text())
        cls.trace = json.loads(
            (FIXTURE / "shot1_trace_compact.json").read_text())

    def test_source_radii_reproduce_more_original_pixels_than_contraction(self):
        original = compare_raster(self.snapshot, self.trace)
        legacy = compare_raster(self.snapshot, self.trace, radius_bias=-1)
        self.assertEqual(original["tested_pixels"], 111540)
        self.assertEqual(original["probe_frames"], 93)
        self.assertEqual(original["event_count"], 11)
        self.assertEqual(original["permanent_mismatches"], 0)
        self.assertEqual(original["mismatches"], 207)
        self.assertEqual(legacy["mismatches"], 1210)
        self.assertLess(original["mismatches"], legacy["mismatches"])
        self.assertEqual(original["incorrectly_left_solid"], 0)
        self.assertEqual(original["incorrectly_cleared"], 207)
        self.assertFalse(original["engine_verified"])

    def test_raw_swf_nested_probe_frames_match_compact_fixture(self):
        original = compare_raster(self.snapshot, self.trace)
        raw = {k: v for k, v in self.trace.items()
               if k != "shard_ground_probes"}
        raw["samples"] = [
            {"elapsed_ms": frame["elapsed_ms"],
             "scene_frame": frame.get("scene_frame"),
             "shard_ground_probes": frame["probes"]}
            for frame in self.trace["shard_ground_probes"]]
        nested = compare_raster(self.snapshot, raw)
        self.assertEqual(nested["probe_source"], "samples_nested")
        self.assertEqual(original["probe_source"], "top_level")
        for field in ("tested_pixels", "mismatches", "permanent_mismatches",
                      "incorrectly_cleared", "incorrectly_left_solid",
                      "first_differences"):
            self.assertEqual(nested[field], original[field], field)
        self.assertEqual(nested["tested_pixels"], 111540)

    def test_missing_ground_capture_is_not_zero_error(self):
        trace = {**self.trace, "shard_ground_probes": []}
        output = compare_raster(self.snapshot, trace)
        self.assertEqual(output["status"],
                         "NOT_COMPARABLE_NO_GROUND_PROBES")
        self.assertIsNone(output["mismatches"])
        self.assertFalse(output["engine_verified"])

    def test_missing_explosions_cannot_look_like_zero_errors(self):
        trace = {**self.trace, "terrain_damage_events": []}
        result = compare_raster(self.snapshot, trace)
        self.assertEqual(result["status"],
                         "NOT_COMPARABLE_NO_EXPLOSION_EVENTS")
        self.assertIsNone(result["mismatches"])
        self.assertFalse(result["engine_verified"])

    def test_wrong_rng_anchor_cannot_pair_two_battles(self):
        trace = {**self.trace,
                 "rng_at_snapshot": {"seed": 1, "counter": 1}}
        with self.assertRaisesRegex(ValueError, "RNG anchors disagree"):
            compare_raster(self.snapshot, trace)
