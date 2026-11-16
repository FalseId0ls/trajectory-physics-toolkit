# Native GroundBreaker isolation POC — stage 1 (terrain only)

**Status: experimental, NOT a complete native physics replay.** This branch
creates an independent experimental path without changing the Aim button,
Python solver, recommendation scoring, RNG, or live weapon firing.

## What works in source

- `FugasAimMod.runNativeGroundBreakerTerrainProbe(events, probes)` is an
  explicit developer-only entry point (not called during normal gameplay).
- Reuses original `SceneGround.init` TileData references captured by the
  existing hook. Each original bitmap is **cloned**, and `drawWithQuality`
  with `BlendMode.ERASE` and `StageQuality.BEST` operates **only** on
  those clones. No live `SceneGround.drawDamage` call occurs.
- Probe collision uses `BitmapData.getPixel()!=0`, as the original
  `GroundTile.hitTest` does.
- Captures byte-level original bitmap snapshots and compares them against the
  original bitmaps after the sandbox runs. Returns an explicit failure if any
  source changed. Clone bitmaps are disposed in `finally`.
- Accepts externally observed crater coordinates and radii. Probe predictions
  are compared against optional expected solid/empty bits.

**Crucial limitation:** The test draws a geometrical unit circle transformed
to each blast. It does **not** reuse the original game `damageShape` object
or its transforms, and does not execute native `GrenadePhysicModel`,
`UnitPhysicModel`, `Scene` events or damage listeners. Thus even its native
AIR raster should **not** be called byte-identical to original game craters.

## One-shot test data

The first saved GroundBreaker live shot in PR #19 records:

- Main impact: `(1633,1064)`, source radius 70.
- Ten shard terrain-damage centers in fuse order:
  `(1633,1131)`, `(1533,1117)`, `(1645,1174)`,
  `(1739,1108)`, `(1725,1131)`, `(1533,1169)`,
  `(1625,1214)`, `(1631,1232)`, `(1626,1269)`,
  `(1627,1277)`; original radius 55 for each.

Developer invocation from the **patched running AIR VM**, after the ground
hook has registered tiles (for example, via a temporary debug/test entry
point; not exposed as a player menu item):

```actionscript
var xy:Array = [
    [1633,1064], [1633,1131], [1533,1117], [1645,1174],
    [1739,1108], [1725,1131], [1533,1169], [1625,1214],
    [1631,1232], [1626,1269], [1627,1277]
];
var events:Array = [];
for (var i:int = 0; i < xy.length; i++) {
    events.push({x:xy[i][0], y:xy[i][1], radius:i == 0 ? 70 : 55});
}
var result:Object = FugasAimMod.runNativeGroundBreakerTerrainProbe(
    events,
    [{x:1626, y:1269}, {x:1627, y:1277}]
);
trace(JSON.stringify(result));
```

This example yields **unverified native sandbox probe values**, not a match
against AIR ground truth. For a parity test, populate probes with
`expected_solid` from original `shard_ground_probes` at the relevant
post-event frame. **Caution:** the current POC samples after all 11 craters,
not after each intermediate frame; use final-scene oracle samples for direct
comparison. The scene may also include other asynchronous terrain effects.

The existing `tests/fixtures/groundbreaker_live/shot1_trace_compact.json`
provides real AIR observations. Its recorded frame/event order will be
necessary to extend the harness to frame-by-frame comparison.

## Preconditions and stop conditions

1. Build the v5 SWF using the existing `scripts/build_v5.py` pipeline.
   The class is included in `CLASSES`; **not yet compiled or device tested**.
2. The game must be on a safe stable scene and original ground tiles
   registered. Do not invoke while the scene is changing.
3. On any missing tile, invalid coordinate, unscanned probe or detectable
   live mutation, the probe returns `unsupported` and should not claim parity.
4. Compare against original AIR evidence; if the isolated stencil differs,
   recover the original shape / tile transforms before pursuing full shots.
5. Only after verifying crater equivalence should an isolated scene adapter
   advance original projectile, shard, and unit physics with private event
   scheduling and RNG. That whole-shot engine is **not implemented here**.

## Next acceptance milestone: actual isolated shot

- Reconstruct exactly the game's damage stencil and per-tile transforms;
  compare post-crater pixels at each source scene frame.
- Create private actor/physics model state, scene hit-test adapter, event queue,
  and cloned RNG. Reject any method that dereferences or mutates live singletons.
- Replay ONE captured angle and charge. Compare ten shard paths, detonation
  coordinates, terrain, target final HP/position, and drowning status.
- Assert real world state/RNG/terrain remain unchanged. Measure replay wall
  time separately.
- Do **not** expose recommendations or parallel worker execution until this
  full differential is passing on several independent shots.

This branch intentionally keeps the existing Python oracle and PR #19 untouched.
