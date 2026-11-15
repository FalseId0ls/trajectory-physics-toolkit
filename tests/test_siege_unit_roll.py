"""Source-derived rollability trigger and unit-contact regressions.

These are small deterministic shape tests, not evidence that the full
AIR Scene and UnitObject event scheduler are reproduced.
"""
from __future__ import annotations

import math
import unittest

from avm2_generic_motion import MotionBody
from shards import WormState, knockback_pop
from siege_unit_roll import process_ground_contact, step_source_rolling


class FlatGroundWorld:
    width = 200
    height = 180
    water_y = 160
    siege_worms = ()
    active_shooter_id = None

    def solid(self, x, y):
        return y >= 30

    def covered(self, x, y, margin=0):
        # Full flat-ground test world: ROI margin is not a cropped scan.
        # The real world separately guards incomplete 420-px captures.
        return 0 <= x < self.width and 0 <= y < self.height


class UnitSourceRollingTests(unittest.TestCase):
    def test_damage_marks_fast_unit_rollable_only_when_opted_in(self):
        source = WormState("2", True, 500, 10, 10, 10, 10)
        source.use_source_rolling = True
        knockback_pop(source, 0, 25, 50)
        self.assertTrue(source.rollable)
        self.assertEqual(source.state, "falling")
        legacy = WormState("2", True, 500, 10, 10, 10, 10)
        knockback_pop(legacy, 0, 25, 50)
        self.assertFalse(legacy.rollable)

    def test_fast_oblique_rollable_contact_enters_rolling(self):
        world = FlatGroundWorld()
        unit = WormState("2", True, 500, 10, 10, 10, 10,
                         dx=15.0, dy=4.0, state="falling",
                         use_source_rolling=True, rollable=True)
        body = MotionBody(11., 11., 15., 4.)
        engine = process_ground_contact(world, unit, body, 10, 10)
        self.assertGreater(unit.rolling, 1)
        self.assertEqual(unit.state, "rolling")
        self.assertEqual([body.x,body.y], [11,10])
        self.assertEqual([body.dx,body.dy], [0,0])
        self.assertFalse(engine.stable)
        before = unit.rolling
        step_source_rolling(world, unit)
        self.assertGreater(unit.x, 11)
        self.assertLess(unit.x, world.width)
        self.assertEqual(unit.rolling, int(before * 0.9))
        self.assertEqual(unit.state, "rolling")

    def test_non_rollable_fast_impact_does_not_invent_roll(self):
        world = FlatGroundWorld()
        unit = WormState("2", True, 500, 10, 10, 10, 10,
                         dx=15.0, dy=4.0, state="falling",
                         use_source_rolling=True, rollable=False)
        body = MotionBody(11., 11., 15., 4.)
        process_ground_contact(world, unit, body, 10, 10)
        self.assertEqual(unit.rolling, 0)
        self.assertNotEqual(unit.state, "rolling")


if __name__ == "__main__":
    unittest.main()
