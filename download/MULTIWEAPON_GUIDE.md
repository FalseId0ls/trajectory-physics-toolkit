# Wormix Aim menu (Fugas / Siege Destroyer / Hellmelon)

## Ally-sacrifice shots and expected Mortar damage

The Aim menu now keeps the full trajectory, tap counts and charge for
`unsafe` results. When an enemy and your own worm would both drown,
the overlay says **ALLY DROWNING RISK**, identifies the friendly worms in
the JSON response, and leaves the modeled shot visible. The assistant
prefers an ally-safe deterministic main-blast shot when available.

For Mortar / Siege Destroyer, the overlay displays an approximate **main
shell HP loss** (rounded up using the game's normal HP-loss rule), explicitly
marked **before armor/buff effects**. It does not include the extra
upgraded Mortar projectiles.

The game can temporarily report an unstable scene after analysis; the
last aim readout is preserved but clearly marked **STALE**, and its
now-unreliable drawn trajectory is hidden. Open Aim menu again when the
battle stabilizes.

## Exhaustive angle enumeration versus probability

The deterministic GroundBreaker and Hellmelon main-explosion solvers
already try **every legal angle on the game's discrete tap grid** for
each supported charge profile. Limiting the search to a geometric
quadrant would incorrectly miss arcing trajectories, wind deflections,
terrain collisions and grenade bounces, so it is not done.

GroundBreaker's 10 random fragments are different. The new shard tier
no longer silently stops after eight impact angles or early-rejects a
candidate before completing all requested random trials. It evaluates
every **distinct modeled impact** reached by the legal angles
(within the captured 420px circle), sampling each impact equally.
The work is split into CPU **processes**; ordinary Python threads are
not effective for these CPU-bound loops because of the GIL.
Terrain bitmap decoding is cached per worker instead of being repeated
for every Monte Carlo trial.

Use the new matching Python scripts and run e.g.:

```sh
python3 bridge.py --dump-snapshots --workers 8 --shard-samples 48 --max-shard-impacts 0
```

`--workers` controls the number of subprocesses (automatic default based
on CPU count); `--shard-samples` controls trials per impact; and
`--max-shard-impacts 0` means **no hard impact cap**. Capping
impacts speeds analysis but can miss candidates. `analysis_ms` in
the JSON reply and displayed UI measures actual elapsed time on your Mac.
**A three-second bound is not guaranteed**, especially if dozens of
impact angles require 48 full ten-shard simulations. Such searches can
exceed the existing 15-second in-game response deadline.

A reported 100% sampled drowning chance means only that **all sampled
random outcomes succeeded**, not that all possible game outcomes will.
No finite Monte Carlo sample count can provide an exact probability
for continuously randomized shard angles and velocities.

Hellmelon's one-tap grenade **does** enumerate all legal initial launch
angles, but its existing bounce physics remain approximate and its six
secondary watermelon pieces still are **not simulated**. Thus the
tool **cannot provide a true 100%-accurate Hellmelon drowning prediction**,
nor guarantee a GroundBreaker hit on a modified map. Accurate treatment
of every game mechanic would require completing and validating a faithful
engine port and any relevant random seed and buff/armor state.

## What this branch changes

The on-screen "Drown shot" button becomes **Aim menu**. Tap it during a
stable local turn with a supported weapon selected. Choose a live enemy from
the menu by their **health points**. The menu also prints their **ID** because
enemies can have equal HP. You never need to choose the weapon in the menu:
`FugasAimMod` reads the equipped ActionScript class.

The client captures a 420-game-pixel **circular** terrain region around the
chosen target, sends the selected `target_id`, equipment, aiming angle,
wind, damage parameters, and the exact supported launch profiles over the
existing TCP bridge. A trajectory leaving the captured region is not a
verified hit or drowning outcome. If the shooter/mortar barrel is outside
the region, the analyzer reports unsupported rather than guessing.

### Equipment modes

| Weapon in game | Class in SWF | Analysis | Launch power |
| --- | --- | --- | --- |
| Fugas | `GroundBreaker` | Enemy drowning from main blast or 10 random shards; ally-safety checks | 15 (one tap), 45 (full charge) |
| Siege Destroyer / Mortar | `Mortar` (upgrade adds `cleverShards`) | Maximize modeled **main-missile** damage to selected enemy at exact barrel-origin positions; explicitly state unreachable/unsupported | 30 fixed |
| Hellmelon | `WatermelonBomb` with `FoulWatermelon` ammo | Model 0.7 bounce, two contact explosion, main crater and worm fall | 5 (one tap only) |

**Important:** Mortar's additional missiles and upgraded clever shards are
not included in its hit optimization. Hellmelon's six secondary pieces,
their additional craters, and poison effects are **not included** in the
drowning search. Both are significant physics omissions. A `none` result
for Hellmelon means only that no *main-explosion-only* drowning was found,
not that the real game has no fragment-assisted shot. The answer explicitly
states this limitation. Armor, dodge, buffs, rolling and unstick self-carve
are also not simulated. Game behavior on Android remains unverified.

### Compatible Python files

Use **all four matching scripts from this feature branch**, not older v5
files mixed with new ones:

- `scripts/bridge.py`
- `scripts/drown_solver.py`
- `scripts/shards.py`
- `scripts/weapon_analysis.py` (new; required)

Run:

```sh
python3 bridge.py --dump-snapshots
# In another Terminal:
adb reverse tcp:51337 tcp:51337
```

The bridge supports older v2 GroundBreaker snapshots that contain just
`charge=20,power=45`. New weapon modes need the updated SWF. A missing
`weapon_analysis.py` will cause an exception on every incoming v2 request.

### Installing the updated Android client

**Updating Python alone does not add the menu.** The checked-in prebuilt
`download/v5/wormix-mobile-patched-cws.swf` may still be an older binary.
The ActionScript sources `mod/v5/FugasAimMod.as` and
`mod/v5/FugasDiagnostics.as` must be recompiled, assembled into the game
SWF, and repacked into the APK.

GitHub Actions workflow `.github/workflows/multiweapon.yml` runs the Python
tests and attempts a full SWF rebuild against the pinned toolchain. After
a **successful** build, download its `multiweapon-swf` artifact. Use the
`wormix-mobile-patched-cws.swf` from that artifact in the existing APK
repacking workflow; keep the previously patched `libCore.so`. For a manual
build, follow `download/v5/TOOLCHAIN.md` and `scripts/build_v5.py`.
Check the workflow and SHA before treating any artifact as ready. No signed
APK is produced by this branch.

### Validation

```sh
python3 -m unittest discover -s tests -v
```

Static client tests are **not** a substitute for the Flex/RABCDAsm build or
on-device testing. All existing replay and safety limitations remain.
