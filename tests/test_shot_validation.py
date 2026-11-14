"""Real-game shot telemetry protocol and outcome validation checks."""
import json
from pathlib import Path
import socket
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

from bridge import BridgeHandler, BridgeServer
from shot_trace_report import report


def shot_trace():
    return {
        "version": 2, "type": "shot_trace",
        "snapshot_id": 42, "weapon": "GroundBreaker",
        "target_id": "enemy", "predicted_status": "conditional",
        "predicted_seeded_enemy_drowned": True,
        "rng_at_snapshot": {"seed": 100, "counter": 12},
        "initial_worms": [{"id": "enemy", "hp": 500}],
        "water_y": 280, "event_reason": "crosshair_deactivated",
        "trigger_elapsed_ms": 250,
        "fire_time_rng_verified": False,
        "samples": [
            {"elapsed_ms": 0, "rng": {"seed": 100, "counter": 12},
             "units": [{"id": "enemy", "x": 70, "y": 200, "hp": 500}]},
            {"elapsed_ms": 200, "rng": {"seed": 100, "counter": 12},
             "units": [{"id": "enemy", "x": 70, "y": 200, "hp": 500}]},
            {"elapsed_ms": 300, "rng": {"seed": 101, "counter": 14},
             "units": [{"id": "enemy", "x": 70, "y": 220, "hp": 494}]},
            {"elapsed_ms": 6200, "rng": {"seed": 300, "counter": 62},
             "units": [{"id": "enemy", "x": 70, "y": 225, "hp": 494}]},
        ],
    }


class ShotTraceTests(unittest.TestCase):
    def test_alive_enemy_contradicts_seeded_drown_model(self):
        result = report(shot_trace())
        self.assertTrue(result["prediction_contradicted"])
        self.assertEqual(result["observed_assessment"],
                         "alive_above_water_after_observation")
        self.assertEqual(result["last_observed_target"]["hp"], 494)
        # RNG changed after the detected shot, not before it.
        self.assertFalse(result["rng_difference_was_before_observed_event"])
        self.assertFalse(result["fire_time_rng_verified"])
        self.assertEqual(result["pre_event_sample_rng"]["counter"], 12)

    def test_rng_drift_before_event_is_detected(self):
        data = shot_trace()
        data["samples"][1]["rng"] = {"seed": 111, "counter": 20}
        result = report(data)
        self.assertTrue(result["rng_difference_was_before_observed_event"])
        self.assertEqual(result["first_rng_difference_elapsed_ms"], 200)

    def test_missing_target_is_not_assumed_drowned(self):
        data = shot_trace()
        data["samples"][-1]["units"] = []
        result = report(data)
        self.assertFalse(result["prediction_contradicted"])
        self.assertEqual(result["observed_assessment"],
                         "target_not_present_at_last_frame_unknown_cause")

    def test_bridge_automatically_saves_fail_closed_physics_comparison(self):
        from test_drown import drowning_snapshot
        original = drowning_snapshot()
        original["rng_state"] = {"seed": 100, "counter": 12}
        trace = shot_trace()
        trace["target_id"] = "target"
        trace["initial_worms"] = [{"id": "target", "hp": 580}]
        for frame in trace["samples"]:
            for unit in frame["units"]:
                if unit["id"] == "enemy":
                    unit["id"] = "target"
        frame = json.dumps(trace).encode("utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "snapshot-before-shot.json").write_text(
                json.dumps(original), encoding="utf-8")
            with BridgeServer(("127.0.0.1", 0), BridgeHandler) as server:
                server.snapshot_dir = Path(tmp)
                server.print_snapshots = False
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    with socket.create_connection(server.server_address, timeout=6) as conn:
                        conn.settimeout(6)
                        conn.sendall(struct.pack(">I", len(frame)) + frame)
                        header = conn.recv(4)
                        self.assertEqual(len(header), 4)
                        count = struct.unpack(">I", header)[0]
                        payload = b""
                        while len(payload) < count:
                            payload += conn.recv(count - len(payload))
                        result = json.loads(payload)
                    self.assertEqual(result["status"], "trace_saved")
                    self.assertTrue(result["prediction_contradicted"])
                    self.assertFalse(result["physics_verified"])
                    saved = list(Path(tmp).glob("physics-diff-*.json"))
                    self.assertEqual(len(saved), 1)
                    comparison = json.loads(saved[0].read_text())
                    self.assertEqual(comparison["verification"], "NOT_VERIFIED")
                    self.assertTrue(all(not part["engine_verified"]
                                        for part in comparison["subsystems"].values()))
                finally:
                    server.shutdown()
                    worker.join(timeout=6)

    def test_bridge_saves_trace_without_invoking_solver(self):
        data = shot_trace()
        frame = json.dumps(data).encode("utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            with BridgeServer(("127.0.0.1", 0), BridgeHandler) as server:
                server.snapshot_dir = Path(tmp)
                server.print_snapshots = False
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    with patch("weapon_analysis.analyze_weapon") as analyzer:
                        with socket.create_connection(server.server_address, timeout=4) as connection:
                            connection.settimeout(4)
                            connection.sendall(struct.pack(">I", len(frame)) + frame)
                            header = connection.recv(4)
                            self.assertEqual(len(header), 4)
                            length = struct.unpack(">I", header)[0]
                            reply = b""
                            while len(reply) < length:
                                reply += connection.recv(length - len(reply))
                            response = json.loads(reply)
                    analyzer.assert_not_called()
                    self.assertEqual(response["status"], "trace_saved")
                    self.assertEqual(response["id"], 42)
                    saved = list(Path(tmp).glob("shot-trace-*.json"))
                    self.assertEqual(len(saved), 1)
                    self.assertEqual(saved[0].read_bytes(), frame)
                    self.assertEqual(list(Path(tmp).glob("snapshot-*.json")), [])
                finally:
                    server.shutdown()
                    worker.join(timeout=4)


if __name__ == "__main__":
    unittest.main()
