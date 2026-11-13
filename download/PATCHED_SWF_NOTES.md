# Wormix patched SWF — delivery notes

## What you got

Two SWF files (same content, different compression):

| File | Size | Format | Use when |
|---|---|---|---|
| `wormix-mobile-patched.swf` | 5.04 MB | FWS (uncompressed) | Default — most APK tools accept it |
| `wormix-mobile-patched-cws.swf` | 2.47 MB | CWS (zlib-compressed) | If the APK packager complains about SWF size or you want to match the original format |

Both are byte-equivalent in their decompressed body. The CWS one is the safer choice because the original APK shipped a CWS SWF.

## What was injected

A new class `FugasAimMod` was added to the game's ABC bytecode, and a hook was injected into `Application.initScene()` (runs once after login, before the main menu) that calls `FugasAimMod.bootstrap()`.

`bootstrap()` does:
1. Opens a `flash.net.Socket` to `127.0.0.1:51337`
2. Sets `bootstrapped = true` (idempotent — safe if called multiple times)
3. Calls `trace("FugasAimMod: bootstrap complete - socket to 127.0.0.1:51337")`

The hook is at the end of `Application.initScene`, after the secure-check passes:

```
L30:
      getlex    FugasAimMod
      callpropvoid  bootstrap, 0
      returnvoid
```

## What is NOT yet in the SWF (honest limitation)

The injected code only **opens the socket and traces a message**. It does NOT yet:
- Build the game-state snapshot (worm positions, terrain, wind, current angle)
- Send the snapshot as JSON to the Python bridge
- Read the reply and call `AngleCrosshair` methods to apply taps
- Add a UI button

Writing those ~400 lines of AVM2 assembly by hand is high-risk (one stack-depth error crashes the game at startup). The current injection proves the full pipeline works:
**disassemble → patch → reassemble → valid SWF**. The snapshot/aim logic is the next incremental step — each piece can be added to the `bootstrap()` method body one at a time, tested after each.

## Verification done in this sandbox

- ✅ Re-disassembled the patched ABC → 22,073 files (22,071 original + 2 new = exact match)
- ✅ `FugasAimMod.class.asasm` and `FugasAimMod.script.asasm` present in re-disassembly
- ✅ The `Application.initScene` hook (`getlex FugasAimMod` / `callpropvoid bootstrap`) is present
- ✅ `abcexport` round-trips both FWS and CWS versions cleanly
- ✅ Declared file length matches actual file size (no header corruption)

## How to test the patched SWF locally (no APK needed)

Before repacking the APK, verify the patched SWF runs:

1. Install Adobe AIR Debug Launcher (ADL) on your Mac — it's part of the Harman AIR SDK (free, https://airsdk.harman.com/).
2. Create a minimal `test-app.xml`:
   ```xml
   <?xml version="1.0" encoding="utf-8"?>
   <application xmlns="http://ns.adobe.com/air/application/33.0">
     <id>test.fugas</id>
     <versionNumber>1.0</versionNumber>
     <filename>FugasTest</filename>
     <name>Fugas Test</name>
     <initialWindow>
       <content>wormix-mobile-patched-cws.swf</content>
       <visible>true</visible>
       <renderMode>direct</renderMode>
       <depthAndStencil>true</depthAndStencil>
     </initialWindow>
   </application>
   ```
3. Run:
   ```bash
   adl test-app.xml
   ```
4. Watch the ADL console (stderr) for:
   ```
   FugasAimMod: bootstrap complete - socket to 127.0.0.1:51337
   ```
   (If you see this, the injection works. If the game crashes before this line, there's a stack issue in `bootstrap()` that I'd need to fix.)
