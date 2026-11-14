"""ECMA/AVM2 native numeric string conversion regression boundaries."""
from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avm2_number_string import as3_string
from avm2_forces import Force
from avm2_phys_params import PhysParams


class AVM2NumberStringTests(unittest.TestCase):
    def test_double_boundary_notation_and_exponent_normalization(self):
        expected = {
            0.0: "0",
            1e-6: "0.000001",
            1e-7: "1e-7",
            1e-8: "1e-8",
            1e20: "100000000000000000000",
            1e21: "1e+21",
            1e22: "1e+22",
            1.2e-7: "1.2e-7",
            1.2e-6: "0.0000012",
            12.5: "12.5",
            -1e21: "-1e+21",
            -1e-7: "-1e-7",
        }
        for value, rendered in expected.items():
            with self.subTest(value=value):
                self.assertEqual(as3_string(value), rendered)

    def test_bool_nan_infinity_and_negative_zero(self):
        self.assertEqual(as3_string(False), "false")
        self.assertEqual(as3_string(True), "true")
        self.assertEqual(as3_string(math.nan), "NaN")
        self.assertEqual(as3_string(math.inf), "Infinity")
        self.assertEqual(as3_string(-math.inf), "-Infinity")
        self.assertEqual(as3_string(-0.0), "0")
        self.assertEqual(as3_string(None), "null")

    def test_force_string_matches_original_fields_and_as3_number_format(self):
        f = Force("test", 0, 0)
        f.ax = -0.0
        f.ay = math.inf
        f.angle = math.nan
        f.module = 1e21
        self.assertEqual(f.to_string(), (
            "Force{name=test,_ax=0,_ay=Infinity,_angle=NaN,_module=1e+21}"
        ))

    def test_physparams_string_has_original_fields_and_cutover_numbers(self):
        p = PhysParams(0)
        p.stable = True
        p.stopped = True
        p._x = -4
        p._y = 7
        p.px = math.nan
        p.py = -0.0
        p.dx = 1e20
        p.dy = 1e-7
        self.assertEqual(p.to_string(), (
            "PhysParams{_stable=true,stopped=true,_x=-4,_y=7,"
            "px=NaN,py=0,dx=100000000000000000000,dy=1e-7}"
        ))


if __name__ == "__main__":
    unittest.main()
