"""Source-derived AmmoPhysicModel ignored-unit and swept-query tests."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avm2_ammo_motion import AmmoUnitTracker, ammo_swept_unit_zone
from bridge import Worm


def unit(i: str, x: float, y: float) -> Worm:
    return Worm(i, x, y, 34, 36, 500, True)


class AmmoPhysicModelTests(unittest.TestCase):
    def test_source_swept_zone_uses_int_not_floor_on_negative_delta(self):
        self.assertEqual(ammo_swept_unit_zone(100, 200, -30.9, 5.5),
                         (52, 182, 117, 223))
        self.assertEqual(ammo_swept_unit_zone(-100, -200, -2.7, -5.5),
                         (-119, -223, -83, -182))

    def test_initially_overlapping_unit_is_ignored_until_exiting(self):
        shooter = unit("self", 0, 0)
        tracker = AmmoUnitTracker()
        tracker.prepare(0, 0, 45, 0, [shooter])
        self.assertIn("self", tracker.ignored_ids)
        self.assertEqual(tracker.get_hits(0, 0), [])
        tracker.prepare(18, 0, -5, 0, [shooter])
        self.assertNotIn("self", tracker.ignored_ids)
        tracker.prepare(0, 0, 0, 0, [shooter])
        self.assertEqual([w.id for w in tracker.get_hits(0, 0)],
                         ["self"])

    def test_worm_candidates_cover_swept_zone(self):
        units = [
            unit("ahead", 140, 200), unit("behind", 20, 200),
            unit("too_high", 140, 150), unit("too_far", 200, 200)
        ]
        tracker = AmmoUnitTracker(ignore_units_on_spawn=False)
        tracker.prepare(100, 200, 40, 0, units)
        self.assertEqual([w.id for w in tracker.candidates], ["ahead"])

    def test_one_collision_is_temporarily_ignored_in_same_tick(self):
        victim = unit("victim", 140, 200)
        tracker = AmmoUnitTracker(ignore_units_on_spawn=False)
        tracker.prepare(100, 200, 50, 0, [victim])
        self.assertEqual([w.id for w in tracker.get_hits(140, 200)],
                         ["victim"])
        self.assertEqual(tracker.get_hits(140, 200), [])

    def test_other_ammo_and_dynamic_objects_not_misrepresented_as_ported(self):
        # The source has COLLIDES_WITH_AMMO and COLLIDES_WITH_OTHER
        # broadphase branches. This helper intentionally covers only UNIT.
        tracker = AmmoUnitTracker()
        self.assertFalse(tracker.initialized)
        self.assertEqual(tracker.candidates, [])


if __name__ == "__main__":
    unittest.main()
