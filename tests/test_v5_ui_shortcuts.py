"""Native v5 UI shortcut contract, anchored to the supplied game pcode.

Static guards verify wiring and source intent; the patched SWF still
requires manual key/focus validation inside the actual AIR game runtime.
"""
from pathlib import Path
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTICS = (ROOT / "mod" / "v5" / "FugasDiagnostics.as").read_text()
AIM = (ROOT / "mod" / "v5" / "FugasAimMod.as").read_text()
ORIGINAL = ROOT / "download" / "scripts.zip"


class AimOverlayHotkeyTests(unittest.TestCase):
    def test_upper_text_box_is_removed_not_just_hidden(self):
        self.assertNotIn("boot:TextField", DIAGNOSTICS)
        self.assertNotIn("layer.addChild(boot)", DIAGNOSTICS)
        self.assertNotIn("boot.text", DIAGNOSTICS)
        self.assertIn('status = field(17, 0xFFFFFF)', DIAGNOSTICS)

    def test_p_toggles_bottom_controls_not_aim_paths(self):
        start = DIAGNOSTICS.index("function toggleControls()")
        end = DIAGNOSTICS.index("function setCharacterActions(", start)
        method = DIAGNOSTICS[start:end]
        self.assertIn("controlsVisible = !controlsVisible", method)
        self.assertIn("button.visible = controlsVisible", method)
        self.assertIn("status.visible = controlsVisible", method)
        self.assertIn("hideTargets()", method)
        self.assertIn("hideCharacters()", method)
        self.assertNotIn("paths.visible", method)
        self.assertNotIn("clearPaths()", method)

    def test_five_opens_and_six_through_nine_select_squad_slot(self):
        keyboard = DIAGNOSTICS.split("function onKeyDown(", 1)[1].split(
            "function onKeyUp(", 1)[0]
        self.assertIn("code == 80", keyboard)
        self.assertIn("digit == 53", keyboard)
        self.assertIn("characterOpenAction()", keyboard)
        self.assertIn("characterSelectAction(digit - 53)", keyboard)
        self.assertIn("code >= 101 && code <= 105", keyboard)
        self.assertIn("if (keysHeld[code]) return", keyboard)
        self.assertIn("event.stopImmediatePropagation()", keyboard)
        self.assertIn("KeyboardEvent.KEY_UP, onKeyUp", DIAGNOSTICS)
        self.assertIn("TextFieldType.INPUT", DIAGNOSTICS)

    def test_picker_has_click_targets_and_uses_roster_identity(self):
        self.assertIn("showCharacters(roster:Array)", DIAGNOSTICS)
        self.assertIn("item.addEventListener(MouseEvent.CLICK, onCharacterClick)",
                      DIAGNOSTICS)
        self.assertIn("String(entry.name)", DIAGNOSTICS)
        self.assertIn("int(entry.hp)", DIAGNOSTICS)
        self.assertIn("getNameHintInfoPanel()", AIM)
        self.assertIn("getUnits(true)", AIM)
        self.assertIn("member.disposed", AIM)
        self.assertIn("target.squad !== context.squad", AIM)

    def test_switch_uses_source_game_mechanics_not_active_unit_assignment(self):
        self.assertIn('context.master["_-i1o"](target)', AIM)
        self.assertNotIn("context.master.activeUnit = target", AIM)
        self.assertIn("FugasDiagnostics.clearPaths()", AIM)
        self.assertIn("Boolean(master.charging)", AIM)
        self.assertIn("!master.localTurn()", AIM)
        self.assertIn("!active.squad.isLocal()", AIM)
        self.assertIn("Finish the current analysis/shot before switching.", AIM)
        with zipfile.ZipFile(ORIGINAL) as src:
            method = next(
                src.read(name).decode("utf-8")
                for name in src.namelist()
                if name.startswith("scripts/ru/pragmatix/wormix/game/")
                and name.endswith(".pcode")
                and "/squad/" not in name
                and "public function §_-i1o§" in src.read(name).decode(
                    "utf-8", errors="ignore")
            ).split("public function §_-i1o§(", 1)[1].split(
                "end ; method", 1)[0]
            self.assertIn('callpropvoid QName(PackageNamespace(""),"deactivateUnit"), 0',
                          method)
            self.assertIn('callpropvoid QName(PackageNamespace(""),"activateUnit"), 0',
                          method)


if __name__ == "__main__":
    unittest.main()
