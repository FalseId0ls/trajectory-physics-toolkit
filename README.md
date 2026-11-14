# Wormix FugasAimMod

The latest work is the **[v5 diagnostic/button candidate](download/v5/README.md)**:
[download bundle](download/wormix-fugas-patch-v5.zip).
It adds visible startup/error reporting and a button that requests a predicted
clear-fall drowning trajectory. The drowning solver was corrected twice from the
decompiled game: **v5.1** fixed the fall model (9-px feet footprint, no unit-unit
collision, deterministic knockback) and **v5.2** fixed underwater ammo flight
(the missile is not sinkable and explodes on the underwater slope), added the
ten-BouncingShard Monte Carlo tier, and made fall bounces game-faithful —
see [`download/FINDINGS_false_negatives.md`](download/FINDINGS_false_negatives.md).
Shard-assisted shots are reported as `status: "predicted"` with a
`drown_probability` (schema-compatible; no APK/SWF rebuild needed).
Android startup is **not yet verified**; the
original and failing APKs are needed to finish diagnosing the reported hang.
Existing v2, v3, and the independently created v4/v4b branches are preserved.

## Earlier Phase 2 build

The Phase 2 build is in [`download/v3`](download/v3/README.md).

- [Download the v3 bundle](download/wormix-fugas-patch-v3.zip)
- [Setup and limitations](download/v3/README.md)
- [AS3 source](mod/FugasAimMod.as)
- [Python bridge](scripts/bridge.py)
- [Build verification](download/v3/BUILD_VERIFICATION.json)

v3 captures live battle state, exchanges framed JSON with a local Python bridge,
and applies an aim angle through the existing crosshair setter. It calculates
full-power GroundBreaker shots during a stable local turn. Charging and firing
remain manual.

This build has compiler, re-disassembly, physics, protocol, and repack checks.
**It has not been tested on an Android device.** Its shot ranking estimates
immediate damage; it is not a validated drown-outcome predictor.

The `wormix-fugas-patch-v2` branch is the unchanged rollback point. The older
files directly under `download/` describe v2 and earlier analysis.
