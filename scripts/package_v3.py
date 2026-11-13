#!/usr/bin/env python3
"""Build the standalone v3 runtime/source bundle from the repository."""
import hashlib
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
V3 = ROOT / "download/v3"


def main():
    files = {name: V3 / name for name in ["README.md", "TOOLCHAIN.md", "BUILD_VERIFICATION.json",
             "repack_apk.sh", "wormix-mobile-patched.swf", "wormix-mobile-patched-cws.swf"]}
    files["libCore.patched.so"] = ROOT / "download/libCore.patched.so"
    # Baseline inputs make compiler checks and the full tests reproducible.
    files["download/libCore.so"] = ROOT / "download/libCore.so"
    files["download/wormix-mobile-patched.swf"] = ROOT / "download/wormix-mobile-patched.swf"
    for name in ["bridge.py", "repack_zip.py", "build_mod.py", "patch_rabcdasm.py"]:
        files["scripts/" + name] = ROOT / "scripts" / name
    for path in (ROOT / "mod").glob("FugasAimMod.*"):
        files["mod/" + path.name] = path
    for path in (ROOT / "tests").glob("test_*.py"):
        files["tests/" + path.name] = path
    target = ROOT / "download/wormix-fugas-patch-v3.zip"
    checksums = []
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, path in sorted(files.items()):
            data = path.read_bytes()
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 13, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            archive.writestr(info, data, compresslevel=9)
            checksums.append(hashlib.sha256(data).hexdigest() + "  " + name)
        archive.writestr("SHA256SUMS", "\n".join(checksums) + "\n")
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() is not None:
            raise ValueError("bundle CRC failure")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix(".zip.sha256").write_text(digest + "  " + target.name + "\n")
    print(f"{target.name}: {target.stat().st_size:,} bytes, {len(files)} payload files")
    print("SHA256:", digest)


if __name__ == "__main__":
    main()
