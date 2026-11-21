#!/usr/bin/env python3
"""Build the v5 diagnostic/button candidate from the supplied v2 baseline."""
import argparse
import json
from pathlib import Path
import re
import shutil
import tempfile
import zipfile
import zlib

from build_mod import ROOT, digest, instruction_template, run, tags, uncompressed

CLASSES = ("FugasAimMod", "FugasMapSync", "FugasDiagnostics", "FugasNativeTerrainProbe",
           "FugasNativeFlightSearch", "FugasNativeWorld", "FugasNativeShotReplay", "FugasNativeShotSearch",
           "FugasNativeShotObserver", "FugasNativePhysicsAudit")


def inject(source, reference, instructions):
    start = source.index('refid "' + reference + '"')
    code = re.search(r"(?m)^\s+code\s*$", source[start:])
    if code is None:
        raise ValueError("missing method code: " + reference)
    after_scope = source.index("\n", source.index("pushscope", start + code.end())) + 1
    return source[:after_scope] + "\n" + instructions + "\n" + source[after_scope:]


def hook_scene_ground_rgb(source):
    """Register LIVE original TileData before SceneGround.init pops the array.

    GroundTile.data is private, but SceneGround.init receives public
    GeneratedTilesData.tileDataArray. TileData.bitmapData is the original
    CPU bitmap used for collision. Cloning the array in the injected AS3
    leaves real game drawing and RNG untouched.
    """
    # The original class has several 'init' reference labels. Identify
    # the actual method by its source call to juggler.repeatCall on
    # GeneratedTilesData.tileDataArray, not by an ambiguous /init name.
    candidates = []
    for match in re.finditer(r'"tileDataArray"', source):
        if '"repeatCall"' not in source[match.end():match.end() + 500]:
            continue
        preceding = source.rfind('refid "', 0, match.start())
        if preceding < 0:
            continue
        reference = source[preceding + len('refid "'):]
        reference = reference.split('"', 1)[0]
        end = source.find("end ; code", preceding)
        if preceding < match.start() < end:
            candidates.append(reference)
    if len(candidates) != 1:
        raise ValueError("expected one SceneGround tileDataArray/repeatCall "
                         "init method, found " + repr(candidates))
    reference = candidates[0]
    instructions = (
        '      getlex QName(PackageNamespace("", "#0"), "FugasAimMod")\n'
        '      getlocal0\n'
        '      getlocal1\n'
        '      getproperty QName(PackageNamespace(""), "tileDataArray")\n'
        '      callpropvoid QName(PackageNamespace("", "#0"), '
        '"registerOriginalGroundTiles"), 2\n')
    return inject(source, reference, instructions)


def mark(message):
    return ('      getlex QName(PackageNamespace("", "#0"), "FugasDiagnostics")\n'
            '      pushstring ' + json.dumps(message) + '\n'
            '      callpropvoid QName(PackageNamespace("", "#0"), "mark"), 1\n')


def linear_script_scope(source):
    initial = int(re.search(r"initscopedepth (\d+)", source)[1])
    maximum = int(re.search(r"maxscopedepth (\d+)", source)[1])
    depth = high = initial
    code = source.split("code\n", 1)[1].split("end ; code", 1)[0]
    for line in code.splitlines():
        op = line.strip().split(" ", 1)[0]
        if op in ("pushscope", "pushwith"):
            depth += 1
        elif op == "popscope":
            depth -= 1
        high = max(high, depth)
    return {"declared": maximum, "required": high, "valid": maximum >= high}


def linear_script_stack(source):
    declared = int(re.search(r"maxstack (\d+)", source)[1])
    depth = high = 0
    effects = {"getlocal0": (0, 1), "getscopeobject": (0, 1), "findpropstrict": (0, 1),
               "getlex": (0, 1), "getproperty": (1, 1), "pushscope": (1, 0),
               "popscope": (0, 0), "newclass": (1, 1), "initproperty": (2, 0)}
    for line in source.split("code\n", 1)[1].split("end ; code", 1)[0].splitlines():
        op = line.strip().split(" ", 1)[0]
        if not op or op.startswith(";"):
            continue
        if op == "returnvoid":
            break
        if op not in effects:
            raise ValueError("unsupported instruction in linear script check: " + op)
        pops, pushes = effects[op]
        if depth < pops:
            return {"declared": declared, "valid": False, "underflow_at": op}
        depth = depth - pops + pushes
        high = max(high, depth)
    return {"declared": declared, "required": high, "final_depth": depth,
            "valid": high <= declared and depth == 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rabcdasm", required=True, type=Path)
    parser.add_argument("--flex", required=True, type=Path)
    parser.add_argument("--playerglobal", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "download/v5")
    args = parser.parse_args()
    tools, output = args.rabcdasm.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    source_root = ROOT / "mod/v5"
    baseline = ROOT / "download/wormix-mobile-patched.swf"
    with tempfile.TemporaryDirectory(prefix="fugas-v5-") as temporary:
        work = Path(temporary)
        swc = work / "mod.swc"
        run(args.flex.resolve() / "bin/compc", "-load-config=",
            f"-external-library-path={args.playerglobal.resolve()}",
            f"-source-path={source_root}", "-include-classes", *CLASSES,
            "-target-player=11.1", "-swf-version=14", "-debug=false", "-optimize=true",
            "-omit-trace-statements=false", f"-output={swc}")
        with zipfile.ZipFile(swc) as archive:
            (work / "mod.swf").write_bytes(archive.read("library.swf"))
        run(tools / "abcexport", work / "mod.swf")
        compiled = {}
        for abc in work.glob("mod-*.abc"):
            run(tools / "rabcdasm", abc)
            for name in CLASSES:
                if (abc.with_suffix("") / (name + ".class.asasm")).exists():
                    if name in compiled:
                        raise ValueError("duplicate compiled class: " + name)
                    compiled[name] = abc.with_suffix("")
        if set(compiled) != set(CLASSES):
            raise ValueError("missing compiled class")
        shutil.copyfile(baseline, work / "game.swf")
        run(tools / "abcexport", work / "game.swf")
        run(tools / "rabcdasm", work / "game-0.abc")
        game = work / "game-0"
        old = {p.relative_to(game): p.read_text() for p in game.rglob("*.asasm")
               if p.name.endswith((".class.asasm", ".script.asasm"))}
        previous_scope = linear_script_scope((game / "FugasAimMod.script.asasm").read_text())
        previous_stack = linear_script_stack((game / "FugasAimMod.script.asasm").read_text())
        scopes = {}
        stacks = {}
        for name, directory in compiled.items():
            for suffix in ("class", "script"):
                filename = f"{name}.{suffix}.asasm"
                shutil.copyfile(directory / filename, game / filename)
                shutil.copyfile(directory / filename, source_root / filename)
            scopes[name] = linear_script_scope((game / f"{name}.script.asasm").read_text())
            stacks[name] = linear_script_stack((game / f"{name}.script.asasm").read_text())
            if not scopes[name]["valid"] or not stacks[name]["valid"]:
                raise ValueError("invalid script scope/operand stack: " + name)
        diagnostic_code = (game / "FugasDiagnostics.class.asasm").read_text()
        if not re.search(r'callprop(?:void|erty)\s+QName\(PackageNamespace\(""\), "trace"\)', diagnostic_code):
            raise ValueError("diagnostic trace calls were stripped")
        main = game / "game-0.main.asasm"
        main.write_text(main.read_text().replace('#include "FugasAimMod.script.asasm"',
            '#include "FugasMapSync.script.asasm"\n #include "FugasDiagnostics.script.asasm"\n #include "FugasNativeTerrainProbe.script.asasm"\n #include "FugasNativeFlightSearch.script.asasm"\n #include "FugasNativeWorld.script.asasm"\n #include "FugasNativeShotReplay.script.asasm"\n #include "FugasNativeShotSearch.script.asasm"\n #include "FugasNativeShotObserver.script.asasm"\n #include "FugasNativePhysicsAudit.script.asasm"\n #include "FugasAimMod.script.asasm"'))
        mobile = game / "MobileMain.class.asasm"
        mobile.write_text(inject(mobile.read_text(), "MobileMain/instance/MobileMain/init",
            '      getlex QName(PackageNamespace("", "#0"), "FugasDiagnostics")\n'
            '      getlocal0\n      callpropvoid QName(PackageNamespace("", "#0"), "attach"), 1\n'))
        app = game / "Application.class.asasm"
        source = app.read_text()
        for reference, label in (("Application/instance/start", "Application.start"),
                ("Application/instance/Application/initSingletons", "Application.initSingletons"),
                ("Application/instance/Application/onAppInit", "Application.onAppInit"),
                ("Application/instance/Application/initScene", "Application.initScene"),
                ("Application/instance/openMainMenu", "Application.openMainMenu")):
            instructions = mark(label)
            if label == "Application.onAppInit":
                instructions += '      getlex QName(PackageNamespace("", "#0"), "FugasAimMod")\n      callpropvoid QName(PackageNamespace("", "#0"), "bootstrap"), 0\n'
            source = inject(source, reference, instructions)
        app.write_text(source)
        # Source-anchored registration before the game asynchronously pops
        # GeneratedTilesData.tileDataArray. This is not a screenshot: the
        # original TileData objects retain live BitmapData as craters change.
        ground_paths = list(game.rglob("*SceneGround.class.asasm"))
        if len(ground_paths) != 1:
            raise ValueError("expected one source SceneGround class; found " +
                             repr([str(p.relative_to(game)) for p in ground_paths[:12]]))
        ground_path = ground_paths[0]
        ground_path.write_text(hook_scene_ground_rgb(ground_path.read_text()))
        # Make the original sealed Dodge buff counter readable by the UI.
        # This changes ONLY the QName namespace on the existing private slot,
        # including its pre-existing method references. No RNG/dodge method
        # instructions are added, and the game still owns the counter.
        exposed = []
        dodge_fields = (
            ("_-814.class.asasm",
             'QName(PrivateNamespace("*", "ru.pragmatix.wormix.objects.buffs.buff:_-814"), "dodgeCounter")',
             'QName(PackageNamespace("", "#0"), "dodgeCounter")'),
            ("_-FY.class.asasm",
             'QName(PrivateNamespace("*", "ru.pragmatix.wormix.objects.buffs.race:_-FY"), "_-H1C")',
             'QName(PackageNamespace("", "#0"), "_-H1C")'),
        )
        for basename, before, after in dodge_fields:
            found = list(game.rglob(basename))
            if len(found) != 1:
                raise ValueError("Dodge source class missing: " + basename)
            original_text = found[0].read_text()
            if original_text.count(before) < 2:
                raise ValueError("Missing original Dodge trait or method refs: " + basename)
            found[0].write_text(original_text.replace(before, after))
            exposed.append(found[0].relative_to(game))
        run(tools / "rabcasm", game / "game-0.main.asasm")
        result = work / "v5.swf"
        shutil.copyfile(baseline, result)
        run(tools / "abcreplace", result, "0", game / "game-0.main.abc")
        run(tools / "abcexport", result)
        run(tools / "rabcdasm", work / "v5-0.abc")
        rebuilt = work / "v5-0"
        allowed = {Path(name) for name in ("Application.class.asasm", "MobileMain.class.asasm",
                   "FugasAimMod.class.asasm", "FugasAimMod.script.asasm",
                   "FugasNativeTerrainProbe.class.asasm", "FugasNativeTerrainProbe.script.asasm",
                   "FugasNativeFlightSearch.class.asasm", "FugasNativeFlightSearch.script.asasm",
                   "FugasNativeWorld.class.asasm", "FugasNativeWorld.script.asasm",
                   "FugasNativeShotReplay.class.asasm", "FugasNativeShotReplay.script.asasm",
                   "FugasNativeShotSearch.class.asasm", "FugasNativeShotSearch.script.asasm",
                   "FugasNativeShotObserver.class.asasm", "FugasNativeShotObserver.script.asasm",
                   "FugasNativePhysicsAudit.class.asasm", "FugasNativePhysicsAudit.script.asasm")}
        allowed.add(ground_path.relative_to(game))
        allowed.update(exposed)
        unrelated = [str(path) for path, before in old.items() if path not in allowed and
                     instruction_template(before) != instruction_template((rebuilt / path).read_text())]
        if unrelated:
            raise ValueError("unrelated templates changed: " + str(unrelated[:10]))
        old_prefix, old_tags = tags(baseline.read_bytes())
        new_prefix, new_tags = tags(result.read_bytes())
        if old_prefix != new_prefix or len(old_tags) != len(new_tags):
            raise ValueError("SWF structure changed")
        changed_tags = [a[0] for a, b in zip(old_tags, new_tags) if a != b]
        if changed_tags != [82]:
            raise ValueError("changes beyond the game DoABC")
        plain = uncompressed(result.read_bytes())
        fws, cws = output / "wormix-mobile-patched.swf", output / "wormix-mobile-patched-cws.swf"
        fws.write_bytes(plain)
        cws.write_bytes(b"CWS" + plain[3:8] + zlib.compress(plain[8:], 9))
        assert uncompressed(cws.read_bytes()) == plain
        native_path = ROOT / "download/libCore.patched.so"
        if not native_path.exists():
            native_path = ROOT / "libCore.patched.so"
        native_hash = digest(native_path)
        if native_hash != "b62b188967dec1c855b5b589b1aaaab353bb40718e23a36691fb8c35c9730c69":
            raise ValueError("native library is not the unchanged v2 patch")
        report = {"status": "diagnostic/button candidate; Android startup not verified",
                  "baseline_sha256": digest(baseline), "v2_script_scope_defect": previous_scope,
                  "v2_script_stack_defect": previous_stack,
                  "compiled_script_scopes": scopes, "compiled_script_stacks": stacks, "trace_calls_retained": True,
                  "unrelated_class_script_template_changes": unrelated,
                  "expected_changed_game_classes": ["Application", "MobileMain",
                                                    "FugasAimMod", "SceneGround",
                                                    "DodgeBuff", "CatDodge"],
                  "ground_rgb_source": "SceneGround.init -> GeneratedTilesData.tileDataArray -> TileData.bitmapData.getPixel",
                  "new_game_classes": ["FugasDiagnostics", "FugasNativeTerrainProbe",
                                       "FugasNativeFlightSearch", "FugasNativeWorld",
                                       "FugasNativeShotReplay", "FugasNativeShotSearch",
                                       "FugasNativeShotObserver", "FugasNativePhysicsAudit"],
                  "asasm_file_count": len(list(rebuilt.rglob("*.asasm"))),
                  "swf_changes": "DoABC only", "cws_fws_equal": True,
                  "native_patch": "unchanged from v2", "native_sha256": native_hash, "device_tested": False,
                  "sha256": {p.name: digest(p) for p in (fws, cws)},
                  "source_sha256": {p.name: digest(p) for p in source_root.glob("*.as")}}
        (output / "BUILD_VERIFICATION.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
