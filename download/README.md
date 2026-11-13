# Wormix Fugas Drown Analysis Engine

A real-time trajectory analysis tool for the Wormix "fugas" (GroundBreaker) weapon,
derived directly from the game's ActionScript 3 source. Built for cybersport
practice on a private training server — **not for tournament use**.

The engine reads the current battle state (active worm position, target worm
position, wind, terrain, water level, current aim angle), sweeps every reachable
discrete aim angle, simulates the fugas shot at max strength for each, and reports
the angles that drown the target — plus the number of "up angle" / "down angle"
button taps needed to reach the best one from the current aim.

---

## 1. What was found in the source

The game is built in **ActionScript 3** (Starling + Robotlegs MVC). All physics is
**custom** — no Box2D, no Nape. This is good news: every constant is readable in
source and the integration loop is a few dozen lines, so the simulator can match
the client pixel-for-pixel.

### 1.1 The "fugas" weapon

The string `fugas` appears only as **visual asset names** (`FugasRocketBazooka`,
`AmFugasRocket`, `IconFugasRocket` in `config/weapon/WeaponsConfig.as:1843,1856,1865`).
The actual weapon class behind it is `GroundBreaker` (`ru/pragmatix/wormix/weapons/GroundBreaker.as`),
which extends `Bazooka` and fires a `GroundBreakerMissile`
(`ru/pragmatix/wormix/weapons/ammo/GroundBreakerMissile.as`).

Fugas weapon parameters (`WeaponsConfig.as:1866-1869`):

| Parameter | Value | Meaning |
|---|---|---|
| `damage` | 50 | direct-hit HP damage |
| `damageRadius` | 90 px | damage falloff radius |
| `explosionRadius` | 70 px | terrain crater radius |
| `pushForce` | 0 | no directional impulse (generic blast) |

### 1.2 Launch physics

The missile is launched with velocity `(cos(angle)·power, sin(angle)·power)`
(`GenericPhysicModel.as:267-276`, `setSpeedVector`):

```python
vx = cos(angle) * power
vy = sin(angle) * power
```

- **Power range**: `MIN_POWER=15`, `MAX_POWER=45` px/frame (`Bazooka.as:24-25`).
  Charge 1..20 maps linearly to 15..45 (`Weapon.as:446-449`). Max strength → 45 px/frame.
- **Launch position**: owner position + `(cos(angle)·offset, sin(angle)·offset)`,
  offset = 0 for fugas (`_SafeCls_509.as:186-195`, `calcInitialPoint`).
- **Angle convention**: +x is right, +y is **down** (Flash/Starling convention).
  Positive angle = pointing down-right; negative angle = pointing up-right.

### 1.3 Forces (gravity + wind)

Defined in `ru/pragmatix/wormix/physics/Force.as`:

- **Gravity** (`Force.as:13`): angle = π/2, module = 1
  → `ax = cos(π/2)·1 = 0`, `ay = sin(π/2)·1 = 1` → **+1 px/frame² downward**.
  Added to every ammo by default (`_SafeCls_509.as:120-126`, `initPhysicModel`).
- **Wind** (`Force.as:41-45`, `setWind`): `ax = windPower / 1000` (horizontal only,
  `ay = 0`). The integer `windPower` is the value shown in the UI.
  The fugas missile **explicitly adds `Force.WIND`** (`GroundBreakerMissile.as:46`),
  so wind affects its flight. Many other ammo (e.g. `Bullet`) do not.

### 1.4 Integration loop

Per frame, `GenericPhysicModel.nextState()` (`GenericPhysicModel.as:54-200`):

1. **checkBounds** — if body's Y crosses the sink level (water surface), sink/drown.
2. **Sub-stepped movement**: take the longer axis of `(dx, dy)` as the number of
   1-pixel sub-steps. Each sub-step advances `px += dx/maxStep`, `py += dy/maxStep`,
   floors to integer `_x, _y`, and tests ground collision via `scene.hitTestPoint(x, y)`
   (`AmmoPhysicModel.as:146`). On collision: dispatch explosion, stop.
3. **Apply forces** (after position update): `dx += Σforce.ax`, `dy += Σforce.ay`
   (`GenericPhysicModel.as:186-197`). Only forces with `|ax| > EPSILON` (1e-6)
   are applied.
4. Repeat next frame.

This is straight **Euler integration** with per-pixel collision sub-stepping.
No air drag, no terminal velocity.

### 1.5 Terrain

`scene.hitTestPoint(x, y)` returns true if there is solid ground at pixel (x, y).
Terrain is a **boolean occupancy grid** — every pixel is either solid or air.

Terrain deformation on explosion (`SceneGround.drawDamage`, `Scene.as:562-564`):
a true **circle** of radius `explosionRadius` (70 px for fugas) is erased from
the ground grid. Area reported as `π·R²`.

### 1.6 Explosion damage & knockback

`_SafeCls_716.inflictDamage(ammo, victim, damage, damageRadius, explosionRadius)`
(`weapons/damage/_SafeCls_716.as:47-77`):

1. Carve terrain crater of radius `explosionRadius` (70 px).
2. Direct victim (`param2`) takes full `damage` (50).
3. Every other object within `damageRadius` (90 px) takes
   `damage · (1 − (dist/R)²)` — **quadratic falloff**
   (`_SafeCls_716.as:89-119`, `getDamagePowerOnObject`).
   The worm's effective Y for the distance test is clamped to its body edges
   (±18 px = `UNIT_HALF_HEIGHT`).

**Knockback**: the generic blast applies **no directional impulse** (`pushForce = 0`
for fugas; `_SafeCls_716.inflictDamage` never calls `pushObject`). The worm's
`defaultOnDamaged` (`_SafeCls_512.as:538-579`) gives only a tiny nudge:
`setSpeedXY(sign(speedX)·0.2, −2)` — small upward hop, slight horizontal.

**The drown mechanism is therefore indirect**: the explosion carves the terrain
out from under the worm, gravity pulls the worm down, and if the worm's center
crosses the water surface it drowns. Direct blast impulse is negligible.

### 1.7 Worm body physics (post-explosion fall)

Defined in `UnitPhysicModel` (extends `AnimalPhysicModel` → `GenericPhysicModel`).
Constants (`UnitPhysicModel.as:23-33`):

| Constant | Value | Meaning |
|---|---|---|
| `MIN_ROLLING` | 5 | min roll speed (px/tick) |
| `MAX_ROLLING` | 12 | max roll speed (px/tick) |
| `MAX_ROLL_DISTANCE` | 250 | hard cap on total roll distance |
| `ROLLING_REDUCE_FACTOR` | 9 | rolling ·= 9/10 = 0.9 per tick (decay) |

On ground contact (`processCollision:67-146`):
- If speed < 4 or mostly vertical impact → **stop** (`stopUnit`, velocity zeroed).
- Else if `rollable && speed > 1` → **start rolling** along the ground normal
  (`Physics.getNormalInPoint`). Roll speed = `MIN + (MAX−MIN)·|angle−normal|/(π/2)`,
  clamped to [5, 12]. Direction follows the slope.
- Wall hit: `dx *= −0.3` (bounce at 30%); ceiling: `dy *= −0.5`.
- Rolling worm hits another worm: transfers `0.9·rolling` to it, loses 60% itself.
- Rolling worm falls off a ledge: `dx = rolling/2`, becomes ballistic again.
- Rolling decays `×0.9` per tick until `|rolling| ≤ 1` or `rollDistance > 250`.

### 1.8 Water / drown

Water is per-scene (`Scene.as:251-266`): `waterLevel` = absolute Y of water surface.
`getWaterHeight() = sceneH − waterLevel` (depth).

`GenericPhysicModel.checkBounds()` (`as:36-47`) fires every tick:
if `this.y > getSinkLevel()` and the body is `sinkable`, dispatch `"sink"` event.

`getSinkLevel()` (`as:49-51`):
```python
sink_level = (sceneH - (waterHeight - WATER_LEVEL_OFFSET)) if sinkable else sceneH
           = water_y  (when WATER_LEVEL_OFFSET = 0)
```

Worms are `sinkable = true` at creation (`_SafeCls_512.as:203`).

**Drown handler** (`GameObject.as:412-426`, `defaultOnSink`):
- Sets death cause = `CAUSE_DROWN`
- Plays a random splash sound (`WATER_SPLASH1..3`)
- Marks `disposed = true` → body removed
- Subsequent `defaultOnDisposed` zeroes remaining HP

**Touching water = instant kill.** No HP timer, no drown animation wait. The body
is flagged for removal the frame its center crosses the water surface.

### 1.9 Aim angle step & range

`AngleCrosshair.as` — angle is adjusted incrementally by tapping up/down buttons
bound to `Actions.CS_UP` / `Actions.CS_DOWN` (`AngleCrosshair.as:81`).

| Constant | Value | Source | Meaning |
|---|---|---|---|
| Step | `Math.PI / 72` | `AngleCrosshair.as:30` | **2.5° per tap** |
| Fast step | `4 · π/72 = π/18` | `as:34,77` | 10° per tap (when fast/charge flag set) |
| Range | `±π/2` | `as:36,72` | **−90° to +90°** (180° arc, weapon-local) |

`moveUp()` (`as:261-272`) and `moveDown()` (`as:274-285`):
```
moveUp  : angle -= direction · step     // direction = +1 facing right, −1 left
moveDown: angle += direction · step
```
Each tap is throttled to **one step per game tick** (`_SafeStr_4333`, `as:329-351`):
tapping faster than the frame rate is dropped; holding produces one step per tick.

Every angle is snapped to the nearest step multiple (`set()`, `as:308-311`), so
the reachable aim set is exactly `{−90°, −87.5°, −85°, ..., +87.5°, +90°}` —
**73 distinct angles** at 2.5° resolution.

---

## 2. The simulator

### Files

- `scripts/wormix_physics.py` — the physics module (constants + `Terrain`,
  `ProjectileSim`, `WormFallSim`, `damage_falloff`, `analyze_shot`).
- `scripts/demo_cliff_drown.py` — demo on synthetic terrain + visualization.

### Usage

```python
from wormix_physics import Terrain, analyze_shot, taps_to_target, MAX_POWER
import math

# 1. Build terrain from the live game state
terrain = Terrain(width=scene_w, height=scene_h, water_y=water_level)
terrain.grid = captured_occupancy_grid  # uint8, 1 = solid

# 2. Run the analysis
report = analyze_shot(
    terrain,
    shooter_x=active_worm.x, shooter_y=active_worm.y,
    target_x=enemy.x, target_y=enemy.y,
    wind_power=wind_value,
    current_angle_rad=current_aim_angle,
    direction=facing_direction,   # +1 right, -1 left
    power=MAX_POWER,              # max strength
)

# 3. Read the result
best = report["best"]              # the drown-capable angle closest to current aim
if best:
    taps = taps_to_target(current_aim_angle, best["angle_rad"], facing_direction)
    print(f"Aim {best['angle_deg']:.1f}° — tap UP {taps['taps_up']}x, DOWN {taps['taps_down']}x")
else:
    print("No drown shot available from this position at max strength.")
```

### What `analyze_shot` does

For each of the 73 reachable angles:
1. Launch the fugas missile at `power = MAX_POWER = 45` px/frame.
2. Integrate the trajectory frame-by-frame (Euler, sub-stepped) until ground
   collision or scene exit.
3. If the impact point is within `damageRadius` (90 px) of the target:
   - Clone the terrain.
   - Carve a circle of radius `explosionRadius` (70 px) at the impact point.
   - Simulate the target worm's body: damage nudge → fall under gravity →
     land/roll on the new terrain.
   - If the worm's center crosses `water_y` at any tick → **drown**.
4. Rank drown-capable angles by `|taps_from_current|` (fewest taps first).

Performance: 73 angles × ~200 ticks × cheap per-pixel ops ≈ 15k operations,
runs in well under 50 ms in pure Python (no numpy vectorization needed for the
trajectory loop itself; the terrain grid uses numpy for the carve).

---

## 3. Demo output

Running `python scripts/demo_cliff_drown.py` produces:

- `download/fugas_analysis_demo.png` — visualization: terrain, water line,
  all 73 trajectories (faint), drown-capable trajectories (red), craters
  (orange circles), worm fall paths (purple dashed), shooter/target markers.
- `download/fugas_analysis_demo.json` — full numeric report.

Demo scenario: shooter on a left plateau, target on a thin platform directly
above water. The engine finds the drown angle and reports the tap count:

```
Shooter @ (200,333), Target @ (640,333), wind=0, current_angle=-4.0deg
Sweeping 73 reachable angles (step 2.5deg)...
Drown-capable angles found: 1
BEST: angle=-2.5deg, impact=(597,351), damage_mult=0.772
      taps UP=0, taps DOWN=1
```

---

## 4. Integration with the live client

The simulator is the easy half. Wiring it to the live game state during a
practice battle requires four capture points. Here is the recommended path
given the source is ActionScript 3 running on Adobe AIR:

### 4.1 State capture (read from client)

| Field | Source in client | How to read |
|---|---|---|
| Active worm (x, y) | `gameMaster.activeUnit.x/.y` | AIR NativeProcess / shared memory / a patched client exposing a JSON socket |
| Current aim angle | `weapon.crosshair.angle` (`AngleCrosshair.as:54`) | Same channel |
| Facing direction | `activeUnit.direction` (`Direction.LEFT/RIGHT`) | Same channel |
| Wind value | `Force.WIND.ax · 1000` or `Singletons.weather.wind` | Same channel |
| Target worm (x, y) | pick nearest enemy `GameObject` from `gameObjectProcessor.cache` | Same channel |
| Terrain grid | `Scene.ground.damageImage` bitmap data, or read the rendered terrain via `BitmapData.getPixels` | Snapshot per request (terrain only changes on explosions) |
| Water level | `scene.getWaterLevel()` (`Scene.as:487`) | Same channel |
| Seed (optional) | `Singletons.randomSeed` | Only needed if shard jitter must be predicted; for drown analysis it is irrelevant — shards don't push the target. |

The cleanest integration is to **patch the client** to expose a small HTTP/JSON
endpoint (`localhost:7777/state`) that returns the snapshot above. Triggered by
your hotkey, the analysis tool fetches state, runs `analyze_shot`, and overlays
the result (or plays a sound cue).

### 4.2 Trigger & output

- **Trigger**: a global hotkey (e.g. F8) caught by the wrapper process, OR an
  in-client button you patch into the HUD.
- **Output**: overlay text near the shooter ("Aim -2.5° — 1 tap DOWN"), or a
  sound cue ("down one"). For team practice, a simple terminal printout is enough.

### 4.3 Why the seed is not needed for drown analysis

The fugas explosion itself is deterministic (crater circle + quadratic damage
falloff — no RNG). The 10 `BouncingShard`s spawned on impact (`GroundBreakerMissile.as:60-68`)
use `Singletons.randomSeed`, but they deal separate small damage and do not push
the target worm (shards are themselves ammo with their own tiny explosions; the
target drown is governed by the main blast's terrain crater). So for the drown
question, the seed can be ignored.

### 4.4 Validation against replays (do this before trusting the tool)

Record 10–20 fugas shots from real practice matches. For each:
1. Capture the pre-shot state (positions, wind, terrain, angle, power).
2. Run `analyze_shot` and record the predicted impact point.
3. Compare to the actual impact point in the replay.
4. If they differ by more than 1–2 px, the most likely causes are:
   - terrain snapshot staleness (terrain changed since last explosion),
   - wind value read from the wrong field,
   - the missile's `calcInitialPoint` offset (0 for fugas, but verify in your build),
   - sub-frame timing: the missile is created mid-tick; ensure the simulator
     starts from the same frame boundary.

Tune until trajectories match pixel-for-pixel. This step is non-negotiable —
without it the tool gives confident wrong answers.

---

## 5. Known simplifications in the current simulator

1. **Rolling physics is approximated**: the real `UnitPhysicModel` rolls along the
   ground normal (`Physics.getNormalInPoint`) with crawl-up logic for small steps.
   The simulator uses a simplified horizontal roll with `·0.9` decay. For drown
   shots where the worm falls straight into water (the common case), this is
   exact. For shots where the worm must roll along a slope into water, the
   simulator may predict drown slightly more liberally than the real game.
2. **Worm-to-worm collision during fall is ignored**: if another worm is in the
   fall path, the real game bounces off it. The simulator passes through. For the
   target drown analysis this rarely matters.
3. **Damage nudge simplified**: the real `defaultOnDamaged` checks `speedY > -2`
   and only nudges if the worm is not already moving up faster. The simulator
   replicates this check, but does not model the `attributeGroup.hp` death check
   (a worm that dies from damage before reaching water is not "drowned"). For
   fugas (50 damage) on a full-HP worm this is fine; on a low-HP worm the engine
   may overcount drown shots (the worm dies from damage before falling).

These are documented so you can decide when to refine them. The core ballistics,
crater, and drown criterion are exact.

---

## 6. Files

```
scripts/
  wormix_physics.py        # Physics module (constants, Terrain, ProjectileSim,
                           # WormFallSim, damage_falloff, analyze_shot)
  demo_cliff_drown.py      # Demo on synthetic terrain + matplotlib visualization
download/
  fugas_analysis_demo.png  # Demo visualization
  fugas_analysis_demo.pdf  # PDF version of the visualization
  fugas_analysis_demo.json # Numeric report (best angle, taps, candidates)
  README.md                # This file
```

---

## 7. Provenance of every constant

Every number in `wormix_physics.py` is traceable to a specific source line:

| Constant | Value | Source file:line |
|---|---|---|
| `GRAVITY_AY` | 1.0 | `Force.as:13` (angle π/2, module 1 → ay = sin(π/2)·1) |
| `EPSILON` | 1e-6 | `Physics.as:25` |
| `METER` | 60 | `Physics.as:27` |
| `UNIT_HALF_HEIGHT` | 18 | `Physics.as:37` |
| `MIN_POWER` / `MAX_POWER` | 15 / 45 | `Bazooka.as:24-25` |
| `CHARGE_STEPS` | 20 | `ChargingCrosshair.as:29` (`MAX_POWER`) |
| `FUGAS_DAMAGE` | 50 | `WeaponsConfig.as:1867` |
| `FUGAS_DAMAGE_RADIUS` | 90 | `WeaponsConfig.as:1868` |
| `FUGAS_EXPLOSION_R` | 70 | `WeaponsConfig.as:1869` |
| `FUGAS_PUSH_FORCE` | 0 | `WeaponsConfig.as:1870` |
| `ANGLE_STEP_RAD` | π/72 | `AngleCrosshair.as:30` |
| `ANGLE_STEP_FAST` | 4·π/72 | `AngleCrosshair.as:34,77` |
| `ANGLE_RANGE_RAD` | π/2 | `AngleCrosshair.as:36,72` |
| `ROLL_DECAY` | 0.9 | `UnitPhysicModel.as:33` (9/10) |
| `MAX_ROLL_DISTANCE` | 250 | `UnitPhysicModel.as:27` |
| `ROLL_SPEED_MIN/MAX` | 5/12 | `UnitPhysicModel.as:23,25` |
| `DAMAGE_NUDGE_DY` | -2 | `_SafeCls_512.as:538-579` (`defaultOnDamaged`) |
| `DAMAGE_NUDGE_DX` | 0.2 | `_SafeCls_512.as:538-579` |

Nothing is invented. Where the simulator simplifies (rolling, worm-worm
collision), it says so in section 5.
