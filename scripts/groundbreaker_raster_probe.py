"""Compare AIR GroundBreaker terrain hit-tests to a crater reconstruction.

This isolates crater rendering from projectile physics: it applies the
ACTUAL recorded explosion centers and radii, then compares GroundTile
hit-test pixels captured during later frames. The source uses
SceneGround.drawDamage -> GroundTile.drawObjectInBitmapData with
BlendMode.ERASE / drawWithQuality(BEST), then GroundTile.hitTest
checks BitmapData.getPixel(...) != 0. The circular Python model is
therefore an approximation, and no result can certify AIR parity.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from bridge import Terrain
from shards import PAD, World
from air_terrain_raster import apply_original_air_patches


def compare_raster(snapshot: dict, trace: dict, *,
                   radius_bias: int = 0, half_pixel_y: bool = True,
                   opaque_pixels: bool = False,
                   raster_mode: str = "analytic") -> dict:
    """Compare original observations to analytic or measured AIR erosion.

    raster_mode="recorded_air" replays lossless original getPixels
    readbacks from the SAME recorded shot; it cannot simulate a new shot.
    """
    if raster_mode not in ("analytic", "recorded_air"):
        raise ValueError("unsupported terrain raster mode")
    if raster_mode == "recorded_air" and (
            radius_bias or not half_pixel_y or opaque_pixels):
        raise ValueError("analytic raster tuning is incompatible with AIR patches")
    if snapshot.get("weapon") != "GroundBreaker":
        raise ValueError("requires GroundBreaker snapshot")
    if str(snapshot.get("id")) != str(trace.get("snapshot_id")):
        raise ValueError("snapshot/trace identifiers do not match")
    if (isinstance(snapshot.get("rng_state"), dict)
            and isinstance(trace.get("rng_at_snapshot"), dict)
            and snapshot["rng_state"] != trace["rng_at_snapshot"]):
        raise ValueError("snapshot/trace RNG anchors disagree")
    terrain_data = snapshot["terrain"]
    if "permanent_data" not in terrain_data:
        raise ValueError("permanent terrain layer is required")
    terrain = Terrain.from_snapshot(terrain_data)
    permanent = Terrain.from_permanent_snapshot(terrain_data)
    world = World(terrain, permanent,
                  scene_ground_half_pixel_y=half_pixel_y,
                  scene_ground_opaque_pixels=opaque_pixels)
    events = sorted(trace.get("terrain_damage_events", ()),
                    key=lambda e: e["elapsed_ms"])
    # The original SWF stores 13x13 RGB/occupancy-adjacent probes INSIDE
    # each raw samples[] frame. Existing compact test fixtures lift those
    # frames to top-level shard_ground_probes. Accept BOTH input formats;
    # previously a full raw AIR trace silently reported NOT COMPARABLE.
    raw_frames = trace.get("shard_ground_probes")
    probe_source = "top_level"
    if not raw_frames:
        probe_source = "samples_nested"
        raw_frames = [
            {"elapsed_ms": sample["elapsed_ms"],
             "scene_frame": sample.get("scene_frame"),
             "terrain_damage_events_seen":
                 sample.get("terrain_damage_events_seen"),
             "probes": sample["shard_ground_probes"]}
            for sample in trace.get("samples", ())
            if isinstance(sample, dict) and sample.get("shard_ground_probes")
        ]
    frames = sorted(raw_frames or (), key=lambda e: e["elapsed_ms"])
    if not events:
        return {"status": "NOT_COMPARABLE_NO_EXPLOSION_EVENTS",
                "engine_verified": False, "tested_pixels": 0,
                "mismatches": None, "event_count": 0}
    if not frames:
        return {"status": "NOT_COMPARABLE_NO_GROUND_PROBES",
                "engine_verified": False, "tested_pixels": 0,
                "mismatches": None, "event_count": len(events)}

    if raster_mode == "recorded_air":
        # Missing patch data, truncated events or ambiguous callback/frame
        # ordering can never become an apparent zero-error success.
        if (trace.get("terrain_damage_events_truncated") or
                any(not isinstance(e.get("raster_patches"), list) or
                    not e["raster_patches"] for e in events)):
            return {"status": "NOT_COMPARABLE_MISSING_AIR_RASTER_PATCHES",
                    "engine_verified": False, "mismatches": None,
                    "event_count": len(events),
                    "capture_errors": [
                        e.get("raster_patch_error", "missing original AIR pixels")
                        for e in events if not e.get("raster_patches")]}
        if any(f.get("terrain_damage_events_seen") is None for f in frames):
            return {"status": "NOT_COMPARABLE_AMBIGUOUS_AIR_EVENT_ORDER",
                    "engine_verified": False, "mismatches": None,
                    "event_count": len(events)}
    index = pixels = ground_errors = permanent_errors = uncovered = 0
    exact_patch_pixels = 0
    exact_patch_outside_roi = 0
    incorrect_clear = incorrect_solid = 0
    first = []
    per_frame = []
    for frame in frames:
        elapsed = float(frame["elapsed_ms"])
        if raster_mode == "recorded_air":
            count = frame["terrain_damage_events_seen"]
            if (isinstance(count, bool) or not isinstance(count, int) or
                    not index <= count <= len(events)):
                raise ValueError("invalid/nonmonotone AIR event ordering")
            while index < count:
                patch_result = apply_original_air_patches(
                    world, events[index]["raster_patches"])
                exact_patch_pixels += patch_result["pixels"]
                exact_patch_outside_roi += patch_result["outside_roi"]
                index += 1
        else:
            while (index < len(events) and
                   float(events[index]["elapsed_ms"]) <= elapsed):
                event = events[index]
                radius = max(0, int(event["radius"]) + radius_bias)
                world.carve(int(event["x"]), int(event["y"]), radius)
                index += 1
        frame_errors = frame_pixels = 0
        for probe in frame.get("probes", ()):
            width = int(probe["width"])
            height = int(probe["height"])
            spacing = int(probe["spacing"])
            if width < 1 or height < 1 or spacing < 1 or width * height > 100_000:
                raise ValueError("invalid probe dimensions")
            observed = probe["ground_bits"]
            perm = probe["permanent_bits"]
            if (len(observed) != width * height or
                len(perm) != width * height or
                any(bit not in "01" for bit in observed + perm)):
                raise ValueError("invalid ground probe data")
            x0 = int(probe["cx"]) - width // 2 * spacing
            y0 = int(probe["cy"]) - height // 2 * spacing
            for bit_index in range(width * height):
                x = x0 + (bit_index % width) * spacing
                y = y0 + (bit_index // width) * spacing
                if not (0 <= x < world.width and 0 <= y < world.height
                        and world.covered(x, y)):
                    uncovered += 1
                    continue
                pixels += 1
                frame_pixels += 1
                game_solid = observed[bit_index] == "1"
                # Scene.hitTestPoint includes immutable permanent ground.
                model_solid = bool((world.rows[y] | world.perm[y]) >> (x + PAD) & 1)
                if model_solid != game_solid:
                    ground_errors += 1
                    frame_errors += 1
                    if game_solid:
                        incorrect_clear += 1
                    else:
                        incorrect_solid += 1
                    if len(first) < 20:
                        first.append({
                            "scene_frame": frame.get("scene_frame"),
                            "elapsed_ms": elapsed, "explosions_seen": index,
                            "shard_uid": probe.get("trace_uid"),
                            "xy": [x, y],
                            "game_solid": game_solid,
                            "model_solid": model_solid})
                if world.permanent_solid(x, y) != (perm[bit_index] == "1"):
                    permanent_errors += 1
        per_frame.append({"scene_frame": frame.get("scene_frame"),
                          "pixels": frame_pixels,
                          "ground_errors": frame_errors,
                          "explosions_seen": index})

    return {
        "status": ("RECORDED_AIR_POST_ERASURE_PIXEL_COMPARISON"
                   if raster_mode == "recorded_air" else
                   "OBSERVED_PIXELS_COMPARED_NOT_ENGINE_VERIFIED"),
        "raster_mode": raster_mode,
        "recorded_air_terrain_replay_exact": (
            raster_mode == "recorded_air" and ground_errors == 0 and
            permanent_errors == 0 and uncovered == 0 and
            index == len(events)),
        "exact_air_patch_pixels_applied": exact_patch_pixels,
        "exact_air_patch_pixels_outside_roi": exact_patch_outside_roi,
        "engine_verified": False,
        "radius_bias": radius_bias,
        "half_pixel_y": half_pixel_y,
        "opaque_pixels": opaque_pixels,
        "event_count": len(events),
        "probe_frames": len(frames),
        "probe_source": probe_source,
        "tested_pixels": pixels,
        "uncovered_pixels_skipped": uncovered,
        "mismatches": ground_errors,
        "incorrectly_cleared": incorrect_clear,
        "incorrectly_left_solid": incorrect_solid,
        "permanent_mismatches": permanent_errors,
        "first_differences": first,
        "per_frame": per_frame,
        "note": "Repeated sampled pixels are counted independently; "
                "missing intermediate AIR states are not reconstructed.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--legacy-radii-minus-one", action="store_true")
    parser.add_argument("--no-half-pixel-y", action="store_true")
    parser.add_argument("--opaque-pixels", action="store_true")
    parser.add_argument("--recorded-air-patches", action="store_true",
                        help="Replay post-erase bitmap readbacks from THIS "
                             "original AIR shot; not a predictor for new shots")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = compare_raster(
        json.loads(args.snapshot.read_text()),
        json.loads(args.trace.read_text()),
        radius_bias=-1 if args.legacy_radii_minus_one else 0,
        half_pixel_y=not args.no_half_pixel_y,
        opaque_pixels=args.opaque_pixels,
        raster_mode="recorded_air" if args.recorded_air_patches else "analytic")
    rendered = json.dumps(result, indent=2, allow_nan=False)
    print(rendered)
    if args.output:
        args.output.write_text(rendered + "\n")


if __name__ == "__main__":
    main()
