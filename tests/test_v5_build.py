import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from build_v5 import linear_script_scope, linear_script_stack


class BuildRegressionTests(unittest.TestCase):
    def test_scope_overflow_is_detected(self):
        source = "initscopedepth 1\nmaxscopedepth 2\ncode\npushscope\npushscope\npopscope\nend ; code"
        self.assertEqual(linear_script_scope(source), {"declared": 2, "required": 3, "valid": False})
        self.assertTrue(linear_script_scope(source.replace("maxscopedepth 2", "maxscopedepth 3"))["valid"])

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
