# Siege Destroyer Python-bridge integration — 2026-11-21

The standard command **does not change**:

```sh
python3 scripts/bridge.py --dump-snapshots snapshots
```

In Wormix, choose the regular **Aim menu** (Python bridge), not Native preview. If
Wormix runs on a USB-connected Android device, run `adb reverse tcp:51337
tcp:51337` in another terminal. The current patched SWF already speaks the
v2 bridge protocol; it does not need another rebuild for this Python update.

## What was changed

- The Siege Destroyer `_shot` replay attaches the **original-source `UnitModel`**
  supplied in `wormix-physics-kit.zip` to each simulated worm, using the same
  private-world adapter already used for GroundBreaker. The old Siege
  `worm_collide` logic remains available for older callers, but is no longer
  the normal production Siege replay path.
- Worm movement, high-speed landing, rolling, crawling, push interaction,
  physics speed precision and the radius-19 unstick carve now pass through the
  source port. The existing **MortarMissile main flight, clever five-shard
  spawning, shard trajectories and explosion ordering were not rewritten**.
- Siege's cloned terrain now supports the **twip-snapped fitted raster stencils**
  from the uploaded `wormix-raster-kit.zip` for relevant crater radii
  `19, 20, 30, 50, 65, 70`. These were precomputed from the uploaded exact
  reference `flash_raster.fitted_stencil`; the bridge needs **no numpy**.
- If a **real** `wormix-raster-calibration.json` is available from the AIR
  calibration SWF, set `WORMIX_RASTER_CALIBRATION=/absolute/path/to/file.json`
  before starting the bridge. The same bridge command then uses measured
  stencil coverage and the alpha ERASE lookup table. Without that file,
  the fallback is the fitted, **not measured** stencil. For a controlled
  comparison, set `WORMIX_SIEGE_RASTER=legacy` to use the old analytical
  circles instead.
- The original snapshot's RGB24 is made available as an internal read-only
  sidecar. The client still does **not** capture original alpha, so the raster
  backend necessarily assumes initially opaque mutable pixels and therefore
  cannot claim exact raster parity in a previously damaged map. The measured
  color arithmetic is currently approximated with div255 rounding rather than
  fully reproducing all color-table transformations.
- The replay now exposes `unit_physics`, `terrain_raster`, `worms_final`,
  `target_x` and `target_y` in individual diagnostic `_shot` reports. The
  bridge returns its original v2 response fields, adding only two optional
  diagnostic labels (`unit_physics`, `terrain_raster`).

## Validating against real shot recordings

After adding the repo's real recording fixtures at `tests/fixtures/siege_live/`:

```sh
python3 scripts/siege_recorded_matrix.py \
  --compare-legacy --out siege-mortar-matrix.json
```

It replays all six saved Siege recordings: A, B, C, D, 7, 8. The report compares
**observed versus modeled total HP loss, all five shard impacts and their order,
target damage events, and final worm position/HP**. It reports unknowns/errors
explicitly and preserves all model-versus-game mismatches. Running this on
unavailable fixtures will fail rather than fabricate exact counts.

`python3 -m unittest discover -s tests -p test_siege_source_unit_raster_bridge.py`
checks the source-engine wiring, original projectile/shard methods, fitted
stencils, 8-bit dark RGB and overlapping crater behavior, plus the legacy
comparison mode.

## What is NOT proven

The user-provided worm kit reproduced recorded shots 1 and 4 using *observed
explosion timings/locations/damage*. Siege's five shard contacts and damage
outputs have their own event-dependent uncertainties. Snapshot-time RNG is
not an atomic fire-time RNG lock. Full-map AIR RGBA state is still unavailable;
calibration JSON wasn't included in the uploads, so the fitted mode is
experimental. Source callback scheduling beyond the modeled events remains
incomplete. Do not interpret an exact HP match alone as validated future
shot accuracy; inspect the complete event ledger and positional deviations.
