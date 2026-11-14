#!/usr/bin/env python3
"""Package the v5 candidate and all inputs required for its build/tests."""
import hashlib
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
V5 = ROOT / "download/v5"


def main():
    names = ["README.md", "TOOLCHAIN.md", "BUILD_VERIFICATION.json", "TEST_VERIFICATION.json",
             "repack_apk.sh", "wormix-mobile-patched.swf", "wormix-mobile-patched-cws.swf"]
    files = {name: V5 / name for name in names}
    files["libCore.patched.so"] = ROOT / "download/libCore.patched.so"
    files["download/libCore.so"] = ROOT / "download/libCore.so"
    files["download/wormix-mobile-patched.swf"] = ROOT / "download/wormix-mobile-patched.swf"
    findings = ROOT / "download/FINDINGS_false_negatives.md"
    if findings.exists():
        files["FINDINGS_false_negatives.md"] = findings
    for name in ["bridge.py", "drown_solver.py", "shards.py", "inspect_apks.py", "repack_zip.py",
                 "build_mod.py", "build_v5.py", "patch_rabcdasm.py"]:
        files["scripts/" + name] = ROOT / "scripts" / name
    for path in (ROOT / "mod/v5").glob("*"):
        if path.is_file():
            files["mod/v5/" + path.name] = path
    for path in (ROOT / "tests").rglob("*"):
        if path.suffix in (".py", ".as") and "__pycache__" not in path.parts:
            files[str(path.relative_to(ROOT))] = path
    target = ROOT / "download/wormix-fugas-patch-v5.zip"
    sums = []
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, path in sorted(files.items()):
            data = path.read_bytes()
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 13, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            archive.writestr(info, data, compresslevel=9)
            sums.append(hashlib.sha256(data).hexdigest() + "  " + name)
        archive.writestr("SHA256SUMS", "\n".join(sums) + "\n")
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix(".zip.sha256").write_text(digest + "  " + target.name + "\n")
    print(f"{target.name}: {target.stat().st_size:,} bytes, {len(files)} payload files")
    print("SHA256:", digest)


if __name__ == "__main__":
    main()
