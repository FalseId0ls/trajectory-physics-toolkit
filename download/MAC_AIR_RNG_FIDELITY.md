# Wormix recovered AIR macOS build: RNG fidelity audit

## Sources inspected

- User archive `Wormix_AIR_recovery(1).zip` README: extraction from
  Android 2.80.26, AIR 51.3. Includes `app/wormix-mobile.swf`, game
  assets, `application-macos.xml`; this is an *experimental packaging
  experiment*, NOT a verified playable macOS port. May depend on
  Android-only ANEs and other missing cross-platform dependencies.
- User archive `WormixLauncher_macOS_source(1).zip` README: a SwiftUI
  frontend that invokes `$AIR_HOME/bin/adl -profile desktop` with a
  per-launch symlinked asset directory and selected existing SWF. It does
  NOT emulate game physics, read/set the RNG, or even parse
  `--wormix-config` inside the currently unmodified game.
  It requires an existing `app/sprites/mobile-emulator/` folder; this
  folder is **absent** in the supplied recovery ZIP, which contains
  `app/sprites/android/` instead.
- Previously supplied decompiled `scripts.zip`:
  `ru/pragmatix/flox/utils/§_-W1P§.pcode` proves there is a game-specific
  RNG with *public* `seed:Number` and `counter:int` fields. It is
  obtained from `ru.pragmatix.wormix.controller.Singletons.randomSeed`.
  `Mortar.pcode`, `Watermelon.pcode` and physics utilities call it.

## Exact RNG algorithm (decompiled)

```python
def get_random():
    counter += 1
    seed = (seed * 9301 + 49297) % 233280
    return seed / 233280
```

The methods `getIntInRange`, `getNumInRange` and `getBoolean`
increment `counter` once before calling `getRandom()`, so each
range/boolean call increments the counter **twice**. Importantly,
`getNumInRange(a,b)` uses `a + (b-a+1) * getRandom()`, even for floats.
`scripts/game_rng.py` implements this faithfully, with tests from
the observed constants.

## Added instrumentation

The updated `mod/v5/FugasAimMod.as` captures, without advancing RNG:

- `rng_at_request: {seed, counter}` — at target selection
- `rng_state: {seed, counter}` — immediately before snapshot send
- `rng_counter_drift` — whether RNG calls occurred during scanning

`weapon_analysis.py` reports a non-mutating `rng_audit`, including
the hypothetical next raw RNG draws. Use
`python3 scripts/rng_probe.py snapshots/snapshot-*.json --draws 12` on
a real captured snapshot to inspect them.

These fields and the RNG port work with the Python bridge on **both
macOS AIR and Android AIR**; the updated SWF must first be compiled
and installed using a compatible base. A Mac-hosted AIR game can
connect directly to `127.0.0.1:51337`; no ADB reverse is required.

## Why capturing RNG is NOT sufficient for 100% trajectory fidelity

1. We capture a seed when the snapshot is **sent**, not at the instant
   the weapon fires. Any intervening game random calls change the
   sequence and the actual result.
2. Fugas is not one random value: its ten shards are created after the
   main shell impact, and other effects can consume RNG beforehand.
3. Upgraded Siege Destroyer spawns a main shell plus **five** Mortar
   shard projectiles (constants in `MortarMissile.pcode`). Their
   trajectories, damage events and upgraded behavior are not
   implemented in the present `weapon_analysis.py`; only the
   main-shell damage is scored.
4. Hellmelon's `Watermelon` family creates **six** secondary pieces.
   The current `hellmelon_impact` approximates the grenade bounce
   and main explosion; it does NOT simulate those pieces, their
   terrain craters, debuffs or further collision events.
5. Knockback, terrain carving, unit contact order, physics time steps,
   buffs and scene dynamics must all match the actual AIR runtime.
   We have not implemented a *cloned, isolated* game-world simulator.
   Running the launcher or computing every tap angle cannot create one.
6. The app itself is not verified runnable on macOS based on the
   supplied recovery ZIP. SwiftUI launcher support is not proof of
   desktop game compatibility.

Consequently, the Python bridge **continues to label outcomes as
predictions**. It does NOT silently replace Monte Carlo with one
hypothetical seed and pretend that outcome is certain.

## Engineering path toward deterministic engine replay

1. Confirm the recovered SWF and Android-patched version are actually
   compatible; get the Mac AIR game launching and the mod UI visible.
2. Install the RNG snapshot build; collect paired snapshots and logs
   around firing. Verify that the LCG sample stream and counter agree
   with the live AIR runtime.
3. Add a precise *fire-event* RNG capture/consumption trace and validate
   it independently for Fugas, Mortar + clever shards, and Hellmelon
   + all secondary pieces.
4. Isolate/clone all mutable scene/terrain/units/game-RNG state in the
   **game's own** physics runtime (or implement and validate a complete
   independent port). Never fire trial shots into the live multiplayer
   state or advance the live RNG.
5. Replay each discrete legal angle and supported power on isolated
   snapshots and compare every actual impact, shard/piece trajectory,
   HP loss and drown outcome with recorded live shots. Only a fully
   verified identical starting state and event sequence can support a
   deterministic claim for a particular shot.
6. Benchmark replay time on the M2 Pro; a <3s guarantee is impossible
   without real measurements of the complete workload.

In particular, **the Mac launcher does not grant access to the native
Adobe AIR runtime's private RNG state or expose an engine-state cloning
API**. The useful seed/counter comes from the game's ActionScript
`Singletons.randomSeed` class, not Swift.
