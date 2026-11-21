"""Regression coverage for bridge-by-default GroundBreaker UnitModel integration.

No AIR runtime, network or live scene needed for these safety checks.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from unit_physics import UnitModel, r7
from groundbreaker_unit_adapter import (
    UnitWorld, attach_source_units, apply_source_knockback,
    advance_source_unit,
)
from shards import WormState, knockback_pop, step_worm


class FakeGround:
    width = 300
    height = 300
    water_y = 250

    def __init__(self):
        self.siege_worms = []
        self.cuts = []

    def covered(self, x, y, margin=0):
        return 0 <= x-margin and x+margin < self.width and (
            0 <= y-margin and y+margin < self.height)

    def solid(self, x, y):
        return 0 <= x < self.width and 130 <= y < self.height

    def permanent_solid(self, x, y):
        return False

    def carve(self, x, y, radius):
        self.cuts.append((x, y, radius))


class GroundBreakerUnitKitTests(unittest.TestCase):
    def setUp(self):
        self.ground = FakeGround()
        self.worm = WormState(
            ident="target", enemy=True, hp=400,
            px=95, py=70, x=95, y=70,
        )
        self.worm.path.append([95, 70])
        self.ground.siege_worms = [self.worm]
        attach_source_units(self.ground, [self.worm], shooter_id="other",
                            gravity=1.0)

    def test_vendored_exact_source_digest(self):
        from unit_physics import source_text
        self.assertEqual(hashlib.sha256(source_text().encode()).hexdigest(),
                         "31b6f74c1d3fa8d1e857cd0a00127676f67a3a2497885ff9a6c41815fc9328f8")
        self.assertTrue(isinstance(self.worm.source_unit_model, UnitModel))
        self.assertEqual(r7(1.000000055), 1.0000001)

    def test_groundbreaker_knockback_routes_to_source_port(self):
        # Source's dx/y rounding and speed clamps run on exact model.
        model = self.worm.source_unit_model
        knockback_pop(self.worm, 50, 70, 12)
        self.assertEqual(self.worm.state, "falling")
        self.assertEqual(model.dx, self.worm.dx)
        self.assertEqual(model.dy, self.worm.dy)
        self.assertAlmostEqual(self.worm.dy, -2)
        self.assertTrue(self.worm.rollable)

    def test_worm_step_uses_original_model_not_reconstructed_collision(self):
        knockback_pop(self.worm, 50, 70, 12)
        before = (self.worm.x, self.worm.y)
        trace = {}
        step_worm(self.ground, self.worm, gravity=1.0, trace_out=trace,
                  frame_tick=7)
        self.assertNotEqual((self.worm.x, self.worm.y), before)
        self.assertEqual((self.worm.dx, self.worm.dy),
                         (self.worm.source_unit_model.dx,
                          self.worm.source_unit_model.dy))
        self.assertEqual(trace.get("incomplete_roi"), None)

    def test_unstick_callback_carves_only_private_world(self):
        m = self.worm.source_unit_model
        m.on_custom_damage(80, 90, 19)
        self.assertEqual(self.ground.cuts, [(80, 90, 19)])
        self.assertIsInstance(self.ground.source_unit_world, UnitWorld)

    def test_outside_recorded_roi_is_not_silently_empty(self):
        self.worm.state = "falling"
        m = self.worm.source_unit_model
        m.stable = False
        self.worm.x = m._x = 2
        self.worm.px = m._px = 2
        trace = {}
        advance_source_unit(self.ground, self.worm, 1.0, trace)
        self.assertEqual(self.worm.state, "lost")
        self.assertTrue(trace["incomplete_roi"])

    def test_runtime_source_wiring_is_groundbreaker_only(self):
        text = (ROOT / "scripts/shards.py").read_text()
        self.assertIn("attach_source_units(world, states, world.active_shooter_id, gravity)", text)
        self.assertIn("apply_source_knockback(worm, bx, by, power)", text)
        self.assertIn("advance_source_unit(world, worm, gravity, trace_out, frame_tick)", text)
        bridge = (ROOT / "scripts/bridge.py").read_text()
        self.assertIn('default=51337', bridge)
        self.assertIn('"127.0.0.1"', bridge)


if __name__ == "__main__":
    unittest.main()
