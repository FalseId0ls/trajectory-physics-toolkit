#!/usr/bin/env python3
"""Compile the AS3 source, replace only FugasAimMod in v2, and verify v3."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run([str(a) for a in args], check=True)


def uncompressed(data):
    if data[:3] == b"CWS":
        data = b"FWS" + data[3:8] + zlib.decompress(data[8:])
    if data[:3] != b"FWS" or struct.unpack_from("<I", data, 4)[0] != len(data):
        raise ValueError("invalid SWF header/length")
    return data


def tags(data):
    data = uncompressed(data)
    rect_bytes = ((5 + 4 * (data[8] >> 3)) + 7) // 8
    offset = 8 + rect_bytes + 4
    prefix = data[8:offset]
    result = []
    while offset < len(data):
        header, = struct.unpack_from("<H", data, offset)
        offset += 2
        kind, size = header >> 6, header & 63
        if size == 63:
            size, = struct.unpack_from("<I", data, offset)
            offset += 4
        body = data[offset:offset + size]
        if len(body) != size:
            raise ValueError("truncated SWF tag")
        result.append((kind, body))
        offset += size
    return prefix, result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def instruction_template(source):
    """Ignore disassembler-assigned aliases and dropped undecoded dead bytes.

    RABCDAsm renumbers method references globally when a class changes. This
    checks instruction/trait templates; it is not a runtime AVM2 verification.
    """
    source = re.sub(r'^\s*refid ".*"\s*$', '', source, flags=re.M)
    source = re.sub(r'(newfunction|callstatic)\s+"[^"]+"', r'\1 "<method>"', source)
    source = re.sub(r'^\s*; 0x[0-9A-F]+\s*$', '', source, flags=re.M)
    source = re.sub(r'(inline_method)#\d+', r'\1#N', source)
    parts = source.split('end ; code')
    for index, part in enumerate(parts):
        labels = {}
        def replace_label(match):
            return labels.setdefault(match[0], 'L' + str(len(labels)))
        parts[index] = re.sub(r'\bL\d+\b', replace_label, part)
    return '\n'.join(line.rstrip() for line in 'end ; code'.join(parts).splitlines() if line.strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rabcdasm", required=True, type=Path, help="RABCDAsm executable directory")
    parser.add_argument("--flex", required=True, type=Path, help="Apache Flex SDK root")
    parser.add_argument("--playerglobal", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "download/v3")
    args = parser.parse_args()
    tools = args.rabcdasm.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    baseline = ROOT / "download/wormix-mobile-patched.swf"
    with tempfile.TemporaryDirectory(prefix="fugas-build-") as temporary:
        work = Path(temporary)
        swc = work / "FugasAimMod.swc"
        run(args.flex.resolve() / "bin/compc", "-load-config=",
            f"-external-library-path={args.playerglobal.resolve()}",
            f"-source-path={ROOT / 'mod'}", "-include-classes", "FugasAimMod",
            "-target-player=11.1", "-swf-version=14", "-debug=false", "-optimize=true",
            f"-output={swc}")
        with zipfile.ZipFile(swc) as archive:
            (work / "mod.swf").write_bytes(archive.read("library.swf"))
        run(tools / "abcexport", work / "mod.swf")
        class_sources = []
        for abc in sorted(work.glob("mod-*.abc")):
            run(tools / "rabcdasm", abc)
            source = abc.with_suffix("") / "FugasAimMod.class.asasm"
            if source.exists():
                class_sources.append(source.parent)
        if len(class_sources) != 1:
            raise ValueError("expected exactly one compiled FugasAimMod")
        compiled = class_sources[0]
        # Read/disassemble the supplied v2, preserving its original boot patches.
        shutil.copyfile(baseline, work / "game.swf")
        run(tools / "abcexport", work / "game.swf")
        run(tools / "rabcdasm", work / "game-0.abc")
        game = work / "game-0"
        old_sources = {p.relative_to(game): p.read_text() for p in game.rglob("*.asasm")
                       if p.name.endswith((".class.asasm", ".script.asasm"))}
        for name in ("FugasAimMod.class.asasm", "FugasAimMod.script.asasm"):
            shutil.copyfile(compiled / name, game / name)
            shutil.copyfile(compiled / name, ROOT / "mod" / name)
        run(tools / "rabcasm", game / "game-0.main.asasm")
        result = work / "v3.swf"
        shutil.copyfile(baseline, result)
        run(tools / "abcreplace", result, "0", game / "game-0.main.abc")
        run(tools / "abcexport", result)
        run(tools / "rabcdasm", work / "v3-0.abc")
        rebuilt = work / "v3-0"
        ignored = {"FugasAimMod.class.asasm", "FugasAimMod.script.asasm", "game-0.main.asasm"}
        changed = []
        for relative, old in old_sources.items():
            if str(relative) in ignored:
                continue
            new = rebuilt / relative
            if not new.exists() or instruction_template(new.read_text()) != instruction_template(old):
                changed.append(str(relative))
        if changed:
            raise ValueError(f"unrelated class/script instruction templates changed: {changed[:10]}")
        original_prefix, original_tags = tags(baseline.read_bytes())
        new_prefix, new_tags = tags(result.read_bytes())
        if original_prefix != new_prefix or len(original_tags) != len(new_tags):
            raise ValueError("SWF structure changed")
        changed_tags = [i for i, (a, b) in enumerate(zip(original_tags, new_tags)) if a != b]
        if len(changed_tags) != 1 or original_tags[changed_tags[0]][0] != 82:
            raise ValueError("changes extend beyond the game's DoABC tag")
        plain = uncompressed(result.read_bytes())
        fws = output / "wormix-mobile-patched.swf"
        cws = output / "wormix-mobile-patched-cws.swf"
        fws.write_bytes(plain)
        cws.write_bytes(b"CWS" + plain[3:8] + zlib.compress(plain[8:], 9))
        if uncompressed(cws.read_bytes()) != plain:
            raise ValueError("CWS/FWS mismatch")
        original_lib = (ROOT / "download/libCore.so").read_bytes()
        patched_path = ROOT / "download/libCore.patched.so"
        if not patched_path.exists():
            patched_path = ROOT / "libCore.patched.so"  # standalone bundle
        patched_lib = patched_path.read_bytes()
        patch_at = 0x79F4F4
        if original_lib[:patch_at] != patched_lib[:patch_at] or original_lib[patch_at + 4:] != patched_lib[patch_at + 4:] or patched_lib[patch_at:patch_at + 4] != bytes.fromhex("1f2003d5"):
            raise ValueError("unexpected native patch")
        report = {"baseline_sha256": digest(baseline), "as3_sha256": digest(ROOT / "mod/FugasAimMod.as"),
                  "unrelated_class_script_template_changes": len(changed),
                  "template_comparison": "method/label aliases and undecoded dead-byte comments normalized; not a runtime verifier",
                  "asasm_file_count": len(list(rebuilt.rglob("*.asasm"))),
                  "changed_swf_tag": "DoABC only", "cws_fws_equal": True,
                  "native_patch": "v2 unchanged: 4 bytes at 0x79f4f4",
                  "device_tested": False,
                  "sha256": {p.name: digest(p) for p in (fws, cws)}}
        (output / "BUILD_VERIFICATION.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
