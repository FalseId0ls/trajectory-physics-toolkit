"""Original pcode behavior tests for 20 GenericPhysicModel API members.

All tests compare Python behavior against the *provided decompilation*,
not live AIR frame-execution parity.
"""
from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from avm2_generic_api import GenericPhysicModelAPI
from avm2_phys_params import PhysParams
from physics_engine_core import to_phys_precision


class DecompiledGenericAPI(unittest.TestCase):
    def setUp(self):
        self.params = PhysParams(0)
        self.phys = GenericPhysicModelAPI(self.params)
        self.events = []
        self.phys.add_listener(lambda kind, model: self.events.append(kind))

    def test_set_speed_vector_uses_precision_and_unstabilizes_when_power_nonzero(self):
        self.phys.stable = True
        self.events.clear()
        self.phys.set_speed_vector(0.123456789, 45)
        a = to_phys_precision(0.123456789)
        self.assertEqual(self.phys.speed_x,
                         to_phys_precision(math.cos(a) * 45))
        self.assertEqual(self.phys.speed_y,
                         to_phys_precision(math.sin(a) * 45))
        self.assertEqual(self.events, ["unstable"])
        self.assertFalse(self.phys.stable)

    def test_zero_power_set_vector_preserves_stability_but_still_overwrites_velocities(self):
        self.phys.stable = True
        self.phys.set_speed_xy(10, 5)
        self.phys.stable = True
        self.events.clear()
        self.phys.set_speed_vector(2.0, 0)
        self.assertTrue(self.phys.stable)
        self.assertEqual((self.phys.speed_x, self.phys.speed_y), (0, 0))
        self.assertEqual(self.events, [])

    def test_add_speed_vector_uses_previous_precise_velocity_and_notifies_even_if_unstable(self):
        self.phys.set_speed_xy(1.2345678, 2.0)
        self.events.clear()
        self.phys.add_speed_vector(math.pi / 2, 3)
        # Source rounds PI/2 to 1e-7 BEFORE cos(), leaving a tiny
        # nonzero cos component; adding 3*cos(rounded angle) rounds the
        # original x velocity up by one 1e-7 unit.
        a = to_phys_precision(math.pi / 2)
        self.assertEqual(self.phys.speed_x,
                         to_phys_precision(1.2345678 + math.cos(a) * 3))
        self.assertEqual(self.phys.speed_y,
                         to_phys_precision(2.0 + math.sin(a) * 3))
        self.assertEqual(self.events, ["unstable"])

    def test_zero_power_add_vector_does_not_emit_unstable(self):
        self.phys.stable = True
        self.events.clear()
        self.phys.add_speed_vector(.25, 0)
        self.assertEqual(self.events, [])
        self.assertTrue(self.phys.stable)

    def test_set_speed_xy_uses_strict_epsilon_for_stability_transition(self):
        self.phys.stable = True
        self.events.clear()
        self.phys.set_speed_xy(.000001, -.000001)
        self.assertTrue(self.phys.stable)
        self.assertEqual(self.events, [])
        self.phys.set_speed_xy(.0000011, 0)
        self.assertFalse(self.phys.stable)
        self.assertEqual(self.events, ["unstable"])

    def test_add_speed_xy_adds_in_source_order_and_unstabilizes_at_threshold(self):
        self.phys.set_speed_xy(1, 2)
        self.phys.stable = True
        self.events.clear()
        self.phys.add_speed_xy(0.0000009, 0)
        self.assertEqual(self.events, [])
        self.assertTrue(self.phys.stable)
        self.assertEqual(self.phys.speed_x, 1.0000009)
        self.phys.add_speed_xy(0, -2)
        self.assertFalse(self.phys.stable)
        self.assertEqual(self.events, ["unstable"])
        self.assertEqual(self.phys.speed_y, 0)

    def test_clear_is_a_no_op_and_stop_only_sets_stopped(self):
        self.phys.set_speed_xy(7, 3)
        self.phys.stable = True
        self.events.clear()
        self.phys.clear()
        self.assertEqual((self.phys.speed_x, self.phys.speed_y), (7, 3))
        self.assertTrue(self.phys.stable)
        self.assertEqual(self.events, [])
        self.assertFalse(self.phys.is_stoped)
        self.phys.stop()
        self.assertTrue(self.phys.is_stoped)
        self.assertTrue(self.phys.stable)
        self.assertEqual(self.events, [])

    def test_last_distance_reads_uint_and_speed_is_math2_distance_rounded(self):
        self.phys._last_travelled_distance = (1 << 32) + 27
        self.assertEqual(self.phys.last_travelled_distance, 27)
        self.phys.set_speed_xy(3, 4)
        self.assertEqual(self.phys.speed, 5)
        self.assertEqual(self.phys.speed_x, 3)
        self.assertEqual(self.phys.speed_y, 4)
        self.assertEqual(self.phys.angle, to_phys_precision(math.atan2(4, 3)))

    def test_x_y_setters_update_private_int_and_fractional_coordinate(self):
        self.phys.x = -25
        self.phys.y = 320
        self.assertEqual((self.phys.x, self.phys.y), (-25, 320))
        self.assertEqual((self.params._x, self.params._y), (-25, 320))
        self.assertEqual((self.params.px, self.params.py), (-25., 320.))
        self.phys.x = (1 << 32) + 11
        self.assertEqual(self.phys.x, 11)

    def test_keep_unstable_getter_setter_and_stable_side_effect(self):
        self.assertFalse(self.phys.keep_unstable)
        self.phys.stable = True
        self.events.clear()
        self.phys.keep_unstable = True
        self.assertTrue(self.phys.keep_unstable)
        self.assertFalse(self.phys.stable)
        self.assertEqual(self.events, ["unstable"])
        self.events.clear()
        self.phys.keep_unstable = False
        self.assertFalse(self.phys.keep_unstable)
        self.assertEqual(self.events, [])
        self.phys.stable = True
        self.events.clear()
        self.phys.keep_unstable = False
        self.assertEqual(self.events, ["unstable"])

    def test_stable_setter_emits_every_time_not_only_on_transition(self):
        self.phys.stable = True
        self.phys.stable = True
        self.phys.stable = False
        self.phys.stable = False
        self.assertEqual(self.events, ["stable", "stable", "unstable", "unstable"])
        self.assertFalse(self.params.stable)

    def test_remove_listener_works_without_affecting_physics_state(self):
        events = []
        cb = lambda kind, obj: events.append(kind)
        self.phys.add_listener(cb)
        self.phys.stable = True
        self.phys.remove_listener(cb)
        self.phys.stable = False
        self.assertEqual(events, ["stable"])


if __name__ == "__main__":
    unittest.main()
