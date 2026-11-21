# Fixed Wormix maps: one-time export and per-battle sync (v1)

This is a **paired SWF + Python bridge** update. A new Python bridge by
itself does not make an older game SWF send cached maps.

## Install and run

1. Load **`wormix-mobile-fixedmap-cws.swf`** into the same Wormix AIR/Android
   launcher previously used with the updated game SWF. The original game
   assets are unchanged; only injected ActionScript changes.
2. Extract the updated **Python bridge bundle** into a dedicated folder.
   Run from its top-level directory:

   ```sh
   python3 scripts/bridge.py --dump-snapshots snapshots
   ```

   For Android over USB, run in another terminal:

   ```sh
   adb reverse tcp:51337 tcp:51337
   ```

3. Open a new match and keep the Python bridge running throughout the match.
   On the first visit to each **distinct fixed map**, the SWF reads its
   original AIR tile pixels and the original scene's terrain and permanent
   collision layers. It transfers them in compressed, acknowledged chunks
   over a separate background TCP connection. This may take multiple frames.
4. Subsequent matches on the **same unchanged map** identify their base map
   using a content fingerprint and sampled tile-pixel witnesses. The Python
   bridge loads its saved map from `maps/*.json.z`; it does **not** re-upload
   the full map. It creates a separate mutable map for the new battle.
5. Crater events send **only affected rectangles** of actual game bitmap
   ARGB pixels and collision occupancy, using strictly increasing revision
   numbers. Post-ERASE patches are sampled after a short frame delay.
6. Click **Aim menu** and choose a target. Once the latest map version is
   acknowledged, the SWF sends the **map ID, session and revision**, plus
   normal live weapon/worm/wind/RNG data and an object inventory. Python
   expands that reference into a complete map before simulating.
   If the cache is not ready or becomes stale, the SWF uses the previous
   **420-pixel target-ROI snapshot** instead. It never uses an unconfirmed
   map version to manufacture full-map coverage.

The same command works whether or not a particular map has been cached.
`--map-library some/other/maps` selects a different persistent map folder.
**Do not delete the `maps/` directory** if you want the one-time upload benefit.

## Design details

- `mod/v5/FugasMapSync.as`: source tile fingerprint; separate TCP channel;
  frame-batched collision scan and full ARGB tile export; original
  SceneGround damage-event listener; post-render patch updates; 3-second
  revision heartbeat; fail-closed disconnect and analysis fallback.
- `mod/v5/FugasAimMod.as`: uses cached map reference only when server
  acknowledgement covers the current revision; unchanged target selection,
  shot diagnostics, original UI and legacy fallback.
- `scripts/map_library.py`: checks exact message sizes and coordinates;
  stores immutable base map with SHA-256; creates independent mutable
  copies for battles; versioned, atomic patch application; rejects missed
  revisions and mismatched fingerprint witnesses.
- `scripts/bridge.py`: receives background `map_v1` messages on port 51337;
  expands current cache references into ordinary v2 snapshots before using
  existing GroundBreaker / Siege Destroyer simulators; saves **expanded**
  `snapshot-*.json` so the post-shot oracle still works.

Original map terrain is **not** inferred from an illustrative screenshot or
regenerated from a guessed analytic circle. The first capture samples real
`Scene.hitTestPoint`, `Scene.hitTestPermanent`, and the original
`TileData.bitmapData.getPixels` ARGB bytes, preserving tile geometry. Bitmap
patches likewise come from the original AIR game, after the blast. Python
currently uses the original collision bitset in the solver, while the saved
ARGB tile data is available for future exact raster replay and differential
analysis.

The normal `snapshot.dynamic_objects` inventory includes original scene
object class names, IDs and positions; **crate collisions are not yet
modeled** by Python. This inventory is observational, not proof that
arbitrary scene objects have been reproduced in the solver.

## Verification and limitations

Run targeted Python tests:

```sh
python3 -m unittest discover -s tests -p 'test_map_library.py' -v
python3 -m unittest discover -s tests -p 'test_map_sync_bridge_transport.py' -v
```

These verify disk persistence and reuse, separate TCP connections, per-battle
isolation, static/permanent data, correct versioned patches, stale-session
rejection, and fully expanded saved shot snapshots.

**On-device AIR verification is still required:** the build and unit tests
do not prove the game's exact event dispatch order or that every possible
terrain mutation emits the hooked event. The fingerprint/witness system
identifies actual *tile pixels* rather than a source-defined map name; a
renderer variant can have a different fingerprint. If the original scene
changes during first capture or the bridge connection fails, the background
cache disables itself for that match and uses the original ROI path. Restart
the match with the bridge running to retry. Exact damage/drowning predictions
still depend on known shard, collision, RNG and scene-event parity.
