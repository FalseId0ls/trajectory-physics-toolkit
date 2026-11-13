# Wormix FugasAimMod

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
