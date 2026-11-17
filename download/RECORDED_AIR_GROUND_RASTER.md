# GroundBreaker: lossless original AIR terrain raster *replay* (PR #19)

## Scope and status

This change records the **original game's post-erasure bitmap output** and
replays those exact pixels when auditing a shot that was actually fired.
It solves a narrower, verifiable problem than independent Flash rendering:

- **Exact recorded-pixel reproduction is possible** when the game sent an
  original post-erasure pixel patch for every terrain-damage event, with a
  reliable scene-event ordering and a matching pre-shot terrain snapshot.
- **Arbitrary what-if-shot rasterization is NOT solved.** Given only a radius,
  RGB24 snapshot and angle, the Python simulator still cannot recreate
  `BitmapData.drawWithQuality(StageQuality.BEST, BlendMode.ERASE)` bit-for-bit.
  In particular, the exact game's `damageShape`, antialias/alpha and
  per-tile transforms must be replicated or executed in a sandboxed AIR VM.
- This is an *original-engine differential oracle*, **not** an independent
  native game engine, and not proof of complete unit/shard/drowning parity.

## Recorded-shot data path

When a GroundBreaker diagnostic trace is active, the existing
`Scene.drawDamage` scene-event observer reads the original registered
`TileData.bitmapData` **after each terrain damage operation**. It uses
`BitmapData.getPixels(new Rectangle(...))` for the affected tile rectangles.

Each `terrain_damage_events[]` record gains `raster_patches[]`:

```json
{
  "x": 10, "y": 20, "width": 2, "height": 1,
  "source": "original TileData.bitmapData.getPixels",
  "encoding": "zlib-base64-argb32-row-major",
  "data": "<zlib-compressed base64 ARGB bytes>"
}
```

The original bitmap is **read only**; no copy is drawn into the live world
and no unrelated weapon messages are modified. Up to 32 tracked
GroundBreaker terrain events can be sampled, each at most 512,000 tile
pixels. The existing 8 MiB shot-trace payload guard remains effective.
Missing readbacks contain `raster_patch_error`; they are not guessed.

Original AIR `getPixels()` stores 32-bit ARGB per pixel. The original
`GroundTile.hitTest` checks `getPixel()!=0`, i.e. **RGB nonzero**, even
when alpha is zero. The Python replay decodes the RGB occupancy and
updates only the mutable `shards.World.rows`. The permanent layer
is left untouched. Overlapping but conflicting tile readbacks,
malformed compression, out-of-map patches and missing patches all
**fail closed**.

The trace also records `samples[].terrain_damage_events_seen` as an
integer at sample time. This is necessary because two callbacks can
share the same `elapsed_ms` or `scene_frame`, and chronological
sorting by milliseconds alone cannot prove what terrain a sample saw.

## Running the differential

Use a NEW real-AIR diagnostic trace captured after this change.
The historical fixtures in `tests/fixtures/groundbreaker_live/` do not
contain original post-damage patches, so they cannot be retroactively
replayed as lossless AIR bitmaps.

```sh
PYTHONPATH=scripts python3 scripts/groundbreaker_raster_probe.py \
  snapshot.json shot-trace.json --recorded-air-patches \
  --output recorded-raster-diff.json
```

`recorded_air_terrain_replay_exact` becomes true only if all terrain
events were replayed and every observed ground/permanent pixel agrees,
with no probes outside the captured ROI. `engine_verified` **always
remains false**: successful playback of already-observed AIR pixels
does not validate generating new craters, missile paths, shard bounces,
scene callbacks, damage or drowning.

To compare the current predictive approximation against the same shot,
run without `--recorded-air-patches`. That continues to use the
original PR #19 `World.carve()` circle approximation. Keep the
approximation's mismatch metrics separate from the AIR readback replay.

## Verification plan

1. Build PR #19 with the pinned Flex/RABCDAsm workflow; run the local
   AIR game and collect a new single GroundBreaker shot. Confirm
   `raster_patches` for **all eleven expected** main/shard erosion
   events; zero missing-event errors and event count captured in frames.
2. Replay the original post-damage patches and require zero pixel
   discrepancies against the independent, original-game 13x13
   `shard_ground_probes` sampled at game frames.
3. If these disagree, inspect whether `TileData.bitmapData` readbacks
   reference the exact mutable GroundTile bitmap at the time of the
   event, and whether event dispatch preceded all drawing/alpha effects.
   Do **not** hide these discrepancies by modifying the circle radius.
4. For an independent predictor, reuse the original AIR
   `damageShape` with the exact original draw matrix on private
   cloned bitmaps; confirm those private craters against step 2's
   original post-erasure pixels. This independent shape/draw operation
   is **the remaining exact-raster milestone**.

## Safety/operational limits

- Event sampling adds readback/compression cost only during active
  GroundBreaker diagnostic tracing. Performance on a device is not yet
  measured; if it stalls, gate this behind a debug-only opt-in rather
  than changing shot physics.
- The trace is sent to the existing local `127.0.0.1:51337` bridge,
  **not** directly to the opponent or game server. The observed
  post-damage bitmaps may contain map art and should not be publicly
  uploaded without review.
- Unobserved or unsupported battle events are **unknown**, never
  interpreted as empty terrain.
