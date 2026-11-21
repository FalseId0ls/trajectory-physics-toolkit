"""Independent crater-raster scorer for Wormix AIR ground probes.

Reads a snapshot + shot-trace fixture pair (data only) and replays the
recorded terrain-damage events with a candidate model of
    SceneGround.drawDamage -> GroundTile.drawObjectInBitmapData
        bitmapData.drawWithQuality(damageShape, M, null, ERASE, null, true, BEST)
where damageShape = Shape{ beginFill(0); drawCircle(0, 0, 1) } scaled by the
integer radius and placed at the integer crater centre.

A pixel is reported solid by GroundTile.hitTest when getPixel() != 0.
Every model is scored against the original-game 13x13 shard_ground_probes.
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import zlib
from dataclasses import dataclass

import numpy as np

TWIPS = 20.0


# ----------------------------------------------------------------- terrain
def _bitset(data: str, width: int, height: int) -> np.ndarray:
    raw = zlib.decompress(base64.b64decode(data))
    stride = (width + 7) // 8
    arr = np.unpackbits(np.frombuffer(raw, np.uint8)).reshape(height, stride * 8)
    return arr[:, :width].astype(bool)


@dataclass
class Terrain:
    solid: np.ndarray      # Scene.hitTestPoint union at snapshot time
    perm: np.ndarray       # permanent (indestructible) layer
    covered: np.ndarray    # pixels actually scanned by the snapshot ROI

    @classmethod
    def load(cls, snap: dict) -> "Terrain":
        t = snap["terrain"]
        w, h = t["width"], t["height"]
        solid = _bitset(t["data"], w, h)
        perm = _bitset(t["permanent_data"], w, h)
        cov = np.zeros((h, w), bool)
        roi = t.get("roi")
        if roi is None:
            cov[:] = True
        else:
            l, tp, r, b = roi["left"], roi["top"], roi["right"], roi["bottom"]
            yy, xx = np.mgrid[tp:b + 1, l:r + 1]
            inside = np.ones_like(xx, bool)
            if "cx" in roi:
                inside = (xx - roi["cx"]) ** 2 + (yy - roi["cy"]) ** 2 <= roi["radius"] ** 2
            cov[tp:b + 1, l:r + 1] = inside
        return cls(solid, perm, cov)


# ------------------------------------------------------------ crater shapes
def quad8_unit(quant: str) -> list[tuple[tuple[float, float], ...]]:
    """drawCircle(0,0,1) as 8 quadratic Beziers, coordinates in twips.

    Anchors at k*45deg on the circle, controls at (r, r*tan(pi/8)) rotated.
    quant: 'none' (exact), 'round' (nearest twip), 'trunc', 'floor'.
    """
    r = 1.0 * TWIPS
    k = math.tan(math.pi / 8)
    s = math.sqrt(0.5)

    def q(v: float) -> float:
        if quant == "none":
            return v
        if quant == "round":
            return float(math.floor(v + 0.5))
        if quant == "trunc":
            return float(math.trunc(v))
        if quant == "floor":
            return float(math.floor(v))
        raise ValueError(quant)

    anchors = [(r, 0), (r * s, r * s), (0, r), (-r * s, r * s),
               (-r, 0), (-r * s, -r * s), (0, -r), (r * s, -r * s)]
    controls = [(r, r * k), (r * k, r), (-r * k, r), (-r, r * k),
                (-r, -r * k), (-r * k, -r), (r * k, -r), (r, -r * k)]
    curves = []
    for i in range(8):
        p0 = anchors[i]
        p1 = anchors[(i + 1) % 8]
        c = controls[i]
        curves.append(tuple((q(x), q(y)) for x, y in (p0, c, p1)))
    return curves


def quad_extents(curves, scale: float, dys: np.ndarray, flatten: int = 0):
    """Horizontal extent [xl, xr] of the scaled shape at each relative y.

    curves are in unit twips; scale converts to device pixels (radius/20).
    flatten>0 replaces every quadratic by that many straight chords.
    Returns (xl, xr); rows that miss the shape get xl=+inf, xr=-inf.
    """
    xl = np.full(dys.shape, np.inf)
    xr = np.full(dys.shape, -np.inf)
    segs = []
    for (p0, c, p1) in curves:
        P0 = np.array(p0) * scale
        C = np.array(c) * scale
        P1 = np.array(p1) * scale
        if flatten:
            ts = np.linspace(0, 1, flatten + 1)
            pts = [((1 - t) ** 2) * P0 + 2 * (1 - t) * t * C + t * t * P1 for t in ts]
            for a, b in zip(pts[:-1], pts[1:]):
                segs.append(("line", a, b))
        else:
            segs.append(("quad", P0, C, P1))
    for seg in segs:
        if seg[0] == "line":
            _, a, b = seg
            y0, y1 = a[1], b[1]
            if y0 == y1:
                continue
            lo, hi = min(y0, y1), max(y0, y1)
            m = (dys >= lo) & (dys <= hi)
            t = (dys[m] - y0) / (y1 - y0)
            x = a[0] + t * (b[0] - a[0])
            xl[m] = np.minimum(xl[m], x)
            xr[m] = np.maximum(xr[m], x)
        else:
            _, P0, C, P1 = seg
            a = P0[1] - 2 * C[1] + P1[1]
            b = 2 * (C[1] - P0[1])
            for sign in (1.0, -1.0):
                cc = P0[1] - dys
                if abs(a) < 1e-12:
                    if abs(b) < 1e-12:
                        continue
                    t = -cc / b
                else:
                    disc = b * b - 4 * a * cc
                    ok = disc >= 0
                    sq = np.sqrt(np.where(ok, disc, 0))
                    t = np.where(ok, (-b + sign * sq) / (2 * a), np.nan)
                m = np.isfinite(t) & (t >= 0) & (t <= 1)
                tt = t[m]
                x = ((1 - tt) ** 2) * P0[0] + 2 * (1 - tt) * tt * C[0] + tt * tt * P1[0]
                xl[m] = np.minimum(xl[m], x)
                xr[m] = np.maximum(xr[m], x)
                if abs(a) < 1e-12:
                    break
    return xl, xr


@dataclass(frozen=True)
class Model:
    name: str
    shape: str = "quad8"        # 'circle' or 'quad8'
    quant: str = "round"        # twip quantization of the unit shape
    grid: int = 4               # AA supersampling grid per axis (1 = aliased)
    offset: float = 0.5         # sample offset inside sub-cell (0.5 = centred)
    threshold: int | None = None  # samples needed to clear (default grid^2)
    flatten: int = 0            # chords per quadratic (0 = exact curve)
    radius_add: float = 0.0     # only for diagnostic circle sweeps
    shift_x: float = 0.0        # device-space centre shift (pixels)
    shift_y: float = 0.0

    def coverage(self, cx: int, cy: int, radius: int, x0: int, y0: int,
                 w: int, h: int) -> np.ndarray:
        """Number of AA samples inside the shape for each pixel of a box."""
        g = self.grid
        sub = (np.arange(g) + self.offset) / g        # sample positions in a pixel
        ys = (y0 + np.arange(h))[:, None] + sub[None, :]   # (h, g)
        dys = ys - (cy + self.shift_y)
        if self.shape == "circle":
            R = radius + self.radius_add
            half = np.sqrt(np.clip(R * R - dys * dys, 0, None))
            miss = dys * dys >= R * R
            xl = np.where(miss, np.inf, -half)
            xr = np.where(miss, -np.inf, half)
        else:
            curves = quad8_unit(self.quant)
            xl, xr = quad_extents(curves, radius / TWIPS, dys.ravel(), self.flatten)
            xl = xl.reshape(dys.shape)
            xr = xr.reshape(dys.shape)
        xl = xl + cx + self.shift_x
        xr = xr + cx + self.shift_x
        xs = (x0 + np.arange(w))[:, None] + sub[None, :]   # (w, g)
        # inside if xl <= sx < xr (half-open, like a scanline fill)
        inside = ((xs[None, :, None, :] >= xl[:, None, :, None]) &
                  (xs[None, :, None, :] < xr[:, None, :, None]))
        return inside.sum(axis=(2, 3))


# ----------------------------------------------------------------- replay
def probe_frames(trace: dict) -> list[dict]:
    frames = list(trace.get("shard_ground_probes") or ())
    for s in trace.get("samples") or ():
        if s.get("shard_ground_probes"):
            frames.append({"elapsed_ms": s["elapsed_ms"],
                           "scene_frame": s.get("scene_frame"),
                           "probes": s["shard_ground_probes"]})
    return sorted(frames, key=lambda f: f["elapsed_ms"])


def score(snap: dict, trace: dict, model: Model, detail: bool = False) -> dict:
    ter = Terrain.load(snap)
    mutable = ter.solid & ~ter.perm
    H, W = mutable.shape
    events = sorted(trace["terrain_damage_events"], key=lambda e: e["elapsed_ms"])
    full = model.grid * model.grid
    thr = model.threshold or full
    idx = 0
    n = wrong_solid = wrong_empty = 0
    errors = []
    for fr in probe_frames(trace):
        while idx < len(events) and events[idx]["elapsed_ms"] <= fr["elapsed_ms"]:
            e = events[idx]
            cx, cy, r = int(e["x"]), int(e["y"]), int(e["radius"])
            pad = 3
            x0, y0 = max(0, cx - r - pad), max(0, cy - r - pad)
            x1, y1 = min(W, cx + r + pad + 1), min(H, cy + r + pad + 1)
            cov = model.coverage(cx, cy, r, x0, y0, x1 - x0, y1 - y0)
            mutable[y0:y1, x0:x1] &= ~(cov >= thr)
            idx += 1
        for p in fr["probes"]:
            wd, ht, sp = p["width"], p["height"], p["spacing"]
            gx0 = p["cx"] - wd // 2 * sp
            gy0 = p["cy"] - ht // 2 * sp
            bits = p["ground_bits"]
            for i, ch in enumerate(bits):
                x = gx0 + (i % wd) * sp
                y = gy0 + (i // wd) * sp
                if not (0 <= x < W and 0 <= y < H and ter.covered[y, x]):
                    continue
                n += 1
                game = ch == "1"
                mine = bool(mutable[y, x] or ter.perm[y, x])
                if game != mine:
                    if mine:
                        wrong_solid += 1
                    else:
                        wrong_empty += 1
                    if detail:
                        errors.append({"frame": fr.get("scene_frame"),
                                       "ms": fr["elapsed_ms"], "x": x, "y": y,
                                       "game": int(game), "events_applied": idx})
    out = {"model": model.name, "observations": n, "wrong_solid": wrong_solid,
           "wrong_empty": wrong_empty, "total": wrong_solid + wrong_empty}
    if detail:
        out["errors"] = errors
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pairs", nargs="+", help="snapshot.json:trace.json")
    ap.add_argument("--detail", default=None, help="model name to dump errors for")
    args = ap.parse_args()
    models = [
        Model("circle r, pixel-centre (aliased)", shape="circle", grid=1),
        Model("circle r, 4x4 full cover", shape="circle"),
        Model("quad8 exact, 4x4 full cover", quant="none"),
        Model("quad8 twips-round, pixel-centre", grid=1),
        Model("quad8 twips-round, 4x4 full cover"),
        Model("quad8 twips-round, 4x4 >=15/16", threshold=15),
        Model("quad8 twips-round, 4x4 corner-offset", offset=0.0),
    ]
    for pair in args.pairs:
        s, t = pair.split(":")
        with open(s) as fh:
            snap = json.load(fh)
        with open(t) as fh:
            trace = json.load(fh)
        print(f"== {t}")
        for m in models:
            res = score(snap, trace, m, detail=(m.name == args.detail))
            print(f"  {res['total']:5d} wrong ({res['wrong_solid']:4d} solid/"
                  f"{res['wrong_empty']:4d} empty) of {res['observations']:6d}  {m.name}")
            if "errors" in res:
                for e in res["errors"][:40]:
                    print("     ", e)


if __name__ == "__main__":
    main()
