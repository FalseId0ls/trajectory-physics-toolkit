# GroundBreaker original AIR snapshot #1: new false-positive drowning

**Status: NOT_VERIFIED.** Original-user AIR trace was observed; this branch's
current Python prediction does not reproduce the final event, HP, or landing.
This is an evidence document, NOT a claim of 100% game-engine compatibility.
No physics constants or crater radii are changed by this investigation.

## Source and conditions

- Saved original snapshot: `tests/fixtures/groundbreaker_live/shot1_snapshot.json`
- AIR shots, unit frames, shard positions, terrain pixels:
  `tests/fixtures/groundbreaker_live/shot1_trace_compact.json`
- Repro: `tests/test_groundbreaker_shot1_differential.py`
- Experiment: [successful run 43748172211](https://github.com/FalseId0ls/my-first-repo/actions/runs/43748172211) — binary-disk sweep across all four AIR false-positive battles
- Weapon GroundBreaker (Fugas), selected target unit 7, shooter unit 2.
- Snapshot charge=1/power=16; predicted charge=1/20, power=16,
  angle -30°, original main impact (1633,1064).
- Snapshot RNG `counter=6,seed=171665`; firing-time RNG was not
  verified, but ten original shard spawn positions agree with the model.
- Waterline y1271. AIR target unit 7 ends **standing** at
  **(1679,1232),470 HP**, after taking 30 damage.
  Model ends **drowned** at (1667,1272),473 HP.
- Main missile sampled states: 5 compared, no mismatch.

## First causally significant divergence

The target's exact (x,y,HP) from the original AIR scene agrees with
Python for **all 92 consecutive physics frames 528–619**.

| Source event | Original AIR | Python |
|---|---|---|
| Shard UID 11's first wrong-bounce state, scene frame 553 | x1639,y1126; vx=-0.8298414 | x1640,y1126; vx=+0.8298414 |
| Final shard UID 11 explosion, frame 620 | (1627,1277) | (1637,1313) |
| Target damage | 3 HP to 470 | No hit, remains 473 |
| Target post-impact velocity | (+1.5601448,-2) | (+0.4022044,+4) |
| Target final | (1679,1232), stable, 470HP | (1667,1272), drowned, 473HP |

The AIR target's surviving contact sequence is not simply free fall:
scene frame 629 x1677,y1237 has `rolling=5`, frame 630
x1679,y1232 has `rolling=1`, and frame 633 at x1679,y1232 is stable,
`rollable=false`. The original source `UnitPhysicModel` fast-contact
branch and accurate crater pixels both matter.

The Python shard UID11 **first** changes horizontal bounce sign
at scene frame 552/553, before any discrepant target HP. The
AIR 13×13 `Scene.hitTestPoint` mask at frame 551 marks ground pixel
(1637,1133) as *empty* and (1640,1133) as *solid*. Reconstructing
Python's legacy main crater (center1633,1064,radius69) leaves both
pixels solid. This produces different grenade leading-edge hit-side
flags and explains the wrong horizontal bounce direction. It is a
bitmap-boundary discrepancy, not an RNG/charge/aim mistake.

## Independent terrain probe audit

For each original `Scene.hitTestPoint` observation, replay the **actual
original AIR explosion locations**, not the predicted Python explosions,
against the initial saved terrain snapshot. This independently measures
binary circle raster mismatch:

| Battlefield | Pixel samples | Legacy integer-radius mismatch | +0.3px center-disk mismatch |
|---|---:|---:|---:|
| New shot #1 | 111,540 | 831 | 99 |
| Previous shot #4 | 111,540 | 75 | 91 |

The +0.3px disk is a useful hypothesis but not a reproduced Flash
`BitmapData.drawWithQuality(... BlendMode.ERASE, StageQuality.BEST)`
renderer. A mismatch-count improvement is not full source parity.

## Multi-battlefield falsification: do not patch radius blindly

The isolated Python cross-shot radius experiment used a **single global
offset for main and shard craters**, and compared the original full
seeded physics solver in battles #1, #2, #4, and #6:

| Shot | Original AIR | Legacy circle | Circle +0.35px | Circle +0.5px |
|---|---|---|---|---|
| #1 | (1679,1232),470HP survives | (1667,1272),473HP drowned | (1679,1236),470HP survives | (1680,1233),470HP survives |
| #2 | (1094,1282),444HP survives | (1018,1251),467HP survives | (1093,1284),445HP survives | (1092,1291),452HP survives |
| #4 | (1734,1289),455HP survives | (1734,1289),454HP survives | (1735,1287),461HP survives | (1735,1289),461HP survives |
| #6 | (1083,1303),506HP survives | (1065,1317),504HP survives | (1077,1312),506HP survives | (962,1331),517HP **drowned** |

This rejects the assumption that blindly expanding all crater
radii yields a physically correct, general fix. It can recreate an
older false positive and regress HP/contacts. **No global crater-radius
change was applied.**

### Controlled experiment with original explosion locations

When the solver receives the ten exact AIR shard explosion coordinates
from this shot, it produces the target's original **470 HP**, but it
still ends **drowned** at (1659,1272), rather than standing at
(1679,1232). This special experiment isolates the remaining
terrain/contact branch; it is not a source-accurate shard trajectory
replay, so it cannot by itself validate the whole engine.

## Required follow-up

1. Reimplement / reproduce the original Flash BEST/ERASE damage bitmap
   (including exact mask and tile-transform edge pixels) and compare
   against the stored per-shard AIR pixel masks **on both battlefields**.
2. Match shard UID 11's earliest incorrect bounce **sign** at frame 552
   and verify the entire shard physics sequence, not only its final crater.
3. Align the final target `UnitPhysicModel.processCollision`,
   `nextRollPos` and stable-event transition with the original
   frames 629–633, using the real shard collision inputs.
4. Run the recorded false-positive test corpus (#1,#2,#4,#6), the
   Siege/Mortar regressions, and then capture a fresh AIR shot before
   claiming game-engine parity.

**Full-engine status: NOT_VERIFIED.**
