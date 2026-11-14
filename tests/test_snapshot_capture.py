"""Verify that the bridge records exact frames before running the solver."""
import json
from pathlib import Path
import socket
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bridge


def read_exact(sock, count):
    chunks = bytearray()
    while len(chunks) < count:
        chunk = sock.recv(count - len(chunks))
        if not chunk:
            raise EOFError("socket closed")
        chunks.extend(chunk)
    return bytes(chunks)


class SnapshotRecordingTests(unittest.TestCase):
    def test_recording_writes_exact_request_json_even_for_none_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            with bridge.BridgeServer(("127.0.0.1", 0), bridge.BridgeHandler) as server:
                server.snapshot_dir = Path(temporary)
                server.print_snapshots = False
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    # Use the full wire protocol twice on one socket. Preserve
                    # terrain encoding byte-for-byte, and keep every capture.
                    frames = [
                        b'{"version":2,"id":3,"terrain":{"data":"abc+/="}}',
                        b'{"version":2,"id":4,"terrain":{"data":"def+/="}}'
                    ]
                    with patch("weapon_analysis.analyze_weapon", side_effect=lambda data: {
                            "version": 2, "id": data["id"], "status": "none"}):
                        with socket.create_connection(server.server_address, timeout=4) as conn:
                            conn.settimeout(4)
                            for frame in frames:
                                conn.sendall(struct.pack(">I", len(frame)) + frame)
                                size = struct.unpack(">I", read_exact(conn, 4))[0]
                                reply = json.loads(read_exact(conn, size))
                                self.assertEqual(reply["status"], "none")
                    saved = list(Path(temporary).glob("snapshot-*.json"))
                    self.assertEqual(len(saved), 2)
                    self.assertEqual({path.read_bytes() for path in saved}, set(frames))
                finally:
                    server.shutdown()
                    worker.join(timeout=4)


if __name__ == "__main__":
    unittest.main()
