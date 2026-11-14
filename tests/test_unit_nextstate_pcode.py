"""Opcode-derived UnitPhysicModel.nextState rolling and crawl tests."""
import unittest

from avm2_unit_motion import UnitStepHooks, UnitStepState, next_unit_state


class UnitPhysicModelSchedulerTests(unittest.TestCase):
    def test_roll_truncates_nine_tenths_toward_zero_then_moves_each_pixel(self):
        s = UnitStepState(100, 200, rolling=10)
        moves = []
        hooks = UnitStepHooks(
            next_roll_pos=lambda state, to: (
                moves.append(to) or setattr(state, "x", to) or True))
        next_unit_state(s, hooks)
        self.assertEqual(s.rolling, 9)
        self.assertEqual(s.x, 109)
        self.assertEqual(moves, list(range(101, 110)))
        self.assertEqual(s.roll_distance, 9)

    def test_negative_roll_moves_left_and_decelerates(self):
        s = UnitStepState(100, 200, rolling=-10)
        hooks = UnitStepHooks(next_roll_pos=lambda state, x: (
            setattr(state, "x", x) or True))
        next_unit_state(s, hooks)
        self.assertEqual((s.x, s.rolling, s.roll_distance), (91, -9, 9))

    def test_roll_magnitude_one_stops_without_parent_step(self):
        s = UnitStepState(100, 200, rolling=1)
        events = []
        hooks = UnitStepHooks(
            stop_speed=lambda _: events.append("stop"),
            super_next_state=lambda _: events.append("parent"))
        next_unit_state(s, hooks)
        self.assertEqual(events, ["stop"])
        self.assertEqual(s.rolling, 0)

    def test_roll_distance_stops_only_when_greater_than_250(self):
        for distance, stopped in ((250, False), (251, True)):
            with self.subTest(distance=distance):
                s = UnitStepState(100, 200, rolling=10,
                                  roll_distance=distance)
                events = []
                hooks = UnitStepHooks(
                    stop_speed=lambda _: events.append("stop"),
                    next_roll_pos=lambda state, x: False)
                next_unit_state(s, hooks)
                self.assertEqual(bool(events), stopped)

    def test_roll_collision_stops_attempts_early(self):
        s = UnitStepState(100, 200, rolling=20)
        events = []
        next_unit_state(s, UnitStepHooks(
            next_roll_pos=lambda state, to: events.append(to) or False))
        self.assertEqual(len(events), 1)
        self.assertEqual(s.roll_distance, 1)

    def test_crawl_energy_moves_only_after_strictly_over_ten(self):
        s = UnitStepState(100, 200, crawling=5)
        steps = []
        hooks = UnitStepHooks(next_crawl_pos=lambda state, to: (
            steps.append(to) or setattr(state, "x", to) or True))
        next_unit_state(s, hooks)
        self.assertEqual((s.walk_energy, s.x), (5, 100))
        next_unit_state(s, hooks)
        self.assertEqual((s.walk_energy, s.x), (10, 100))
        next_unit_state(s, hooks)
        self.assertEqual((s.walk_energy, s.x), (5, 101))
        self.assertEqual(steps, [101])

    def test_negative_crawl_energy_changes_direction(self):
        s = UnitStepState(100, 200, crawling=-22)
        hooks = UnitStepHooks(next_crawl_pos=lambda state, to: (
            setattr(state, "x", to) or True))
        next_unit_state(s, hooks)
        self.assertEqual((s.x, s.walk_energy), (98, -2))

    def test_crawl_block_resets_energy_and_no_parent_step(self):
        s = UnitStepState(100, 200, crawling=20)
        events = []
        next_unit_state(s, UnitStepHooks(
            next_crawl_pos=lambda state, to: events.append("blocked") or False,
            super_next_state=lambda state: events.append("parent")))
        self.assertEqual(events, ["blocked"])
        self.assertEqual(s.walk_energy, 0)

    def test_ordinary_unit_delegates_to_parent_and_bounds_last(self):
        s = UnitStepState(100, 200)
        events = []
        next_unit_state(s, UnitStepHooks(
            super_next_state=lambda state: events.append("parent"),
            check_bounds=lambda state: events.append("bounds")))
        self.assertEqual(events, ["parent", "bounds"])

    def test_stable_resets_roll_distance_and_disposed_skips_bounds(self):
        s = UnitStepState(100, 200, stable=True, disposed=True,
                          roll_distance=42)
        events = []
        next_unit_state(s, UnitStepHooks(
            check_bounds=lambda state: events.append("bounds")))
        self.assertEqual(s.roll_distance, 0)
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main()
