# GroundBreaker RGB false positive — original AIR shot 7

Source evidence: the user-provided `scripts(8).zip` original pcode, the
2026-11-15 captured `snapshot-1794776687449840000.json`,
`shot-trace-1794776703697502000.json` and
`physics-diff-1794776703900521000.json`.

## Input calibration was not the problem

The recommended launch angle was 105° and the charged power 16. The first
original missile observation has velocity `(-4.9231045,16.4548133)`,
already reflecting one original `(-0.782,+1)` wind/gravity update. The
recovered initial speed is `(-4.1411045,15.4548133)` (= power 16 at
105°). The main explosion was `(1615,963)` in both game and model.

## Earliest decisive post-blast divergence

At shot scene frame 871, BEFORE shard #2's third bounce, original AIR
13×13 ground probes record this five-by-five pixel matrix, x1625..1629,
y1027..1031 (1=solid, 0=empty):

```
       1625 1626 1627 1628 1629
1027     0    0    0    0    0
1028     0    0    0    0    0
1029     0    0    0    0    0
1030     0    0    0    0    0
1031     0    0    0    1    1
```

Original GroundTile.hitTest uses `bitmapData.getPixel()!=0`.
Its physics bounce at scene frame 872 flips shard #2 horizontal velocity
from +3.164005 to -1.5820025.

At the same attempted collision, the legacy Python (69-radius,
half-pixel) raster instead has row y1031 = `11111`. Its
GrenadePhysicModel perimeter mask is `LEFT|RIGHT|BOTTOM=13`,
which preserves the **positive** x-velocity. The AIR bounce sign requires
the left side empty, giving `RIGHT|BOTTOM=12`. The original
SceneGround.drawDamage passes 70 to the circle renderer (no `-1`),
and uses `GroundTile.drawWithQuality(BEST, BlendMode.ERASE)`.
The exact Flash raster is not cloned.

Consequences in the pre-existing Python model:
- Shard #2 detonation: Python (1633,1025), AIR (1618,1025)
- The misplaced hole triggers a spurious shard #3 rebound at (1577,1017)
- Shard #3 detonation: Python (1578,1010), AIR (1583,1081)
- Python destroys a landing region under enemy #1 and predicts drowning
- AIR target ends safely at (1563,989), 497 HP

Controlled differential (original impact, RNG and all other simulator
inputs preserved): overriding ONLY shard #2's detonation coordinate to
(1618,1025) changes Python's final enemy state from drowned
(1589,1325), 468 HP to alive (1563,988), 497 HP. This isolates a
causal chain, not a full simulation proof.

## Ground pixels: captured engine probes, not synthetic ground

The original full shot trace stores 93 frames of `shard_ground_probes`
INSIDE `samples[]`, not only at top level. The pixel audit now reads
both raw and compact forms. Each variant below was compared against
111,540 original-game pixel observations, replaying the ACTUAL observed
explosion coordinates at the ACTUAL observed timestamps.

| Raster approximation | Wrong solid | Wrong empty | Total |
|---|---:|---:|---:|
| Radius 69/54, half-pixel y | 347 | 0 | 347 |
| Radius 69/54, full-pixel erase | 588 | 0 | 588 |
| Source radius 70/55, half-pixel y | 0 | 101 | 101 |
| Source radius 70/55, full-pixel erase (+0.1) | 116 | 6 | 122 |
| Source radius 70/55, full-pixel erase (+0.4) | 0 | 34 | 34 |

Even the best measured approximation mismatches 34 observations and
*still* predicts a drowned target, because the remaining colliding
projectile state and crater updates do not reproduce AIR exactly.
Do NOT tune one global effective radius to fit this one shot. Historical
original-game cross-shot regressions contradict that approach.

## Production guardrail and next work

If the SWF sends original RGB24, the Python search now independently
replays each nominal drowning candidate under the two candidate
crater-edge policies and the contracted/source radius. It will not
recommend a shot that drowns only under one of these models.
This reduces brittle false-positive recommendations but does NOT turn
the model into a verified AIR clone. All reports must retain
`physics_verified=false` and `flash_best_erase_verified=false`.

**Still missing for 100% parity:** a byte-equivalent Flash BEST-quality
vector-circle ERASE raster including alpha/tile transforms, pixel-accurate
cross-event GroundTile updates, full physics/scene event ordering,
fire-time RNG locking, and cross-battlefield tests including live
shard trajectories, final HP and all terrain pixels.
