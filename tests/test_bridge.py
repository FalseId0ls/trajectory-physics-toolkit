import base64
import copy
import json
import math
from pathlib import Path
import socket
import struct
import sys
import threading
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bridge


def terrain(width=512, height=240, solid=lambda x, y: y >= 180):
    stride = (width + 7) // 8
    bits = bytearray(stride * height)
    for y in range(height):
        for x in range(width):
            if solid(x, y):
                bits[y * stride + x // 8] |= 128 >> (x % 8)
    return {"width": width, "height": height, "water_y": height - 1,
            "encoding": "zlib-base64-bitset-msb",
            "data": base64.b64encode(zlib.compress(bits)).decode()}


def worm(id, x, y, enemy=False):
    return dict(id=id, x=x, y=y, width=24, height=36, hp=100,
                speed_x=0, speed_y=0, enemy=enemy)


def snapshot():
    shooter = worm("shooter", 100, 100)
    return dict(version=1, id=1, turn=2, shooter=shooter,
                worms=[shooter, worm("enemy", 300, 100, True)],
                direction=1, current_angle=0, angle_step=math.pi / 72,
                weapon="GroundBreaker", power=45, charge=20,
                damage=50, damage_radius=90, explosion_radius=70,
                gravity=1, wind_power=0, wind_ax=0, terrain=terrain())


def frame(data):
    body = json.dumps(data, separators=(",", ":")).encode()
    return struct.pack(">I", len(body)) + body


class PhysicsTests(unittest.TestCase):
    def test_row_padding_and_cave(self):
        # Ground above AND below an air pocket; height profiles would lose it.
        t = bridge.Terrain.from_snapshot(terrain(13, 20, lambda x, y: 2 <= y < 5 or y >= 15))
        self.assertTrue(t.solid(12, 3))
        self.assertFalse(t.solid(12, 10))
        self.assertTrue(t.solid(12, 16))
        self.assertFalse(t.solid(-1, 3))
        self.assertFalse(t.solid(13, 3))

    def test_bad_terrain_streams(self):
        for raw in [b"", b"\0" * 99, b"\0" * 1000]:
            t = terrain(8, 100)
            t["data"] = base64.b64encode(zlib.compress(raw)).decode()
            with self.assertRaises(ValueError):
                bridge.Terrain.from_snapshot(t)
        t = terrain(8, 100)
        t["data"] += "?"
        with self.assertRaises(ValueError):
            bridge.Terrain.from_snapshot(t)

    def test_candidate_ranges_both_directions(self):
        right = bridge.aim_candidates(0, 1, math.pi / 72)
        left = bridge.aim_candidates(math.pi, -1, math.pi / 72)
        self.assertEqual(len(right), 73)
        self.assertEqual(len(left), 73)
        self.assertAlmostEqual(left[0], math.pi / 2)
        self.assertAlmostEqual(left[-1], 3 * math.pi / 2)
        offset = bridge.aim_candidates(0.01, 1, math.pi / 72)
        self.assertTrue(all(abs((a - .01) / (math.pi / 72) - round((a - .01) / (math.pi / 72))) < 1e-8 for a in offset))

    def test_floor_substeps_and_synchronous_explosion_pixel(self):
        t = bridge.Terrain.from_snapshot(terrain(50, 50, lambda x, y: x == 25))
        shooter = bridge.Worm.from_snapshot(worm("s", 10, 10), t)
        impact = bridge.simulate(t, shooter, [], 0, 7.5, 1, 0)
        # ceil(7.5) substeps would instead hit (25, 10).
        self.assertEqual((impact.x, impact.y, impact.victim), (25, 11, None))
        # The shard spread uses the missile's flight direction at the hit.
        self.assertAlmostEqual(impact.vx, 7.5)
        self.assertAlmostEqual(impact.vy, 2.0)

    def test_gravity_after_position_and_wind(self):
        t = bridge.Terrain.from_snapshot(terrain(200, 100, lambda x, y: y >= 50))
        shooter = bridge.Worm.from_snapshot(worm("s", 20, 20), t)
        still = bridge.simulate(t, shooter, [], 0, 5, 1, 0)
        windy = bridge.simulate(t, shooter, [], 0, 5, 1, .5)
        self.assertIsNotNone(still)
        self.assertGreater(windy.x, still.x)
        self.assertEqual(still.y, 50)

    def test_direct_shot_right_and_left(self):
        s = snapshot()
        self.assertAlmostEqual(bridge.compute_aim(s), 0)
        s["shooter"]["x"] = 300
        s["worms"][1]["x"] = 100
        s["direction"] = -1
        s["current_angle"] = math.pi
        self.assertAlmostEqual(bridge.compute_aim(s), math.pi)

    def test_no_enemy_or_moving_enemy(self):
        s = snapshot()
        s["worms"][1]["enemy"] = False
        self.assertIsNone(bridge.compute_aim(s))
        s = snapshot()
        s["worms"][1]["speed_x"] = 1
        self.assertIsNone(bridge.compute_aim(s))

    def test_spawn_overlap_ignored_until_exit(self):
        s = snapshot()
        t = bridge.Terrain.from_snapshot(s["terrain"])
        worms = [bridge.Worm.from_snapshot(w, t) for w in s["worms"]]
        impact = bridge.simulate(t, worms[0], worms, 0, 45, 1, 0)
        self.assertEqual(impact.victim, "enemy")

    def test_damage_uses_center_inside_vertical_band(self):
        t = bridge.Terrain.from_snapshot(terrain())
        target = bridge.Worm.from_snapshot(worm("target", 200, 100, True), t)
        self.assertAlmostEqual(bridge.expected_damage(bridge.Impact(200, 110), target), 50 * (1 - 100 / 8100))
        self.assertAlmostEqual(bridge.expected_damage(bridge.Impact(200, 128), target), 50 * (1 - 100 / 8100))

    def test_invalid_inputs(self):
        for field, value in [("power", 20), ("charge", 1), ("wind_ax", 5),
                             ("current_angle", float("nan")), ("direction", 0),
                             ("weapon", "Bazooka"), ("angle_step", 0)]:
            s = snapshot()
            s[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                bridge.compute_aim(s)
        s = snapshot()
        s["worms"].append(copy.deepcopy(s["worms"][1]))
        with self.assertRaises(ValueError):
            bridge.compute_aim(s)


class SocketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = bridge.BridgeServer(("127.0.0.1", 0), bridge.BridgeHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def connect(self):
        sock = socket.create_connection(self.server.server_address, timeout=5)
        self.addCleanup(sock.close)
        return sock

    def reply(self, sock):
        size, = struct.unpack(">I", bridge.recv_exact(sock, 4))
        return json.loads(bridge.recv_exact(sock, size))

    def test_fragmented_prefix_body_and_coalesced_frames(self):
        sock = self.connect()
        encoded = frame(snapshot())
        for part in [encoded[:1], encoded[1:3], encoded[3:7], encoded[7:]]:
            sock.sendall(part)
        self.assertAlmostEqual(self.reply(sock), 0)
        s = snapshot()
        s["worms"][1]["enemy"] = False
        sock.sendall(frame(s) + encoded)
        self.assertIsNone(self.reply(sock))
        self.assertAlmostEqual(self.reply(sock), 0)

    def test_oversize_malformed_and_reconnect(self):
        for payload in [struct.pack(">I", bridge.MAX_FRAME + 1),
                        struct.pack(">I", 1) + b"{",
                        frame({"version": 1})]:
            sock = self.connect()
            sock.sendall(payload)
            self.assertEqual(sock.recv(1), b"")
            sock.close()
        sock = self.connect()
        sock.sendall(frame(snapshot()))
        self.assertAlmostEqual(self.reply(sock), 0)

    def test_truncated_frame_does_not_affect_new_connection(self):
        sock = self.connect()
        sock.sendall(struct.pack(">I", 20) + b"{}")
        sock.shutdown(socket.SHUT_WR)
        self.assertEqual(sock.recv(1), b"")
        other = self.connect()
        other.sendall(frame(snapshot()))
        self.assertAlmostEqual(self.reply(other), 0)

    def test_fire_event_rng_is_transferred_and_saved_without_replay(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            self.server.snapshot_dir = Path(folder)
            try:
                sock = self.connect()
                event = {
                    "version": 2, "type": "rng_fire_event",
                    "event": "GroundBreakerMissile.constructor.after_manage",
                    "snapshot_id": 7, "observed_ms": 12345,
                    "rng_state": {"seed": 97923, "counter": 2},
                }
                sock.sendall(frame(event))
                result = self.reply(sock)
                self.assertEqual(result["status"], "rng_saved")
                self.assertEqual(result["snapshot_id"], 7)
                self.assertEqual(result["rng_at_missile_creation"],
                                 {"seed": 97923.0, "counter": 2})
                saved = list(Path(folder).glob("rng-fire-*.json"))
                self.assertEqual(len(saved), 1)
                self.assertEqual(json.loads(saved[0].read_text()), event)
                # More than one event may be sent over a single connection.
                event["rng_state"] = {"seed": 23423, "counter": 42}
                sock.sendall(frame(event))
                self.assertEqual(self.reply(sock)["rng_at_missile_creation"],
                                 {"seed": 23423.0, "counter": 42})
                self.assertEqual(len(list(Path(folder).glob("rng-fire-*.json"))), 2)
            finally:
                del self.server.snapshot_dir

    def test_invalid_direct_fire_rng_is_rejected(self):
        event = {"version": 2, "type": "rng_fire_event",
                 "event": "GroundBreakerMissile.constructor.after_manage",
                 "snapshot_id": 7, "rng_state": {"seed": 97923, "counter": 2}}
        for change in (
                {"event": "unverified_event"},
                {"rng_state": {"seed": float("nan"), "counter": 2}},
                {"rng_state": {"seed": 97923, "counter": "two"}},
                {"snapshot_id": True}):
            data = dict(event, **change)
            with self.subTest(change=change):
                sock = self.connect()
                sock.sendall(frame(data))
                self.assertEqual(sock.recv(1), b"")

    def test_v2_drowning_response_includes_matching_id_and_paths(self):
        from test_drown import drowning_snapshot
        sock = self.connect()
        encoded = frame(drowning_snapshot())
        sock.sendall(encoded[:3])
        sock.sendall(encoded[3:])
        result = self.reply(sock)
        self.assertEqual(result["version"], 2)
        self.assertEqual(result["id"], 42)
        self.assertEqual(result["status"], "predicted")
        self.assertGreater(len(result["trajectory"]), 1)
        self.assertGreater(result["fall_path"][-1][1], 230)


if __name__ == "__main__":
    unittest.main()
