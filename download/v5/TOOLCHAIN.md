# Build toolchain

The delivered AS3 was compiled with Apache Flex rather than handwritten AVM2.
RABCDAsm then replaced the existing FugasAimMod class, added FugasDiagnostics,
and inserted startup checkpoints in MobileMain/Application in the supplied v2 ABC.
Flex generates stack/local/scope declarations and exception tables.

The Linux build used these inputs:

| Dependency | URL | SHA-256 |
| --- | --- | --- |
| DMD 2.109.0 | https://downloads.dlang.org/releases/2.x/2.109.0/dmd.2.109.0.linux.tar.xz | `968cb7b23744447eb1a9654780c1edbe8248a696b132d3cd49abc2c6a1aad090` |
| Apache Flex 4.16.1 | https://archive.apache.org/dist/flex/4.16.1/binaries/apache-flex-sdk-4.16.1-bin.tar.gz | `17fda7ac8d3e476cad3127f345455ef316acfb87c6f4322e5897bd8d9b09388e` |
| Flash Player 11.1 API SWC | https://raw.githubusercontent.com/nexussays/playerglobal/master/11.1/playerglobal.swc | `2bbd5ffff3bb20c117db7206080079479b04c4b55d68dd21ab31b6566c99fb6b` |
| RABCDAsm source | https://codeload.github.com/CyberShadow/RABCDAsm/zip/8ed623a3225ec9947f75f50bc78f5d2412a0802d | `57f933f39edcef53d65fd9b162816d819dfc6ee0a45a10094100360e0f6cbaf5` |

RABCDAsm revision: `8ed623a3225ec9947f75f50bc78f5d2412a0802d`.
The playerglobal mirror is only a compile-time API definition, not a runtime
redistribution; verify its checksum if downloading the moving `master` URL.
Java is needed for Flex; a C compiler/linker is needed to build RABCDAsm.

Extract the tools outside the repository, verify checksums, then patch/build
RABCDAsm (substitute your own absolute directories):

```sh
python3 scripts/patch_rabcdasm.py /path/to/RABCDAsm
export PATH="/path/to/dmd2/linux/bin64:$PATH"
cd /path/to/RABCDAsm
rdmd build_rabcdasm.d rabcasm rabcdasm abcexport abcreplace
```

The `dumpDouble` fix writes exact hexadecimal double literals (`%.13a`) and
avoids the upstream decimal round-trip assertion. This build does not require
LZMA; a missing optional LZMA development library does not prevent CWS/FWS work.

From the repository root (or the unpacked bundle):

```sh
python3 scripts/build_v5.py \
  --rabcdasm /path/to/RABCDAsm \
  --flex /path/to/apache-flex-sdk \
  --playerglobal /path/to/playerglobal.swc
python3 -m unittest discover -s tests -v
```

`build_mod.py` invokes compc with `-load-config=` and the explicit SWC, so no
AIR/Flex UI framework installation is required. Target: Flash Player 11.1,
SWF version 14. Both compiled mod classes/scripts are imported from the SWC;
the generated Flex wrapper Sprite is excluded. Traces are explicitly retained.

Build inputs are the original Phase 1 **patched** FWS at
`download/wormix-mobile-patched.swf`, native original at `download/libCore.so`,
and patched native library at `download/libCore.patched.so` (or bundle root).
They are included in the bundle so build checks/tests do not depend on an
original APK. The original unpatched game SWF is not required.

Outputs go to `download/v5/` by default in the repository. When rebuilding
from the standalone bundle, add `--output .` to update its root SWFs and
verification report; its existing `repack_apk.sh` then uses that rebuilt CWS.

The build checks:

- FugasAimMod source compilation, ABC assembly, and re-disassembly.
- Class/script instruction templates outside FugasAimMod, MobileMain and Application stay unchanged after
  normalizing method-reference aliases, labels, and undecoded dead-byte comments.
- Exactly one SWF tag changes: the game's DoABC. Other tag payloads are identical.
- CWS decompresses to the exact FWS result.
- The native library retains only the existing v2 four-byte NOP patch.

RABCDAsm may reorder constant pools and method IDs. Rebuild hashes can differ;
the supplied `BUILD_VERIFICATION.json` identifies this delivered build. Neither
compilation nor re-disassembly proves Android runtime behavior. The full game
requires its original AIR environment; no on-device test was available.

For v5, include both FugasAimMod and FugasDiagnostics; keep trace calls. See README.md for v5-specific commands and verification limits.
