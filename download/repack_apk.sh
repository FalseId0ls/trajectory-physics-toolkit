#!/usr/bin/env bash
# =============================================================================
# repack_apk.sh — Replace the game SWF inside the original Wormix APK and
# re-sign it for sideloading on Android.
#
# Run this on your Mac. Prerequisites (install once):
#
#   brew install apktool          # for APK disassembly/reassembly
#   brew install apksigner         # for re-signing (part of Android build-tools)
#   brew install --cask zulu@17    # Java 17 (apksigner needs it)
#   # OR install Android Studio which bundles all of the above.
#
# You also need a keystore. Create one once:
#   keytool -genkeypair -v -keystore wormix-debug.keystore \
#     -alias wormix -keyalg RSA -keysize 2048 -validity 10000 \
#     -storepass wormixdebug -keypass wormixdebug \
#     -dname "CN=WormixMod, OU=Dev, O=Self, L=City, ST=State, C=US"
# =============================================================================

set -euo pipefail

# === CONFIG — edit these paths ===
ORIGINAL_APK="$1"                                    # e.g. ~/Downloads/wormix.apk
PATCHED_SWF="/home/z/my-project/download/wormix-mobile-patched-cws.swf"
# (copy this file from the download folder to your Mac first)
KEYSTORE="$HOME/wormix-debug.keystore"
STORE_PASS="wormixdebug"
KEY_ALIAS="wormix"
KEY_PASS="wormixdebug"
# ==================================

WORK="/tmp/wormix_repack"
rm -rf "$WORK" && mkdir -p "$WORK"

echo "=== [1/5] Decompile the original APK ==="
apktool d -f -o "$WORK/app" "$ORIGINAL_APK"
echo "Decompiled to $WORK/app"

echo
echo "=== [2/5] Find and replace the game SWF ==="
# The SWF is at assets/META-INF/AIR/extensions/... no — it's at the APK's
# assets/ root, named after the AIR content tag. Common names:
SWF_CANDIDATES=(
  "$WORK/app/assets/bin/MobileMain.swf"
  "$WORK/app/assets/bin/wormix-mobile.swf"
  "$WORK/app/assets/MobileMain.swf"
  "$WORK/app/assets/wormix-mobile.swf"
  "$WORK/app/assets/_MobileMain.swf"
)
TARGET=""
for c in "${SWF_CANDIDATES[@]}"; do
  if [ -f "$c" ]; then TARGET="$c"; break; fi
done

if [ -z "$TARGET" ]; then
  echo "SWF not found at expected paths. Listing all .swf in assets/:"
  find "$WORK/app/assets" -name "*.swf" -exec ls -la {} \;
  echo "Pick the right one (the largest, usually 2-5 MB) and set TARGET manually."
  exit 1
fi
echo "Replacing: $TARGET"
cp "$PATCHED_SWF" "$TARGET"

echo
echo "=== [3/5] Rebuild the APK ==="
apktool b -o "$WORK/wormix-patched-unsigned.apk" "$WORK/app"
echo "Built: $WORK/wormix-patched-unsigned.apk"

echo
echo "=== [4/5] Zipalign (required by Android) ==="
ZIPALIGN=$(command -v zipalign || echo "$ANDROID_HOME/build-tools/33.0.0/zipalign")
if [ ! -x "$ZIPALIGN" ]; then
  echo "zipalign not found. Install Android SDK build-tools, or run:"
  echo "  brew install --cask android-commandlinetools"
  exit 1
fi
"$ZIPALIGN" -f -v 4 \
  "$WORK/wormix-patched-unsigned.apk" \
  "$WORK/wormix-patched-aligned.apk"

echo
echo "=== [5/5] Sign with your debug keystore ==="
APKSIGNER=$(command -v apksigner || echo "$ANDROID_HOME/build-tools/33.0.0/apksigner")
"$APKSIGNER" sign \
  --ks "$KEYSTORE" \
  --ks-key-alias "$KEY_ALIAS" \
  --ks-pass "pass:$STORE_PASS" \
  --key-pass "pass:$KEY_PASS" \
  --out "$WORK/wormix-patched-signed.apk" \
  "$WORK/wormix-patched-aligned.apk"

echo
echo "=== DONE ==="
echo "Signed APK: $WORK/wormix-patched-signed.apk"
ls -la "$WORK/wormix-patched-signed.apk"

echo
echo "=== Install on your phone ==="
echo "1. Enable USB debugging on the phone (Settings → Developer options)"
echo "2. Connect via USB"
echo "3. Run:"
echo "   adb install -r $WORK/wormix-patched-signed.apk"
echo
echo "If 'INSTALL_FAILED_UPDATE_INCOMPATIBLE' — uninstall the official Wormix first:"
echo "   adb uninstall air.ru.pragmatix.wormix.mobile"
echo "   adb install $WORK/wormix-patched-signed.apk"
