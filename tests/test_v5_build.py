import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_v5 import linear_script_scope, linear_script_stack, hook_scene_ground_rgb


class BuildRegressionTests(unittest.TestCase):
    def test_scope_overflow_is_detected(self):
        source = "initscopedepth 1\nmaxscopedepth 2\ncode\npushscope\npushscope\npopscope\nend ; code"
        self.assertEqual(linear_script_scope(source), {"declared": 2, "required": 3, "valid": False})
        self.assertTrue(linear_script_scope(source.replace("maxscopedepth 2", "maxscopedepth 3"))["valid"])

    def test_original_ground_rgb_hook_preserves_source_tile_array(self):
        asasm = ('refid "SceneGround/instance/SceneGround/init"\n'
                 'maxstack 6\ninitscopedepth 10\nmaxscopedepth 11\n'
                 '      code\n      getlocal0\n      pushscope\n'
                 'getlocal1\ngetproperty QName(PackageNamespace(""), '
                 '"tileDataArray")\n'
                 'callproperty QName(PackageNamespace(""), "repeatCall"), 4\n'
                 'returnvoid\nend ; code\n')
        updated = hook_scene_ground_rgb(asasm)
        self.assertIn('"registerOriginalGroundTiles"), 2', updated)
        self.assertLess(updated.index('"registerOriginalGroundTiles"'),
                        updated.index('"repeatCall"'))
        self.assertIn('"tileDataArray"', updated)
        with self.assertRaises(ValueError):
            hook_scene_ground_rgb(asasm.replace('"repeatCall"', '"clear"'))
        with self.assertRaises(ValueError):
            hook_scene_ground_rgb(asasm + asasm)

    def test_delivered_candidate_has_fixed_scopes_and_retained_logging(self):
        path = ROOT / "download/v5/BUILD_VERIFICATION.json"
        if not path.exists():
            path = ROOT / "BUILD_VERIFICATION.json"
        report = json.loads(path.read_text())
        self.assertFalse(report["v2_script_scope_defect"]["valid"])
        self.assertTrue(all(s["valid"] for s in report["compiled_script_scopes"].values()))
        self.assertFalse(report["v2_script_stack_defect"]["valid"])
        self.assertTrue(all(s["valid"] for s in report["compiled_script_stacks"].values()))
        self.assertTrue(report["trace_calls_retained"])
        self.assertFalse(report["device_tested"])
        self.assertEqual(report["unrelated_class_script_template_changes"], [])


if __name__ == "__main__":
    unittest.main()
