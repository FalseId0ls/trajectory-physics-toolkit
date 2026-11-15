# Siege Destroyer original-game shot trace and physics differential

The updated SWF reuses the Ground Breaker shot telemetry for Mortar
(MortarMissile and Shard both live in
`ru.pragmatix.wormix.weapons.ammo`). It does **not** alter weapon physics,
the game RNG, or how a shot fires.

For a successful aim-analysis response, the client starts a frame
observation when the recommendation is displayed. It detects the shot
using the crosshair/unstable-physics transition and continues sampling
for six seconds after the trigger. Up to 540 rolling frames are retained
to preserve pre-fire motion and exact first-seen projectile velocities.
It collects the original AIR live object's:

- qualified ammo class, unique object ID, x/y, vx/vy, stable flag;
- physics bounce/hit-wall/stop-moving event and true event coordinates;
- captured RNG state at each frame and physics event;
- all visible worms' positions, speed and HP;
- engine damage event power, victim, attacker, source qualified class,
  source object ID and source/victim coordinates when accessible;
- sparse original-game terrain hitTestPoint probes around the aim impact
  and selected target.

The SWF sends a version-2 `shot_trace` message to the bridge on port
51337. The bridge saves `shot-trace-*.json`, finds the matching
`snapshot-*.json` using **both snapshot ID and RNG state**, and calls
`physics_oracle.compare()`. For Mortar the new `mortar_oracle` writes
`physics-diff-*.json`. Ground Breaker's existing independent eight-part
physics oracle is unchanged.

The Mortar differential includes:

- original observed target HP loss vs the model's reproducible
  eight-RNG-scenario mean, range and snapshot-seed damage;
- live main MortarMissile positions and partial movement comparison;
- count and initial observed states of the five clever Shards;
- damage event powers/source categories, scene physics events,
  target displacement, and RNG drift;
- clear `NOT_VERIFIED` physics status regardless of how closely
  samples agree.

The SWF also displays the observed target HP loss and modeled mean after
the bridge acknowledges a saved Mortar differential. It never labels
sampled positions or a seeded replay as 100% engine verification.

## Installation

Install the SWF artifact from the latest passing build. Stop the
running Mac bridge, then update these Python files in
`/Users/bohdank/Desktop/bridge` from the **same pinned commit**:

```bash
for f in bridge.py physics_oracle.py mortar_oracle.py; do
  curl -fL "https://raw.githubusercontent.com/FalseId0ls/my-first-repo/feat/deterministic-physics-end-to-end/scripts/$f" \
    -o "$f" || exit 1
done
python3 bridge.py --dump-snapshots --workers 8
```

`bridge.py` and `physics_oracle.py` from older builds will save raw
traces but will not generate Mortar differentials. Missing
`mortar_oracle.py` is also a supported fallback: the bridge logs
an oracle warning but still saves the raw trace.

After selecting Siege Destroyer and an opponent, get a recommendation
then fire one shot. The bridge should log **saved post-shot trace** and
**Mortar game-vs-model**, and save the three matched JSON artifacts.
Submit all three if more physics analysis is needed.

## Evidence boundaries

- Capturing the game at ENTER_FRAME resolution cannot atomically lock
  the exact RNG state when the weapon fires.
- Individual Shards and even missiles may be created and destroyed
  between samples. A partial sample is not proof of absent fragments.
- A 420-pixel terrain scan cannot determine unknown terrain outside its
  sampled circle.
- Difference between two turn snapshots can reveal observed HP change
  and displacement; it does not independently prove which projectile
  caused every change.
- No live Siege Destroyer shot has been measured yet using this revised
  trace format. Python unit tests and SWF compilation cannot substitute
  for original-game validation.
