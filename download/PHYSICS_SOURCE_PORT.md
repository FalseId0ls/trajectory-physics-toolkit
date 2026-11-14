# Wormix source-first physics port — method-level status

## What was inspected

The user-supplied `scripts(2).zip` contains **4,105 ZIP entries**. Its
`scripts/ru/pragmatix/wormix/physics/` subtree has **17 .pcode files**
with **179 named methods, getters, setters and constructors**.
That count includes supporting physics classes which are not needed by
Fugas (e.g. rope, animals and cats). Five additional
`newfunction <method-id>` references occur in that subtree without
their anonymous-function bodies being embedded at the call site.
`GroundBreakerMissile.pcode` also references `newfunction 30010`
and `BouncingShard.pcode` references `newfunction 33361`.
Those closure bodies must be recovered from the original SWF's ABC
method table before a full dependency-complete engine port is possible.

The user-supplied `scripts(2).zip` and previous `scripts.zip`
are byte-for-byte identical. The new information in this turn came
from the **two real shot traces**, not changes to the pcode.

Generate the complete per-function checklist from the uploaded file:

```sh
python3 physics_source_inventory.py '/path/to/scripts(2).zip' \
    --output physics-methods.json
```

The JSON lists every named function/constructor, decompiled source
SHA, anonymous closure references and an explicit **UNVERIFIED**
status. It makes completion measurable instead of saying "physics
ported" when only some formulas were copied.

## Observed game errors: fixed, source-grounded

Both uploaded `physics-diff` reports say:

```
ReferenceError: Error #1069:
Property getAllObjects not found on
ru.pragmatix.wormix.objects._-O1n
```

The original pcode shows `Scene.gameObjectProcessor` has type
`_-O1n`, and `_-O1n.cache` has type `_-Za`, which exposes
`getAllObjects()`. The old observer called the method on
the **wrong object**. It consequently captured no Fugas missiles,
no bouncing shards, and no real bounce/hit-wall events.

The patched SWF now calls:

```actionscript
shown.state.scene.gameObjectProcessor.cache.getAllObjects()
```

This is source-verified API correction; live observation of the
corrected call is **pending**. It cannot retroactively restore
missile traces from the two old files.

## Real game ground truth from two supplied shots

| Field | Shot 2 | Shot 3 |
| --- | --- | --- |
| Predicted impact | (903, 1164) | (807, 1189) |
| Enemy initial x,y | (883, 1185) | (835, 1173) |
| First observed HP loss | 494 to 460 (-34) | 540 to 527 (-13) |
| First horizontal kick | -3.8231201 | -2.006311 |
| Later HP | target absent (cause unknown) | 525 at (819,1171), above water |
| Seeded predictor drowning | unavailable/older status | **yes (false positive)** |
| Observed RNG counter at blast | 6 to 46 | 8 to 48 |

Shot 3 has a particularly useful disagreement: the modeled
impact x=807 was **left** of the target x=835, yet the first observed
horizontal knockback was to the **left**, not right. This contradicts
the simplest isolated radial main-blast interpretation. It
**doesn't prove** whether the actual impact was elsewhere, a
secondary shard was responsible, or an unmodeled unit event changed
the force. We need the repaired projectile tracer to decide.

Ground truth excerpts from these user traces are retained in
`tests/fixtures/real_fugas_shot_{2,3}_excerpt.json`, with tests
that preserve the confirmed false positive and avoid assuming that
a missing worm necessarily drowned. The original whole-map terrain
snapshots were not supplied, so complete deterministic replay
of either shot is currently impossible.

## Functions newly corrected or translated from original opcodes

`scripts/physics_engine_core.py`:

1. **`GrenadePhysicModel.hitTestGround`:** literal 5×5 *perimeter*
   collision test, compared exhaustively over many interior
   positions to the existing fast bitset implementation.
2. **`GrenadePhysicModel.processCollision` (terrain branch):**
   correctly combines TOP minus BOTTOM and LEFT minus RIGHT
   contact directions **before** changing the velocity.
   Opposite faces cancel. The previous Python code reflected in
   sequence and got this case wrong. Integrated into actual
   `shards.step_shard`.
3. **`GenericPhysicModel.setSpeedVector`:** uses
   `MathUtil.toPhysPrecision(angle)`, with AVM2 Math.round
   to 1e-7, **before** calculating cos/sin. Integrated into
   actual `bridge.simulate`.
4. **`GenericPhysicModel.nextState` scalar step count:**
   explicitly models AVM2 `int(max(abs(dx),abs(dy)))`, with
   `ToInt32` tests (other nextState behavior is not fully ported).
5. **`Force.setWind` scalar calculation:**
   confirms `WIND.ax = wind_power / 1000`.

Tests check exact source-opcode expectations. They are
**source-based unit tests**, not proof of all real game events.

## Additional opcode ports: movement and ammo collisions

Since the initial source-port commit, the following control-flow ports
have been added:

6. **`GenericPhysicModel.nextState`:** `avm2_generic_motion.py`
   now implements the source's per-frame movement loop, including
   AVM2-truncated substep count, unrounded divisor, ordered
   ground-versus-unit collision queries (objects only every fourth
   substep), stop/dispose checks, one collision callback per substep,
   cancellation and application of physics forces **after** movement.
   The exact `Physics.EPSILON = 1e-6` threshold comes directly from
   `Physics.pcode`. **The live Scene event callbacks and caches
   remain injected, not cloned.** This control-flow implementation is
   integrated into the production Fugas main-missile `bridge.simulate`,
   replacing its hand-written duplicate stepping loop.
7. **`AmmoPhysicModel.nextState` hit preparation:** new
   `avm2_ammo_motion.py` implements the original per-frame ignored
   unit lifetime and the source's swept collision candidate rectangle
   (with 17px horizontal and 18px vertical enlargement and AVM2
   `int` endpoint conversions). It is integrated into the production
   Fugas main-missile collision callbacks. Ammo-versus-ammo and
   ammo-versus-other interaction branches still depend on the game's
   actual object cache and are not implemented.
8. **`UnitPhysicModel.nextState` outer rolling/crawling scheduler:**
   new `avm2_unit_motion.py` models the original frame-level switch
   between rolling, walking/crawling, and the inherited
   `AnimalPhysicModel.nextState`. It includes rolling*0.9 with
   AVM2 truncation, 250px roll-distance cutoff, signed walk-energy
   accumulation and source-ordered bounds checking. **Geometric
   nextRollPos, nextCrawlPos, HitTest and terrain interactions are
   injected callbacks** that remain to be ported. This module is
   independently regression-tested but is *not yet used* in the
   live worm fall solver; adding unvalidated geometry there would
   produce another false claim of exactness.

All three additions use explicit callback boundaries at the places
where original mutable AIR state is needed. They are **not** substitutes
for complete scene, unit, damage and event systems. Synthetic
opcode-level tests verify control flow only, not real shot parity.

## Pass II: source-ported Force, PhysParams, and Physics queries

This phase adds full source-defined scalar and callable behavior for
55 named methods/accessors/constructors, counting methods only when
their pcode-defined behavior is translated and source-derived Python
tests exist. The complete original AIR game has **not** been replayed
or exhaustively verified.

- `scripts/avm2_forces.py` — `Force` and `ComponentForce`
  constructors and property setters; original FORCE_CHANGED notification
  order; repeated clamping events; and wind power state.
- `scripts/avm2_phys_params.py` — collision-type masks, movement
  precision setters, force table, ground-shift compensation, sinkable,
  disposed and epsilon speed logic.
- `scripts/avm2_generic_motion.py` — positional and velocity
  assignments now invoke the actual `MathUtil.toPhysPrecision`
  rounding to 1e−7 on **each substep and force update** rather than
  only when the missile is launched. The bridge's main Fugas
  trajectory already uses this shared model.
- `scripts/avm2_physics_queries.py` — seven spatial queries from
  `Physics.pcode`, including object-extent-aware broadphase,
  inclusive radius test, strict rectangle bounds, optional unit
  vertical-edge clamp and ground-shift tests.
- `scripts/avm2_ammo_motion.py` — the live Fugas collision
  candidate selector now applies the game's
  `Physics.getGameObjectsInZone` body-overlap test, replacing an
  incorrect center-only inclusion test.
- `scripts/physics_source_inventory.py` — corrected nested QName
  parsing to identify private methods by their **actual names**
  rather than obfuscated namespace numbers.
- `scripts/physics_port_coverage.py` — repeatable source-method
  coverage report using the exact original ZIP and explicit
  source-port, partial and missing declarations.

To regenerate the ledger locally:

```sh
python3 physics_port_coverage.py 'scripts(2).zip' \
  --output physics-port-coverage.json
```

### Auditable port percentage after this pass

| Status | Named physics source entries |
| --- | ---: |
| Source behavior implemented and Python source-unit-tested | 55 |
| Partially implemented (missing dependencies/branches) | 16 |
| Unported | 108 |
| Total | 179 |

**124 / 179 = 69.27% of named physics methods are not fully
source-ported.** This is a method-count metric, **not 69.27% of all
game physics instructions or gameplay mechanics**. Simple getters
and complex event handlers are counted equally. Additional weapon,
object, terrain and event classes and anonymous ABC methods are
outside this denominator. `physics_port_coverage.py` marks
**zero methods verified against live AIR**, because no complete
game-versus-Python method replay suite exists.

The most important remaining dependencies for drowning accuracy are
`AnimalPhysicModel`, `UnitPhysicModel.nextRollPos`,
`NotStuckingPhysicModel`, full crater/damage listener ordering,
original `Scene` and `GameObject` collision caching, and the
`GroundBreakerMissile`/secondary-shard anonymous event methods.
The prior false-positive shot has not yet been matched frame by frame.

## Pass III: 30 previously unported methods completed

The phase-III modules translate **30 additional methods that were
previously unported** from the supplied `scripts(2).zip`, plus **two
methods previously marked partial**. The original 179-member source
inventory now reads:

| Status | Phase II | Phase III |
| --- | ---: | ---: |
| Source-translated and source-unit-tested | 55 | **87** |
| Partially implemented | 16 | **14** |
| Unported | 108 | **78** |
| Total | 179 | 179 |
| Still not fully source-ported | 124 (69.27%) | **92 (51.40%)** |

### Newly source-ported methods

- `avm2_generic_api.py` covers **20 methods/getters/setters** from
  `GenericPhysicModel`: `setSpeedVector`, `addSpeedVector`,
  `setSpeedXY`, `addSpeedXY`, `clear`, `stop`,
  `lastTravelledDistance`, `isStoped`, `speed`, `speedX`,
  `speedY`, `angle`, both getters/setters for `x`, `y`,
  `keepUnstable`, and `stable`. Two of these, `setSpeedVector`
  and `addSpeedVector`, were previously partial; the other
  **18 were unported**. Stable/unstable events are emitted on
  every stable-property write, as in the AVM2 bytecode. Setting
  `keepUnstable` while stable emits the corresponding unstable event.
- `avm2_ammo_api.py` covers **8 previously unported**
  `AmmoPhysicModel` methods: constructor, `stopOnCollision`
  setter, `checkEnemiesOnStart`, `addToIgnored`,
  `checkAndAddToIgnored`, `isObjectIgnored`, `clear`, and
  `setDefault`. The original scene-specific `hitTestObject`
  operation is an **injected required callback**, not an invented
  geometric test.
- `avm2_notstucking_props.py` covers **4 previously unported**
  `NotStuckingPhysicModel` methods: `radius` and `moveLimit`
  getters/setters, including ActionScript int32 conversion.

Every newly source-ported method has regression tests of its
source-defined behavior. The existing `avm2_generic_motion.py`
remains the production main-missile stepping engine; newly introduced
API adapters model source-correct scalar/control interfaces but do
**not** magically clone Scene events, unit terrain geometry, physics
listener closures, or the original shared game-object cache.

### What the percentages DO and DO NOT mean

**51.40%** is the share of **named methods/constructors in the 17
physics pcode files** that have not been marked as fully source
translated. It is **not** a measurement of lines of physics logic,
implementation difficulty or probability of an accurate shot.
Methods vary enormously in size; all weapon damage/event classes and
anonymous AVM2 functions outside those pcode members are excluded.

The new methods are tested against their decompiled opcode behavior.
They have **not** each been independently exercised inside a live
AIR game as a differential oracle. The earlier seeded drowning
false-positive remains unresolved until full terrain, unit movement,
shard collision/explosion and listener-event parity are verified.

Reproduce the report directly from the user's archive:

```sh
python3 scripts/physics_port_coverage.py 'scripts(2).zip' \
    --output physics-port-coverage-pass3.json
```

## Pass IV: 30 additional methods from original bytecode

This pass compares directly with the original user-uploaded
`scripts(2).zip` and checks that **all thirty** named members were
`unported` in the pass-III inventory. It implements them with
source-focused tests; no method receives a live-engine verification flag
without real AIR differential evidence.

| Pcode class | Methods newly source-translated |
| --- | ---: |
| `CollideType`, `Joint` | 2 constructors |
| `GameObjectUtils` | 3 (constructor and disposed-vector splices) |
| `HitTest` | 5 (constructor, unit, point, castRayVec, castRay) |
| `RopePhysicModel` | 7 (normalizeAngle, clear, setLength, reset, totalLength, angle getter, getJoints) |
| `GrenadePhysicModel` | 3 (stabilityCheck, stabilize, lifeTimeExpired) |
| `GenericPhysicModel` | 3 (getSinkLevel, hitTestObject, getHitObjects) |
| `AmmoPhysicModel` | 2 (checkHitObject, initIgnored) |
| `Physics` | 5 (constructor, nearestObject, nearestObjectToPoint, getGameObjectsInCircle, isGameObjectsInCircle) |
| **Total** | **30** |

Modules: `avm2_misc_apis.py`, `avm2_hit_test_api.py`,
`avm2_grenade_events.py`; additions to `avm2_generic_api.py`,
`avm2_ammo_api.py`, and `avm2_physics_queries.py`.
Source-grounded tests:
`test_pcode_pass4_misc.py` and `test_pcode_pass4_physics.py`.

### Source method count after Pass IV

| Status | Pass III | Pass IV |
| --- | ---: | ---: |
| Source-translated and unit-tested | 87 | **117** |
| Partial | 14 | **14** |
| Unported | 78 | **48** |
| Total named members in 17 pcode files | 179 | 179 |
| **Not fully source-translated** | **92 (51.40%)** | **62 (34.64%)** |

This **34.64% is only a count of named physics methods and
constructors**. It is not a workload/complexity measure or a guarantee
that 65.36% of game physics is correct. Critical Scene, physics
listeners, HitTest.gameObject, live unit terrain geometry, hidden AVM2
closures, frame/event scheduling, and damage dependencies are
**not included in this denominator**. Some new source-matched methods
require injected real Scene callbacks and are not yet used in the
production Fugas, Mortar, or Hellmelon simulator.

The current implementation is **not** proven 100% identical to the AIR
game. Previously observed false-positive Fugas drowning remains
unresolved until complete live trajectory, collision, and event
comparisons succeed.

## Pass V: 32 additional original physics functions translated

Reopened the **exact** user-uploaded `scripts(2).zip` and
`physics_port_coverage_pass4.json`, matching the original class,
trait kind and method name for every addition. This pass completes
**32** original source member translations: **25 previously unported**
and **seven previously partial**. The port has source-derived Python
regression tests; **none is exhaustively validated against the live
AIR engine**.

| Pcode class | Members newly translated |
| --- | ---: |
| `HitTest` | 4 (`gameObject`, `gobjUpDown`, `gobjLeftRight`, `circle`) |
| `Physics` | 7 (unit radius, cone, girder radius, ground displacement, 2 normals, nearestFreePoint) |
| `GenericPhysicModel` | 4 (constructor, checkBounds, hitTestGround, processCollision) |
| `AmmoPhysicModel` | 4 (getHitObjects, setCollisionPretenders, nextState, processCollision) |
| `NotStuckingPhysicModel` | 3 (constructor, processCollision, collideWithGround) |
| `AnimalPhysicModel` | 4 (constructor, hitTestGround, nextState, tryCrawlDown) |
| `UnitPhysicModel` | 2 (constructor, stopUnit) |
| `CatPhysicModel` | 4 (constructor, stopUnit, hitTestGround, nearestGroundPoint) |
| **Total** | **32** |

The implementations are in
`avm2_hit_test_api.py`, `avm2_physics_queries.py`,
`avm2_generic_collisions.py`, `avm2_ammo_api.py`,
`avm2_notstucking_engine.py`, `avm2_animal_engine.py`,
`avm2_unit_engine.py`, and `avm2_cat_engine.py`.
`tests/test_physics_pass5.py` checks those routines and their
source-specific event, precision and geometry edge cases.

**One counterintuitive source behavior:** the original
`Physics.getUnitsInCircle` loop decrements its index and then
branches only if nonzero. It therefore filters indices
`length−1` down through `1` but **never evaluates index `0`**.
The Python reference port preserves that source behavior rather than
silently substituting an intuitive complete-list filter.

### Named-method counts after Pass V

| Source status | Before | After |
| --- | ---: | ---: |
| Source-translated and Python-tested | 117 | **149** |
| Partially translated | 14 | **7** |
| Unported | 48 | **23** |
| Total | 179 | 179 |
| **Not fully translated** | **62 (34.64%)** | **30 (16.76%)** |

This **16.76% is a simple method-count figure inside 17 physics pcode
files**, not the percentage of original game physics still missing.
Complexity, scene/damage effects, hidden ABC closures, the entire
game scheduler, weapon-specific callbacks and other dependencies
are excluded. Several translated methods require the original
`Scene` hit-test, object cache, or event dispatch via explicit
callbacks, and the new adapters are **not automatically integrated
into every production weapon**.

The original Fugas false-positive remains unresolved until the
complete original game-vs-Python state traces agree frame by frame.
A passing Python test suite and compiled SWF do not validate that
shot's physics.

## Remaining engine classes, with *unverified* coverage

All of the following have functions still requiring individual
source-faithful ports and game comparison:

- `Physics`, `HitTest`, `GameObjectUtils`
- `ComponentForce`, `Force`, `PhysParams`
- `GenericPhysicModel`, `AmmoPhysicModel`
- `GrenadePhysicModel`, `UnitPhysicModel`
- `NotStuckingPhysicModel`
- `AnimalPhysicModel`, `CatPhysicModel`, `RopePhysicModel`
- `Joint`, `CollideType`, `IPhysicModel`

The relevant out-of-folder dependencies also include:
`Scene`, game-object cache/processor, `GameObject`, game unit
types, `GroundBreakerMissile`, `BouncingShard`, the explosion
damage system, `MathUtil`, the game frame/event scheduler,
`Singletons`, terrain bitmaps and scene effects. These cannot
be silently skipped when verifying gameplay.

For a complete source-level port, each function needs an input/
output spec, a matching Python implementation, an original-engine
test vector, and a passing regression comparing real AIR values.
An object/method with unobserved side effects must remain unverified,
even if the final worm HP happens to match.

## How to validate the next build

Download the updated `wormix-mobile-patched-cws.swf` from the
latest successful GitHub Actions artifact for this PR.
Load it directly through the existing Mac AIR launcher;
the launcher and APK are unchanged.

Update the bridge's matching scripts, including the new
`physics_engine_core.py`. Run:

```sh
python3 bridge.py --dump-snapshots --workers 8
```

After shooting and allowing six seconds of observation, check that
the saved `shot-trace-*.json` **no longer contains**
`object_sample_error`, and inspect real missile/shard objects.
Then compare the matching `snapshot-*.json` and
`shot-trace-*.json` using `physics_oracle.py`.

**Not complete:** The user-requested full port of all 179 physics
entries plus dependent weapon/event/terrain functions is not done.
Neither 100% trajectory accuracy nor all-events verification has
been established. These tests only certify the specifically named
source translations and the Python/SWF build, not complete game
physics parity.
