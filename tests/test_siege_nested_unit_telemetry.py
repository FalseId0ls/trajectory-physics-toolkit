"""Regression for nested AIR UnitPhysicModel telemetry in live traces."""
from __future__ import annotations

import unittest

from siege_live_diff import observed_zero_dx_target_moves


def frame(ms, scene, x, y, rolling, crawling=0):
    return {
        "elapsed_ms": ms, "scene_frame": scene,
        "units": [{
            "id": "2", "x": x, "y": y, "hp": 400,
            "physics": {"dx": 0.0, "dy": 0.0},
            "model_state": {
                "rolling": rolling, "rollable": rolling != 0,
                "crawling": crawling, "model_stable": False,
                "unit_stable": False
            },
            "ground_probe": {"below": True}
        }]
    }


class NestedUnitTelemetryTests(unittest.TestCase):
    def test_nested_roll_and_probe_are_preserved(self):
        trace = {"samples": [
            frame(100, 10, 100, 200, 9),
            frame(117, 11, 108, 201, 8),
        ]}
        transitions = observed_zero_dx_target_moves(trace, "2")
        self.assertEqual(len(transitions), 1)
        self.assertEqual(transitions[0]["before"]["rolling"], 9)
        self.assertEqual(transitions[0]["after"]["rolling"], 8)
        self.assertEqual(transitions[0]["after"]["rollable"], True)
        self.assertEqual(transitions[0]["after"]["ground_probe"]["below"], True)

    def test_scene_reset_not_reported_as_zero_dx_displacement(self):
        trace = {"samples": [
            frame(100, 950, 100, 200, 0),
            frame(150, 24, 50, 220, 0),
        ]}
        self.assertEqual(observed_zero_dx_target_moves(trace, "2"), [])

    def test_legacy_trace_without_scene_frames_keeps_observation(self):
        trace = {"samples": [
            frame(100, None, 1835, 590, 0),
            frame(116, None, 1827, 586, 0),
        ]}
        changes = observed_zero_dx_target_moves(trace, "2")
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["after"]["x"], 1827)

    def test_two_samples_in_same_scene_frame_are_not_reset(self):
        trace = {"samples": [
            frame(100, 17, 100, 200, 4),
            frame(106, 17, 101, 200, 4),
        ]}
        self.assertEqual(len(observed_zero_dx_target_moves(trace, "2")), 1)


if __name__ == "__main__":
    unittest.main()
