#!/usr/bin/env python3
"""Compare original/failing APK payloads without Android SDK tools or execution."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import zipfile

MISSING_IN_LOG = ["com.distriqt.extension.square.okhttp.OkhttpExtension",
                  "com.distriqt.extension.square.okhttp3.Okhttp3Extension",
                  "com.distriqt.extension.googleplay.appupdate.AppupdateExtension"]


def dex_classes(data):
    if len(data) < 112 or not data.startswith(b"dex\n"):
        raise ValueError("not a supported standard DEX file")
    string_count, string_at, type_count, type_at = struct.unpack_from("<4I", data, 56)
    class_count, class_at = struct.unpack_from("<2I", data, 96)
    classes = set()
    for index in range(class_count):
        type_index, = struct.unpack_from("<I", data, class_at + index * 32)
        if type_index >= type_count:
            raise ValueError("invalid DEX class type index")
        string_index, = struct.unpack_from("<I", data, type_at + type_index * 4)
        if string_index >= string_count:
            raise ValueError("invalid DEX descriptor index")
        offset, = struct.unpack_from("<I", data, string_at + string_index * 4)
        while data[offset] & 128:  # descriptor UTF-16 length ULEB128
            offset += 1
        offset += 1
        end = data.index(b"\0", offset)
        descriptor = data[offset:end].decode("utf-8", "replace")
        if descriptor.startswith("L") and descriptor.endswith(";"):
            descriptor = descriptor[1:-1]
        classes.add(descriptor.replace("/", "."))
    return classes


def inspect(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        dex = [n for n in names if re.fullmatch(r"classes\d*\.dex", n)]
        classes = set()
        for name in dex:
            classes.update(dex_classes(archive.read(name)))
        important = [name for name in names if name.endswith((".swf", "libCore.so", "extension.xml")) or name in dex or name == "AndroidManifest.xml"]
        checksum = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                checksum.update(block)
        return {"filename": path.name, "sha256": checksum.hexdigest(),
                "zip_valid": archive.testzip() is None, "dex_files": dex,
                "dex_class_count": len(classes),
                "logged_extension_classes_present": {n: n in classes for n in MISSING_IN_LOG},
                "important_files": {n: {"size": archive.getinfo(n).file_size,
                    "sha256": hashlib.sha256(archive.read(n)).hexdigest()} for n in important}}


def compare(original, failing):
    before, after = inspect(original), inspect(failing)
    a, b = before["important_files"], after["important_files"]
    return {"original": before, "failing": after,
            "removed_important_files": sorted(a.keys() - b.keys()),
            "added_important_files": sorted(b.keys() - a.keys()),
            "changed_important_files": sorted(n for n in a.keys() & b.keys() if a[n] != b[n]),
            "interpretation": "Missing classes present in BOTH APKs may be optional; their log messages alone do not prove the startup cause."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("failing", type=Path)
    parser.add_argument("--output", type=Path, default=Path("apk-comparison.json"))
    args = parser.parse_args()
    result = compare(args.original, args.failing)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(args.output)
    print("Changed:", result["changed_important_files"])
    print("Removed:", result["removed_important_files"])


if __name__ == "__main__":
    main()
