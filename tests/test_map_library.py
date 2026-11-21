"""Integration tests for immutable map library + live per-battle patches."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from map_library import MapLibrary, _compress
from bridge import Terrain

MID = "map_abcd76543210"
SID = "session_battle1234"


def request(action, **fields):
    return {"type": "map_v1", "action": action, "map_id": MID,
            "session_id": SID, **fields}


class TestFixedMapCache(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.library = MapLibrary(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def setup_base(self):
        response = self.library.handle(request("hello", width=16, height=8,
                                    water_y=7, witnesses=[{"argb": 0xFF010203}],
                                    tiles=[{"x": 0, "y": 0, "width": 2, "height": 2}]))
        self.assertEqual(response["status"], "need_base")
        # 2 bytes/row, split into uneven chunks to verify row coverage.
        occ = b"\xff\x01" * 8
        perm = b"\x00\x01" * 8
        for y, n in ((0, 3), (3, 5)):
            raw = occ[y*2:(y+n)*2] + perm[y*2:(y+n)*2]
            ack = self.library.handle(request("base_rows", y=y, rows=n,
                                               data=_compress(raw)))
            self.assertEqual(ack["status"], "received")
        tiles = bytes(range(16))
        self.library.handle(request("tile_rows", index=0, y=0, rows=1,
                                    data=_compress(tiles[:8])))
        self.library.handle(request("tile_rows", index=0, y=1, rows=1,
                                    data=_compress(tiles[8:])))
        self.assertEqual(self.library.handle(request("base_done")),
                         {"status": "ready", "revision": 0})

    def test_persistence_full_map_and_immutable_reuse(self):
        self.setup_base()
        model = self.library.expand({"id": 11, "version": 2, "water_y": 7,
            "terrain": {"encoding": "map-library-ref-v1", "map_id": MID,
                        "session_id": SID, "revision": 0}})
        ground = Terrain.from_snapshot(model["terrain"])
        self.assertEqual(ground.roi, None)
        self.assertTrue(ground.solid(0, 0))
        self.assertFalse(ground.solid(8, 0))
        self.assertTrue(ground.solid(15, 0))  # permanent ground
        self.assertEqual(model["map_cache"]["revision"], 0)
        # New Python process / battle can load cached map without reupload.
        other = MapLibrary(self.temp.name)
        msg = request("hello", width=16, height=8, water_y=7,
                      witnesses=[{"argb": 0xFF010203}],
                      tiles=[{"x": 0, "y": 0, "width": 2, "height": 2}])
        msg["session_id"] = "session_secondmatch"
        self.assertEqual(other.handle(msg)["status"], "known")

    def test_patches_are_revisioned_and_isolated_to_battle(self):
        self.setup_base()
        rev0 = {"id": 4, "version": 2, "water_y": 7,
                "terrain": {"encoding": "map-library-ref-v1", "map_id": MID,
                            "session_id": SID, "revision": 0}}
        patch = request("patch", revision=1, rect=[0, 0, 3, 2],
                        data=_compress(b"\x00\x00" + b"\x00\x00"),
                        tile_patches=[{"index": 0, "x": 0, "y": 0,
                                       "width": 2, "height": 2,
                                       "data": _compress(b"\x00"*16)}])
        self.assertEqual(self.library.handle(patch),
                         {"status": "patched", "revision": 1})
        with self.assertRaisesRegex(ValueError, "STALE_MAP_REVISION"):
            self.library.expand(rev0)
        rev0["terrain"]["revision"] = 1
        current = self.library.expand(rev0)
        self.assertFalse(Terrain.from_snapshot(current["terrain"]).solid(0, 0))
        # The immutable base is never changed by the battle carve.
        next_battle = request("hello", width=16, height=8, water_y=7,
                              witnesses=[{"argb": 0xFF010203}],
                              tiles=[{"x": 0, "y": 0, "width": 2, "height": 2}])
        next_battle["session_id"] = "session_newbattle21"
        self.assertEqual(self.library.handle(next_battle)["status"], "known")
        rev0["terrain"]["session_id"] = "session_newbattle21"
        rev0["terrain"]["revision"] = 0
        self.assertTrue(Terrain.from_snapshot(self.library.expand(rev0)["terrain"]).solid(0, 0))

    def test_missed_patch_and_identity_mismatch_fail_closed(self):
        self.setup_base()
        resp = self.library.handle(request("patch", revision=2, rect=[0, 0, 1, 1],
                                          data=_compress(b"\x00\x00")))
        self.assertEqual(resp, {"status": "revision_mismatch", "revision": 0})
        msg = request("hello", width=16, height=8, water_y=7,
                      witnesses=[{"argb": 0x10101010}], tiles=[])
        self.assertEqual(self.library.handle(msg)["status"], "map_identity_mismatch")
        with self.assertRaisesRegex(ValueError, "STALE_MAP_REVISION"):
            self.library.expand({"terrain": {"encoding": "map-library-ref-v1",
                 "map_id": MID, "session_id": SID, "revision": 0}})

    def test_full_upload_must_complete_before_aim(self):
        self.library.handle(request("hello", width=16, height=8, water_y=7,
                                    witnesses=[], tiles=[]))
        self.library.handle(request("base_rows", y=0, rows=1,
                                    data=_compress(b"\x00"*4)))
        with self.assertRaisesRegex(ValueError, "incomplete base map"):
            self.library.handle(request("base_done"))
        with self.assertRaisesRegex(ValueError, "STALE_MAP_REVISION"):
            self.library.expand({"terrain": {"encoding": "map-library-ref-v1",
                "map_id": MID, "session_id": SID, "revision": 0}})


if __name__ == "__main__":
    unittest.main()
