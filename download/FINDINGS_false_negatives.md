# Drown-shot false negatives — root-cause investigation (v5 → v5.2)

**Branch:** `wormix-fugas-patch-v5.1` (investigation + fix; `wormix-fugas-patch-v5` left intact
as the rollback point)
**Scope:** the v5 **Drown shot** button — `scripts/drown_solver.py` (Python bridge side only;
no SWF/APK change is required for the fix).
**Method:** every claim below was verified against the decompiled game p-code in
`download/scripts.zip` (file + behavior), then reproduced with standalone scenarios against
the actual solver code. Reproduction scripts and regression tests are included (see §6).

## 1. Summary

The solver's projectile side (`bridge.simulate`) is a faithful port of
`GenericPhysicModel.nextState` / `AmmoPhysicModel` and is **not** the problem. The false
negatives come from the **post-explosion worm-fall model** in `drown_solver.py`, which was
written from an over-cautious mental model of the worm's body. Three of its assumptions are
wrong versus the real game, and together they suppress nearly every drowning shot on
realistic terrain:

| # | Solver assumed | Game actually does | Impact |
|---|---|---|---|
| 1 | The worm's whole 34×36 body box must stay clear during the fall (`bounds()` + `exposed_clear`) | While falling, only a **9-px-wide triangle under the feet** is sampled (plus a 9-px leading edge while drifting). The body box is never tested. | Dominant false-negative source |
| 2 | The fall is blocked if the body box touches **any other worm** (`overlaps_other`) | Falling units have **no unit-unit collision at all** (`collidesWith = COLLIDES_WITH_GROUND`) | Large |
| 3 | The knockback is unknown, so **five** fall variants (vx ∈ {0, ±0.2} × vy ∈ {−2, 0}) must all be clear | The knockback is **deterministic**: a damaged survivor gets `(+0.2, −2)` (Math2.sign(0) = **+1**); an undamaged worm falls from rest `(0, 0)` | Medium |
| 4 | The fall fails when `x` leaves `[0, width]` | The game disposes only past `x < −width` or `x > 2·width`; a worm drifting past the scene edge still drowns at the water line | Small |
| 5 | Crater radius `floor(r) − 1` | `int(round(r))` (0.1 % of crater area difference) | Negligible |

Secondary (documented, unmodeled) sources that can still hide valid shots: rolling after a
landing (`UnitPhysicModel` roll), the "unstick" self-carve (`customDamage` radius
`UNIT_HALF_HEIGHT + 1` while colliding), armor/buffs reducing blast damage below lethal, and
shard RNG.

## 2. What the game really does (p-code evidence)

All references are to `download/scripts.zip` (`ru/pragmatix/wormix/…`).

### 2.1 The worm's ground footprint while falling is tiny

* `physics/model/GenericPhysicModel.pcode` — `nextState()` moves per substep
  (`int(max(|dx|,|dy|))` substeps of `v/longest`), then calls `hitTestGround(prevX, prevY)`.
* `physics/model/AnimalPhysicModel.pcode` — `hitTestGround` override: when the step delta is
  ≤ 1 px (always true for substeps), a vertical step delegates to `HitTest.gobjUpDown` and a
  horizontal step to `HitTest.gobjLeftRight`; only jumps larger than 1 px use the full
  diamond (`HitTest.gameObject`).
* `physics/HitTest.pcode` — `GOBJ_HALF_WIDTH = 4`, `GOBJ_MIN_HEIGHT = 5`;
  `gobjUpDown(x, y, halfHeight=Physics.UNIT_HALF_HEIGHT=18, …)` samples **9 points**: columns
  `x−4 … x+4` on rows `y+14 … y+18` forming a V under the feet (apex at `(x, y+18)`),
  mirrored above the head (`y−18 … y−14`) while rising. `gobjLeftRight` samples the leading
  edge column `x±4` from row `y−14` to `y+18` plus the top diagonal from `(x, y−18)`.
* `physics/Physics.pcode` — `UNIT_WIDTH = 34`, `UNIT_HEIGHT = 36`, so the body box is 34×36,
  but it is **never sampled during free fall**. A worm fits through any gap wider than 9 px
  and slides past walls/ledges that touch only its shoulders.
* Standing worms are likewise legal with their box corners inside terrain: landing
  (`UnitPhysicModel.processCollision`) only requires the ±4 px **diamond** (`HitTest.unit`)
  to be free and pops the worm up by up to `crawlHeight` (10) px. So the old solver's very
  first check — the whole starting box must be clear after the crater — rejected enemies
  that legally stand in slots, grooves and slopes.

### 2.2 Falling worms do not collide with other worms

* `objects/§_-219§.pcode` — `initPhysicModel`: `physParams.collidesWith =
  PhysParams.COLLIDES_WITH_GROUND` (units never set `COLLIDES_WITH_UNIT`).
* `physics/model/GenericPhysicModel.pcode` — the per-substep unit check runs
  `getHitObjects()`, which is gated by `collidesWithUnit` (false for units). Worms pass
  through each other while falling. (Unit-unit pushing only happens in the rolling/crawl
  paths via `Physics.processEachUnitCollidingUnits`.)

The old `overlaps_other()` gate therefore rejected every shot whose fall path came within
one body width of any other worm — including the very common "enemy team standing together
near water" case, which is precisely the shot a player wants.

### 2.3 The knockback is deterministic

* `objects/§_-219§.pcode` — `defaultOnDamaged`: for a `UnitPhysicModel`, if
  `speedY > −2 + ε` then `setSpeedXY(speedX, −2)`; then if `|speedX| < 0.2 + ε` then
  `setSpeedXY(Math2.sign(speedX) * 0.2, speedY)`.
* `ru/pragmatix/flox/utils/Math2.pcode` — `sign(v) = v < 0 ? −1 : 1`, so
  **`sign(0) = +1`**: a stationary worm always drifts **right** at 0.2 px/tick while popping
  up at −2 px/tick.
* The button only analyzes snapshots where every worm is stationary
  (`bridge.analyze_drown` rejects moving worms, and the AS3 gate requires
  `isSceneStable()`), so the damaged-survivor case is always exactly `(+0.2, −2)` and the
  only-loses-ground case (no `damaged` event ⇒ no `defaultOnDamaged`) is exactly `(0, 0)`.
* The old code required **five** variants — `(0, −2), (±0.2, −2), (±0.2, 0)` — to all be
  clear. Four of them cannot occur for a damaged worm (`vy` is forced to −2 and `vx` is
  never 0), so any fall clear to the right but blocked to the left (a wall on the left of
  the drop, which the ±0.2 drift reaches within ~3 px over a long fall) was falsely
  rejected.

### 2.4 Verified-faithful parts (not causes)

Checked line-by-line against the p-code and left unchanged:

* Launch from the worm center at speed 45 (`calcInitialPoint(angle, 0)`,
  `setSpeedVector`, `Weapon._-U1W` full-charge = `MAX_POWER`).
* Substep movement order, ground test at the new pixel each substep, worm-body test every
  4th substep with `hitTestObject` (`|int(dx)| < width/2`, `|int(dy)| < height/2`),
  forces applied **after** movement (`GRAVITY.ay = 1`, `WIND.ax = windPower/1000`).
* Explosion at the ammo's current pixel; crater = circle `int(round(explosionRadius))` on
  the destructible layer only (`§_-Z1C§.drawGroundDamage` → `SceneGround.drawDamage` with
  `DAMAGE_IMAGE_RADIUS_REVERT = 0.02` scaling — a circle of the passed radius).
* Damage falloff `damage · (1 − d²/damageRadius²)` with the `UNIT_HALF_HEIGHT = 18`
  vertical band (`getDamagePowerOnObject`).
* Drowning when the unit's **center** passes the water line
  (`checkBounds` → `getSinkLevel()` = `sceneH − getWaterHeight()` = `Scene.getWaterLevel()`).
* Angle grid: taps are `current ± n·angleStep` clamped to the crosshair bounds; left-facing
  angles live in `[π/2, 3π/2]` (`AngleCrosshair.moveUp/moveDown/setAngle`).

## 3. Reproduced false negatives (before the fix)

Scenarios are fully valid game states (worms stand per the diamond rule, center ≈ surface − 19).
Each was confirmed to drown under a game-faithful simulator using the rules in §2, while the
v5 solver answered `none` for **every** angle:

| Scenario | Game | v5 solver |
|---|---|---|
| A. Enemy falls down a 17-px slot between permanent walls | drowns | `none` (initial box check) |
| B. Permanent ledge 10 px beside the drop line | drowns | `none` (box clips ledge mid-fall) |
| C. Second enemy worm standing 20 px from the fall path | drowns (no unit collision) | `none` (`overlaps_other`) |
| D. Control: identical to B with the ledge 35 px away | drowns | `predicted` |

The geometry behind A–C is exactly what real Wormix maps look like (islands, caves, pillar
shoulders, worms clustered near water), which matches the reported symptom: the button
essentially never finds a shot except on wide-open platforms.

## 4. The fix (this branch)

`scripts/drown_solver.py` was rewritten to use the game's own footprint:

* `foot_points(x, y, up)` / `side_points(x, y, left)` port `HitTest.gobjUpDown` /
  `HitTest.gobjLeftRight` exactly (9-point feet V, 9-px leading edge).
* `clear_fall()` now tests, per substep, only those sample points against the carved
  terrain; vertical and horizontal steps run their respective sample set; the fall ignores
  all other worms; world exit only past `x < −width`, `x > 2·width`, `y < −1.2·height`;
  drowning at `y > water_y` (center), as in `checkBounds`.
* The starting-box and worm-overlap gates are gone — standing validity is guaranteed by the
  snapshot itself (the game put the worm there).
* `knockback()` picks the deterministic post-blast velocity: `(+0.2, −2)` when the target
  takes non-lethal damage, `(0, 0)` when it only loses ground. The five-way nudge fan-out
  is removed.
* The ally gate keeps its purpose (never suggest a shot that drowns your own worm) but now
  uses the same game-faithful fall, and skips allies that die to the blast.
* Crater conservatism (`floor(r) − 1` ring) is kept deliberately — it is sound and worth
  0.1 % of crater area.

**No SWF/APK change is needed** — the v2 snapshot/reply schema is untouched; the client
rendering, angle math and diagnostics are unaffected. Deploy by replacing
`scripts/drown_solver.py` (and `tests/`) in the v5 bundle; `download/wormix-fugas-patch-v5.zip`
on this branch was regenerated with the fixed files.

## 5. Remaining known limitations (can still hide valid shots)

* Rolling after a non-clear landing (`UnitPhysicModel.nextState` / `nextRollPos`,
  `ROLLING_REDUCE_FACTOR = 9/10`, `MAX_ROLL_DISTANCE = 250`) — a worm that lands on a slope
  and rolls into water is not predicted.
* The "unstick" self-carve (`customDamage` with radius `UNIT_HALF_HEIGHT + 1` when the
  diamond collides) can let a worm dig through thin remaining floors — not modeled.
* Armor/dodge/buffs (`adjustDamage`) can reduce blast damage below the solver's estimate,
  making an "expected lethal" hit actually survivable.
* GroundBreaker shards (10, RNG spread/damage) are not modeled.
* A ceiling hit during the −2 pop rejects the fall, while the game bounces the worm off the
  ceiling and it may still fall through; rare (needs ≤ 3 px headroom above a clear drop).
* The blast destabilization radius (`isGobjInRadius` with `explosionRadius + clip.width`)
  is wider than the crater; destabilized-but-supported worms merely settle in the game and
  are correctly not predicted, but the exact settle jiggle is not simulated.

## 6. Evidence in this repository

* `tests/test_drown.py` — four new regression tests
  (`test_narrow_slot_fall_survives_walls_beside_the_body`,
  `test_ledge_beside_the_drop_line_survives`,
  `test_enemy_worm_in_the_fall_path_does_not_block`,
  `test_fall_survives_past_the_scene_edge`) plus the reworked ally test. All 34 tests pass:
  `python3 -m unittest discover -s tests`.
* `scripts/drown_solver.py` — the fixed fall model with per-rule p-code references in the
  module docstring.
* The before/after scenario table in §3 was produced with the solver code itself
  (pre-fix checkout vs this branch) using `tests/test_bridge.py` helpers.

<<<<<<< HEAD

# Part 2 — the "enemy at the very brink of water" false negatives (v5.2)

**Report:** after the v5.1 fix the button still answers *no shot* for enemies standing
right at the water's edge, and the shots clearly work in the game. Question raised:
*did the script consider the shards that appear after the explosion of the GroundBreaker
("fugas") main warhead?*

**Answer to the shard question: no.** v5.1 modeled only the main warhead; its reply even
said so (`limitations: "...No rolling, shards..."`). The decompiled game spawns **ten
`BouncingShard`s on every GroundBreaker explosion**, and this investigation found two
further outright bugs on top. All three findings below suppress drowning shots; the first
one alone explains the reported brink-of-water cases.

## 7. New findings vs the decompiled game (p-code evidence)

All references: `download/scripts.zip` plus the FFDec ActionScript export referenced from
the v1 branch commit (`upload/extracted_newest/Newest/scripts`).

### 7.1 BUG — the missile does not sink at the water line; it explodes underwater

`bridge.simulate` killed the trajectory the moment `y > water_y` ("ammo falls into water →
dud"). The game does not:

* `physics/model/PhysParams.pcode` — `_sinkable:Boolean = false` is the **default**.
* `objects/§_-219§.pcode` (the worm) — `initPhysicModel` sets `physParams.sinkable = true`
  explicitly, and **nothing** in `§_-SU§` (ammo base), `GroundBreakerMissile.pcode` or
  `weapons/ammo/BouncingShard.pcode` ever sets it. Zero `sinkable` hits in those files.
* `physics/model/GenericPhysicModel.pcode` — `getSinkLevel()` returns
  `sinkable ? sceneH - getWaterHeight() : scene.sceneH`, and `checkBounds()` disposes an
  object only past that level. For ammo the sink level is therefore the **scene bottom**,
  not the water line. Water has no drag and no collision surface.

So a GroundBreaker missile aimed at the water beside a shore enemy **flies through the
water and explodes on the underwater slope** (islands extend below the water line in the
destructible layer). That is the most natural "enemy at the very brink" shot — shoot the
water at their feet — and v5.1 never even considered it, because the trajectory was
discarded at the splash. The underwater crater carves the shore from below and the blast
pops the enemy in; `getDamagePowerOnObject` has no water attenuation.

### 7.2 MISSING FEATURE — the ten shards (the reported suspicion, confirmed)

`GroundBreakerMissile.pcode` static `SHARDS_COUNT = 10`; the explosion listener (decompiled
AS export, `weapons/ammo/GroundBreakerMissile.as`) spawns the shards **before** the warhead's
own `inflictDamage`, then explodes:

```
shardAngle = PI + getNumInRange(angle - PI/4, angle + PI/4)      // angle = current flight direction
spawn      = impact + 10 px along shardAngle                     // AS3 int() truncation
velocity   = -PI/2 + shardAngle * (i even ? +1 : -1)
speed      = getIntInRange(9, 20)                                // integers 9..20
fuse       = 40 + 6*i  scene frames                              // 40, 46, ..., 94
```

Two non-obvious details, both replicated in `scripts/shards.py`:

* `flox/utils/_-W1P§.pcode getNumInRange(lo, hi)` is `lo + (hi - lo + 1) * random()` — the
  `+1` span quirk makes the real spread **π/2 + 1 radians (≈147.3°)**, not the ±45° the call
  suggests.
* The shards are already on the object list when the warhead's `inflictDamage` runs, so the
  main blast **pops every shard radially away from the impact** with
  `max(2, damage/4) ≈ 12.35` px/tick (`GameObject.defaultOnDamaged` +
  `BouncingShard.defaultOnDamaged`, which also lifts them to speedY = −3). The shards
  therefore burst backwards over the terrain the shot came from — most land **100–250 px
  behind the impact point**, far outside the main crater.

Each shard then flies with `GrenadePhysicModel(bounceCoeff = 0.5, lifeTime = 0)`: a 5×5 px
ground box per substep, bounce with speed halved and reflected away from the hit side, rest
when `|dx| < 0.2, speed < 3` and hitting the ground below, gravity only (no wind), **no unit
collision**. Like the missile, shards are **not sinkable**: they keep moving underwater and
explode at their fuse frame wherever they are — including underwater beside the shore. The
explosion is `inflictDamage(null, 10, 75, 55)`: a **55 px crater** plus 10 damage inside a
**75 px falloff radius**. Every damaged unit takes the §_-219§ knockback pop
(`speedY → −2`, `speedX → Math2.sign(speedX)·0.2`), which re-launches standing worms whose
footing the blast carved; every damaged shard is popped away again (chain reaction).

Effect: around every real GroundBreaker impact the game destroys a *much* wider area than
the main 70 px crater — ten 55 px craters scattered over the surrounding terrain — and
keeps popping the enemy while the ground under them is progressively shredded. Near water
this routinely converts "enemy lands on the crater floor" into "enemy drops through into
the water". v5.1 modeled none of it.

### 7.3 BUG — wall and ledge contacts do not end a fall

`drown_solver.clear_fall` v5.1 returned *not drowning* as soon as the 9-px feet triangle
or the 9-px leading edge touched anything. The game
(`physics/model/UnitPhysicModel.pcode processCollision`, param1 == null) is different:

* Ground below inside the ±4 px diamond (`HitTest.unit`) → the worm lands: it pops up to
  9 px (`crawlHeight = 10`, success only when the free spot is found below 10) and
  `stopUnit()`. **Only this ends the fall.**
* Anything else — a wall beside the drop, a ledge the leading edge clips, a ceiling hit
  during the −2 pop → the worm **bounces**: `dy *= −0.5`, position restored, `dx *= −0.3`,
  drop one more row when the feet below are free, and the fall **continues**. (v5.1's
  own §5 even mentions the ceiling case as unmodeled; it was in fact the generic rule.)

Enemies sliding down a cliff face or under an overhang into water were falsely rejected.

### 7.4 Correction to the v5.1 write-up

The v5.1 docstring cited `§_-b1k§.defaultOnGroundDamaged` for the "worm only loses ground →
falls from rest" rule. `§_-b1k§` is the **grave** class (`objects/§_-b1k§.pcode` —
"graves", zombie slot); the destabilization listener registered there belongs to grave
objects, not worms. The real mechanism is simpler and is now documented: the damage radius
is always larger than the crater radius (90 > 70 for the warhead, 75 > 55 for shards), so
**any worm whose footing a crater removes is inside the damage circle** and takes the
knockback pop instead of a from-rest fall. The (0, 0) from-rest branch in
`knockback()` stays (it is conservative), but the docstring no longer misattributes it.

## 8. The fix (v5.2, Python side only — same deploy model as v5.1)

* `scripts/bridge.py`
  * `simulate` no longer disposes the ammo at the water line; it disposes only past the
    scene bottom / side bounds, exactly like `checkBounds` for non-sinkable objects. An
    underwater impact now produces a normal `Impact` (the game-faithful underwater
    explosion).
  * `Impact` carries `vx/vy` (the current tick velocity at the hit) because the shard
    spread uses the missile's flight direction at the explosion.
* `scripts/drown_solver.py`
  * `clear_fall` now runs the real `UnitPhysicModel.processCollision` per contact
    (`worm_collide`): landing with ground inside the diamond below pops up ≤ 9 px and ends
    the fall; every other contact bounces (`dy *= −0.5`, `dx *= −0.3`, keep falling).
    `HitTest.unit`/`gameObject` (the ±4 px diamond) is ported in `diamond_solid`.
  * `analyze_drown` keeps the deterministic v5.1 tier unchanged (now with the two fixes),
    and adds a **second tier**: impacts whose blast a valid enemy target can reach
    (failed deterministic fall, or within shard reach but beyond the damage band) are
    handed to the shard Monte Carlo.
* `scripts/shards.py` (new) — the shard tier, a full port of the post-explosion world:
  * exact listener port: 10 shards, spawn offsets via AS3 `int()` truncation, the
    `getNumInRange` span quirk, `getIntInRange(9, 20)` speeds, fuses 40+6i;
  * the warhead's `inflictDamage` pops the fresh shards radially (they burst backwards);
  * `GrenadePhysicModel` flight: substep movement, 5×5 ground box, 0.5 bounces, rest
    condition, gravity, underwater flight, disposal at the scene edges (dud);
  * shard explosions carve `floor(55)−1` and damage 10/75 with the unit y-band falloff;
    damaged worms get the §_-219§ pop; damaged shards get the radial push + `speedY = −3`
    chain pop; `MathUtil.toPhysPrecision` (7 decimals) is replicated;
  * frame order per `GameObjectProcessor.onEnterFrame`: all physics first (worms before
    ammo, as registered), then the scene `FRAME` event decrements fuses — explosions
    affect the next frame;
  * the worm side uses the same `foot_points`/`side_points`/`worm_collide` as the
    deterministic tier, so both tiers cannot drift apart;
  * shards are RNG, so results are honest **probabilities**: seeded sequential Monte Carlo
    (min 16, max 48 samples, early accept/reject), reported only when the enemy drowns in
    ≥ 50% of samples and allies drown in ≤ 25%. Deterministic shots are still reported
    exactly as before.
* **Reply schema is unchanged** for the AS3 client: shard-assisted shots use the same
  `status: "predicted"` (the mod renders them like any prediction) and add the optional
  fields `shard_assisted`, `drown_probability`, `ally_drown_probability`, `shard_samples`,
  `shard_count`. A shard-assisted shot is a probability, not a guarantee — retrying the
  same shot can change the outcome; the message and `limitations` fields say so.
* Timing: the deterministic tier stays at ~0.1 s; the shard tier runs only when no
  deterministic shot exists and takes ≲ 5 s worst case (4 candidate impacts × ≤ 48
  samples with early exits) — well inside the mod's 15 s bridge timeout.

## 9. Evidence in this repository (v5.2)

`tests/test_shards.py` — 13 new tests; 47 in total, all passing:

    python3 -m unittest discover -s tests

| Test | Locks down |
|---|---|
| `test_simulate_continues_below_the_water_line` | underwater flight (pre-fix: `None`) |
| `test_brink_enemy_drowns_from_an_underwater_impact` | the reported case: an enemy at the brink drowned by an underwater impact; v5.1 answered `none` for every angle |
| `test_landing_with_ground_below_stops_the_fall` / `test_side_contact_bounces_and_keeps_falling` | `processCollision` port (worm_collide) |
| `test_fall_bounces_off_a_ledge_and_drowns` | the ledge false negative (pre-fix: `none`) |
| `test_worm_lands_on_a_dry_crater_floor` / `test_falls_through_when_the_carve_reaches_water` | landing vs breakthrough semantics |
| `test_shard_keeps_flying_underwater`, `test_shard_bounces_on_ground`, `test_spawn_matches_the_game_listener` | shard physics ports |
| `test_shard_assisted_shot_is_reported_with_probability` | the second tier fires where v5.1 said `none` and reports `shard_assisted` + probability |
| `test_shard_shot_that_risks_an_ally_is_rejected` | ally gate under Monte Carlo |
| `test_no_shard_suggestion_when_the_floor_is_permanent` | no false positives on uncarvable ground |

## 10. Remaining known limitations (unchanged unless noted)

* Rolling after a non-clear landing and the unstick self-carve remain unmodeled (both end
  the fall conservatively); armor/buffs/dodge still shift real damage; the destabilize
  band beyond the damage circle still only settles, as in the game.
* Shard-assisted results are probabilities from the game's own shard code; the exact RNG
  of a battle round is unknown to the bridge, so the same shot can fail on an unlucky
  draw — the reply states the estimated drown rate.
* The second tier samples the best ≤ 4 candidate impacts ranked by distance to the
  target; impacts farther than 250 px from every enemy cannot be shard-assisted in
  practice (the back-spray lands within ~100–250 px of the impact).
>>>>>>> origin/wormix-fugas-patch-v5.1

## 11. Third investigation round (v5.3): frozen targets, the unstick carve and the exact explosion closure

The v5.2 fall model was verified against the class-level p-code, but three
game behaviours live in places the p-code dump does not show (anonymous
closures) or that the first pass misread. All three were recovered by parsing
the patched SWF's ABC directly (the explosion closure is method 25777 in the
patched ABC, hoisted from `newfunction` in GroundBreakerMissile's constructor)
and re-reading the unit classes.

### 11.1 The GroundBreaker fires a 10-shard cluster that the solver ignored

`GroundBreakerMissile`'s collision closure (recovered in full):

```actionscript
for (i = 0; i < SHARDS_COUNT.value; i++) {          // 10
    theta = PI + seed.getNumInRange(angle - PI/4, angle + PI/4);   // missile arrival angle
    new BouncingShard(owner, x + cos(theta)*10, y + sin(theta)*10,
                      -PI/2 + theta * (i%2==0 ? 1 : -1),
                      seed.getIntInRange(9, 20),      // speed
                      40 + 6*i);                      // fuse frames
}
inflictDamage(other, damage, damageRadius, explosionRadius);   // the main blast
```

`BouncingShard` (damage **10**, damageRadius **75**, crater **55**,
bounceCoeff 0.5) flies with gravity, bounces off terrain, ignores worms
(GrenadePhysicModel.processCollision does nothing for non-null others), and
explodes where its fuse runs out with the same knockback rules as the main
blast. So every Fugas shot is a cluster of 11 explosions - and the v5.1
solver modelled exactly one of them. Any drown that only a bomblet achieves
(enemy behind cover, out of main-blast reach, low-HP enemy the 50-damage main
blast would kill but the 10-damage shard does not) was reported as `none`.

v5.3 keeps the shard tier and adds: when no deterministic shot exists, the
solver samples the shard fan (3 theta x 2 speed extremes per shard, 10
shards) per angle, simulates the bouncing flights over the carved terrain,
and reports shots where a bomblet can blast the target into the water - with
an explicit RNG warning in the message. The pass is time-boxed to 9 s so the
bridge always answers inside the mod's 15 s timeout (measured worst case
9.8 s, mean 1.5 s over random island maps).

### 11.2 Frozen enemies never receive the knockback

`IMMOBILITY` (`objects/buffs/debuff/_-W19`) registers a damage listener at
priority -10 - after the unit's own `defaultOnDamaged` - and calls
`unit.setSpeedXY(0, 0)` unless 200 damage has accumulated, the source is a
Drill, or it is FIRE damage. GroundBreaker (50) and its shards (10) never
thaw a frozen worm, so a frozen enemy gets **no** (+0.2, -2) knockback: it
falls from rest, and only when the crater actually removes its footing.
The v5.1 solver assumed the knockback for every survivor, which mispredicts
both ways for frozen targets. The snapshot schema now accepts an optional
per-worm `frozen` flag (v5.3) (the AS3 one-liner is in section 9); with it the
solver uses the rest fall for that worm.

### 11.3 The fall's landing branches were missing

`UnitPhysicModel.processCollision` does not simply stop at the first ground
contact:

* a blocked landing diamond carves a **radius-19 hole**
  (`_-Z1C.customDamage(null, x, y, ..., UNIT_HALF_HEIGHT+1, false)`) and the
  fall continues through it - falls the v5.1 solver called blocked often dig
  through;
* a rising contact (the -2 pop-up under a ceiling) **bounces**
  (`dy *= -0.5`) and the fall continues;
* the stopped branch restores the pre-collision x, damps `dx *= -0.3`, and
  continues one pixel lower when nothing supports the restored position;
* a genuine landing pops the worm up to crawlHeight (10) until the
  `HitTest.gameObject` diamond (columns x-4..x+4, rows y-18+|i|..y+18-|i|)
  is free - that is a stand, not a drown.

Rolling, conversely, is unreachable for this weapon: a roll start needs
landing speed >= 4 **and** |dx/dy| >= 0.1, and the (+0.2, -2) knockback and
all rest falls fail at least one of the two at every fall duration.

v5.3 ports the unstick carve into the v5.2 landing machine (`worm_collide`).

### 11.4 The target-reach gate used the wrong radius

v5.1 skipped targets farther than `explosionRadius + 18` = 88 px from the
impact even though damage reaches `damageRadius` (+18 vertical band) = 108
px and destabilization reaches `explosionRadius + clip.width` ~ 110 px. The
gate is gone: reach is now decided by the damage falloff itself
(`post_blast_state`), with a generous destabilization reach whose only
effect is *attempting* a rest fall that immediately re-stands on intact
ground.

### 11.5 Result

On 60 random island maps the v5.1 solver predicts 7 drowning shots; v5.3
predicts 25 - every previously-found shot plus the shard/frozen/landing
cases. All 54 repository tests pass, including regressions for the frozen rest
fall, the unstick carve, the ceiling bounce, the crawl-up stand, underwater
impacts and the shard spray.

## 12. How the target is chosen (and frozen behaviour in the UI)

The AS3 mod snapshots **every** unit of `master.getAllUnits()` (enemy =
membership in `master.getEnemies(activeUnit)`) and the solver evaluates each
enemy worm per candidate angle - stationary, above water, surviving the
blast, with a drowning fall - preferring fewest taps, then lowest HP, then
lower angle. A frozen *shooter* never gets that far: `readState` requires an
active crosshair, and frozen worms cannot open the weapon UI, so no snapshot
is sent. Frozen *enemies* are analysed but need the `frozen` flag (9) to be
modelled correctly.

## 13. Optional AS3 addition to report frozen enemies (v5 mod)

```actionscript
// mod/v5/FugasAimMod.as, inside describeUnit():
return {id:String(unit.getId()), x:Number(unit.x), y:Number(unit.y),
    width:Number(unit.width), height:Number(unit.height), hp:Number(unit.hp),
    speed_x:Number(unit.speedX), speed_y:Number(unit.speedY), enemy:enemy,
    frozen: Boolean(unit.buffs) && unit.buffs.hasBuff("IMMOBILITY")};
```

The bridge passes unknown worm fields through, and the solver reads `frozen`
when present. Without the flag nothing breaks - the worm is simply treated
as unfrozen.
=======
