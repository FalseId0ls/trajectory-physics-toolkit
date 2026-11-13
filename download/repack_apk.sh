#!/usr/bin/env bash
# =============================================================================
# repack_apk.sh v2 — Swap BOTH the patched SWF and patched libCore.so into the
# original Wormix APK, zipalign, re-sign, and install on Android.
#
# This version fixes the Adobe AIR native signature-integrity check that killed
# the v1 repack: libCore.so has a 4-byte NOP patch (tbz @0x79f4f4 -> nop) that
# forces the verifySignature result to always pass, so a re-signed APK boots.
#
# Prerequisites (install once on your Mac):
#   brew install apktool
#   brew install --cask android-commandlinetools   # zipalign + apksigner
#   brew install --cask zulu@17                     # Java 17 for apksigner
#
# Create a debug keystore once:
#   keytool -genkeypair -v -keystore ~/wormix-debug.keystore \
#     -alias wormix -keyalg RSA -keysize 2048 -validity 10000 \
#     -storepass wormixdebug -keypass wormixdebug \
#     -dname "CN=WormixMod, OU=Dev, O=Self, L=City, ST=State, C=US"
# =============================================================================

set -euo pipefail

ORIGINAL_APK="${1:?usage: repack_apk.sh <original.apk>}"
# Edit these paths if you keep the deliverables elsewhere:
PATCHED_SWF="$(dirname "$0")/wormix-mobile-patched-cws.swf"
PATCHED_SO="$(dirname "$0")/libCore.patched.so"
KEYSTORE="${HOME}/wormix-debug.keystore"
STORE_PASS="wormixdebug"
KEY_ALIAS="wormix"
KEY_PASS="wormixdebug"

WORK="/tmp/wormix_repack"
rm -rf "$WORK" && mkdir -p "$WORK"

echo "=== [1/6] Decompile the original APK ==="
apktool d -f -o "$WORK/app" "$ORIGINAL_APK"

echo
echo "=== [2/6] Replace the game SWF (assets/*.swf) ==="
SWF_TARGET=$(find "$WORK/app/assets" -name "*.swf" | head -1)
if [ -z "$SWF_TARGET" ]; then
  echo "ERROR: no .swf found under $WORK/app/assets/"; exit 1
fi
echo "  replacing: $SWF_TARGET"
cp "$PATCHED_SWF" "$SWF_TARGET"

echo
echo "=== [3/6] Replace libCore.so in EVERY lib/<abi>/ directory ==="
SO_COUNT=0
for SO in "$WORK/app/lib"/*/libCore.so; do
  if [ -f "$SO" ]; then
    echo "  replacing: $SO"
    cp "$PATCHED_SO" "$SO"
    SO_COUNT=$((SO_COUNT+1))
  fi
done
if [ "$SO_COUNT" -eq 0 ]; then
  echo "ERROR: no libCore.so found under $WORK/app/lib/*/"; exit 1
fi
echo "  replaced libCore.so in $SO_COUNT ABI dir(s)"

echo
echo "=== [4/6] Rebuild the APK ==="
apktool b -o "$WORK/wormix-patched-unsigned.apk" "$WORK/app"

echo
echo "=== [5/6] Zipalign ==="
ZIPALIGN=$(command -v zipalign || echo "${ANDROID_HOME:-$HOME/Library/Android/sdk}/build-tools/33.0.0/zipalign")
"$ZIPALIGN" -f -v 4 \
  "$WORK/wormix-patched-unsigned.apk" \
  "$WORK/wormix-patched-aligned.apk" >/dev/null

echo
echo "=== [6/6] Sign ==="
APKSIGNER=$(command -v apksigner || echo "${ANDROID_HOME:-$HOME/Library/Android/sdk}/build-tools/33.0.0/apksigner")
"$APKSIGNER" sign \
  --ks "$KEYSTORE" --ks-key-alias "$KEY_ALIAS" \
  --ks-pass "pass:$STORE_PASS" --key-pass "pass:$KEY_PASS" \
  --out "$WORK/wormix-patched-signed.apk" \
  "$WORK/wormix-patched-aligned.apk"

echo
echo "=== DONE ==="
ls -la "$WORK/wormix-patched-signed.apk"

echo
echo "=== Install ==="
echo "  adb install -r $WORK/wormix-patched-signed.apk"
echo "If INSTALL_FAILED_UPDATE_INCOMPATIBLE, uninstall the official Wormix first:"
echo "  adb uninstall air.ru.pragmatix.wormix.mobile"
echo "  adb install $WORK/wormix-patched-signed.apk"
