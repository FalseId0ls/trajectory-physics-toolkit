# Physics parity: original AIR engine versus the Python Fugas model

## Scope and honest verification status

This branch extends the **patched game SWF**, not the Mac launcher or APK.
The Mac launcher can select the rebuilt CWS SWF directly.

**None of the eight physics subsystems is claimed 100% verified.**
The original AIR game is the ground-truth oracle. Decompiled source and
synthetic Python tests can support a formula, but they cannot establish
that a cloned, counterfactual shot reproduces every relevant event.

The user has reported a concrete Fugas false positive: seeded Python
model predicted drowning, actual enemy survived. This remains an
unresolved model discrepancy until recorded engine traces identify and
correct the earliest divergence.

## Original source evidence

The user's previously supplied decompiled `scripts.zip` includes:

- `ru/pragmatix/wormix/objects/§_-Za§.pcode`:
  `getAllObjects():Vector.<GameObject>`,
  `getActiveObjects():Vector.<GameObject>`.
  These are used to observe real missile and shard objects.
- `ru/pragmatix/wormix/objects/GameObject.pcode`:
  public `getId`, `getPhysicModel`, `x`, `y`, `speedX`,
  `speedY`, `stable` and `disposed` accessors.
- `ru/pragmatix/wormix/events/physic/§_-61b§.pcode`:
  game physics event strings `bounce`, `hit_wall`,
  `stop_moving`. These names are attached to original physics models.
- `ru/pragmatix/wormix/Scene.pcode`:
  `hitTestPoint` and `hitTestPermanent` read actual game terrain.
- `ru/pragmatix/wormix/weapons/ammo/BouncingShard.pcode`:
  the grenade physics and timer-driven shard explosion.
- `ru/pragmatix/wormix/weapons/ammo/GroundBreakerMissile.pcode`:
  game ammunition and wind force configuration.
- `ru/pragmatix/flox/utils/§_-W1P§.pcode`:
  public RNG seed and counter, and deterministic LCG.

## Passive full-shot oracle capture

The modified `FugasAimMod.as` adds to the existing frame-level
`shot-trace-*.json` records:

- `samples[*].objects`: actual game ammo objects with
  `id, kind, x, y, vx, vy, stable` per observation frame.
- `physics_events`: original game-model `bounce`, `hit_wall`,
  `stop_moving` callback events with object ID, observation time,
  RNG, and any available physics model coordinates/velocities.
- `samples[*].terrain_probes`: 5×5 sampled `hitTestPoint` grid
  around the predicted main impact and selected enemy, recorded
  every few frames; represents only 25–50 pixels, NOT a full crater.
- Existing RNG seed/counter, crosshair state, worm positions, HP
  and velocity for the subsequent six seconds.
- Explicit `object_cap_exceeded`, `events_truncated` and any
  `object_sample_error`/`event_capture_error` markers.

Observing physics in the original AIR runtime is substantially more
reliable than guessing collisions from screenshots. But these hooks
still operate in an event loop; they do not capture every
`GenericPhysicModel.nextState` substep, every private game event, or
an atomic fire-time RNG. The tracer caps 64 ammo objects per frame
and 2000 event callbacks. The extra work may affect frame timing.
Therefore **complete execution-event coverage is not established**.

## Python differential instrumentation

`bridge.simulate(..., frame_states=...)` records
modeled main-missile positions and collision events per physics tick.
`shards.run_sample(..., trace_out=...)` records:

- 10 seeded shard initial positions, velocities, fuses;
- frame-by-frame shard and worm positions and velocities;
- individual modeled shard ground-contact and worm collision events;
- main and secondary explosions and their crater radii;
- final modeled terrain at chosen probe coordinates;
- RNG counter immediately after shard spawning.

These optional debug modes do not change normal aiming throughput.

`scripts/physics_oracle.py` compares a **matching pair** of
real-game observation trace and original terrain snapshot. It
distinguishes missing observations from a mismatched result, provides
the first sampled main-projectile positional disagreement where
observable, checks game-versus-model impact and terrain probes,
counts observed and modeled shard objects/events, compares the
last observed target HP and location, and audits the seed/counter.
It never marks a subsystem `engine_verified:true` based on
partial observations.

### Coverage of the requested subsystems

| Subsystem | What oracle compares | Still required for 100% |
| --- | --- | --- |
| Main Fugas trajectory | Actual missile ID, positions, velocity, modeled frame samples | Atomic physics ticks and exact main impact |
| Terrain collision | Original hit-wall/bounce callbacks versus model impact | Every original collision test and unit contact |
| Main explosion/crater | Post-shot `hitTestPoint` probes versus model carved terrain | Complete pixels and exact event ordering |
| Worm motion/knockback | Actual x/y/vx/vy/HP against modeled frames | Intermediate substeps, buffs, unit animations |
| Ten shards | Ten original shard IDs, spawns versus model 10 | Exact spawn order and true fire-time LCG |
| Shard collisions/explosions | Physics event callbacks, model contact/explosion logs | Every substep, fuse and secondary interactions |
| Game RNG | Full sampled seed/counter and modeled 40-tick spawn sequence | Atomic pre-fire RNG and all intervening calls |
| Other events | Observed event strings and source coverage/limits | Instrument all relevant game listeners and side effects |

## Running the comparison on the Mac

Install the patched SWF from a **successful CI artifact for this branch**
in the existing Mac launcher. Update matching Python scripts:

```sh
cd ~/Desktop/bridge
for f in bridge.py drown_solver.py shards.py weapon_analysis.py game_rng.py shot_trace_report.py physics_oracle.py; do
  curl -fL "https://raw.githubusercontent.com/FalseId0ls/my-first-repo/feat/full-physics-oracle-traces/scripts/$f" -o "$f"
done
python3 bridge.py --dump-snapshots --workers 8
```

Then run one **real** Fugas shot after requesting an Aim-menu
analysis and leave the game running for six seconds. The bridge
saves an original `snapshot-*.json` and a matching
`shot-trace-*.json`. It **also automatically runs the differential
checker and saves `physics-diff-*.json`**, if the snapshot ID and
RNG state match; the SWF shows a prominent warning if the game
observations contradict a predicted drowning.

```sh
python3 physics_oracle.py "$(ls -t snapshots/shot-trace-*.json | head -1)" \
  --output latest-physics-diff.json
```

The script automatically finds a `snapshot-*.json` with the same
snapshot ID in the trace's directory. If the game observation is
partial, the report says so. A synthetic test cannot replace real
trace evidence.

## Next steps toward exactness

For each discrepancy, update the Python port **only after** locating
the first mismatching engine observation and comparing it to the
decompiled game method. Add that real observed trace to the regression
suite (with privacy-sensitive data removed). Repeat until verified
shot events and final outcomes match. The 420px capture ROI prevents
claims about trajectories that travel outside the scanned circle.

To claim exactly correct outcomes for future shots, additional
engineering is required: an isolated original-engine world clone
including terrain, actors, physics substeps, event queues, buff state,
timers and atomic fire-time random state. This branch does not
implement or claim that clone. The time limit and the absence of
actual runtime trace files in the uploaded materials prevent
verifying that level of parity now.
