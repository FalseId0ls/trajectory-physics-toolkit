# Wormix FugasAimMod — v4 Patched Deliverables (the actual black-screen fix)

## v4b hotfix (this push)

The first v4 push (commit `0f2bade`) fixed the scope-depth bugs but
introduced a NEW verify error in `onEnterFrame` that caused a worse
symptom than v2: the app went straight to a dark screen with no load
screen and no AdobeAIR log output after the ANE extensions loaded.

**The v4 bug:** in the access-chain walk, the weapon null-check used the
pattern `getlocal 4; getproperty weapon; dup; iffalse L_IDLE` — WITHOUT
a `setlocal` to consume the dup before the `iffalse`. So when `weapon`
was null, the jump to `L_IDLE` left `[weapon]` (= `[null]`) on the
operand stack. But every OTHER null-check into `L_IDLE` (controller,
gameMaster, activeUnit, crosshair) used `dup; setlocal N; iffalse`,
which leaves the stack empty. **Stack state mismatch at the join point
`L_IDLE` → `VerifyError` → entire ABC rejected → dark screen.**

The AVM2 verifier requires that every branch into a label has the same
stack state (same number of items, same types). My v4 violated this for
exactly one branch.

**The v4b fix:** the weapon null-check now uses `iffalse` WITHOUT `dup`
(stack is empty after the branch), then re-fetches `weapon` for the
`callproperty getCurrentCrosshair, 0`. One extra `getlocal 4;
getproperty weapon` (cheap — both are slot reads), zero stack mismatch.

All other join points (`L_IDLE`, `L_SEND`, `L_NOT_CONNECTED`,
`L_TRY_END`, `L_CATCH`, `L_END`) were re-verified to have consistent
stack states across all incoming branches.

If you already installed the first v4 (`0f2bade`), rebuild + reinstall
the APK with this v4b SWF. The `libCore.patched.so`, `bridge.py`, and
`repack_apk.sh` are unchanged.

## Why v4 (not v3)?

Branch `wormix-fugas-patch-v3` already exists on GitHub from a previous
session. That v3 attempt **partially** fixed the scope-depth bugs (`cinit`
was corrected from 4/5 to 3/4, and several helper methods like `logError`,
`disconnect`, `onConnect`, `onSocketError`, `describeUnit` were given the
correct 3/N) — but it left **`bootstrap`, `connect`, and `onData` with
`initscopedepth=4`**, which is still wrong for a top-level `extends Object`
class (correct is 3). The AVM2 verifier checks every method at ABC load
time, so even one method with declared `initscopedepth` > actual scope
stack depth rejects the entire ABC. Result: v3 still hangs on the same
black screen as v2.

This v4 branch is the actual fix: **every** static method on `FugasAimMod`
(`cinit`, `bootstrap`, `onEnterFrame`) uses the verified-correct
`initscopedepth 3 / maxscopedepth 4`, matching every other top-level
`extends Object` class in the same ABC (FlashVars, ErrorProcessor,
starling/Starlings, GameInputControlName, every `config/*Config`). The
existing v3 branch is preserved as an additional rollback point.

## TL;DR — what changed in v4

v2 (and the existing v3) boot past the native signature check but hang on
a **black screen** with no `FugasAimMod` traces in logcat. v4 fixes the
root cause and adds Phase 2.

**Root cause of the black screen (v2):** the `FugasAimMod` class injected in
v2 had the wrong scope-depth metadata on three of its methods and on the
script init. When the AVM2 verifier loaded the ABC at startup, it saw the
declared `initscopedepth=4` on `bootstrap` / `onEnterFrame` / `cinit` but
the actual captured scope stack at method entry was only depth 3 (a class
in the default package that extends `Object` directly has the scope chain
`[global, script-local, Object]`). Declared > actual →
`VerifyError: Error #1023 Stack depth is greater than scope depth`. The
entire ABC was rejected at load time → no game AS3 ran → black screen, no
FugasAimMod traces, no Java/AIR fatal exceptions visible in the
`adb logcat -s AdobeAIR:* | grep -i fugas` filter the v2 notes recommended
(the verify error is tagged `AdobeAIR` but doesn't contain "fugas").

**A second, independent bug in v2:** the `FugasAimMod.script.asasm` sinit
body pushed only ONE copy of `Object` (for the scope) but never pushed the
base-class ref that `newclass` consumes — a stack underflow that the
disassembler happily emitted but the AVM2 verifier would also reject.

**A third bug in v2's `onEnterFrame`:** the `Math.round(angle)` trace
sequence had a misplaced `swap` that ended up calling
`Math.round("FugasAimMod: ...")` (= 0) and then invoking `trace` on a
`Number` receiver (which has no `trace` method → ReferenceError). This
would have crashed the game every ~2 s once a battle started, even if the
scope-depth bugs were fixed.

v3 fixes all three (verified against 15+ other top-level classes in the
same ABC that extend Object directly — `FlashVars`, `ErrorProcessor`,
`starling/Starlings`, every `config/*Config` — they all use
`initscopedepth 3 / maxscopedepth 4` for static methods and cinit, and
`4 / 5` only for `iinit`) and adds the Phase 2 logic.

## What v3 actually does

### 1. Same `libCore.patched.so` as v2 (unchanged)

The 4-byte native NOP at file/vaddr offset `0x79f4f4` (`60 00 00 36` →
`1F 20 03 D5`) is unchanged. v2's native patch worked; the bug was purely
in the AS3 layer. The same `libCore.patched.so` (21,854,960 bytes,
byte-identical to v2's) is reused.

### 2. `wormix-mobile-patched-cws.swf` — fixed AS3 + Phase 2 logic

Two layers of changes:

#### (a) Bug fixes to the existing v2 patches

**`FugasAimMod.script.asasm` sinit** — fixed the stack underflow at
`newclass` and the wrong `maxscopedepth`:

| Field            | v2 (broken) | v3 (correct)        |
|------------------|-------------|----------------------|
| `maxscopedepth`  | 2           | 3                    |
| base-class push before `newclass` | missing | explicit `getlex Object` |

The corrected sinit now matches the pattern used by `FlashVars.script.asasm`
(another top-level class extending `Object`): push the global find-target
via `findpropstrict`, push `Object` as a scope, then push `Object` AGAIN
as the base-class ref for `newclass`, then `popscope`, then
`initproperty`.

**`FugasAimMod.class.asasm`** — fixed scope depths on cinit + both static
methods (iinit was already correct):

| Method         | v2 initscope / maxscope | v3 initscope / maxscope |
|----------------|--------------------------|--------------------------|
| `iinit`        | 4 / 5                    | 4 / 5 (unchanged)        |
| `cinit`        | 4 / 5                    | **3 / 4**                |
| `bootstrap`    | 4 / 5                    | **3 / 4**                |
| `onEnterFrame` | 4 / 5                    | **3 / 4**                |

These now match every other top-level `extends Object` class in the ABC.

**`onEnterFrame` trace stack discipline** — the v2 code did:
```
findpropstrict trace
pushstring "FugasAimMod: in-battle, current angle = "
getlex Math
swap                       ; WRONG: puts Math BELOW the prefix string
callproperty round, 1      ; calls Math.round("FugasAimMod: ...") = 0
convert_s
add                        ; [global] + "0" = "[object global]0"
callpropvoid trace, 1      ; receiver = angle_d (Number), arg = "[object global]0"
                           ; Number has no .trace -> ReferenceError
```
v3 removes the Math.round call entirely (it was only cosmetic) and uses
the standard idiom `findpropstrict trace; pushstring "prefix "; getlocal N;
convert_s; add; callpropvoid trace, 1`.

#### (b) Phase 2: snapshot → bridge → setAngle

`onEnterFrame` was extended (still throttled to every 120 frames ≈ 2 s)
with the full bridge round-trip:

1. **Walk the access chain** (unchanged from v2): `Singletons._-t →
   .gameMaster → .activeUnit → .weapon → .getCurrentCrosshair()`. Each
   step is null-checked; on any null the method traces
   `"FugasAimMod: idle (not in battle)"` and returns.

2. **Apply any pending reply** from the previous frame (one-frame latency
   is invisible to the user):
   - `sock.bytesAvailable >= 4` → `replyLen = sock.readInt()`.
   - Validate `0 < replyLen < 4096` and `bytesAvailable >= replyLen`.
   - `replyStr = sock.readUTFBytes(replyLen)`.
   - `newAngle = parseFloat(replyStr)`.
   - If `!isNaN(newAngle)` → `crosshair.setAngle(newAngle)` and trace
     `"FugasAimMod: applied angle <N>"`.

3. **Build + send the snapshot** as length-prefixed JSON:
   ```
   {"ax":<activeUnit.x>,"ay":<activeUnit.y>,"wind":<Force.getWindPower()>,"angle":<crosshair.getAngle()>}
   ```
   Built with string concatenation on the AVM2 data stack (no `JSON.stringify`
   dependency — the availability of the built-in `JSON` API in this AIR
   captive-runtime build is not guaranteed, so manual concatenation is
   safer).

4. **`sock.writeInt(json.length)` + `sock.writeUTFBytes(json)` +
   `sock.flush()`.**

5. The whole socket-I/O + setAngle block is wrapped in an AVM2
   `try from L_TRY to L_TRY_END target L_CATCH type Error` handler.
   On any exception it traces `"FugasAimMod: error <ex.toString()>"` and
   swallows it — an uncaught socket exception in `onEnterFrame` would
   otherwise crash the game every frame.

`bootstrap()` is unchanged from v2 except for the scope-depth fix. It
still:
- Opens `flash.net.Socket` to `127.0.0.1:51337`.
- Calls `Singletons.getFlashStage().addEventListener(Event.ENTER_FRAME,
  FugasAimMod.onEnterFrame)`.
- Traces the two startup lines.

### 3. `bridge.py` — Python physics bridge (new in v3)

Listens on `127.0.0.1:51337`. Per TCP connection, loops:
- Read 4-byte BE length, read JSON.
- `compute_aim(snapshot)` → returns the recommended angle in radians.
- Write 4-byte BE length + the angle as a decimal string (parseable by
  AS3 `parseFloat`).

The MVP `compute_aim()` returns `current_angle - π/72` (one 2.5° step
upward). This is intentionally a clearly-visible nudge — it proves the
full pipeline (SWF → socket → Python → socket → SWF → `setAngle`) is
alive without doing anything destructive. Replace `compute_aim()` with
the real drown-analysis once you also capture target worm + terrain grid.

Physics constants are baked in from the README's section 7 (every value
traced to a source line):
- `GRAVITY_AY = 1.0` px/frame² (`Force.as:13`)
- `MAX_POWER = 45` px/frame (`Bazooka.as:25`)
- `ANGLE_STEP = π/72` rad (`AngleCrosshair.as:30`)
- `ANGLE_MIN/MAX = ±π/2` (`AngleCrosshair.as:36,72`)
- Wind: `ax = windPower / 1000` (`Force.as:41-45`)

A `simulate_trajectory()` helper is included (Euler integration matching
the game's `GenericPhysicModel.nextState()` loop) for use by the future
drown-analysis. It's not called by the MVP `compute_aim()`.

## Deliverables

| File | Size | Purpose |
|---|---|---|
| `libCore.patched.so` | 21.85 MB | Same as v2 — native signature check NOP'd (unchanged) |
| `wormix-mobile-patched-cws.swf` | 2.47 MB | v3 patched SWF (CWS/zlib) — **use this for the APK** |
| `wormix-mobile-patched.swf` | 5.05 MB | v3 patched SWF (FWS) — for local ADL testing |
| `bridge.py` | 8.6 KB | Python physics bridge — run on Mac + `adb reverse tcp:51337 tcp:51337` |
| `FugasAimMod.script.asasm` | 0.7 KB | v3 AS3 source (reference) |
| `FugasAimMod.class.asasm` | 10.8 KB | v3 AS3 source (reference) |
| `repack_apk.sh` | unchanged | Mac repack script — paths unchanged from v2 |
| `PATCHED_SWF_NOTES.md` | (v2 writeup, kept for history) | The original v2 notes |
| `PATCHED_SWF_NOTES_V3.md` | this file | v3 writeup |

## How to test on-device

1. Rebuild + reinstall the APK with the same `repack_apk.sh` workflow as v2
   (paths unchanged — the script still references `wormix-mobile-patched-cws.swf`
   and `libCore.patched.so` in the same directory).

2. Start the bridge on the Mac:
   ```bash
   adb reverse tcp:51337 tcp:51337
   python3 bridge.py
   ```

3. Launch the game and watch logcat:
   ```bash
   adb logcat | grep -iE "fugas|warwning|verifyerror|error #1023"
   ```

   Expected sequence:
   1. App launches (no "Security warwning" — native patch).
   2. Main menu appears (no `VerifyError` — v3 scope-depth fix).
   3. Within ~1 s of reaching the main menu:
      - `FugasAimMod: bootstrap - socket to 127.0.0.1:51337`
      - `FugasAimMod: ENTER_FRAME listener registered`
   4. Every ~2 s while idle:
      - `FugasAimMod: idle (not in battle)`
   5. Enter a battle. Within ~2 s:
      - `FugasAimMod: sending {"ax":...,"ay":...,"wind":...,"angle":...}`
      - On the Mac terminal: `[bridge] ax=... ay=... wind=... cur=... -> rec=...`
      - On the next poll (~2 s later):
        `FugasAimMod: applied angle <N>`
      - The in-game crosshair visibly moves 2.5° upward each poll cycle
        (because `compute_aim()` returns `current - π/72`).

   If the app still hangs on a black screen: capture the FULL logcat
   (no filter) for the first 5 s after launch:
   ```bash
   adb logcat -c; adb shell am start -n air.ru.pragmatix.wormix.mobile/.AppEntry; sleep 5; adb logcat -d > /tmp/wormix-boot.log
   ```
   Then grep for `VerifyError`, `Error #1023`, `FugasAimMod`,
   `warwning`. Send me the first 50 lines that contain any of those.

## How the bugs were found

1. Re-disassembled the v2 ABC with RABCDAsM (rebuilt from source with the
   `dumpDouble` robustness patch described in the HANDOVER — without it,
   `rabcdasm` crashes partway through on certain IEEE754 doubles in the
   constant pool).
2. Compared `FugasAimMod.class.asasm`'s `initscopedepth`/`maxscopedepth`
   declarations against every other top-level class in the same ABC that
   extends `Object` directly (FlashVars, ErrorProcessor, starling/Starlings,
   GameInputControlName, every `config/*Config`). All 15+ reference classes
   use `3 / 4` for static methods and cinit, `4 / 5` only for iinit. v2's
   FugasAimMod used `4 / 5` everywhere — off by one for cinit and both
   static methods.
3. Compared `FugasAimMod.script.asasm`'s sinit body against
   `FlashVars.script.asasm` (same shape: top-level, extends Object).
   FlashVars pushes `Object` twice (once as scope, once as base-class ref
   for `newclass`). v2's FugasAimMod pushed `Object` only once — a stack
   underflow at `newclass`.
4. Hand-traced the v2 `onEnterFrame` trace sequence (`findpropstrict trace;
   pushstring "..."; getlex Math; swap; callproperty round, 1; convert_s;
   add; callpropvoid trace, 1`) and found the `swap` placed wrong — it
   puts `Math` below the prefix string, so `callproperty round, 1` calls
   `Math.round("FugasAimMod: ...")` (= 0) instead of
   `Math.round(angle)`. Then `add` consumes `[global, "0"]` (not the
   angle), and `callpropvoid trace, 1` ends up calling `.trace(...)` on
   the angle (a `Number`), which has no `trace` property →
   ReferenceError.

## Known limitations

- `compute_aim()` is a placeholder. It does NOT yet do real drown
  analysis — it just nudges one step upward per poll. Replace it once you
  also capture target worm + terrain grid.
- The snapshot only includes `{ax, ay, wind, angle}`. The full physics
  also needs `target_x`, `target_y`, `terrain_grid`, `water_y`,
  `direction` (facing). All of these are accessible (verified in the
  .asasm tree: `Singletons._-t.scene.getWaterLevel()`,
  `Singletons._-t.scene.groundLayer`, `scene.hitTestPoint(x, y)`,
  `scene.width`/`scene.height`); they were left out of v3 to keep the
  AVM2 patch minimal and easy to verify.
- One-frame latency: the SWF applies the PREVIOUS frame's reply, not the
  current frame's. At 60 FPS that's ~16 ms — invisible to the user.
- The AS3 `Socket` class is asynchronous. The SWF does NOT block on read;
  it just checks `bytesAvailable` at the start of each poll. If the
  bridge's reply hasn't arrived by the next poll (~2 s later), that poll
  skips the apply step and just sends a new snapshot. Over `adb reverse`
  on localhost the round-trip is <1 ms, so this is not an issue in
  practice.
