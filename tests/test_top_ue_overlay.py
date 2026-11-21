"""Regression contract for the bridge-only top HUD and German-Ü shortcuts.

These source assertions guard accidental restoration of the native preview
button and loss of the hidden-overlay keyboard passthrough. Flash's actual
keyboard mappings still require a live AIR check on a German keyboard.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
DIAG = ROOT / "mod" / "v5" / "FugasDiagnostics.as"
AIM = ROOT / "mod" / "v5" / "FugasAimMod.as"


def method(src: str, start: str, until: str) -> str:
    return src.split(start, 1)[1].split(until, 1)[0]


class TopUeOverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = DIAG.read_text()
        cls.aim = AIM.read_text()

    def test_only_ue_menu_no_aim_button(self):
        self.assertNotIn('label.text = "Aim menu";', self.source)
        self.assertNotIn("button = new Sprite();", self.source)
        self.assertNotIn("nativeButton", self.source)
        self.assertNotIn("onNativeClick", self.source)
        self.assertNotIn("setNativePreviewAction", self.source)
        self.assertNotIn("Native preview", self.source)
        self.assertNotIn("setNativePreviewAction", self.aim)
        self.assertNotIn("FugasDiagnostics.setAction(requestAnalysis);", self.aim)
        self.assertIn("FugasDiagnostics.setTargetPickerAction(openTargetPicker)", self.aim)

    def test_top_ten_percent_layout_without_button(self):
        layout = method(self.source, "private static function layout(",
                        "private static function keepVisible(")
        self.assertIn("nativeStage.stageHeight * 0.10", layout)
        self.assertNotIn("button.y = top;", layout)
        self.assertIn("status.y = top;", layout)
        self.assertIn("targetPanel.y = top;", layout)
        self.assertNotIn("stageHeight - status.height", layout)
        self.assertNotIn("nativeButton", layout)

    def test_unicode_german_ue_toggles_without_p(self):
        check = method(self.source, "private static function isMenuToggleKey(",
                       "private static function onKeyDown(")
        self.assertIn("character == 252 || character == 220", check)
        self.assertIn("int(event.keyCode) == 186 || int(event.keyCode) == 219", check)
        down = method(self.source, "private static function onKeyDown(",
                      "private static function onKeyUp(")
        self.assertNotRegex(down, r"code\s*==\s*80")
        self.assertIn("if (toggle) {", down)
        self.assertIn("toggleControls();", down)

    def test_hidden_overlay_passes_5_to_9_to_game(self):
        down = method(self.source, "private static function onKeyDown(",
                      "private static function onKeyUp(")
        self.assertLess(down.index("if (!toggle && !controlsVisible) return;"),
                        down.index("event.preventDefault();"))
        self.assertLess(down.index("if (!toggle && !controlsVisible) return;"),
                        down.index("event.stopImmediatePropagation();"))
        self.assertNotIn("if (!controlsVisible) toggleControls();", down)
        self.assertIn("selectTargetSlot(digit - 53);", down)
        up = method(self.source, "private static function onKeyUp(",
                    "private static function onError(")
        self.assertLess(up.index("if (!toggle && !controlsVisible) return;"),
                        up.index("event.preventDefault();"))
        self.assertIn("delete keysHeld[code];", up)

    def test_toggling_closed_menu_clears_target_shortcuts(self):
        toggle = method(self.source, "public static function toggleControls(",
                        "public static function setTargetPickerAction(")
        self.assertIn("controlsVisible = !controlsVisible;", toggle)
        self.assertIn("status.visible = false;", toggle)
        self.assertIn("status.visible = true;", toggle)
        self.assertIn("hideTargets();", toggle)
        self.assertIn("targetPickerAction();", toggle)
        self.assertNotIn("button.visible", toggle)
        self.assertNotIn("paths.visible", toggle)


if __name__ == "__main__":
    unittest.main()
