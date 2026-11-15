# GroundBreaker live parity audit (2026-11-15)

Source branch: `fix/siege-fast-contact-source-parity` at `f728a8174af52914b40b211e4b808c2748454e5b` (90 commits ahead of `feat/deterministic-physics-end-to-end`).
Ground truth: user-uploaded `snapshot-1794767143581829000(2).json`, `shot-trace-1794767158246637000(2).json`, `physics-diff-1794767158289025000(2).json` (not committed to the repository).

## Why the old comparison is insufficient

- The observed main GroundBreaker impact is (1633,1064). All ten original shards launch from this impact, matching the seed-conditioned launch state within the existing capture's limits.
- The game registers 11 terrain-damage events (one missile, ten shards). The shard detonation coordinates, in order, are (1633,1131), (1533,1117), (1645,1174), (1739,1108), (1725,1131), (1533,1169), (1625,1214), (1631,1232), (1626,1269), (1627,1277).
- Worm 7 stays alive (470 HP), on a ground edge at (1679,1232). The prior model ends drowned at about (1667,1272), 473 HP. The last **real** shard at (1627,1277) deals another physical damage event to the target (floating event power 2.826272449975502). The model has one fewer target damage event.
- Both `modeled_shard_explosions: 10` and `actual_bounces: 69` previously said nothing about parity of each trajectory. Counts alone hide a displaced detonation or a difference in when the target is within its radius.

## Fixes and diagnostics in this branch

1. The newer upstream branch **already** implements the opcode's near-vertical/slow condition `abs(dx/dy) < .1 || speed < 4`, so this patch does NOT redundantly change `worm_collide`. It also has an opt-in rolling adapter for Siege; GroundBreaker remains on the simplified fall path. The remaining self-unsticking damage and Scene callbacks are **not** fully cloned.
2. `physics_oracle` now compares each of the ten game-recorded shard terrain-damage event coordinates with the respective modeled explosion by chronological fuse order, reporting paired positions, errors and the first mismatch. It does **not** presume that milliseconds are deterministic physics ticks, nor convert equal sampled positions into verification.
3. The oracle now also attempts to map each actual shard to its unique RNG launch state and compare unique sampled motion states to modeled physics ticks, identifying the first sampled trajectory/velocity mismatch with a bounded forward window. If a shard cannot be unambiguously identified or sampled, it is explicitly incomplete, not verified.\n4. New regression tests cover detonation positions, sampled trajectory alignment and incomplete evidence. Existing upstream ground-contact regressions remain unchanged.

Run against the supplied files:

```sh
PYTHONPATH=scripts python3 scripts/physics_oracle.py \
    'shot-trace-1794767158246637000(2).json' \
    --snapshot 'snapshot-1794767143581829000(2).json' \
    --output groundbreaker-live-audit.json
```

Inspect `subsystems.ten_shards.shard_path_details` and `shard_path_first_mismatch` to locate the first sampled movement discrepancy. Then inspect `subsystems.shard_collisions_and_explosions.detonation_comparison_pairs` and `first_detonation_mismatch` to locate the first visible detonation discrepancy. That identifies the earliest visible misplaced detonation **without** guessing from final worm HP. The first mismatching shard needs its frame/substep contact checked against the original `GrenadePhysicModel`, original `Scene.hitTestPoint`, and crater raster output. Do not assume the final shard is the first difference.

## Source-grounded raster experiment (newest branch)

I obtained the exact CI source artifact for PR #19 and replayed the complete
user-uploaded snapshot #1 and AIR trace. The original center-sampled crater
uses `World(terrain, permanent)`; the selected alternative uses
`World(terrain, permanent, scene_ground_half_pixel_y=True)`. All ten
original explosions are compared in fuse order. This affects only the
GroundBreaker post-blast simulator and is a *tested approximation* to
`SceneGround.drawDamage -> drawObject -> BitmapData.drawWithQuality(BEST)`;
Flash's antialiased pixel stencil has not been cloned byte-exactly.

| Independent AIR recording | Old center-sampled prediction | Half-pixel prediction | Original game |
|---|---|---|---|
| Uploaded shot #1, target 7 | drowned (1667,1272), 473 HP, five damage events | standing **(1679,1232), 470 HP, six events** | standing **(1679,1232), 470 HP**, six events |
| Existing `tests/fixtures/groundbreaker_real_snapshot_2.json`, target 4 | drowned (1469,1254), 485 HP | standing (1492,1143), 484 HP | standing (1494,1139), 486 HP |

Across the uploaded first shot, the old raster predicts shard detonation
coordinate errors (in px) of
`[1.414,0,5.099,0,0,1,10,0,1,37.363]`;
the half-pixel raster predicts
`[1.414,0,4.123,0,0,1,0,0,14,1]`.
The total detonation error falls from roughly 55.9 px to 21.5 px.
Other raster variations (exact radius 70/55, fully opaque pixel-only erase)
were also checked; no variant matches every shard contact and all event
powers. This makes the user-facing *outcome* correct for shot #1 but does
**not** justify claiming 100% engine parity. In particular its ninth shard
still detonates 14 px away in the half-pixel simulation.

The source-backed `UnitPhysicModel` rolling adapter is already enabled
in the latest GroundBreaker `run_sample()`; this is **not** an omitted
feature in the newest commit. Earlier summaries based on older branches
incorrectly described it as Siege-only.


## AIR pixel-level crater audit (source-radius finding)

A new standalone audit, \`scripts/groundbreaker_raster_probe.py\`, uses
\`tests/fixtures/groundbreaker_live/shot1_snapshot.json\` and the recorded
\`shot1_trace_compact.json\`. It applies **original** recorded
\`terrain_damage_events\` centers/timestamps (not Python predicted contacts),
then compares the game's 13×13 \`shard_ground_probes\` at each recorded frame.

The original \`SceneGround.drawDamage\` pcode passes its third argument
unchanged to \`damageShape.scaleX/scaleY\`. The GroundBreaker original event
radii are **70** for the main crater and **55** for all ten shards.
\`GroundTile.drawObjectInBitmapData\` uses
\`BlendMode.ERASE\` + \`BitmapData.drawWithQuality(StageQuality.BEST)\`;
the original \`GroundTile.hitTest\` checks
\`BitmapData.getPixel\` \`!= 0\`. This is antialiased/color-sensitive,
not simply "point inside a perfect mathematical disk."

The half-pixel-Y analytic raster on 93 recorded frames gives:

| Original explosion radii supplied to the analytic raster | Ground disagreements | False cleared / false still-solid |
|---|---:|---:|
| Production 69 main / 54 shard (both contracted by one) | **1210 / 111540** | 1 / 1209 |
| Source 70 main / 55 shard (unmodified) | **207 / 111540** | 207 / 0 |

All permanent-layer sampled pixels agree in both cases. Observations
repeat overlapping pixel locations across frames, so 111540 counts
*pixel observations*, not independent locations. Many pixels are unknown
outside the captured ROI and cannot be inferred from zero bits.

Run independently, without reproducing a single Python shot:

\`\`\`sh
PYTHONPATH=scripts python3 scripts/groundbreaker_raster_probe.py \
  tests/fixtures/groundbreaker_live/shot1_snapshot.json \
  tests/fixtures/groundbreaker_live/shot1_trace_compact.json \
  --output source-radius-raster-diff.json

PYTHONPATH=scripts python3 scripts/groundbreaker_raster_probe.py \
  tests/fixtures/groundbreaker_live/shot1_snapshot.json \
  tests/fixtures/groundbreaker_live/shot1_trace_compact.json \
  --legacy-radii-minus-one --output legacy-radius-raster-diff.json
\`\`\`

**Not an automatic production-radius change:** Using both source radii
in the current analytic half-pixel model makes shot #1 target stand at
(1680,1235) rather than original AIR (1679,1232), even though it
massively improves sampled terrain pixels. It also changes the sequence
of secondary contacts. The 207 residual pixel disagreements prove
that simply increasing a numeric radius does NOT faithfully implement
Flash's original RGB/alpha rasterizer. Keep recording these oracle
failures until an original-runtime image/tile renderer or a more
source-accurate verified draw is available.


## Earliest shard physics/precision disagreement (shot #1)

The original AIR trace contains 93 sampled shard frames and the underlying
PhysParams \`px/py\`, not just the rounded integer \`x/y\`. Pairing these
with the 10 exact seeded launch signatures gives these examples under the
current half-pixel / 69+54 model:

- First observed shard integer-position difference: shard #10 (index 9),
  **scene frame 531**, a 1-pixel Y difference; velocity still agrees.
- Earliest meaningful velocity difference: shard #3 (index 2),
  **scene frame 559 / tick 31**, after earlier 1-pixel position drift:
  game \`vx=-0.4892525, vy=0.318447\`, model
  \`vx=-0.9785051, vy=2.3631061\`. The original game has already
  bounced, while the Python model processes the equivalent bounce
  a physics update later. This predates the first shard detonation.
- Largest causal late difference: shard #9 (index 8),
  **scene frame 608 / tick 80**. AIR reports
  \`(1626,1266),vx=0.0989095,vy=11.5953509\`;
  the model reports \`(1626,1265),vx=0.0494548,vy=-4.2976754\`,
  because its \`GrenadePhysicModel\` contact has occurred prematurely.
  AIR's comparable bounce is at scene frame 610, about 17px below.

The source-radius-55 variant moves the shard #9 bounce to AIR's observed
frame and produces the same post-bounce velocity, but at a Y coordinate
2–3 px lower. It also worsens the final modeled worm outcome. Hence an
early contact and a late erroneous bounce **both** trace to original
terrain raster/collision differences; no arbitrary per-shard velocity
patch should be used to conceal them.

The model's full \`shard.frames\` trace now includes both integer
\`x/y\` and fractional \`px/py\`; \`physics_oracle\` reports the first
available **subpixel** difference separately, even if the integer
coordinates and velocities still agree.

## Why the current terrain snapshot is not information-complete

The original \`GroundTile.hitTest\` pcode reads
\`bitmapData.getPixel(localX, localY)\` and returns whether RGB is
nonzero. \`drawObjectInBitmapData\` applies a BEST-quality
antialiased \`ERASE\` blend to the original color data. The current
snapshot stores **only one solid/empty bit per pixel**.

Those bits discard information needed to calculate a partial erase:
e.g. two pixels with different nonzero initial RGB intensities both
encode as \`1\`, but under the same fractional erase one can round to
RGB zero while the other stays nonzero. No deterministic function of
the binary occupancy map and integer circle radius alone can
reconstruct both outputs for arbitrary original terrain textures.

**An exactness-enabling game capture must include:**
1. The original per-tile color/alpha bytes from
   \`GroundTile.data.bitmapData\` and tile-local coordinate/offset
   transforms at the moment of the shot, or a proven mathematically
   sufficient representation of them.
2. The source \`Graphics.drawCircle\` and
   \`BitmapData.drawWithQuality(StageQuality.BEST)\` raster/blend behavior
   and GroundTile \`getPixel != 0\` evaluation.
3. The original scene frame scheduling and full mutable unit/object
   physics state, including all callback and RNG event ordering.

Capturing only the hitTestPoint bitset is **insufficient** for a
provable 100%-accurate post-crater trajectory simulator. A model can
still be useful as an approximation with explicit uncertainty.

## Remaining blockers for 100% equivalence

- Source method-port coverage is 149/179 **named** physics members, 7 partial, 23 unported; entire Scene/cache, object notifications, hit-test callbacks, anonymous ABC methods, mutable unit/weapon state and event queue lie outside that count.
- Source bytecode translation and synthetic Python tests are not equivalent to an executable AIR oracle. Fire-time RNG is sampled per render frame, not captured atomically at the firing instruction.
- The 420px terrain ROI is intentionally incomplete; unsampled terrain, related objects, buffs and external effects can change trajectories.
- Source-port adapters `UnitEngineAPI`, `AnimalEngineAPI`, `NotStuckingEngineAPI` are only partially connected to the production fall solver. Full integration requires real Scene callback behavior rather than guessed stubs.
- The supplied build verification report says `device_tested:false`; a compiled SWF does not prove Android startup or physics parity.

**Verification gate:** Do not label any shot `100% deterministic` until projectile, all ten shard trajectories and contact events, every actual explosion and damage event, unit state at every physics tick, final terrain and final worm state all match live AIR on diverse recordings, with exact fire-time seed and full relevant scene state.

## Chronology correction

The newer `fix/siege-fast-contact-source-parity` head supersedes the Nov-15 12:49 UTC `feat/deterministic-physics-end-to-end` head. The first draft PR #18 was based on that older head; this audit is based on the newer branch and adds only the missing comparison and report, avoiding a duplicate landing-code patch.
