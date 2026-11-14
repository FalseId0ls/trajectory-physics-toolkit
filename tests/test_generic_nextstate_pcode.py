"""Opcode-level control-flow tests for GenericPhysicModel.nextState."""
import math
import unittest

from avm2_generic_motion import MotionBody, MotionHooks, next_state


class FakeObject:
    def __init__(self, identity, disposed=False):
        self.id = identity
        self.disposed = disposed


class GenericMotionNextStateTests(unittest.TestCase):
    def test_zero_velocity_still_receives_force_after_zero_substeps(self):
        body = MotionBody(10.4, 20.7, 0, 0, forces=[(0.2, 1.0)])
        trace = []
        next_state(body, trace=trace)
        self.assertEqual((body.x, body.y), (10, 20))
        self.assertEqual((body.dx, body.dy), (0.2, 1))
        self.assertEqual(body.last_travelled_distance, 0)
        self.assertEqual(trace, [])

    def test_round_down_step_count_but_normalize_using_unrounded_speed(self):
        body = MotionBody(10, 20, 4.5, 2.25)
        trace = []
        next_state(body, trace=trace)
        # int(4.5)=4, each substep=(1,.5), NOT (4.5/4,2.25/4).
        self.assertEqual((body.x, body.y), (14, 22))
        self.assertAlmostEqual(body.px, 14.0)
        self.assertAlmostEqual(body.py, 22.0)
        self.assertEqual(body.last_travelled_distance, int(math.hypot(4, 2)))
        self.assertEqual(len([x for x in trace if x["kind"] == "substep"]), 4)

    def test_terrain_is_checked_each_substep_objects_only_every_fourth(self):
        body = MotionBody(10, 20, 9, 0)
        ground = []
        objects = []
        hooks = MotionHooks(
            hit_ground=lambda body, old_x, old_y: ground.append(body.x) or False,
            get_hit_objects=lambda body: objects.append(body.x) or (),
        )
        next_state(body, hooks)
        self.assertEqual(ground, list(range(11, 20)))
        self.assertEqual(objects, [11, 15, 19])

    def test_collides_with_nothing_moves_full_fractional_velocity(self):
        body = MotionBody(10.25, 20.75, 4.5, -2.25,
                          collides=False, forces=[(0.25, 1.0)])
        next_state(body, MotionHooks(
            hit_ground=lambda *args: self.fail("unexpected ground test"),
            get_hit_objects=lambda *args: self.fail("unexpected object test")
        ))
        self.assertAlmostEqual(body.px, 14.75)
        self.assertAlmostEqual(body.py, 18.5)
        self.assertEqual((body.x, body.y), (14, 18))
        self.assertEqual((body.dx, body.dy), (4.75, -1.25))

    def test_ground_collision_can_stop_and_force_addition_occurs_after(self):
        body = MotionBody(10, 20, 6, 0, forces=[(.2, 1)])
        hit_calls = []
        def hit(body, *_):
            hit_calls.append(body.x)
            return body.x == 13
        def collision(body, other, prev_x, prev_y, _):
            self.assertIsNone(other)
            self.assertEqual((prev_x, prev_y), (12, 20))
            body.px, body.py = prev_x, prev_y
            body.x, body.y = prev_x, prev_y
            body.stopped = True
        next_state(body, MotionHooks(hit_ground=hit, process_collision=collision))
        self.assertEqual(hit_calls, [11, 12, 13])
        self.assertEqual((body.x, body.y), (12, 20))
        self.assertEqual(body.last_travelled_distance, 2)
        self.assertEqual((body.dx, body.dy), (6.2, 1))

    def test_collision_handler_can_stop_movement_becoming_stable(self):
        body = MotionBody(10, 20, 6, 0, forces=[(1, 1)])
        def collision(body, *_):
            body.stable = True
        next_state(body, MotionHooks(
            hit_ground=lambda body, *_: body.x == 11,
            process_collision=collision))
        self.assertEqual((body.x, body.y), (11, 20))
        self.assertEqual((body.dx, body.dy), (6, 0))

    def test_cancelled_object_collision_does_not_call_collision_handler(self):
        body = MotionBody(10, 20, 9, 0)
        called = []
        hooks = MotionHooks(
            get_hit_objects=lambda body: [FakeObject("ghost")] if body.x == 11 else (),
            cancel_object_collision=lambda body, other: True,
            process_collision=lambda *args: called.append(args),
        )
        next_state(body, hooks)
        self.assertEqual(called, [])
        self.assertEqual(body.x, 19)

    def test_only_first_non_cancelled_object_processed_per_substep(self):
        body = MotionBody(10, 20, 1, 0)
        calls = []
        hooks = MotionHooks(
            get_hit_objects=lambda body: [
                FakeObject("gone", disposed=True),
                FakeObject("one"), FakeObject("two")],
            process_collision=lambda body, other, x, y, stop: calls.append(other.id),
        )
        next_state(body, hooks)
        self.assertEqual(calls, ["one"])

    def test_ground_collision_without_stop_continues_remaining_substeps(self):
        body = MotionBody(10, 20, 3, 0)
        processed = []
        hooks = MotionHooks(
            hit_ground=lambda body, *_: body.x == 11,
            process_collision=lambda body, other, *_: processed.append(body.x),
        )
        next_state(body, hooks)
        self.assertEqual(processed, [11])
        self.assertEqual(body.x, 13)

    def test_disposal_from_bounds_check_stops_before_collision_checks(self):
        body = MotionBody(10, 20, 9, 0)
        visited = []
        def check(body):
            if body.x >= 14:
                body.disposed = True
        hooks = MotionHooks(
            check_bounds=check,
            hit_ground=lambda body, *_: visited.append(body.x) or False,
        )
        next_state(body, hooks)
        self.assertTrue(body.disposed)
        self.assertEqual(visited, [11, 12, 13])
        self.assertEqual(body.x, 14)

    def test_epsilon_force_threshold_exactly_matches_strict_greater_than(self):
        # Physics.EPSILON is exactly 0.000001 in Physics.pcode.
        body = MotionBody(0, 0, 0, 0,
                          forces=[(0.000001, -0.000001),
                                  (0.000001001, -0.000001001)])
        next_state(body)
        self.assertAlmostEqual(body.dx, .000001001)
        self.assertAlmostEqual(body.dy, -.000001001)

    def test_stable_body_does_not_move_or_receive_force(self):
        body = MotionBody(5, 8, 7, 9, stable=True, forces=[(3, 4)])
        next_state(body)
        self.assertEqual((body.x, body.y, body.dx, body.dy), (5, 8, 7, 9))


if __name__ == "__main__":
    unittest.main()
