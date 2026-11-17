"""Lossless *recorded* AIR GroundTile post-erasure patch replay.

Unlike an analytical circle stamp, these patch bytes are the exact
BitmapData.getPixels() output observed after the original game's
Scene.drawDamage event. They can replay known terrain changes for
frame-by-frame differential tests, but CANNOT predict an unobserved
explosion or certify independent renderer/physics parity.
"""
from __future__ import annotations

import base64
import binascii
import zlib

from shards import PAD

MAX_PATCH_PIXELS = 256_000
MAX_EVENT_PIXELS = 512_000


def _decode_argb32(patch: dict) -> tuple[int, int, int, int, bytes]:
    """Strictly decode a measured local bitmap rectangle, not a screenshot."""
    if not isinstance(patch, dict):
        raise ValueError("AIR raster patch must be an object")
    if patch.get("encoding") != "zlib-base64-argb32-row-major":
        raise ValueError("unsupported AIR raster patch encoding")
    if patch.get("source") != "original TileData.bitmapData.getPixels":
        raise ValueError("unverified AIR raster patch source")
    coordinates = []
    for key in ("x", "y", "width", "height"):
        v = patch.get(key)
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("AIR raster patch " + key + " must be integer")
        coordinates.append(v)
    x, y, w, h = coordinates
    if w <= 0 or h <= 0 or w * h > MAX_PATCH_PIXELS:
        raise ValueError("AIR raster patch dimensions outside limit")
    raw = patch.get("data")
    if not isinstance(raw, str):
        raise ValueError("AIR raster patch missing compressed bytes")
    try:
        compressed = base64.b64decode(raw, validate=True)
        decoder = zlib.decompressobj()
        result = decoder.decompress(compressed, 4 * w * h + 1)
    except (binascii.Error, zlib.error, ValueError) as exc:
        raise ValueError("invalid AIR raster patch payload") from exc
    if (len(result) != 4 * w * h or not decoder.eof or
            decoder.unused_data or decoder.unconsumed_tail):
        raise ValueError("AIR raster patch size or zlib stream mismatch")
    return x, y, w, h, result


def apply_original_air_patches(world, patches: list[dict]) -> dict:
    """Replay exact post-event AIR RGB occupancy, atomically per event.

    getPixels returns 32-bit ARGB in big-endian byte order; the original
    GroundTile.hitTest uses getPixel != 0, i.e. RGB WITHOUT alpha.
    All payloads and ROI bounds are checked before mutating World.rows.
    Permanent terrain remains independent and untouched.
    """
    if not isinstance(patches, list) or not patches:
        raise ValueError("missing original AIR post-erasure patches")
    decoded = []
    total = 0
    for patch in patches:
        x, y, w, h, buf = _decode_argb32(patch)
        if (x < 0 or y < 0 or x + w > world.width or y + h > world.height):
            raise ValueError("AIR raster patch outside ground bounds")
        total += w * h
        if total > MAX_EVENT_PIXELS:
            raise ValueError("AIR raster event exceeds pixel limit")
        decoded.append((x, y, w, h, buf))

    # A tile overlap must not silently overwrite contradicting readbacks.
    observations = {}
    skipped = 0
    for x, y, w, h, buf in decoded:
        for ry in range(h):
            yy = y + ry
            for rx in range(w):
                xx = x + rx
                if not world.covered(xx, yy):
                    skipped += 1
                    continue
                i = 4 * (ry * w + rx)
                solid = bool(buf[i + 1] | buf[i + 2] | buf[i + 3])
                key = (xx, yy)
                if key in observations and observations[key] != solid:
                    raise ValueError("conflicting overlapping AIR tile pixels")
                observations[key] = solid
    for (x, y), solid in observations.items():
        bit = 1 << (x + PAD)
        if solid:
            world.rows[y] |= bit
        else:
            world.rows[y] &= ~bit
    return {"pixels": len(observations), "outside_roi": skipped,
            "patch_count": len(decoded)}


def synthetic_air_patch(x: int, y: int, width: int, height: int,
                        argb: bytes) -> dict:
    """Small deterministic test fixture generator, never used as AIR evidence."""
    if len(argb) != 4 * width * height:
        raise ValueError("incorrect test ARGB length")
    return {"x": x, "y": y, "width": width, "height": height,
            "source": "original TileData.bitmapData.getPixels",
            "encoding": "zlib-base64-argb32-row-major",
            "data": base64.b64encode(zlib.compress(argb)).decode("ascii")}
