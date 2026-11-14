# Diagnosing a Fugas false positive against a real shot

The previous snapshot-seed Fugas solver predicted drowning and the
user-fired Fugas missed. A deterministic LCG is NOT evidence that
the physics/collision/event simulation matches the AIR engine.

## What actually changed in the RNG

The game's `Singletons.randomSeed` is expected to advance **during
firing**, especially when it generates the 10 secondary shards.
A screenshot with "RNG CHANGED SINCE CAPTURE" *after* launching
does not prove that the RNG changed before the button press.

The current Python shard model also differs from the live engine
in some physics and collision behaviors. We have not established an
atomic fire-time seed or validated exact game events. This is why
a "model predicts drowning" result can be a false positive.

## New diagnostic instrumented SWF

This branch adds a **passive** shot telemetry recorder to
`mod/v5/FugasAimMod.as`, not the launcher and not an APK.
It activates after a predicted shot and samples, every game frame:

- the live RNG `seed` and `counter`;
- whether the original crosshair is still active and the current angle;
- whether the scene and shooter are stable;
- current x, y, speed and HP for all visible living units.

It detects a likely shot transition when the original crosshair
deactivates or the scene/shooter stays unstable for 4 frames, and
records six more seconds of post-shot samples (up to the latest
360 frames). That is an **observed frame-level event**, NOT an
atomic hook at the weapon's exact fire instruction. The recorder
does not mutate game state, adjust the angle or consume any RNG.

The saved report includes the previous modeled trajectory/charge,
the selected target and original worm HP, waterline, and a
`fire_time_rng_verified:false` marker. If the real generator
changes before an observed shot, the old drawn seed-conditioned
trajectory is immediately hidden and explicitly invalidated.

## Local Mac setup

The macOS launcher already loads patched SWFs. Use a SWF from
a successful CI build on branch `fix/fugas-shot-validation-trace`,
and update **all** matching Python bridge files:

```sh
cd ~/Desktop/bridge
for file in bridge.py drown_solver.py shards.py weapon_analysis.py game_rng.py shot_trace_report.py; do
  curl -fL \
    "https://raw.githubusercontent.com/FalseId0ls/my-first-repo/fix/fugas-shot-validation-trace/scripts/$file" \
    -o "$file"
done
python3 bridge.py --dump-snapshots --workers 8
```

In the game: select a supported weapon, tap Aim menu, select a target,
and obtain a trajectory. If you fire a shot, allow the six-second
observation to finish. The same localhost bridge receives a separate
`shot_trace` message, saves it as
`~/Desktop/bridge/snapshots/shot-trace-<timestamp>.json`,
and logs the filename in Terminal. The ordinary aim snapshot is
still saved as `snapshot-<timestamp>.json`.

To review real-vs-modeled outcome:

```sh
python3 shot_trace_report.py snapshots/shot-trace-<timestamp>.json
```

The report compares the previous predicted drowning to the
actual target HP and position after observation. If the target
is present, alive, and above the waterline at the final sample,
the report says `prediction_contradicted:true`. If it has
disappeared, the report says the cause is unknown—**not** that
the target drowned.

The report also indicates whether RNG drift was first observed
**before** or **at/after** the frame-level shot transition;
it never claims to prove fire-time RNG. A seed can change between
frames before our detector reacts, so a pre-transition change
can also have occurred during the actual firing instruction.

## Limitations

- This instrumentation is still based on **frame sampling**.
  To obtain exact fire-time RNG and exact shard spawn data we must
  instrument the actual `GroundBreakerMissile` listener/call sites
  and validate which random calls precede the shards.
- Our Python simulation is still an **approximate port**. A true
  100%-accurate trajectory predictor requires matching original
  AIR projectile physics, terrain, worm movement and event order,
  not just the LCG.
- If the user closes the game, switches weapons or loses the original
  worm reference before the shot transition, telemetry may be partial
  or not recorded. The trace reports its event detection reason.
- If the old SWF is still used, it won't send `shot_trace` packets.
- Neither a successful CI compile nor a passing synthetic unit test
  validates real on-device/macOS AIR physics behavior.
