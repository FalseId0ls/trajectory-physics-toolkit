"""Regression tests for direct Ü opponent picker and read-only Dodge countdown.

Do not infer the countdown from percentage alone: private counter must be
available and random initialization has to have occurred. A Dodge check can
only advance once per game frame, not once per overlapping pellet.
"""
import math
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AIM = (ROOT / "mod/v5/FugasAimMod.as").read_text()
UI = (ROOT / "mod/v5/FugasDiagnostics.as").read_text()
BUILD = (ROOT / "scripts/build_v5.py").read_text()


def hits_until_dodge(counter, value, eligible=True):
    if not eligible or counter is None or value is None:
        return None
    if not (0 <= counter < 100 and 0 < value <= 100):
        return None
    return math.floor((100-counter)/value) + 1


class DodgeMenuTests(unittest.TestCase):
    def test_threshold_is_strictly_greater_than_100(self):
        self.assertEqual(hits_until_dodge(63,20),2)
        self.assertEqual(hits_until_dodge(80,20),2)
        self.assertEqual(hits_until_dodge(99,1),2)
        self.assertEqual(hits_until_dodge(0,20),6)
        self.assertEqual(hits_until_dodge(99,2),1)
        self.assertIsNone(hits_until_dodge(-1,20))
        self.assertIsNone(hits_until_dodge(65,20,False))

    def test_source_uses_read_only_buff_counter_not_rng(self):
        part = AIM.split("private static function readDodgeHitsRemaining(",1)[1].split(
            "// Siege Destroyer",1)[0]
        self.assertIn('unit.buffs.getBuff("DODGE")', part)
        self.assertIn('unit.buffs.getBuff("CAT_DODGE")', part)
        self.assertIn('buff["dodgeCounter"]', part)
        self.assertIn("Math.floor((100 - current) / increment) + 1",part)
        self.assertIn('unit.attributes.hp.dodgeMode', part)
        self.assertIn('unit.canDodge', part)
        self.assertIn('buff["_-H1C"]',part)
        self.assertNotIn("randomSeed",part)
        self.assertNotIn("_-314",part.replace("original -814._-314 check",""))
        self.assertIn("hits:null",part)

    def test_picker_has_no_visible_aim_button(self):
        self.assertNotIn('button = new Sprite()',UI)
        self.assertNotIn('label.text = "Aim menu"',UI)
        self.assertIn('controlsVisible:Boolean = false',UI)
        self.assertIn('targetPickerAction();',UI)
        self.assertIn('if (!toggle && !controlsVisible) return;',UI)
        self.assertIn('if (toggle) {',UI)
        self.assertIn('toggleControls();',UI)

    def test_visible_labels_are_live_hits_or_na(self):
        self.assertIn('enemy.hits_before_dodge !== null',UI)
        self.assertIn('" hits before dodge"',UI)
        self.assertIn('var dodgeText:String = "N/A"',UI)
        self.assertIn('readDodgeHitsRemaining(unit)',AIM)
        self.assertIn('requestAnalysis(true)',AIM)
        self.assertIn('Unsupported weapon or unstable turn',AIM)

    def test_sealed_slots_are_exposed_in_original_abc_without_rng(self):
        self.assertIn('dodgeCounter")',BUILD)
        self.assertIn('"_ -H1C"',BUILD.replace("_-H1C","_ -H1C"))
        self.assertIn('original_text.replace(before, after)',BUILD)
        self.assertIn('allowed.update(exposed)',BUILD)


if __name__ == '__main__':
    unittest.main()
