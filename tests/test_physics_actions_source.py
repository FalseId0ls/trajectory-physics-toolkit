"""Grounded Physics.pcode world-action tests.

These assert recovered AVM2 observable ordering only, using fake Scene
objects; they are not differential verification against a running game.
"""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace as Obj

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avm2_physics_actions import process_each_unit_colliding_units, teleport_unit


class PhysicsWorldActionSourceTests(unittest.TestCase):
    def test_units_require_stable_other_model_and_strict_16x36_bounds(self):
        source = Obj(x=100, y=100, stable=True)
        near = Obj(x=115, y=135, stable=True)
        x_edge = Obj(x=116, y=100, stable=True)
        y_edge = Obj(x=100, y=136, stable=True)
        moving = Obj(x=100, y=100, stable=False)
        def wrap(model, disposed=False):
            return Obj(disposed=disposed, get_physic_model=lambda: model)
        unit_near, unit_x, unit_y, unit_moving = [
            wrap(near), wrap(x_edge), wrap(y_edge), wrap(moving)]
        units = [wrap(source), wrap(near, True),
                 unit_x, unit_y, unit_moving, unit_near]
        visits = []
        process_each_unit_colliding_units(
            source, Obj(process_unit=lambda u: visits.append(u) or False),
            units)
        self.assertEqual(visits, [unit_near])

    def test_processing_stops_on_first_truthy_callback(self):
        source = Obj(x=0, y=0)
        units = [
            Obj(disposed=False, get_physic_model=lambda: Obj(
                x=1, y=1, stable=True)),
            Obj(disposed=False, get_physic_model=lambda: Obj(
                x=2, y=2, stable=True))]
        visited = []
        process_each_unit_colliding_units(
            source, Obj(process_unit=lambda u: visited.append(u) or True),
            units)
        self.assertEqual(visited, [units[0]])

    def test_teleport_mutates_coords_before_callback_then_dispatch_then_unstable(self):
        actions = []
        class Unit:
            x, y, stable = 100, 200, True
            def set_speed_xy(self, dx, dy):
                actions.append(("speed", dx, dy, self.x, self.y))
            def set_clip_pos(self):
                actions.append(("clip", self.x, self.y))
            def dispatch_teleport(self, event, old, new):
                actions.append(("event", event.old, event.new, self.stable))
        u = Unit()
        def cb():
            actions.append(("callback", u.x, u.y))
        event = teleport_unit(u, 400, 150, cb)
        self.assertEqual(actions, [
            ("callback", 400, 150),
            ("speed", 0, 0, 400, 150),
            ("clip", 400, 150),
            ("event", (100, 200), (400, 150), True),
        ])
        self.assertEqual(event.old, (100, 200))
        self.assertEqual(event.new, (400, 150))
        self.assertFalse(u.stable)

    def test_pool_receives_original_point_before_destination(self):
        calls = []
        class Unit:
            x, y, stable = -1, -2, False
            def set_speed_xy(self, *_): pass
            def set_clip_pos(self): pass
            def dispatch_teleport(self, event, old, new):
                calls.append(("observed", old, new))
        u = Unit()
        teleport_unit(
            u, 5, 9,
            point_pool=lambda x, y: calls.append(("pool", x, y)) or (x,y))
        self.assertEqual(calls, [
            ("pool", -1, -2), ("pool", 5, 9),
            ("observed", (-1,-2), (5,9))
        ])
        self.assertFalse(u.stable)


if __name__ == "__main__":
    unittest.main()
