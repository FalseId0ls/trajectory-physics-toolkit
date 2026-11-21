## Python bridge integration of uploaded worm-physics kit (2026-11-21)

**Normal entry point unchanged**: from the root of this repo,

```bash
python3 scripts/bridge.py --dump-snapshots snapshots
```

For an Android launcher attached by USB also run
`adb reverse tcp:51337 tcp:51337` in another terminal. In the patched
game select GroundBreaker, tap **Aim menu** (not Native preview), and
select a target. The existing v2 framed JSON protocol and port 51337
remain unchanged. Snapshots and observed shot traces still save to
`snapshots/` where `physics_oracle.compare` can analyze them.

The standard Python `analyze_weapon -> drown_solver -> shards.run_sample`
path now **automatically attaches one original-source-ported
`UnitModel` to each simulated GroundBreaker worm** via
`groundbreaker_unit_adapter.py`; no flags or additional process.
`shards.knockback_pop` delegates damaged-worm impulses to
`UnitModel.on_damaged`, and `shards.step_worm` delegates every frame
to `UnitModel.next_state`. The existing source-ordered
`GroundBreakerSceneScheduler` still moves game objects before
`Scene.FRAME` shard-fuse listeners, and the port can now execute
original rolling, crawling, the 1e-6 collision cutoff, 1e-7 precision,
and on-collision unstick crater calls in its **private** mutable world.
Other weapon analyzers keep their previous methods.

`scripts/unit_physics.py` vendors the exact original `unit_physics.py`
from the uploaded `wormix-physics-kit.zip` as a lossless, checksum-
validated zlib+base64 payload. `python3 -c 'import sys; sys.path.insert(0,
"scripts"); from unit_physics import source_text; print(source_text())'`
prints the full readable original source for review. SHA-256
`31b6f74c1d3fa8d1e857cd0a00127676f67a3a2497885ff9a6c41815fc9328f8`.

**Scope and remaining blockers:** the kit's 115/115 and 235/235 frame
matches come from two provided original AIR traces under *recorded
explosion timing, positions, damage power, and fitted crater stencils*.
The kit itself did not contain the full trace fixtures to reproduce
those claims in this environment. GroundBreaker shard trajectories,
fire-time RNG and all AIR event listeners are **not yet engine-verified**.
The latest bridge still uses its prior, unverified analytic raster
policy for candidate search; the uploaded `flash_raster.py` calibration
has not been made the production ground backend. The SWF currently
captures RGB24, not the original ARGB alpha state required for exact
mid-battle rerasterization. Therefore **do not claim full-shot physics
or drowning parity merely because the same bridge command now uses the
worm model**.

The standalone raster calibration app from the previous update remains
available separately. Save `wormix-raster-calibration.json` and a new
`snapshot-*.json` plus corresponding `shot-trace-*.json` pair to test
the remaining mismatches.

# Native GroundBreaker isolation POC — stages 1–4 (experimental)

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


## Stage 2 — in-game native flight search (wired, opt-in)

The patch now includes `FugasNativeFlightSearch.as` and a **Native preview**
button next to the normal **Aim menu**. This button uses no socket/bridge.
After the player chooses a GroundBreaker target it:

1. Enumerates every legal aim tap for both facing directions as applicable,
   and each of the 1–20 charge inputs (deduplicating equal native powers).
2. Uses the game's `weapon.getBarrelPoint(angle)` and native power mapping.
3. Uses the **live game's read-only** `Scene.hitTestPoint` to locate
   main-projectile contacts, with an AVM2-like frame/substep motion port.
4. Runs in bounded chunks across `ENTER_FRAME` updates to keep the UI
   responsive. If battle state changes, it is cancelled.
5. Scores **only nominal main-warhead direct blast damage**, before armor,
   shards, knockback or water. The display explicitly says it is NOT the
   best complete-shot trajectory and cannot predict drowning.

**This is a partial native calculation**, not native `GenericPhysicModel`.
It does not prove original physics parity. The real game method is used for
terrain contact, not for isolated time advancement.

## Stage 3 — isolated complete-shot MODEL, diagnostic only

The isolated full-shot engine is `FugasNativeShotReplay`. Its legacy
developer-only entry point
`FugasAimMod.runNativeGroundBreakerSingleShotDiagnostic()`
replays **one** chosen impact. The player's second **Native preview** press
now starts the Stage 4 all-impact search (below). The replay calls:

- `FugasNativeWorld.create` to clone original game terrain bitmap tiles;
  the permanent terrain is read through `Scene.hitTestPermanent`.
- `FugasNativeShotReplay.run` to replay the snapshot-conditioned game LCG,
  ten deterministic `BouncingShard` launches, 11 separate crater events,
  source-shaped shard contact/fuse timing, physical HP/impulse math, and
  character falls/water detection.
- `FugasNativeWorld.close` to verify source tiles have not changed, release
  all private bitmap clones, and reject results if the live scene or RNG
  has drifted.

**Critical:** this is a *port of source-shaped equations in ActionScript*,
not cloned native game `UnitPhysicModel`, `GrenadePhysicModel`, or the
full `Scene` event dispatcher. It still has unresolved rolling/crawling
and original damage-stencil parity. It may report experimental modeled
drowning, but is explicitly barred from claiming verified drowning or
from choosing the player-facing best *full* trajectory.

Use the source-level tests in `tests/test_native_groundbreaker_probe.py`
for basic safety regressions. CI now attempts to compile the native classes,
independently from already failing historical Python parity tests.
Neither successful compilation nor identical end HP in one shot would
establish cross-map/game physics parity.

## Stage 4 — bounded all-impact full-shot search (wired, opt-in)

The new `FugasNativeShotSearch.as` combines the earlier main flight
search with the ten-shard+character model.

1. First tap **Native preview**; select a living GroundBreaker target.
   It scans each legal aim tap and all native charge powers in bounded
   on-frame work. The cyan line is the best main-warhead *preview*, now
   projected through the real Starling viewport; it displays live
   UP/DOWN instructions and charge/power.
2. Tap **Native preview** again. The full model searches **every known
   main impact**, **including zero-main-damage shots**, because an indirect
   shard blast or terrain loss may drown the target. Each candidate
   uses a private cloned game terrain bitmap and private seeded RNG.
   One candidate's source-derived unit and shard simulation advances in
   small frame batches. The UI shows a progress counter.
3. Tap during the search to **cancel** and dispose the active clone
   safely; no live weapon is fired or game aim modified. Battle state or
   captured RNG changes also cancel.
4. After completion, the display shows the experimental best **modeled**
   full-shot angle, tap delta relative to current crosshair, charge,
   damage/HP, whether target was modeled drowned, and the green target
   trajectory, with the cyan original flight path. It prefers modeled
   target drowning, refuses to favor shots where an ally was *modeled*
   drowned, then ranks enemy HP loss, allied HP loss and tap distance.
5. A further tap starts a fresh main-flight snapshot/target selection.

**Coverage:** Shots without a known main impact or whose physics state
cannot resolve remain explicitly unknown. `complete_angle_search` is
false if any candidate failed or the main trajectory left the captured
bounds. "All known impacts" does not mean the entire AIR world has been
proven complete. There is **no silent cap** on modeled hit candidates up
to the source guard of 8000, so the experimental search may be
computationally expensive on Android. It is frame-batched and cancellable,
**not multithreaded**.

**Source fidelity:** This is still NOT the isolated original game
`GenericPhysicModel`, `GrenadePhysicModel`, `UnitPhysicModel` or full
`Scene` event dispatcher. It omits source rolling/crawling and certain
listener side effects; the private AIR circle stencil and original terrain
blend transforms have not been proved pixel-identical. It has no atomic
fire-time RNG lock. `native_game_physics_verified`,
`native_drowning_verified` and `source_raster_verified` are **false**.
The result must be treated as an **experimental candidate for testing**,
never as verified guaranteed drowning.

The normal Aim button and Python bridge remain unchanged. The native
search itself uses no bridge/socket.

**Automated validation:** In CI, the modified SWF successfully compiled
with the pinned Flex/RABCDAsm pipeline; native-source safety tests pass.
The inherited Python/AIR parity suite still has 11 failures (after the new
source test is fixed), and the new native all-shot loop is **not yet
tested on device**. Real-shot verification requires matching each of the
10 shard trajectories/detonations, crater pixels, per-frame unit motion,
final HP, and whether water actually killed the target.

## Current architecture

```
 Player -> Native preview -> NativeFlightSearch (all legal angle/charge)
               |                 | all known impact/velocity outcomes
               |                 +-- main-warhead cyan preview
               +-- second tap -> NativeShotSearch (cancellable, frame-batched)
                                      |
                                      +-- NativeShotReplay for EACH known hit
                                      |     private AIR terrain bitmap clone
                                      |     private 40-draw seeded shard RNG
                                      |     ten shard paths/explosions +
                                      |     source-shaped unit motion/water
                                      +-- model-only best full shot and
                                          green target trajectory (UNVERIFIED)

 Player -> Aim menu -> existing Python bridge (unchanged and still needed)
```

`main` and PR #19 are not changed. This is **not** a bridgeless replacement
for the player-facing GroundBreaker drowning assistant yet.

## Stage 5 — real AIR post-shot observation (read-only)

A real shot or crosshair deactivation makes the normal `readState()`
unavailable because it requires a stable local aiming turn. Previously the
native preview immediately cleared and displayed the misleading generic
`Native preview stale: battle changed.` message. That says **nothing**
about what happened to the enemy.

The new `FugasNativeShotObserver.as` is independent of the Python bridge:

- When the original crosshair becomes inactive after a displayed native
  preview, start a *read-only* gameMaster/Scene target observer.
- Sample actual target HP, x/y, speed and stable state while original
  game physics continue. Wait for 18 stable scene+target frames and
  at least 6 seconds to cover delayed shard fuses; give up after
  18 seconds rather than invent an outcome. Read-only original game
  object-cache sampling tracks whether a GroundBreaker missile or shards
  were actually observed, so simply cancelling the crosshair cannot
  establish a false-positive physics comparison. A present, stable target with positive HP = **confirmed
  observed survival**. An absent unit is **UNKNOWN**, not proof of
  drowning or HP death.
- Compare **actual survival** with an available experimental full-shot
  modeled-drowned flag, and explicitly mark model-versus-game disagreement
  when observed survival contradicts modeled drowning. Distinguish the
  main-only preview (which never predicts drowning).
- Record the last observed crosshair angle for a **non-atomic**
  angle-consistency check. Neither exact firing charge nor the fire-time
  RNG value is proven by this observer, so mismatches are not ascribed
  solely to physics.
- Write a data-only report to AIR SharedObject
  `fugas_native_last_observation_v1`, and show a real-game status message
  such as `REAL GAME: target SURVIVED ...` instead of `preview stale`.
- If the game map/Scene is replaced or target sample is missing,
  show `UNKNOWN`; never infer drowning.
- In the existing native model display, if the saved seed/counter
  advances before the crosshair becomes inactive, invalidate the
  provisional shard result and ask for a new search rather than displaying
  a stale seed-conditioned angle.

**Important limitations:** A crosshair transition can also occur without
a real shot. The observer does not atomically intercept the firing
instruction and cannot know fire-time charge. Recorded target survival
is positive evidence; target disappearance is not a cause-of-death
diagnosis. It also does not make the modeled shard/terrain/unit
physics source-identical. This is a diagnostic step to isolate false
drowning predictions, NOT proof that such predictions are now fixed.

**Screenshot regression (2026-11-16):** Worm9 was visible alive at
**469 HP** after following a native angle, while the UI merely reported
`Native preview stale: battle changed`. The screenshot supports
survival; it does not establish which particular native candidate
was selected, its exact predicted terminal status, its fire-time RNG,
or whether the last firing angle/charge matched. The observer gathers
this evidence on subsequent tests.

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
