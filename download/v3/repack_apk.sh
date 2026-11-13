#!/usr/bin/env bash
# ARM64 only. Requires Python 3, Android SDK zipalign/apksigner, and a keystore.
set -euo pipefail

ORIGINAL_APK="${1:?usage: repack_apk.sh original.apk [signed-output.apk]}"
HERE="$(cd -- "$(dirname -- "$0")" && pwd)"
OUTPUT="${2:-$PWD/wormix-v3-signed.apk}"
PYTHON="${PYTHON:-python3}"
KEYSTORE="${KEYSTORE:-$HOME/wormix-debug.keystore}"
KEY_ALIAS="${KEY_ALIAS:-wormix}"
STORE_PASS="${STORE_PASS:-wormixdebug}"
KEY_PASS="${KEY_PASS:-$STORE_PASS}"
export STORE_PASS KEY_PASS
command -v zipalign >/dev/null
command -v apksigner >/dev/null
test -f "$KEYSTORE"
if [ -e "$OUTPUT" ]; then
    echo "Output already exists; choose another filename: $OUTPUT" >&2
    exit 1
fi
WORK="$(mktemp -d "${TMPDIR:-/tmp}/wormix-v3.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

# The standalone bundle has scripts beside the SWF; the repo keeps them at root.
REPACK="$HERE/scripts/repack_zip.py"
if [ ! -f "$REPACK" ]; then REPACK="$HERE/../../scripts/repack_zip.py"; fi
NATIVE="$HERE/libCore.patched.so"
if [ ! -f "$NATIVE" ]; then NATIVE="$HERE/../libCore.patched.so"; fi
"$PYTHON" "$REPACK" "$ORIGINAL_APK" "$WORK/unsigned.apk" \
    --swf "$HERE/wormix-mobile-patched-cws.swf" --native "$NATIVE"
zipalign -p -f 4 "$WORK/unsigned.apk" "$WORK/aligned.apk"
apksigner sign --ks "$KEYSTORE" --ks-key-alias "$KEY_ALIAS" \
    --ks-pass env:STORE_PASS --key-pass env:KEY_PASS \
    --out "$OUTPUT" "$WORK/aligned.apk"
apksigner verify --verbose "$OUTPUT"
zipalign -c -p 4 "$OUTPUT"
echo "Signed APK: $OUTPUT"
echo "Install on an ARM64 device: adb install -r \"$OUTPUT\""
echo "If the installed app uses another signer, back up its data before replacing it."
