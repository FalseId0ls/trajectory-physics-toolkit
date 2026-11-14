"""Tests from Force, ComponentForce and PhysParams recovered AVM2 methods."""
from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avm2_forces import ComponentForce, FORCE_CHANGED, Force, GameForces
from avm2_phys_params import (
    COLLIDES_WITH_ALL, COLLIDES_WITH_AMMO, COLLIDES_WITH_GROUND,
    COLLIDES_WITH_NOTHING, COLLIDES_WITH_UNIT, PhysParams,
)
from avm2_generic_motion import MotionBody, MotionHooks, next_state
from physics_engine_core import to_phys_precision


class DecompiledForceTests(unittest.TestCase):
    def test_force_constructor_sets_initial_components(self):
        f = Force("gravity", math.pi / 2, 1)
        self.assertAlmostEqual(f.ax, 0, places=15)
        self.assertEqual(f.ay, 1)
        self.assertEqual(f.angle, math.pi / 2)
        self.assertEqual(f.module, 1)

    def test_angle_and_module_setters_notify_without_updating_ax_ay(self):
        f = Force("test", 0, 5)
        observed = []
        f.add_listener(lambda name, source: observed.append((name, source.ax)))
        f.angle = math.pi
        f.module = 7
        self.assertEqual((f.ax, f.ay), (5, 0))
        self.assertEqual(observed, [(FORCE_CHANGED, 5)] * 2)

    def test_ax_and_ay_setter_notify_on_unchanged_values(self):
        f = Force("test", 0, 0)
        events = []
        f.add_listener(lambda name, source: events.append(name))
        f.ax = f.ax
        f.ay = f.ay
        self.assertEqual(events, [FORCE_CHANGED, FORCE_CHANGED])

    def test_wind_power_is_avm2_int32_and_dispatches_change(self):
        world = GameForces()
        self.assertEqual(world.get_wind_power(), 0)
        self.assertEqual(world.wind.ax, 0)
        events = []
        world.wind.add_listener(lambda name, source: events.append(source.ax))
        world.set_wind(-392)
        self.assertEqual(world.get_wind_power(), -392)
        self.assertEqual(world.wind.ax, -.392)
        world.set_wind(-392)
        self.assertEqual(events, [-.392, -.392])
        world.set_wind(2 ** 32 + 250)
        self.assertEqual(world.get_wind_power(), 250)
        self.assertEqual(world.wind.ax, .25)

    def test_component_positive_negative_layers_and_separate_clamps(self):
        f = ComponentForce("walk", 3.0, -2.0, 5.0, 4.0)
        observed = []
        f.add_listener(lambda name, source: observed.append((source.ax, source.ay)))
        f.x_pos = 4
        self.assertEqual(f.ax, 5)
        self.assertEqual(f.ay, -2)
        self.assertEqual(len(observed), 3)  # ax, ay, clamped ax
        f.y_neg = 7
        self.assertEqual(f.ax, 5)
        self.assertEqual(f.ay, -4)
        # Recalc re-applies x clamping even if the final x value is
        # unchanged: ax, ay, clamped ax, clamped ay => four more events.
        self.assertEqual(len(observed), 7)
        f.x_neg = 8
        self.assertEqual(f.ax, -1)
        self.assertEqual(f.ay, -4)

    def test_component_without_limits_keeps_very_large_axis_values(self):
        f = ComponentForce("free", 5, -8)
        f.x_pos = 1000
        f.y_pos = 2000
        self.assertEqual((f.ax, f.ay), (1005, 1992))

    def test_component_recalc_does_not_change_original_vector_angle_module(self):
        f = ComponentForce("force", 3, 4)
        self.assertAlmostEqual(f.module, 5)
        self.assertAlmostEqual(f.angle, math.atan2(4, 3))
        f.x_pos = 10
        self.assertEqual(f.module, 5)
        self.assertEqual(f.ax, 13)
        self.assertEqual(f.ay, 4)

    def test_motion_reads_dynamic_force_object_after_component_recalc(self):
        wind = Force("wind", 0, 0)
        body = MotionBody(0, 0, 0, 0, forces=[wind])
        wind.ax = 2
        next_state(body)
        self.assertEqual((body.dx, body.dy), (2, 0))


class DecompiledPhysParamsTests(unittest.TestCase):
    def test_constructor_initializes_real_engine_defaults(self):
        p = PhysParams(123)
        self.assertEqual(p.collide_type, 123)
        self.assertEqual(p.collides_with, COLLIDES_WITH_NOTHING)
        self.assertEqual((p.dx, p.dy), (0, 0))
        self.assertTrue(math.isnan(p.px))
        self.assertTrue(math.isnan(p.py))
        self.assertEqual((p.ground_shift_x, p.ground_shift_y), (0, 0))
        self.assertFalse(p.sinkable)
        self.assertFalse(p.disposed)
        self.assertFalse(p.stable)
        self.assertTrue(p.optimized_movement)

    def test_collider_flags_use_mask_then_strictly_greater_than_sixteen(self):
        p = PhysParams(0)
        for mask, expected in (
            (COLLIDES_WITH_NOTHING, (False, False, False)),
            (COLLIDES_WITH_GROUND, (True, False, False)),
            (COLLIDES_WITH_UNIT, (False, True, False)),
            (COLLIDES_WITH_AMMO, (False, False, True)),
            (COLLIDES_WITH_ALL, (True, True, True)),
        ):
            p.collides_with = mask
            self.assertEqual(
                (p.collides_with_ground, p.collides_with_unit,
                 p.collides_with_ammo), expected, mask)

    def test_ground_shift_adjusts_previous_integer_coords_and_resets_fractional(self):
        p = PhysParams(0)
        p._x, p._y = 200, 150
        p.px, p.py = 200.3, 150.8
        p.set_ground_shift(10, -4)
        self.assertEqual((p._x, p._y), (190, 154))
        self.assertEqual((p.px, p.py), (190, 154))
        p.set_ground_shift(5, 1)
        self.assertEqual((p._x, p._y), (195, 149))
        self.assertEqual((p.ground_shift_x, p.ground_shift_y), (5, 1))

    def test_physparams_rounds_each_position_and_velocity_setter(self):
        p = PhysParams(0)
        for name in ("dx", "dy", "px", "py"):
            setattr(p, name, 1.23456789)
            self.assertEqual(getattr(p, name), 1.2345679, name)
            setattr(p, name, -0.00000005)
            self.assertEqual(getattr(p, name), 0.0, name)

    def test_physparams_epsilon_check_is_strict_not_equal(self):
        p = PhysParams(0)
        p.dx = .0000009
        p.dy = .000001
        p.epsilon_speed_check()
        self.assertEqual(p.dx, 0)
        self.assertEqual(p.dy, .000001)
        p.epsilon_speed_check(.00001)
        self.assertEqual(p.dy, 0)

    def test_force_map_is_keyed_by_name_and_replacement_preserves_other_keys(self):
        p = PhysParams(0)
        first, later = Force("wind", 0, 2), Force("wind", 0, 3)
        gravity = Force("gravity", math.pi / 2, 1)
        p.add_force(first)
        p.add_force(gravity)
        self.assertTrue(p.has_force("wind"))
        p.add_force(later)
        self.assertIs(p.forces["wind"], later)
        self.assertIs(p.forces["gravity"], gravity)
        prior = p.forces
        p.remove_all_forces()
        self.assertIsNot(prior, p.forces)
        self.assertFalse(p.has_force("wind"))
        self.assertIn("wind", prior)
        p.add_force(first)
        p.remove_force("wind")
        self.assertFalse(p.has_force("wind"))

    def test_physparams_number_to_string_has_original_field_order(self):
        p = PhysParams(0)
        p.dx = 2
        p.px = 10
        text = p.to_string()
        self.assertEqual(
            text, "PhysParams{_stable=false,stopped=false,_x=0,"
                  "_y=0,px=10,py=NaN,dx=2,dy=0}")

    def test_dispose_sink_ignore_and_collide_type_setters(self):
        p = PhysParams(7)
        p.disposed = True
        p.sinkable = True
        p.ignores_terrain = True
        p.collide_type = 2 ** 32 + 12
        self.assertTrue(p.disposed)
        self.assertTrue(p.sinkable)
        self.assertTrue(p.ignores_terrain)
        self.assertEqual(p.collide_type, 12)


class DecompiledPrecisionTests(unittest.TestCase):
    def test_motion_model_rounds_each_substep_position_to_1e7(self):
        body = MotionBody(0, 0, 3, 1)
        next_state(body)
        # At every one of 3 substeps px += 1, py += 1/3.
        # PhysParams.py rounds the result after *each* assignment.
        self.assertEqual(body.px, 3)
        self.assertEqual(body.py, 0.9999999)
        self.assertEqual(body.y, 0)

    def test_motion_model_rounds_velocity_after_each_separate_force(self):
        body = MotionBody(0, 0, 0, 0,
                          forces=[(0.12345678, 0), (0.12345678, 0)])
        next_state(body)
        self.assertEqual(body.dx, 0.2469136)

    def test_to_phys_precision_handles_nonfinite_as3_rounding_inputs(self):
        self.assertTrue(math.isnan(to_phys_precision(math.nan)))
        self.assertEqual(to_phys_precision(math.inf), math.inf)
        self.assertEqual(to_phys_precision(-math.inf), -math.inf)
        v = to_phys_precision(-0.0)
        self.assertEqual(math.copysign(1, v), -1)


if __name__ == "__main__":
    unittest.main()
