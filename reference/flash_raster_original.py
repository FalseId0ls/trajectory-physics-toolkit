"""Exact Wormix destructible-ground raster driven by AIR calibration data.

Model of the original pipeline (pcode: SceneGround.drawDamage,
GroundTile.drawObjectInBitmapData, GroundTile.hitTest):

* every crater is the static unit Shape drawCircle(0,0,1) scaled by an
  integer radius and placed at an integer centre, so the per-pixel AA
  coverage depends only on (radius, dx, dy): one stencil per radius;
* ERASE scales the premultiplied ARGB of each tile pixel by (255 - s)/255
  with Flash's own 8-bit rounding, s = AA coverage alpha of that pixel;
* hitTest(x, y) == getPixel(x, y) != 0, i.e. any premultiplied colour
  channel still non-zero.

Stencils and 8-bit arithmetic come from `wormix-raster-calibration.json`
produced by air_calibration/RasterCalibration.as on the real AIR runtime.
Nothing here is guessed when that file is present; without it, use
`fitted_stencil()` (best fit to recorded probes, not exact).
"""
from __future__ import annotations

import base64
import json
import zlib
from dataclasses import dataclass, field
from typing import Callable

import numpy as np


def _unpack(text: str) -> bytes:
    return zlib.decompress(base64.b64decode(text))


# --------------------------------------------------------------- stencils
@dataclass(frozen=True)
class Stencil:
    radius: int
    center: int                 # index of the crater centre inside the arrays
    coverage: np.ndarray        # uint8 AA coverage alpha s (NORMAL on transparent)
    erase_white: np.ndarray     # uint8 alpha left after ERASE on opaque white

    @property
    def size(self) -> int:
        return self.coverage.shape[0]


# ------------------------------------------------------- 8-bit arithmetic
def _div255_floor(v, s):
    return (v * (255 - s)) // 255


def _div255_round(v, s):
    return (v * (255 - s) + 127) // 255


def _mul256_shift(v, s):
    return (v * (256 - s)) >> 8


def _mul256_plus1(v, s):
    return (v * (256 - s - (s >> 7))) >> 8


def _sub_round(v, s):
    return v - ((v * s + 127) // 255)


def _sub_floor(v, s):
    return v - ((v * s) // 255)


ERASE_FORMULAS: dict[str, Callable] = {
    "div255_floor": _div255_floor, "div255_round": _div255_round,
    "mul256_shift": _mul256_shift, "mul256_plus1": _mul256_plus1,
    "sub_round": _sub_round, "sub_floor": _sub_floor,
}

PREMUL_FORMULAS: dict[str, Callable] = {
    "floor": lambda c, a: (c * a) // 255,
    "round": lambda c, a: (c * a + 127) // 255,
    "shift": lambda c, a: (c * (a + 1)) >> 8,
    "exact255": lambda c, a: np.where(a == 255, c, (c * a + 127) // 255),
}

UNPREMUL_FORMULAS: dict[str, Callable] = {
    "floor": lambda p, a: np.where(a == 0, 0, (p * 255) // np.maximum(a, 1)),
    "round": lambda p, a: np.where(a == 0, 0, (p * 255 + a // 2) // np.maximum(a, 1)),
}


@dataclass
class EraseMath:
    erase: str = "div255_round"
    premul: str = "round"
    unpremul: str = "round"
    fit_report: dict = field(default_factory=dict)
    lut: np.ndarray | None = None      # measured f(value, source_alpha), 256x256
    lut_measured: np.ndarray | None = None  # which source-alpha columns were measured

    def apply(self, v: np.ndarray, s: np.ndarray) -> np.ndarray:
        v = np.asarray(v, np.int64)
        s = np.asarray(s, np.int64)
        if self.lut is not None:
            sb = np.broadcast_to(s, v.shape)
            out = self.lut[v, sb].astype(np.int64)
            if self.lut_measured is not None:
                miss = ~self.lut_measured[sb]
                if miss.any():   # source alphas the table never produced
                    out = np.where(miss, ERASE_FORMULAS[self.erase](v, sb), out)
            return out
        return ERASE_FORMULAS[self.erase](v, s)

    def premultiply(self, c, a):
        return PREMUL_FORMULAS[self.premul](np.asarray(c, np.int64), np.asarray(a, np.int64))

    def unpremultiply(self, p, a):
        return UNPREMUL_FORMULAS[self.unpremul](np.asarray(p, np.int64), np.asarray(a, np.int64))

    @classmethod
    def fit(cls, table: dict) -> "EraseMath":
        """Pick the formula triple that reproduces every calibrated pixel."""
        w = table["width"]
        before = np.frombuffer(_unpack(table["before_argb"]), np.uint8).reshape(-1, w, 4).astype(np.int64)
        after = np.frombuffer(_unpack(table["after_argb"]), np.uint8).reshape(-1, w, 4).astype(np.int64)
        src = np.frombuffer(_unpack(table["source_alpha"]), np.uint8).astype(np.int64)
        rows = table["rows"]
        set_a = np.array([r["alpha"] for r in rows], np.int64)[:, None] * np.ones((1, w), np.int64)
        set_c = np.array([[(r["rgb"] >> 16) & 255, (r["rgb"] >> 8) & 255, r["rgb"] & 255]
                          for r in rows], np.int64)[:, None, :] * np.ones((1, w, 1), np.int64)
        s = np.broadcast_to(src[None, :], set_a.shape)
        report = {}
        best = None
        for pn in PREMUL_FORMULAS:
            for un in UNPREMUL_FORMULAS:
                m = cls(premul=pn, unpremul=un)
                pm = m.premultiply(set_c, set_a[..., None])
                stored = m.unpremultiply(pm, set_a[..., None])
                bad_store = int(np.sum(stored != before[..., 1:]))
                for en in ERASE_FORMULAS:
                    m.erase = en
                    a2 = m.apply(set_a, s)
                    p2 = m.apply(pm, s[..., None])
                    c2 = m.unpremultiply(p2, a2[..., None])
                    bad = int(np.sum(a2 != after[..., 0]) + np.sum(c2 != after[..., 1:]))
                    report[f"{pn}/{un}/{en}"] = bad_store + bad
                    if best is None or bad_store + bad < best[0]:
                        best = (bad_store + bad, pn, un, en)
        ties = sorted(k for k, v in report.items() if v == best[0])
        out = cls(erase=best[3], premul=best[1], unpremul=best[2], fit_report=report)
        out.fit_report["best_mismatches"] = best[0]
        out.fit_report["tied_best"] = ties
        if "alpha_lut_after" in table:
            # Measured ERASE on every (destination alpha, source alpha) pair.
            before_a = np.frombuffer(_unpack(table["alpha_lut_before"]), np.uint8).reshape(256, 256)
            lut = np.frombuffer(_unpack(table["alpha_lut_after"]), np.uint8).reshape(256, 256)
            if np.all(before_a == np.arange(256)[:, None]):
                src_cols = src if len(src) == 256 else np.arange(256)
                full = np.zeros((256, 256), np.uint8)
                full[:, src_cols] = lut         # index by effective 8-bit source alpha
                measured = np.zeros(256, bool)
                measured[src_cols] = True
                out.lut = full
                out.lut_measured = measured
                out.fit_report["lut_unmeasured_source_alphas"] = int((~measured).sum())
                # does the measured LUT also explain the colour-channel table?
                pm = out.premultiply(set_c, set_a[..., None])
                a2 = out.apply(set_a, s)
                p2 = out.apply(pm, s[..., None])
                c2 = out.unpremultiply(p2, a2[..., None])
                out.fit_report["lut_mismatches"] = int(np.sum(a2 != after[..., 0]) +
                                                       np.sum(c2 != after[..., 1:]))
            else:
                out.fit_report["lut_error"] = "setPixel32 alpha not stored verbatim; LUT unused"
        return out


# ------------------------------------------------------------ calibration
@dataclass
class Calibration:
    stencils: dict[int, Stencil]
    math: EraseMath
    environment: dict

    @classmethod
    def load(cls, path: str) -> "Calibration":
        with open(path) as fh:
            data = json.load(fh)
        if data.get("format") != "wormix-raster-calibration-v1":
            raise ValueError("unexpected calibration format")
        st = {}
        for rec in data["stencils"]:
            n = rec["size"]
            cov = np.frombuffer(_unpack(rec["coverage_alpha"]), np.uint8).reshape(n, n)
            ew = np.frombuffer(_unpack(rec["erase_white_alpha"]), np.uint8).reshape(n, n)
            st[rec["radius"]] = Stencil(rec["radius"], rec["center"], cov, ew)
        math = EraseMath.fit(data["erase_table"]) if "erase_table" in data else EraseMath()
        return cls(st, math, data.get("environment", {}))


# ------------------------------------------------------------- the ground
class FlashGround:
    """Destructible layer as Flash stores it: alpha + premultiplied RGB (uint8)."""

    def __init__(self, alpha: np.ndarray, rgb_premul: np.ndarray, permanent: np.ndarray,
                 math: EraseMath):
        self.a = alpha.astype(np.int64)
        self.p = rgb_premul.astype(np.int64)       # (H, W, 3)
        self.perm = permanent.astype(bool)
        self.math = math

    @classmethod
    def from_occupancy(cls, solid: np.ndarray, permanent: np.ndarray, math: EraseMath,
                       assume_rgb: int = 255) -> "FlashGround":
        """Legacy snapshots: occupancy only. Assumes opaque pixels of one colour."""
        mut = solid & ~permanent
        a = np.where(mut, 255, 0)
        p = np.zeros(solid.shape + (3,), np.int64)
        p[mut] = assume_rgb
        return cls(a, p, permanent, math)

    def erase_stencil(self, cx: int, cy: int, s: Stencil) -> None:
        H, W = self.a.shape
        x0, y0 = cx - s.center, cy - s.center
        x1, y1 = x0 + s.size, y0 + s.size
        ax0, ay0, ax1, ay1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if ax0 >= ax1 or ay0 >= ay1:
            return
        cov = s.coverage[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0].astype(np.int64)
        m = cov > 0
        if not m.any():
            return
        a = self.a[ay0:ay1, ax0:ax1]
        p = self.p[ay0:ay1, ax0:ax1]
        a[m] = self.math.apply(a[m], cov[m])
        p[m] = self.math.apply(p[m], cov[m][:, None])
        p[a == 0] = 0

    def hit_test(self, x: int, y: int) -> bool:
        """Scene.hitTestPoint: GroundTile getPixel()!=0 OR permanent ground."""
        if self.perm[y, x]:
            return True
        return bool(self.a[y, x] > 0 and self.p[y, x].max() > 0)


# ----------------------------------------------- fallback without AIR data
def fitted_stencil(radius: int, box=(0.0, 58 / 64, 0.0, 42 / 64), pad: int = 4) -> Stencil:
    """Best fit to recorded AIR probes (NOT exact): pixel fully erased iff the
    AA sample box [a,b]x[c,d] lies inside the twip-snapped 8-quad unit circle
    scaled by `radius`; other covered pixels get partial coverage < 255."""
    from raster_fit import TWIPS, quad8_unit, quad_extents
    a, b, c, d = box
    n = 2 * radius + 1 + 2 * pad
    ctr = radius + pad
    rel = np.arange(n) - ctr
    curves = quad8_unit("round")
    l1, r1 = quad_extents(curves, radius / TWIPS, rel + c)
    l2, r2 = quad_extents(curves, radius / TWIPS, rel + d)
    lo = np.maximum(l1, l2)
    hi = np.minimum(r1, r2)
    full = (rel[None, :] + a >= lo[:, None]) & (rel[None, :] + b <= hi[:, None])
    # partial pixels: approximate area via 8x8 sampling (only matters for dark terrain)
    sub = (np.arange(8) + 0.5) / 8
    ys = rel[:, None] + sub[None, :]
    xl, xr = quad_extents(curves, radius / TWIPS, ys.ravel())
    xl = xl.reshape(ys.shape)
    xr = xr.reshape(ys.shape)
    xs = rel[:, None] + sub[None, :]
    inside = (xs[None, :, None, :] >= xl[:, None, :, None]) & (xs[None, :, None, :] < xr[:, None, :, None])
    area = inside.mean(axis=(2, 3))
    cov = np.where(full, 255, np.minimum(254, np.round(area * 255))).astype(np.uint8)
    return Stencil(radius, ctr, cov, (255 - cov).astype(np.uint8))
