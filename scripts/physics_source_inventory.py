#!/usr/bin/env python3
"""Build a method-level port inventory from the user's Wormix pcode ZIP.

Usage:
  python3 physics_source_inventory.py '/path/to/scripts(2).zip' \
      --output physics-methods.json

All symbols start UNVERIFIED. The archive has source-like AVM2 pcode
but some closure bodies are not embedded at the call site: `newfunction
30010` in GroundBreakerMissile, for example, references a separate
method in the original SWF ABC method table. Do not claim a full port
on the strength of counting the named functions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile


PHYSICS_PREFIX = "scripts/ru/pragmatix/wormix/physics/"
EXTRA_SOURCES = (
    "scripts/ru/pragmatix/wormix/weapons/ammo/GroundBreakerMissile.pcode",
    "scripts/ru/pragmatix/wormix/weapons/ammo/BouncingShard.pcode",
    "scripts/ru/pragmatix/wormix/weapons/damage/",
    "scripts/ru/pragmatix/wormix/objects/GameObject.pcode",
    "scripts/ru/pragmatix/wormix/Scene.pcode",
)
METHOD = re.compile(r'trait\s+(method|getter|setter)\s+QName\((?:[^()]|\([^()]*\))*?,\s*"([^"]+)"\)')
ANONYMOUS = re.compile(r'\bnewfunction\s+(\d+)')
CONSTRUCTOR = re.compile(r'^\s*public function ([^ (]+)\(', re.M)


def inventory(archive: zipfile.ZipFile) -> dict:
    rows = []
    for file_name in sorted(archive.namelist()):
        if not (file_name.startswith(PHYSICS_PREFIX) and
                file_name.endswith(".pcode")):
            continue
        raw = archive.read(file_name)
        text = raw.decode("utf-8", errors="replace")
        name = file_name[len(PHYSICS_PREFIX):]
        members = [
            {"name": title, "kind": kind, "port_status": "UNVERIFIED"}
            for kind, title in METHOD.findall(text)
        ]
        # A class constructor is a named public function, not listed as
        # trait method in the disassembly.
        class_name = Path(name).stem
        for title in CONSTRUCTOR.findall(text):
            if title == class_name:
                members.append({
                    "name": title, "kind": "constructor",
                    "port_status": "UNVERIFIED"
                })
        rows.append({
            "source": name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "method_count": len(members),
            "members": members,
            "anonymous_method_refs": ANONYMOUS.findall(text),
        })
    required = {}
    for prefix in EXTRA_SOURCES:
        matched = [
            n for n in archive.namelist()
            if n == prefix or (prefix.endswith("/") and n.startswith(prefix)
                               and n.endswith(".pcode"))
        ]
        required[prefix] = {
            "files": len(matched),
            "newfunction_refs": sum(len(ANONYMOUS.findall(
                archive.read(n).decode("utf-8", errors="replace")))
                for n in matched)
        }
    return {
        "physics_file_count": len(rows),
        "physics_named_entries": sum(x["method_count"] for x in rows),
        "physics_anonymous_refs": sum(len(x["anonymous_method_refs"])
                                      for x in rows),
        "method_level_verification_complete": False,
        "source_dependency_summary": required,
        "source_files": rows,
        "caveat": ("Ported symbols must be tested against real game behavior "
                   "and all event dependencies; unresolved anonymous methods "
                   "and mutable world state prevent a full exactness claim."),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, default=Path("physics-methods.json"))
    args = parser.parse_args()
    with zipfile.ZipFile(args.archive) as package:
        result = inventory(package)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(f"Found {result['physics_named_entries']} named functions/constructors "
          f"in {result['physics_file_count']} physics files "
          f"(plus {result['physics_anonymous_refs']} closure references).")
    print(f"Method inventory: {args.output}")


if __name__ == "__main__":
    main()
