"""Wormix Siege damage-circle raster: user-supplied fitted or AIR-measured stencils.

The uploaded flash_raster.py model establishes fixed radius/offset stencils,
Flash ERASE rounding and premultiplied RGB solidity. This stdlib-only bridge
adapter applies those stencils to the *existing* row-bitmask Siege World so
Missile and Shard collision code is unchanged and stays fast.

`WORMIX_RASTER_CALIBRATION=/path/wormix-raster-calibration.json` loads measured
per-radius coverage and the measured alpha-ERASE lookup table. Without that
file, the default is precomputed *fitted* stencils from the uploaded raster
kit, explicitly NOT pixel-perfect AIR calibration. A legacy circle fallback
is available as `WORMIX_SIEGE_RASTER=legacy` for A/B regression comparisons.

Current client snapshots provide RGB24 but not prior-turn alpha. We assume
opaque initial mutable pixels, conservatively report this limitation, and do
NOT call predictions engine-verified. Original ARGB will be needed for truly
exact mid-battle simulation.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from functools import lru_cache
import json
import os
from pathlib import Path
import zlib


@dataclass(frozen=True)
class Stencil:
    radius: int
    size: int
    center: int
    coverage: bytes
    opaque_masks: tuple[int, ...]
    partials: tuple[tuple[tuple[int, int], ...], ...]


@dataclass(frozen=True)
class StencilSet:
    origin: str
    stencils: dict[int, Stencil]
    alpha_lut: bytes | None = None
    source_alpha: bytes | None = None
    alpha_columns: tuple[int, ...] | None = None
    rgb_math: str = "premultiplied-div255-round-approximation"


def _decode(payload: str, expected: int) -> bytes:
    compressed = base64.b64decode(payload, validate=True)
    dc = zlib.decompressobj()
    raw = dc.decompress(compressed, expected + 1)
    if (len(raw) != expected or not dc.eof or dc.unused_data
            or dc.unconsumed_tail):
        raise ValueError("invalid crater raster calibration data size")
    return raw


def _load_stencils(path: str, measured: bool) -> StencilSet:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    expected_format = ("wormix-raster-calibration-v1" if measured
                       else "wormix-fitted-stencil-v1")
    if data.get("format") != expected_format:
        raise ValueError("wrong crater calibration format")
    if measured and data.get("environment", {}).get("mock") is True:
        raise ValueError("synthetic calibration cannot be used as AIR measurement")
    stencils = {}
    for rec in data["stencils"]:
        radius, size, center = (int(rec[k]) for k in ("radius", "size", "center"))
        if not 1 <= radius <= 200 or size > 420 or not 0 <= center < size:
            raise ValueError("invalid crater stencil dimensions")
        coverage = _decode(rec["coverage_alpha"], size * size)
        if radius in stencils:
            raise ValueError("duplicate crater stencil radius")
        opaque = []
        partial = []
        for y in range(size):
            row = coverage[y*size:(y+1)*size]
            opaque.append(sum(1 << x for x, s in enumerate(row) if s == 255))
            partial.append(tuple((x, s) for x, s in enumerate(row) if 0 < s < 255))
        stencils[radius] = Stencil(radius, size, center, coverage,
                                    tuple(opaque), tuple(partial))
    lut = src = columns = None
    table = data.get("erase_table")
    if measured and isinstance(table, dict) and "alpha_lut_after" in table:
        lut = _decode(table["alpha_lut_after"], 256 * 256)
        src = _decode(table["source_alpha"], 256)
        before = _decode(table["alpha_lut_before"], 256 * 256)
        if any(before[row * 256 + col] != row
               for row in range(256) for col in (0, 64, 128, 255)):
            raise ValueError("calibration alpha LUT input does not match setPixel32")
        reverse = [-1] * 256
        for col, effective in enumerate(src):
            if reverse[effective] == -1:
                reverse[effective] = col
        columns = tuple(reverse)
    return StencilSet("measured" if measured else "fitted", stencils,
                      lut, src, columns)


@lru_cache(maxsize=4)
def load_stencils(calibration_path: str | None = None) -> StencilSet:
    if calibration_path:
        path = Path(calibration_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"AIR raster calibration not found: {path}")
        return _load_stencils(str(path), measured=True)
    return _load_stencils(str(Path(__file__).with_name("siege_fitted_stencils.json")),
                          measured=False)


@lru_cache(maxsize=4)
def _decode_rgb24(compressed: str, width: int, height: int) -> bytes:
    return _decode(compressed, width * height * 3)


def _round255(v: int, a: int) -> int:
    return (v * (255 - a) + 127) // 255


class RasterOverlay:
    """Sparse premultiplied ARGB edge state over frozen Siege bitset rows."""

    def __init__(self, world, stencils: StencilSet,
                 source_rgb: dict | None = None):
        self.world = world
        self.stencils = stencils
        self.fringe: dict[tuple[int, int], tuple[int, int, int, int]] = {}
        self.patch_count = 0
        self.missing_radii: set[int] = set()
        self.uses_assumed_alpha = True
        self.rgb = None
        self.rgb_bounds = None
        if source_rgb and source_rgb.get("rgb_encoding") == "zlib-base64-rgb24-roi-row-major":
            roi = source_rgb.get("roi", {})
            left, top, right, bottom = (roi.get(k) for k in
                                         ("left", "top", "right", "bottom"))
            if all(isinstance(v, int) for v in (left, top, right, bottom)):
                width, height = right - left + 1, bottom - top + 1
                if 0 < width <= 10000 and 0 < height <= 10000 and width * height <= 16_000_000:
                    self.rgb = _decode_rgb24(source_rgb["rgb_data"], width, height)
                    self.rgb_bounds = (left, top, width, height)

    def _initial_rgb(self, x: int, y: int) -> tuple[int, int, int]:
        if self.rgb is not None and self.rgb_bounds is not None:
            left, top, w, h = self.rgb_bounds
            if left <= x < left + w and top <= y < top + h:
                j = 3 * ((y - top) * w + (x - left))
                rgb = self.rgb[j], self.rgb[j+1], self.rgb[j+2]
                if rgb != (0, 0, 0):
                    return rgb
        # Solid occupancy with unseen/zero RGB is not necessarily black
        # ground: fall back to opaque white, not air.
        return (255, 255, 255)

    def _erase(self, value: int, alpha: int) -> int:
        cols = self.stencils.alpha_columns
        lut = self.stencils.alpha_lut
        if cols is not None and lut is not None:
            col = cols[alpha]
            if col >= 0:
                return lut[value * 256 + col]
        return _round255(value, alpha)

    def carve(self, cx: int, cy: int, radius: int) -> None:
        stencil = self.stencils.stencils.get(radius)
        if stencil is None:
            # Never silently substitute another radius or interpolate an
            # unknown calibrated stencil. Let the normal fallback run,
            # record degraded fidelity for the shot diagnostics.
            self.missing_radii.add(radius)
            self.world.carve_legacy(cx, cy, radius)
            return
        n = stencil.size
        x0, y0 = cx - stencil.center, cy - stencil.center
        coverage = stencil.coverage
        pad = 8  # siege_pr18_shards.PAD, independent from GroundBreaker PAD=4
        self.patch_count += 1
        for ry in range(n):
            y = y0 + ry
            if y < 0 or y >= self.world.height:
                continue
            raw = self.world.rows[y]
            opaque_mask = stencil.opaque_masks[ry]
            if opaque_mask:
                shift = x0 + pad
                if shift >= 0:
                    raw &= ~(opaque_mask << shift)
                else:
                    raw &= ~(opaque_mask >> -shift)
            for rx, source_alpha in stencil.partials[ry]:
                x = x0 + rx
                if x < 0 or x >= self.world.width:
                    continue
                bit = 1 << (x + pad)
                key = (x, y)
                if not (raw & bit):
                    continue
                old = self.fringe.get(key)
                if old is None:
                    r,g,b = self._initial_rgb(x,y)
                    old = (255,r,g,b)
                a,r,g,b = (self._erase(v,source_alpha) for v in old)
                if a <= 0 or not (r or g or b):
                    raw &= ~bit
                    self.fringe.pop(key, None)
                else:
                    self.fringe[key] = (a,r,g,b)
            self.world.rows[y] = raw


def attach_raster(world, *, source_rgb: dict | None = None) -> str:
    """Enable kit stencil raster, or preserve legacy only if requested."""
    mode = os.environ.get("WORMIX_SIEGE_RASTER", "fitted").strip().lower()
    if mode == "legacy":
        return "legacy-analytic-circle"
    if mode != "fitted":
        raise ValueError("WORMIX_SIEGE_RASTER must be fitted or legacy")
    calibration = os.environ.get("WORMIX_RASTER_CALIBRATION")
    stamps = load_stencils(calibration)
    world.siege_raster_overlay = RasterOverlay(world, stamps, source_rgb)
    return stamps.origin + "-kit-stencil-assumed-initial-alpha"
