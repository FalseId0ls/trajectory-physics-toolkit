# FugasAimMod v3 — Phase 2

The live-state bridge and crosshair setter are implemented. These binaries are
statically checked and **await Android testing**. Use the matching original
game build and an ARM64 device.

## Run

Download and unpack [`wormix-fugas-patch-v3.zip`](../wormix-fugas-patch-v3.zip).
The bundle includes the SWFs, unchanged v2 native patch, Python bridge, repack
script, source, tests, and verification notes. Python 3.10+ is required; there
are no Python package dependencies.

On the Mac/computer connected to the phone:

```sh
python3 scripts/bridge.py
```

Leave it running. In another terminal:

```sh
adb reverse tcp:51337 tcp:51337
adb reverse --list
```

The server binds only to `127.0.0.1:51337`. ADB reverse lets the Android app reach
it through the phone's localhost. Alternatively, run the bridge in Termux on the
phone; no reverse forwarding is needed in that case. Re-run `adb reverse` after
reconnecting the phone when necessary.

## Build/install the APK

Use `wormix-mobile-patched-cws.swf` for the APK. The uncompressed
`wormix-mobile-patched.swf` is for inspection/local AIR testing.

Install Android SDK build tools and put `zipalign`, `apksigner`, and `adb` on
PATH. Java and Python 3 are also required. Create a development keystore if you
do not already have one:

```sh
keytool -genkeypair -keystore "$HOME/wormix-debug.keystore" \
  -alias wormix -keyalg RSA -keysize 2048 -validity 10000 \
  -storepass wormixdebug -keypass wormixdebug -dname "CN=WormixMod"
bash repack_apk.sh /path/to/original.apk "$PWD/wormix-v3-signed.apk"
adb install -r "$PWD/wormix-v3-signed.apk"
```

When working from the repository, run
`bash download/v3/repack_apk.sh /path/to/original.apk` instead. The script finds
the unchanged native patch in `download/` and the repack helper in `scripts/`.

The repacker checks that the APK's ARM64 `libCore.so` matches the supplied
original or patched runtime. It replaces exactly the game SWF and
`lib/arm64-v8a/libCore.so`, removes obsolete signing records, aligns, signs, and
verifies the output. It does not decode/rebuild game resources or install the
APK automatically. Other ABIs are left untouched; **32-bit execution is not
supported by this patch**. The native runtime hash alone does not identify the
game SWF version, so use the original APK for the supplied game build.

Keystore settings can be overridden with `KEYSTORE`, `KEY_ALIAS`, `STORE_PASS`,
and `KEY_PASS`. The example password is for the local development keystore.
If the installed app has a different signer, Android can reject an update.
Back up app data before replacing an existing installation; this script does
not uninstall it.

## Behavior

1. Bootstrap installs one native Flash `ENTER_FRAME` listener. Socket failures
   are handled and reconnect after three seconds; a missing bridge is harmless.
2. Capture runs only on a local, stable turn with an active **GroundBreaker**
   crosshair, outside charging. Enemies come from `getEnemies(activeUnit)`;
   worms come from `getAllUnits()`, not just the active squad.
3. Capture reads positions, sizes, HP, velocities, facing, turn number, angle,
   angle step, live gravity/wind, and the weapon's actual damage/radii. Power
   is the weapon's conversion of charge 20: **45 px/frame** in this build.
4. Terrain is the full `Scene.hitTestPoint(x, y)` occupancy map, including
   caves, overhangs, and permanent ground. It is packed per row, MSB first,
   zlib-compressed, then base64-encoded. Sampling has a roughly 4 ms/frame
   budget, with at most 65,536 samples per frame. Compression and serialization
   happen at completion; they are not covered by that sampling budget.
5. The bridge simulates reachable angles and returns the best estimated net
   immediate damage (enemies minus friendlies), breaking ties by fewest angle
   steps. No useful supported shot returns `null`, leaving aim unchanged.
6. Replies are received asynchronously, including split prefixes/bodies.
   Only one request is outstanding. Physical state, crosshair identity, and
   the user's original angle must still match before `setAngle` is called.
   Responses time out after ten seconds; the connection is reset so a late
   reply cannot be mistaken for a later request.
7. Snapshots are sent no more often than every two seconds, once terrain is
   available. Terrain is cached while physical state remains unchanged and
   invalidated on an unstable scene, unsupported state, or disconnect.

Aim is calculated **for a full-power shot**. Charge fully before firing to
match the prediction. The mod never changes charge or fires a weapon. Manual
aim changes while a request is pending cause its result to be discarded.
Large maps can require several seconds for initial terrain capture.

## Physics and scope

The simulator follows the supplied `GenericPhysicModel`/`AmmoPhysicModel`:
gravity normally adds **+1 px/frame²** after movement; horizontal wind is
`windPower / 1000`; each frame executes `int(max(abs(dx), abs(dy)))` substeps
using the unrounded maximum as divisor. Terrain is tested at each substep and
worm bodies every fourth substep. Units overlapping the projectile at spawn
are ignored until it leaves them. GroundBreaker's synchronous collision
listener explodes at the current collision pixel before movement rollback.
Left-facing world angles are in `[pi/2, 3*pi/2]`.

This is an **immediate-impact aim selector**, not the complete drown-analysis
engine described by the older `download/README.md`. It does not simulate
post-crater falling/rolling or shard RNG. Damage ranking uses the live weapon
damage/radius with the source's quadratic falloff and vertical unit-body rule;
it does not model armor, buffs, dodge, moving non-worm objects, or custom map
logic. Moving worm snapshots return `null`. These limits can affect which
angle is best even when the trajectory itself is accurate. Replay/device
comparison is still required before relying on predictions.

## Wire protocol

Each direction uses a four-byte unsigned **big-endian UTF-8 byte length**,
followed by exactly that many UTF-8 bytes. Requests are JSON objects with
`version: 1`; responses are JSON numbers (world radians) or `null`.
Lengths are bounded; malformed input closes the connection.

Request fields:

| Field | Meaning |
| --- | --- |
| `id`, `turn`, `version` | Diagnostic serial, turn, schema version |
| `shooter`, `worms[]` | ID, x/y, width/height, HP, speed_x/y, enemy flag |
| `direction`, `current_angle`, `angle_step` | Facing +/-1 and radians |
| `weapon`, `charge`, `power` | GroundBreaker, 20, 45 |
| `damage`, `damage_radius`, `explosion_radius` | Live primary ammo parameters |
| `gravity`, `wind_power`, `wind_ax` | Live force values |
| `terrain.width/height/water_y` | Scene geometry and water surface |
| `terrain.encoding` | `zlib-base64-bitset-msb` |
| `terrain.data` | Base64(zlib(row-padded bits)); 1=solid |

The snapshot serial is diagnostic. Since the response is a single number,
the client enforces one pending request per socket and reconnects on timeout.

## Verification and first device test

```sh
python3 -m unittest discover -s tests -v
adb logcat | grep -iE 'FugasAimMod|VerifyError|Security warwning'
```

The development checks cover AS3 compilation, ABC reassembly/re-disassembly,
all 22,073 ASASM files, unchanged unrelated class/script instruction templates,
SWF tag isolation, CWS/FWS equivalence, and the unchanged native patch. See
`BUILD_VERIFICATION.json`; template comparison normalizes method/label aliases
and undecoded dead-byte comments and is not an AVM2 runtime verifier. The
Python test suite has **16 tests**, covering physics, both facing directions,
terrain encoding, protocol framing/reconnects, and APK replacement boundaries.

On-device boot, login, actual socket access, AVM2 runtime verification,
crosshair behavior, and prediction accuracy **have not been tested here**.
There is no original APK or Android device in this workspace, so no signed
APK is supplied. Expected logs during a stable local Fugas turn:

```text
FugasAimMod v3: bridge ready; full-power GroundBreaker only
FugasAimMod: bridge connected
FugasAimMod: terrain captured <width>x<height>
FugasAimMod: applied full-power angle <radians>
```

A `no supported shot` message is a valid result. For failures, collect the
first `VerifyError`/FugasAimMod log line and the bridge terminal output. Compare
recorded full-power practice shots against predictions before further tuning.

## Rebuild

Sources are in `mod/FugasAimMod.as` and `scripts/bridge.py`. The checked-in
`mod/FugasAimMod.*.asasm` files are compiler-generated, not hand-maintained.
See `TOOLCHAIN.md` for the exact build dependencies and commands. Existing v2
boot/security patches are retained; v3 changes only the injected class. The
v2 branch and v2 deliverables remain the rollback point.
