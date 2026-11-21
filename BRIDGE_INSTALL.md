# Wormix Python bridge — fixed-map edition (2026-11-21)

**This new architecture requires BOTH the fixed-map SWF and this Python bridge.**
An older Wormix SWF still runs with the same Python server but cannot cache
maps or send background crater updates.

## Start the engine

Extract the ZIP into a clean folder, open Terminal inside that folder, and run:

```sh
python3 scripts/bridge.py --dump-snapshots snapshots
```

For a Wormix Android launcher connected to your Mac by USB, open a second
Terminal and run:

```sh
adb reverse tcp:51337 tcp:51337
```

Load the paired `wormix-mobile-fixedmap-cws.swf` in your launcher. Open a
battle with the bridge running. The first map visit uploads the original full
map in the background; subsequent visits recognize its bitmap fingerprint and
reuse the immutable copy already stored in `maps/*.json.z`. The SWF sends
original post-explosion terrain rectangles as versioned patches. Aim menu
then sends the cache reference + current weapon, worm, wind, RNG and object
states. The Python engine expands the map reference before simulation. If
not synchronized, the old 420-pixel ROI snapshot still works.

**Use Aim menu, not Native preview.** All analysis runs through the Python
bridge. It does not alter player aim, charging, game RNG or firing. The
regular bridge protocol remains v2 and uses localhost port 51337. Keep
`maps/` if you want the speedup across battles. You may set a different map
folder with `--map-library`.

## Physics currently included

- GroundBreaker: source-ported `UnitModel` for worm motion and knockback,
  ten modeled shards, modeled crater terrain and event scheduling.
- Siege Destroyer: source-ported `UnitModel`, original source-derived Mortar
  main shell and five-shard logic, fitted raster stencils from the uploaded
  `wormix-raster-kit.zip`. Use the genuine AIR-measured calibration JSON via
  `WORMIX_RASTER_CALIBRATION` if you collected it.
- Original shot-trace observation, snapshot capture and post-shot physics
  differential analysis remain available under `snapshots/`.

**Physics fidelity is still experimental.** The bridge saves original game
ARGB tile bytes and exact Scene.hitTestPoint occupancy in its map library,
but the Python Siege raster model does not yet use every original pixel alpha
during candidate simulation. Dynamic crate/object positions are recorded,
not yet modeled as independent colliders. Unhooked scene changes, late
terrain edits, exact fire-time RNG and some shard/physics callbacks remain
unknown. Failed or out-of-sync map sessions use the safe legacy ROI fallback.

See [MAP_LIBRARY_README.md](MAP_LIBRARY_README.md) for protocol details,
verification commands, and device-validation limits.


## v34: full-attack damage counts

The earlier v33 Jackhammer (9 pellets), Assault Rifle (one burst) and Energy
Rifle (one impact) totals were incomplete. Verified from the original game
description and relevant `Shotgun`, `Kalash`, `Bullet` and `_-S1A`
AVM2 methods:

- **Jackhammer:** 2 shots × 6 pellets per shot × 14 raw damage = 12 separately
  rounded physical impacts, 168 unmodified base HP.
- **Assault Rifle:** 3 bursts × 3 bullets × 18 raw damage = 9 physical impacts,
  162 unmodified base HP. Each bullet calls
  `Bullet.setArmorReductionPc(30)`: before that impact, the victim loses
  `Math.round(armor * 0.30)` armor temporarily; it is restored immediately
  afterward. Normal attacker penetration and HP rounding still apply.
  The Aim snapshot includes `weapon_armor_reduction`, and an unverified
  upgrade is refused.
- **Energy Rifle:** initial 45 SHOCK hit followed by 3 × 30 SHOCK strikes
  (`_-S1A` constants), four independently rounded damage events totaling
  135 unmodified base HP. All four bypass physical attack/armor and use
  SHOCK bonuses/resistance.
- The separately modeled, hypothetical point-blank Kamikaze Belt remains
  70 raw PHYSICAL damage and appears as
  `weapon+kamikaze: <combined> |         kamikaze damage:<belt>`.

No trajectories are computed for these damage-only weapons. Siege Destroyer
retains live and snapshot UP/DOWN aiming instructions and shows only its
captured-seed damage. These are all-hits *counterfactual* damage estimates,
not guarantees of actual collisions or real-time AIR parity.
