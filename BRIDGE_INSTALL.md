# Wormix Python bridge — merged worm-physics kit (2026-11-21)

This is a runnable Python bridge source bundle, not a patched SWF/APK.
It includes the user's original `UnitModel` (with a verifiable, lossless
embedded module and a plain-text reference copy), the GroundBreaker adapter,
existing projectile/shard/terrain simulation, and bridge shot-trace logging.

## Run with the updated game SWF

1. Extract this ZIP to an empty folder, or merge `scripts/` into your existing
   `my-first-repo/` checkout. Do NOT run the bridge from `wormix-physics-kit/`.
2. In Terminal from the extracted folder:

       python3 scripts/bridge.py --dump-snapshots snapshots

   This starts a TCP bridge on 127.0.0.1:51337, and automatically uses the
   uploaded source-ported `UnitModel` for GroundBreaker full-shot simulations.
   No extra model flag is needed.
3. For Wormix on Android connected by USB, open a second Terminal:

       adb reverse tcp:51337 tcp:51337

4. In the patched Wormix game SWF, equip GroundBreaker and use **Aim menu**,
   not Native preview. Select an enemy, wait for bridge response, then fire.
   New `snapshot-*.json`, `shot-trace-*.json`, and `physics-diff-*.json`
   files will be saved under `snapshots/` when the relevant trace is received.

You can verify the bridge source import/startup without firing by checking
for: `GroundBreaker worm engine: uploaded source-ported UnitModel`.

## What's actually merged

- Knockback/landing/rolling/crawling, 1e-6 epsilon, 1e-7 speed and position
  rounding, and on-collision radius-19 unstick erasure on private terrain
  are delegated to the uploaded worm physics port.
- WORMIX's source-ordered movement before Scene.FRAME shard fuses is retained.
- The port is automatic for the *Python GroundBreaker replay* including the
  default captured-RNG deterministic path. Mortar code is unchanged.
- No new SWF is needed beyond the existing updated launcher SWF.

## Accuracy limitations

The uploaded kit reports frame-exact matches on two recorded shots when
explosion times/positions/powers and fitted craters are supplied. The bridge
still has unverified AIR crater blending, shard trajectories, some Scene
callbacks, fire-time RNG, and drowning/ledge-drop cases. The fitted AIR
raster backend is NOT yet enabled in the bridge. A modeled drown remains a
hypothesis until a shot trace confirms it. Original game RGB24 snapshots
lack per-pixel alpha for exact crater rerendering.

`reference/unit_physics_original.py` is the exact readable uploaded source;
`unit_physics.py` is the byte-for-byte checked bundled copy required by the
bridge. See `download/NATIVE_GROUNDBREAKER_POC.md` for integration details.

## New fixed-map cache (requires paired new game SWF)

With the **fixed-map SWF**, the same bridge command now maintains a persistent
`maps/` library. A first visit to each map uploads the original terrain in
the background; later visits send only a map fingerprint plus versioned
crater-area updates. When synchronized, Aim requests send a tiny map reference
instead of an ROI capture, and the Python solver receives the full map.
An old SWF still works, but does not use the cache. See `MAP_LIBRARY_README.md`
for integration, fail-closed synchronization and reliability limitations.
