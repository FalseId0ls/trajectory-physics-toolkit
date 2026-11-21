"""Versioned fixed-map library and per-battle terrain cache for Wormix.

An AIR client registers an immutable ORIGINAL map once. Subsequent matches
identify it by the source bitmap fingerprint; collisions are guarded by map
geometry and sampled ARGB witnesses. Every battle gets its own mutable copy.

The running game's Scene.hitTestPoint / hitTestPermanent bits, not inferred
PNG transparency, are authoritative for collision. Source ARGB tile data is
stored separately for diagnostics and later original-raster replay. This
module never guesses whether missing terrain is empty or synchronized.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import zlib

MAX_DIM = 8192
MAX_PIXELS = 16_000_000
MAX_UNCOMPRESSED = 512 * 1024
MAX_TILES = 256
_MAP_ID = re.compile(r"^[a-zA-Z0-9_-]{8,128}$")
_SESSION_ID = re.compile(r"^[a-zA-Z0-9_-]{8,128}$")


def _uint(x, name, lo, hi):
    if isinstance(x, bool) or not isinstance(x, int) or not lo <= x <= hi:
        raise ValueError(f"invalid {name}")
    return x


def _key(msg, name, regex):
    value = msg.get(name)
    if not isinstance(value, str) or regex.fullmatch(value) is None:
        raise ValueError(f"invalid {name}")
    return value


def _inflate(value, n):
    if not isinstance(value, str) or len(value) > 3 * MAX_UNCOMPRESSED:
        raise ValueError("invalid encoded map chunk")
    try:
        packed = base64.b64decode(value, validate=True)
        dec = zlib.decompressobj()
        raw = dec.decompress(packed, n + 1)
        if len(raw) != n or not dec.eof or dec.unused_data or dec.unconsumed_tail:
            raise ValueError("map chunk size or stream mismatch")
        return raw
    except (ValueError, zlib.error) as e:
        raise ValueError("invalid map chunk encoding") from e


def _compress(raw):
    return base64.b64encode(zlib.compress(bytes(raw), 6)).decode("ascii")


def _bit(buf, stride, x, y):
    return bool(buf[y * stride + (x >> 3)] & (0x80 >> (x & 7)))


def _set_bit(buf, stride, x, y, value):
    offset = y * stride + (x >> 3)
    mask = 0x80 >> (x & 7)
    if value:
        buf[offset] |= mask
    else:
        buf[offset] &= ~mask & 255


@dataclass
class MapAsset:
    map_id: str
    width: int
    height: int
    water_y: float
    witnesses: list
    bits: bytearray
    permanent: bytearray
    tile_info: list = field(default_factory=list)
    tile_argb: list = field(default_factory=list)  # One bytearray per tile
    received_rows: set = field(default_factory=set)
    received_tile_rows: list = field(default_factory=list)
    completed: bool = False
    initial_objects: list = field(default_factory=list)

    @property
    def stride(self):
        return (self.width + 7) // 8

    def copy_battle(self, session_id):
        if not self.completed:
            raise ValueError("map base not finished")
        return MapBattle(session_id, self.map_id, self.width, self.height,
                         self.water_y, bytearray(self.bits),
                         bytearray(self.permanent),
                         [bytearray(t) for t in self.tile_argb],
                         list(self.tile_info))


@dataclass
class MapBattle:
    session_id: str
    map_id: str
    width: int
    height: int
    water_y: float
    bits: bytearray
    permanent: bytearray
    tile_argb: list
    tile_info: list
    revision: int = 0
    objects: list = field(default_factory=list)

    @property
    def stride(self):
        return (self.width + 7) // 8


class MapLibrary:
    """Process-local active battles; durable immutable maps saved to disk."""
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.assets = {}
        self.sessions = {}
        self.pending = {}

    def _filename(self, map_id):
        if _MAP_ID.fullmatch(map_id) is None:
            raise ValueError("invalid map id")
        return self.directory / (map_id + ".json.z")

    def _read(self, map_id):
        cached = self.assets.get(map_id)
        if cached is not None:
            return cached
        file = self._filename(map_id)
        if not file.exists():
            return None
        raw = file.read_bytes()
        if len(raw) > 24 * 1024 * 1024:
            raise ValueError("stored map too large")
        data = json.loads(zlib.decompress(raw))
        geom = data["geometry"]
        width, height = geom["width"], geom["height"]
        _uint(width, "map width", 1, MAX_DIM)
        _uint(height, "map height", 1, MAX_DIM)
        if width * height > MAX_PIXELS:
            raise ValueError("map dimensions too large")
        stride = (width + 7) // 8
        bits = bytearray(base64.b64decode(data["bits"], validate=True))
        permanent = bytearray(base64.b64decode(data["permanent"], validate=True))
        if len(bits) != stride * height or len(permanent) != len(bits):
            raise ValueError("stored map collision data corrupt")
        tiles = [bytearray(base64.b64decode(v, validate=True)) for v in data["tiles"]]
        info = data["tile_info"]
        if len(tiles) != len(info) or len(tiles) > MAX_TILES or any(
                len(t) != row["width"] * row["height"] * 4
                for t, row in zip(tiles, info)):
            raise ValueError("stored map ARGB tiles corrupt")
        digest = hashlib.sha256(bits + permanent + b"".join(tiles)).hexdigest()
        if digest != data["sha256"]:
            raise ValueError("stored map checksum mismatch")
        a = MapAsset(map_id, width, height, geom["water_y"],
                     data["witnesses"], bits, permanent, info, tiles,
                     completed=True)
        self.assets[map_id] = a
        return a

    def _save(self, a):
        base = a.bits + a.permanent + b"".join(a.tile_argb)
        data = {"schema": "wormix-base-map-v1", "map_id": a.map_id,
                "geometry": {"width": a.width, "height": a.height,
                             "water_y": a.water_y},
                "witnesses": a.witnesses,
                "bits": base64.b64encode(a.bits).decode("ascii"),
                "permanent": base64.b64encode(a.permanent).decode("ascii"),
                "tile_info": a.tile_info,
                "tiles": [base64.b64encode(t).decode("ascii") for t in a.tile_argb],
                "sha256": hashlib.sha256(base).hexdigest()}
        path = self._filename(a.map_id)
        tmp = path.with_name(path.name + ".tmp-" + str(os.getpid()))
        tmp.write_bytes(zlib.compress(json.dumps(data, separators=(",", ":")).encode(), 6))
        os.replace(tmp, path)

    def handle(self, packet):
        if not isinstance(packet, dict) or packet.get("type") != "map_v1":
            raise ValueError("invalid map synchronization packet")
        with self.lock:
            op = packet.get("action")
            map_id = _key(packet, "map_id", _MAP_ID)
            session = _key(packet, "session_id", _SESSION_ID)
            if op == "hello":
                width = _uint(packet.get("width"), "width", 1, MAX_DIM)
                height = _uint(packet.get("height"), "height", 1, MAX_DIM)
                if width * height > MAX_PIXELS:
                    raise ValueError("map pixel limit")
                water = packet.get("water_y")
                if isinstance(water, bool) or not isinstance(water, (float, int)) or not 0 <= water <= height:
                    raise ValueError("invalid map water level")
                witness = packet.get("witnesses")
                if not isinstance(witness, list) or len(witness) > 256:
                    raise ValueError("invalid map witnesses")
                objects = packet.get("objects", [])
                if not isinstance(objects, list) or len(objects) > 256 or any(
                        not isinstance(row, dict) or not isinstance(row.get("kind"), str)
                        for row in objects):
                    raise ValueError("invalid battle object registry")
                source = self._read(map_id)
                # A known fingerprint with a different witness set is NOT
                # silently reused: assets or tile pixels were different.
                if source is not None:
                    if (width, height) != (source.width, source.height) or source.witnesses != witness:
                        self.sessions.pop(session, None)
                        self.pending.pop(session, None)
                        return {"status": "map_identity_mismatch", "revision": -1}
                    self.sessions[session] = source.copy_battle(session)
                    self.sessions[session].water_y = float(water)
                    self.sessions[session].objects = objects
                    self.pending.pop(session, None)
                    return {"status": "known", "revision": 0}
                tiles = packet.get("tiles")
                if not isinstance(tiles, list) or len(tiles) > MAX_TILES:
                    raise ValueError("invalid tile list")
                specs = []
                tile_pixels_total = 0
                for info in tiles:
                    if not isinstance(info, dict):
                        raise ValueError("invalid tile")
                    row = {}
                    for key in ("x", "y", "width", "height"):
                        value = info.get(key)
                        if isinstance(value, bool) or not isinstance(value, int) or not (
                                (-MAX_DIM if key in ("x", "y") else 1) <= value <= MAX_DIM):
                            raise ValueError("invalid tile " + key)
                        row[key] = value
                    # Tile x/y may extend beyond map (out-of-bounds assets),
                    # but cap total bytes to avoid unreasonable allocations.
                    pixel_count = row["width"] * row["height"]
                    tile_pixels_total += pixel_count
                    if pixel_count > 4_000_000 or tile_pixels_total > 2 * MAX_PIXELS:
                        raise ValueError("tile asset pixel budget exceeded")
                    specs.append(row)
                stride = (width + 7) // 8
                a = MapAsset(map_id, width, height, float(water), witness,
                             bytearray(stride * height), bytearray(stride * height),
                             specs, [bytearray(v["width"]*v["height"]*4) for v in specs],
                             set(), [set() for _ in specs])
                a.initial_objects = objects
                self.pending[session] = a
                self.sessions.pop(session, None)
                return {"status": "need_base", "revision": -1}

            if op == "ping":
                b = self.sessions.get(session)
                if b is None or b.map_id != map_id:
                    return {"status": "revision_mismatch", "revision": -1}
                rev = _uint(packet.get("revision"), "revision", 0, 2**31-1)
                if rev != b.revision:
                    return {"status": "revision_mismatch", "revision": b.revision}
                return {"status": "pong", "revision": rev}

            if op == "base_rows":
                a = self.pending.get(session)
                if a is None or a.map_id != map_id:
                    raise ValueError("base upload not initialized")
                y = _uint(packet.get("y"), "row", 0, a.height - 1)
                count = _uint(packet.get("rows"), "row count", 1, a.height - y)
                stride = a.stride
                if stride * count * 2 > MAX_UNCOMPRESSED:
                    raise ValueError("base chunk too large")
                raw = _inflate(packet.get("data"), stride * count * 2)
                for j in range(count):
                    if y+j in a.received_rows:
                        raise ValueError("duplicate map row")
                p = stride * count
                a.bits[y*stride:(y+count)*stride] = raw[:p]
                a.permanent[y*stride:(y+count)*stride] = raw[p:]
                a.received_rows.update(range(y, y+count))
                return {"status": "received", "rows": len(a.received_rows)}

            if op == "tile_rows":
                a = self.pending.get(session)
                if a is None or a.map_id != map_id:
                    raise ValueError("tile upload not initialized")
                idx = _uint(packet.get("index"), "tile index", 0, len(a.tile_info)-1)
                tile = a.tile_info[idx]
                y = _uint(packet.get("y"), "tile row", 0, tile["height"] - 1)
                count = _uint(packet.get("rows"), "tile row count", 1, tile["height"] - y)
                n = count * tile["width"] * 4
                if n > MAX_UNCOMPRESSED:
                    raise ValueError("tile chunk too large")
                raw = _inflate(packet.get("data"), n)
                if any(j in a.received_tile_rows[idx] for j in range(y, y+count)):
                    raise ValueError("duplicate tile row")
                start = y * tile["width"] * 4
                a.tile_argb[idx][start:start+n] = raw
                a.received_tile_rows[idx].update(range(y, y+count))
                return {"status": "received", "tile": idx}

            if op == "base_done":
                a = self.pending.get(session)
                if a is None or a.map_id != map_id:
                    raise ValueError("base upload not initialized")
                if len(a.received_rows) != a.height or any(
                        len(rows) != tile["height"]
                        for rows, tile in zip(a.received_tile_rows, a.tile_info)):
                    raise ValueError("incomplete base map")
                a.completed = True
                self._save(a)
                self.assets[map_id] = a
                self.sessions[session] = a.copy_battle(session)
                self.sessions[session].objects = a.initial_objects
                a.initial_objects = []
                del self.pending[session]
                return {"status": "ready", "revision": 0}

            if op == "patch":
                b = self.sessions.get(session)
                if b is None or b.map_id != map_id:
                    raise ValueError("map session unavailable")
                rev = _uint(packet.get("revision"), "revision", 1, 2**31-1)
                if rev != b.revision + 1:
                    return {"status": "revision_mismatch", "revision": b.revision}
                rect = packet.get("rect")
                if not isinstance(rect, list) or len(rect) != 4:
                    raise ValueError("invalid map rectangle")
                x, y, w, h = rect
                for key, val, lo, hi in zip(("x", "y", "w", "h"), rect,
                                           (0, 0, 1, 1),
                                           (b.width-1, b.height-1, b.width, b.height)):
                    _uint(val, key, lo, hi)
                if x+w > b.width or y+h > b.height:
                    raise ValueError("map patch out of bounds")
                stride = (w+7)//8
                if stride*h*2 > MAX_UNCOMPRESSED:
                    raise ValueError("map patch too large")
                raw = _inflate(packet.get("data"), stride*h*2)
                tile_patches = packet.get("tile_patches", [])
                if not isinstance(tile_patches, list) or len(tile_patches) > MAX_TILES:
                    raise ValueError("invalid patch tile data")
                # Validate all patches FIRST: a single bad tile must not
                # partially mutate the battle terrain or advance revision.
                decoded = []
                for patch in tile_patches:
                    idx = _uint(patch.get("index"), "tile index", 0, len(b.tile_info)-1)
                    t = b.tile_info[idx]
                    tx, ty = patch.get("x"), patch.get("y")
                    tw, th = patch.get("width"), patch.get("height")
                    for name, value, low, high in (("tile x", tx, 0, t["width"]-1),
                                                   ("tile y", ty, 0, t["height"]-1),
                                                   ("tile width", tw, 1, t["width"]),
                                                   ("tile height", th, 1, t["height"])):
                        _uint(value, name, low, high)
                    if tx+tw > t["width"] or ty+th > t["height"]:
                        raise ValueError("ARGB patch outside tile")
                    if tw*th*4 > MAX_UNCOMPRESSED:
                        raise ValueError("ARGB patch too large")
                    decoded.append((idx, tx, ty, tw, th,
                                    _inflate(patch.get("data"), tw*th*4)))
                occ = raw[:stride*h]
                perm = raw[stride*h:]
                for yy in range(h):
                    for xx in range(w):
                        _set_bit(b.bits, b.stride, x+xx, y+yy, _bit(occ, stride, xx, yy))
                        _set_bit(b.permanent, b.stride, x+xx, y+yy, _bit(perm, stride, xx, yy))
                for idx, tx, ty, tw, th, pixels in decoded:
                    tile = b.tile_info[idx]
                    for row in range(th):
                        dst = ((ty+row)*tile["width"]+tx)*4
                        src = row*tw*4
                        b.tile_argb[idx][dst:dst+tw*4] = pixels[src:src+tw*4]
                b.revision = rev
                return {"status": "patched", "revision": rev}

            raise ValueError("unsupported map operation")

    def expand(self, snapshot):
        """Return an ordinary v2 snapshot; never hand out mutable cache bytes."""
        if not isinstance(snapshot, dict):
            raise ValueError("invalid snapshot")
        ref = snapshot.get("terrain")
        if not isinstance(ref, dict) or ref.get("encoding") != "map-library-ref-v1":
            return snapshot
        with self.lock:
            session = _key(ref, "session_id", _SESSION_ID)
            map_id = _key(ref, "map_id", _MAP_ID)
            rev = _uint(ref.get("revision"), "revision", 0, 2**31-1)
            b = self.sessions.get(session)
            if b is None or b.map_id != map_id or rev != b.revision:
                raise ValueError("STALE_MAP_REVISION: map sync unavailable or revision changed")
            if (snapshot.get("water_y") is not None
                    and abs(float(snapshot["water_y"])-b.water_y) > 1e-5):
                raise ValueError("STALE_MAP_REVISION: water level mismatch")
            return {**snapshot,
                    "terrain": {"width": b.width, "height": b.height,
                                "water_y": b.water_y,
                                "encoding": "zlib-base64-bitset-msb",
                                "data": _compress(b.bits),
                                "permanent_data": _compress(b.permanent)},
                    "dynamic_objects": snapshot.get("dynamic_objects", list(b.objects)),
                    "map_cache": {"map_id": map_id, "session_id": session,
                                  "revision": rev, "full_map": True,
                                  "argb_tile_count": len(b.tile_argb),
                                  "dynamic_objects_captured": len(snapshot.get("dynamic_objects",b.objects)),
                                  "dynamic_objects_physics_modeled": False,
                                  "pixel_alpha_retained_in_map_library": True}}
