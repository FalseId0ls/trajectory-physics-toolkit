# Why the old Aim menu showed 62% despite capturing the game RNG

The older `shards.sample_impact` used
`random.Random(f"{snapshot_id}|{impact.x}|{impact.y}|{trial}")`.
The recorded `rng_state` was only used for `rng_audit`, not for the
shard simulation. For 48 Monte Carlo trials, 30 successes appear
as 62.5% (displayed as 62% under Python's even rounding). This number
never meant "the next actual shot has a deterministic 62% outcome".

## New mode when `rng_state` is present

The game-supplied `seed` and `counter` are cloned for every
hypothetical GroundBreaker impact, and the ten shard pairs of
`getNumInRange` and `getIntInRange` now use the actual game's
`GameRNG` LCG rather than Python's Mersenne Twister.

- Each shard consumes two range calls, advancing the game's public
  counter by four ticks; ten initial shards consume 40 ticks in
  the model. This does NOT account for other possible RNG consumers.
- One seeded replay runs for **each candidate impact** (rather than
  48 unrelated seeded Monte Carlo outcomes). Each candidate starts
  from an independent **copy** of the same snapshot seed; no live
  game RNG is changed.
- The response has `rng_replay: "snapshot_conditioned"`,
  `seeded_enemy_drowned: true`, `seeded_ally_drowned: bool`, and
  `rng_verified_at_fire: false`. There is deliberately **no
  `drown_probability` field** for a single seeded replay.
- If a shot passes in this model, the UI says
  `CAPTURED-SEED MODEL (NOT FIRE-VERIFIED)`. If the game RNG
  has advanced by the time the result is displayed, the UI
  additionally says `RNG CHANGED SINCE CAPTURE!`.
- If zero candidates drown with the snapshot seed, the reply is
  `incomplete`, **not** a declaration that no real shot can drown.
- Snapshots **without** `rng_state` still use legacy 48-trial
  Monte Carlo, prominently marked `RNG NOT CAPTURED`.
- The previous SWF's displayed literal `\\n` is fixed to a real
  newline. Transient `isSceneStable()` failures must persist for
  at least 15 frames before the UI marks a previously computed
  result as stale.

## Crucial accuracy limitation

This is a **conditional deterministic preview**, not an exact replay of
a future shot. The captured state is observed when the *snapshot is
sent*, potentially several seconds before pressing Shoot. More game
random calls may occur during that delay, during the shot, or before
the warhead spawns its shards. Scene stability does not imply a
frozen random generator. The current Python post-impact physics is
still an approximate port; it does not clone the running AIR game
engine and still omits various collision, effect and state interactions.

An actual 100%-accurate prediction would require reproducing the
**fire-time** RNG stream and *all* game physics and ordering, with
observed live-game validation. The snapshot seed alone is insufficient.

## Installation (the launcher needs no patch)

Your Mac AIR launcher can load the newly compiled patched game SWF
directly, so there is no need to change the launcher or package an APK.

Update these **matching Python files** from this feature branch:
`bridge.py`, `drown_solver.py`, `shards.py`,
`weapon_analysis.py`, `game_rng.py`, then run:

```sh
python3 bridge.py --dump-snapshots --workers 8
```

Download the `multiweapon-swf` artifact from a **successful** GitHub
Actions build for `fix/seed-conditioned-fugas-preview` and select its
`wormix-mobile-patched-cws.swf` in the launcher.

If you still see `Shard Monte Carlo:`, confirm the new snapshot has
`rng_state` (check `--dump-snapshots`). If it does not, the client
is still running an older SWF or RNG capture is unavailable.

Report both the displayed `analysis_ms` and actual impact coordinates
when validating a shot: no M2 Pro under-3s or live-game accuracy
guarantee has been measured for this model.
