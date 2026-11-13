#!/usr/bin/env python3
"""Replace the game SWF and the matching ARM64 runtime without decoding resources."""
import argparse
import hashlib
from pathlib import Path
import re
import zipfile

ORIGINAL_LIB_SHA256 = "c41a3b6a18cfb0245c32a07596ea782f27de1da54ea63dd68bc5509594d41c93"
PATCHED_LIB_SHA256 = "b62b188967dec1c855b5b589b1aaaab353bb40718e23a36691fb8c35c9730c69"
ARM64_PATH = "lib/arm64-v8a/libCore.so"


def repack(original: Path, output: Path, swf: Path, native: Path) -> None:
    if output.resolve() == original.resolve():
        raise ValueError("output must not overwrite the original APK")
    native_bytes = native.read_bytes()
    if hashlib.sha256(native_bytes).hexdigest() != PATCHED_LIB_SHA256:
        raise ValueError("unexpected patched native library")
    if native_bytes[:5] != b"\x7fELF\x02" or native_bytes[18:20] != b"\xb7\x00":
        raise ValueError("runtime is not AArch64 ELF64")
    swf_bytes = swf.read_bytes()
    if swf_bytes[:3] != b"CWS":
        raise ValueError("APK input must be the compressed CWS SWF")
    with zipfile.ZipFile(original) as source:
        entries = source.infolist()
        names = [entry.filename for entry in entries]
        if len(names) != len(set(names)):
            raise ValueError("duplicate ZIP entries are not supported")
        swfs = [name for name in names if name.startswith("assets/") and name.endswith("/wormix-mobile.swf")]
        if len(swfs) != 1 or ARM64_PATH not in names:
            raise ValueError("expected one assets/**/wormix-mobile.swf and an ARM64 libCore.so")
        original_hash = hashlib.sha256(source.read(ARM64_PATH)).hexdigest()
        if original_hash not in (ORIGINAL_LIB_SHA256, PATCHED_LIB_SHA256):
            raise ValueError("APK runtime does not match the supplied game build")
        # The APK v2/v3 signing block is omitted by writing a fresh ZIP. Remove
        # only v1 signature records; preserve other META-INF data/resources.
        signatures = re.compile(r"META-INF/(?:MANIFEST\.MF|[^/]+\.(?:SF|RSA|DSA|EC))$", re.I)
        with zipfile.ZipFile(output, "w") as destination:
            for entry in entries:
                if signatures.fullmatch(entry.filename):
                    continue
                data = native_bytes if entry.filename == ARM64_PATH else swf_bytes if entry.filename == swfs[0] else source.read(entry)
                destination.writestr(entry, data)
    with zipfile.ZipFile(output) as result:
        if result.testzip() is not None:
            raise ValueError("output ZIP integrity check failed")
    print(f"Repacked {output}; ARM64 only, other ABIs unchanged")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--swf", required=True, type=Path)
    parser.add_argument("--native", required=True, type=Path)
    args = parser.parse_args()
    repack(args.original, args.output, args.swf, args.native)


if __name__ == "__main__":
    main()
