# FugasAimMod v5 — diagnostic/button candidate

> **v5.2 correction (this branch):** the v5.1 fix still reported false negatives for
> enemies at the very brink of water. Three further findings and the Python-side fix are
> in [`download/FINDINGS_false_negatives.md`](../FINDINGS_false_negatives.md), Part 2:
> (1) ammo is **not sinkable** — the missile flies through water and explodes on the
> underwater slope, so every "shoot the water at their feet" shot was invisible to the
> solver; (2) the warhead's **ten BouncingShards were not modeled** — they burst back
> over the terrain 100–250 px behind every impact, carve 55 px craters on RNG fuses
> (40+6i frames), fly underwater, and repeatedly pop the enemy while shredding its
> footing; (3) wall/ceiling contacts wrongly ended falls — the game bounces
> (`dx *= −0.3`, `dy *= −0.5`) and keeps falling. The fixed solver adds an honest
> shard Monte Carlo tier (schema-compatible, no APK/SWF rebuild needed); shard-assisted
> shots reply `status: "predicted"` with a `drown_probability` field. `wormix-fugas-patch-v5.zip`
> on this branch is regenerated with the fix and 13 new regression tests.

> **v5.1 correction (earlier on this branch):** the drowning-shot search on the original v5 reported
> false negatives on most real terrain. The root cause and the Python-side fix are in
> [`download/FINDINGS_false_negatives.md`](../FINDINGS_false_negatives.md): the fall model
> demanded a clear 34x36 body box and worm-free path, while the game samples only a 9-px
> feet triangle and has no unit-unit collision while falling. The fixed
> `scripts/drown_solver.py` (schema-compatible, no APK/SWF rebuild needed) and regression
> tests are included; `wormix-fugas-patch-v5.zip` on this branch is regenerated with them.

**The reported Android black screen is not yet confirmed fixed.** This candidate
repairs known v2 bytecode defects, restores logging, adds early visible errors,
and implements a manual **Drown shot** analysis button. It needs a device test
and the exact original/failing APKs before the startup cause can be confirmed.

## What was established

- v2's injected script declares `maxscopedepth 2` but executes at depth 3. It also
  omits the superclass operand before `newclass`, leaving too few operands for
  `initproperty`. Re-disassembly alone did not catch these verifier defects.
- v3's compiler-generated script repaired those script-level defects, but its
  default optimized build omitted `trace()` calls. Therefore, no FugasAimMod
  traces do **not** establish whether its hook ran.
- Scope depth 4 on a method with a catch activation is not itself evidence of
  bad bytecode. The original game's `GamepadControlsMap.deserialize`,
  `GamepadControlsMapData.deserialize`, and `WormixCrashLogger` use that pattern.
  v5 retains compiler-generated method metadata and explicitly preserves traces.
- The supplied log records missing Okhttp, Okhttp3, and Appupdate Java extension
  classes. Whether these are optional in the original APK or lost during repack
  cannot be determined from this log. They have not been removed or bypassed.
- An existing `wormix-fugas-patch-v4`/v4b branch was found and left intact. This
  branch is based on v3, with the supplied v2 FWS used as the rebuild baseline.

## Finish the startup diagnosis

Provide the **original unmodified APK** and the **installed/repacked APK that
hangs**. These identify the actual SWF version and whether native extensions,
DEX classes, or resources changed. No original or failing APK was available
for this build; there is no verified signed APK here.

Alternatively, compare both APKs locally and share the generated report first:

```sh
python3 scripts/inspect_apks.py original.apk failing.apk --output apk-comparison.json
```

The report lists SWF/native/DEX hashes, removed payloads, and the presence of
the three Java classes named in the log. It does not execute either APK.

## Run the candidate

Unpack `wormix-fugas-patch-v5.zip`. Python 3.10+ is required, with no extra Python
packages for the bridge. On the computer connected to the Android phone:

```sh
python3 scripts/bridge.py
# Keep that terminal running. In another terminal:
adb reverse tcp:51337 tcp:51337
```

The bridge listens only on `127.0.0.1`. The app makes no socket connection until
the analysis button is tapped. It never changes aim, charge, or fires a weapon.
The version 1 snapshot/numeric-angle protocol remains supported for v3 clients;
this button uses version 2 with request IDs and structured trajectory replies.
Use the bridge from this bundle; the independently created v4 client/bridge
uses its own schema and is not a substitute for the v5 bridge.

Repack the matching original APK using Python, Android SDK `zipalign` and
`apksigner`, Java, and your existing development keystore:

```sh
bash repack_apk.sh original.apk "$PWD/wormix-v5-signed.apk"
adb install -r "$PWD/wormix-v5-signed.apk"
```

From a repository checkout, use `bash download/v5/repack_apk.sh original.apk`.
The wrapper uses the same keystore defaults and overrides as v3:
`KEYSTORE`, `KEY_ALIAS`, `STORE_PASS`, `KEY_PASS` (default alias `wormix`,
development password `wormixdebug`, file `$HOME/wormix-debug.keystore`).
It does not uninstall or install the app automatically. Back up app data before
replacing an installation signed with another certificate.

Only `assets/**/wormix-mobile.swf` and the matching ARM64 `libCore.so` are replaced.
Original DEX and resource bytes are preserved. The original native runtime hash
is checked. Use an ARM64 device and the same game build; other ABIs are not
patched. The native NOP patch remains byte-identical to v2.

## What to see

Before Starling/menu initialization, a small native Flash diagnostic area should
show **Fugas v5** and the latest startup step. It captures uncaught AS3 errors
visibly and stores the last error in the app's `fugas_diagnostics_v5` SharedObject.
The game's existing error handling remains enabled.

Expected checkpoints are `MobileMain.init`, `Application.start`,
`Application.initSingletons`, `Application.onAppInit`, `analysis button ready`,
`Application.initScene`, and `Application.openMainMenu`. Their exact order may
vary around asynchronous login/tutorial initialization. A checkpoint at method
entry does not prove that method finished.

If it remains black, report the exact **last visible checkpoint/error**, plus:

```sh
adb logcat -c
adb logcat -v threadtime > wormix-startup.log
# Launch the app, wait for the hang, then stop logcat with Ctrl-C.
```

Keep the complete log; a Fugas-only filter can hide the underlying error.
If no v5 diagnostic is visible, identify the SWF hash inside the installed APK
using the comparison script rather than assuming the new SWF was installed.

## Drowning-shot button

During a stable local turn, select **GroundBreaker/Fugas** and tap **Drown shot**.
The client captures every live worm, weapon damage/radii, angle/step, full-power
launch speed, gravity/wind, water level, full terrain occupancy, and a separate
permanent-terrain map. Sampling is spread across frames with an approximately
4 ms budget; compression/serialization happen at completion.

For a candidate shot, the button displays:

- **Cyan** — predicted projectile trajectory.
- **Orange** — explosion crater outline.
- **Green** — predicted target fall into the water.
- Remaining UP/DOWN steps from the current angle, for a **full-power shot**.

Aim and fire manually. Taps update as you adjust aim. Camera movement is mapped
through the current scene transform. Physical battle changes invalidate the
overlay; tap again for fresh analysis.

The search simulates all reachable angles, carves only destructible ground,
excludes main-blast lethal hits, and checks a clear body-sized fall to water.
It rejects modeled falls blocked by permanent terrain or another worm and
checks small horizontal/upward nudge alternatives. It leaves a one-pixel crater
edge ring intact as a conservative margin. Eligible results are ranked by
fewest aim steps. If no result is accepted, it displays a no-shot message; it
does not silently substitute an ordinary damage shot.

These are **predictions for clear falls**, not a full game emulator. Rolling,
shard RNG/damage, buffs, armor/dodge effects, non-worm moving objects, and custom
map scripts are not modeled. Valid shots requiring rolling may be missed, and
unmodeled game effects can change the outcome. This has not been calibrated
against Android replays; do not treat the path as a guaranteed kill.

## Verification and rebuilding

`BUILD_VERIFICATION.json` records both v2 script defects, valid generated script
scope/operand stacks, retained traces, expected modified classes, SWF hashes,
CWS/FWS equivalence, and unchanged unrelated class/script instruction templates.
Only the game DoABC tag changes; Application and MobileMain gain diagnostic
hooks. Template checks normalize disassembler aliases/dead-byte comments and
are not a full AVM2 verifier.

The Python suite covers framing/reconnects, both facing directions, permanent
ground, lethal hits, fall blockers, APK payload boundaries/DEX inspection, and
the script-stack regression. Run:

```sh
python3 -m unittest discover -s tests -v
```

The isolated AS3 smoke harness in `tests/as3` compiles with the actual mod
classes. **Its runtime could not be exercised here:** the environment blocked
Chromium IPC when launching the Flash emulator. Android runtime, menu startup,
button interaction, coordinate mapping, and prediction accuracy remain
unverified. The harness is not evidence of an on-device pass.

Use the dependency versions/checksums in `TOOLCHAIN.md`. The v5 build command is:

```sh
python3 scripts/build_v5.py \
  --rabcdasm /path/to/RABCDAsm \
  --flex /path/to/apache-flex-sdk \
  --playerglobal /path/to/playerglobal.swc
```

When rebuilding an unpacked bundle, append `--output .` to update its root SWFs.
Sources are in `mod/v5/`; the build includes both generated classes and retains
`trace()` using `-omit-trace-statements=false`. Do not force every static method
to the same scope depth by hand. The smoke harness can be compiled with:

```sh
/path/to/flex/bin/mxmlc -load-config= \
  -external-library-path=/path/to/playerglobal.swc \
  -source-path=tests/as3,mod/v5 -target-player=11.1 -swf-version=14 \
  -debug=true -omit-trace-statements=false \
  -output=SmokeMain.swf tests/as3/SmokeMain.as
```
