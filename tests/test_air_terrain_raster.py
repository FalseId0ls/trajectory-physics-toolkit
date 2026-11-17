"""Lossless recorded-AIR GroundBreaker crater replay safety tests."""
from __future__ import annotations

import base64
import zlib
import sys
from pathlib import Path
from unittest import TestCase

# This file sorts before test_bridge.py, the usual source-path bootstrap.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from air_terrain_raster import (apply_original_air_patches,
                                synthetic_air_patch)
from bridge import Terrain
from groundbreaker_raster_probe import compare_raster
from shards import PAD, World


def _terrain_snapshot():
    raw = bytes(8 * 3 // 8)
    packed = base64.b64encode(zlib.compress(raw)).decode("ascii")
    return {"width": 8, "height": 3, "water_y": 2,
            "encoding": "zlib-base64-bitset-msb",
            "data": packed, "permanent_data": packed}


class RecordedAIRRasterTests(TestCase):
    def world(self):
        terrain = Terrain.from_snapshot(_terrain_snapshot())
        return World(terrain, terrain)

    def test_rgbs_not_alpha_are_the_ground_hit_test(self):
        world = self.world()
        # ARGB: zero alpha but red must be solid. Opaque black is empty.
        patch = synthetic_air_patch(
            1, 1, 2, 1, bytes([0, 255, 0, 0, 255, 0, 0, 0]))
        status = apply_original_air_patches(world, [patch])
        self.assertEqual(status["pixels"], 2)
        self.assertTrue(world.rows[1] >> (1 + PAD) & 1)
        self.assertFalse(world.rows[1] >> (2 + PAD) & 1)

    def test_post_event_erase_removes_solid_but_not_permanent(self):
        terrain = Terrain(8, 3, 2, bytes([0, 64, 0]))
        perm = Terrain(8, 3, 2, bytes([0, 64, 0]))
        world = World(terrain, perm)
        patch = synthetic_air_patch(1, 1, 1, 1, bytes([0, 0, 0, 0]))
        apply_original_air_patches(world, [patch])
        self.assertFalse(world.rows[1] >> (1 + PAD) & 1)
        self.assertTrue(world.permanent_solid(1, 1))
        self.assertTrue(world.solid(1, 1))

    def test_corrupt_patch_is_rejected_before_any_mutation(self):
        world = self.world()
        good = synthetic_air_patch(1, 1, 1, 1, bytes([255, 1, 0, 0]))
        bad = dict(good, data="%%%")
        original = tuple(world.rows)
        with self.assertRaisesRegex(ValueError, "payload"):
            apply_original_air_patches(world, [good, bad])
        self.assertEqual(tuple(world.rows), original)

    def test_conflicting_overlap_is_rejected_atomically(self):
        world = self.world()
        a = synthetic_air_patch(1, 1, 1, 1, bytes([255, 2, 0, 0]))
        b = synthetic_air_patch(1, 1, 1, 1, bytes([255, 0, 0, 0]))
        original = tuple(world.rows)
        with self.assertRaisesRegex(ValueError, "overlapping"):
            apply_original_air_patches(world, [a, b])
        self.assertEqual(tuple(world.rows), original)

    def test_captured_air_event_replays_exact_observed_pixels(self):
        patch = synthetic_air_patch(
            1, 1, 2, 1, bytes([255, 15, 0, 0, 255, 0, 0, 0]))
        snapshot = {"weapon": "GroundBreaker", "id": 123,
                    "terrain": _terrain_snapshot()}
        trace = {"snapshot_id": 123, "terrain_damage_events": [
            {"elapsed_ms": 2, "radius": 1, "x": 1, "y": 1,
             "raster_patches": [patch]}],
            "shard_ground_probes": [
                {"elapsed_ms": 1, "scene_frame": 1,
                 "terrain_damage_events_seen": 0, "probes": [
                     {"width": 2, "height": 1, "spacing": 1,
                      "cx": 2, "cy": 1, "ground_bits": "00",
                      "permanent_bits": "00"}]},
                {"elapsed_ms": 3, "scene_frame": 2,
                 "terrain_damage_events_seen": 1, "probes": [
                     {"width": 2, "height": 1, "spacing": 1,
                      "cx": 2, "cy": 1, "ground_bits": "10",
                      "permanent_bits": "00"}]}]}
        output = compare_raster(snapshot, trace, raster_mode="recorded_air")
        self.assertEqual(output["mismatches"], 0)
        self.assertTrue(output["recorded_air_terrain_replay_exact"])
        self.assertFalse(output["engine_verified"])
        self.assertEqual(output["exact_air_patch_pixels_applied"], 2)
        # Event order must be explicit; timestamps may alias on one tick.
        del trace["shard_ground_probes"][0]["terrain_damage_events_seen"]
        status = compare_raster(snapshot, trace, raster_mode="recorded_air")
        self.assertEqual(status["status"],
                         "NOT_COMPARABLE_AMBIGUOUS_AIR_EVENT_ORDER")
        self.assertIsNone(status["mismatches"])

    def test_original_scene_hit_test_includes_permanent_pixels(self):
        base = _terrain_snapshot()
        base["permanent_data"] = base64.b64encode(
            zlib.compress(bytes([0, 64, 0]))).decode("ascii")
        snapshot = {"weapon": "GroundBreaker", "id": 123,
                    "terrain": base}
        patch = synthetic_air_patch(1, 1, 1, 1, bytes([255, 0, 0, 0]))
        trace = {"snapshot_id": 123, "terrain_damage_events": [
            {"elapsed_ms": 1, "x": 1, "y": 1, "radius": 1,
             "raster_patches": [patch]}],
            "shard_ground_probes": [{"elapsed_ms": 2, "scene_frame": 1,
                "terrain_damage_events_seen": 1, "probes": [{
                    "width": 1, "height": 1, "spacing": 1,
                    "cx": 1, "cy": 1, "ground_bits": "1",
                    "permanent_bits": "1"}]}]}
        result = compare_raster(snapshot, trace, raster_mode="recorded_air")
        self.assertEqual(result["mismatches"], 0)
        self.assertEqual(result["permanent_mismatches"], 0)
        self.assertTrue(result["recorded_air_terrain_replay_exact"])

    def test_no_recorded_patches_fails_closed(self):
        snapshot = {"weapon": "GroundBreaker", "id": 123,
                    "terrain": _terrain_snapshot()}
        trace = {"snapshot_id": 123, "terrain_damage_events": [
            {"elapsed_ms": 2, "radius": 1, "x": 1, "y": 1}],
            "shard_ground_probes": [
                {"elapsed_ms": 3, "scene_frame": 2,
                 "terrain_damage_events_seen": 1, "probes": []}]}
        result = compare_raster(snapshot, trace, raster_mode="recorded_air")
        self.assertEqual(result["status"],
                         "NOT_COMPARABLE_MISSING_AIR_RASTER_PATCHES")
        self.assertIsNone(result["mismatches"])
