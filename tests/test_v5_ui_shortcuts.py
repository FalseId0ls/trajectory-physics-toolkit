"""Source-regression checks for keyboard opponent targeting in v5.

The UI must ONLY select enemy IDs for bridge analysis. Never switch the
player's own active game character or call gameplay activation functions.
The SWF compiler independently checks that ActionScript is valid.
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTICS = (ROOT / "mod" / "v5" / "FugasDiagnostics.as").read_text()
AIM = (ROOT / "mod" / "v5" / "FugasAimMod.as").read_text()


class AimOverlayHotkeyTests(unittest.TestCase):
    def test_upper_text_box_removed(self):
        self.assertNotIn("boot:TextField", DIAGNOSTICS)
        self.assertNotIn("layer.addChild(boot)", DIAGNOSTICS)
        self.assertNotIn("boot.text", DIAGNOSTICS)
        self.assertIn('status = field(17, 0xFFFFFF)', DIAGNOSTICS)

    def test_ue_hides_top_controls_without_clearing_trajectory(self):
        body = DIAGNOSTICS.split("function toggleControls():void", 1)[1].split(
            "function setTargetPickerAction(", 1)[0]
        self.assertIn("controlsVisible = !controlsVisible", body)
        self.assertNotIn("button.visible", body)
        self.assertIn("status.visible = false", body)
        self.assertIn("status.visible = true", body)
        self.assertIn("targetPickerAction()", body)
        self.assertIn("hideTargets()", body)
        self.assertNotIn("clearPaths()", body)
        self.assertNotIn("paths.visible", body)

    def test_five_opens_original_opponent_picker(self):
        body = DIAGNOSTICS.split("function onKeyDown(", 1)[1].split(
            "function onKeyUp(", 1)[0]
        # P is no longer an overlay shortcut. German ü toggles the menu.
        self.assertNotIn("code == 80", body)
        self.assertIn("isMenuToggleKey(event)", body)
        self.assertIn("if (!toggle && !controlsVisible) return", body)
        self.assertIn("digit == 53", body)
        self.assertIn("targetPickerAction()", body)
        self.assertIn("targetPanel && targetPanel.visible", body)
        self.assertIn("hideTargets()", body)
        self.assertIn("code >= 101 && code <= 105", body)
        self.assertIn("if (keysHeld[code]) return", body)
        self.assertIn("event.stopImmediatePropagation()", body)
        self.assertIn("KeyboardEvent.KEY_UP, onKeyUp", DIAGNOSTICS)
        self.assertIn("TextFieldType.INPUT", DIAGNOSTICS)
        self.assertIn("FugasDiagnostics.setTargetPickerAction(openTargetPicker)", AIM)
        self.assertIn("requestAnalysis(true)", AIM)

    def test_six_through_nine_pick_first_four_mouse_menu_enemies(self):
        body = DIAGNOSTICS.split("function onKeyDown(", 1)[1].split(
            "function onKeyUp(", 1)[0]
        self.assertIn("selectTargetSlot(digit - 53)", body)
        self.assertIn("targetIds.push(String(enemy.id))", DIAGNOSTICS)
        self.assertIn("item.name = String(enemy.id)", DIAGNOSTICS)
        self.assertIn("if (!enemy.enemy || Number(enemy.hp) <= 0) continue", DIAGNOSTICS)
        self.assertIn("slot > targetIds.length", DIAGNOSTICS)
        self.assertIn("chooseTarget(String(targetIds[slot - 1]))", DIAGNOSTICS)
        self.assertIn("chooseTarget(Sprite(event.currentTarget).name)", DIAGNOSTICS)
        selector = DIAGNOSTICS.split("function chooseTarget(", 1)[1].split(
            "function selectTargetSlot(", 1)[0]
        self.assertIn("var callback:Function = targetCallback", selector)
        self.assertIn("hideTargets()", selector)
        self.assertIn("callback(id)", selector)
        self.assertIn("targetIds = []", DIAGNOSTICS)

    def test_shares_existing_physics_target_callback_and_one_enemy_menu(self):
        self.assertIn("FugasDiagnostics.showTargets(livingEnemies, state.weapon_display, onTargetSelected)", AIM)
        self.assertIn("if (enemy.enemy && Number(enemy.hp) > 0)", AIM)
        self.assertIn("if (livingEnemies.length == 1 && !alwaysShowTargets)", AIM)
        self.assertIn("public static function requestAnalysis(alwaysShowTargets:Boolean = false)", AIM)
        self.assertIn("private static function onTargetSelected(id:String)", AIM)
        self.assertIn("selectedTarget = id", AIM)
        self.assertIn("if (candidate.enemy && candidate.id == id && candidate.hp > 0)", AIM)
        self.assertIn("requested = true", AIM)
        self.assertIn("if (!socket || !socket.connected) connect()", AIM)

    def test_shortcuts_never_switch_local_active_character(self):
        for old in (
            "context.master", '["_-i1o"](target)', "localCharacterContext",
            "localCharacterRoster", "selectCharacterSlot", "showCharacters",
            "characterPanel", "hideCharacters", "setCharacterActions",
            "context.squad", "activateUnit()", "activeUnit =",
        ):
            with self.subTest(disallowed=old):
                self.assertNotIn(old, AIM)
                self.assertNotIn(old, DIAGNOSTICS)


if __name__ == "__main__":
    unittest.main()
