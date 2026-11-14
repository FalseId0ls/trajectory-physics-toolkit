"""Source-ordered regression suite for Wormix pcode physics pass V.

Tests compare source-defined function behavior with the Python ports.
They do not establish live AIR engine parity or clone external Scene.
"""
from pathlib import Path
import math
import sys
import unittest
from types import SimpleNamespace as Obj

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from avm2_hit_test_api import HitTestAPI, Point
from avm2_physics_queries import (
    get_ground_diff, get_normal_in_point, get_normal, get_units_in_circle,
    get_game_objects_in_cone, girder_check_game_objects_in_circle,
    nearest_free_point)
from avm2_phys_params import (
    PhysParams, COLLIDES_WITH_GROUND, COLLIDES_WITH_UNIT, COLLIDES_WITH_ALL)
from avm2_generic_collisions import GenericCollisionAPI, SceneState
from avm2_ammo_api import AmmoPhysicModelAPI
from avm2_notstucking_engine import NotStuckingEngineAPI
from avm2_animal_engine import AnimalEngineAPI
from avm2_unit_engine import UnitEngineAPI
from avm2_cat_engine import CatEngineAPI


class Pass5HitTestTests(unittest.TestCase):
    def test_gameobject_stencil_min_height_and_strict_first_hit(self):
        queries = []
        hit = HitTestAPI(
            lambda x, y: queries.append((x, y)) or (x, y) == (4, 0),
            lambda *_: False)
        self.assertTrue(hit.game_object(0, 0, 1))
        self.assertIn((4, 0), queries)
        self.assertFalse(hit.game_object(20, 20, 5))

    def test_directional_updown_sweep_reverses_at_center(self):
        queries = []
        hit = HitTestAPI(
            lambda x, y: queries.append((x, y)) or False,
            lambda *_: False)
        hit.gobj_up_down(100, 100, 18, False, True, full_sweep=False)
        self.assertEqual(len(queries), 7)
        self.assertEqual([x for x, y in queries], list(range(103, 96, -1)))
        # The S-shaped probe reverses Y halfway through, returning
        # to its original height after the final sample.
        self.assertEqual(queries[0][1], queries[-1][1])
        self.assertEqual(min(y for _, y in queries), 82)

    def test_directional_leftright_hits_only_leading_sweep(self):
        hit = HitTestAPI(
            lambda x, y: (x, y) == (96, 100), lambda *_: False)
        self.assertTrue(hit.gobj_left_right(100, 100, 18, False, True))
        self.assertFalse(hit.gobj_left_right(100, 100, 18, False, False))

    def test_circle_midpoint_samples_permanent_and_current(self):
        recorded = []
        hit = HitTestAPI(
            lambda x, y: recorded.append(("current", x, y)) or False,
            lambda x, y: recorded.append(("permanent", x, y)) or
            (x, y) == (1, -3))
        self.assertTrue(hit.circle(1, 1, True, 4, permanent=True))
        self.assertTrue(all(v[0] == "permanent" for v in recorded))
        self.assertFalse(hit.circle(20, 20, True, 4, permanent=True))
        self.assertFalse(hit.circle(1, 1, False, 4, permanent=False))


class Pass5PhysicsTests(unittest.TestCase):
    def _unit(self, x, y, kind=1):
        return Obj(x=x, y=y, width=34, height=36,
                   phys_params=Obj(collide_type=kind),
                   ground_shift_x=0, ground_shift_y=0,
                   has_physic_model=True)

    def test_get_units_in_circle_mutates_original_list_and_inverts(self):
        center = self._unit(100, 100)
        far = self._unit(200, 200)
        v = [center, far]
        self.assertIs(get_units_in_circle(100, 100, 10, v), v)
        self.assertEqual(v, [center])
        v2 = [center, far]
        # The actual Vector loop intentionally (?) skips index zero.
        self.assertEqual(get_units_in_circle(100, 100, 10, v2, inside=False),
                         [center, far])
        self.assertEqual(get_units_in_circle(
            100, 100, 10, get_scene_units=lambda: [center, far]), [center])
        self.assertEqual(get_units_in_circle(
            100, 100, 10, [far]), [far])  # index zero never visited

    def test_get_game_objects_in_cone_strict_angle_and_wrap(self):
        right = self._unit(120, 100, 2)
        left = self._unit(80, 100, 2)
        up = self._unit(100, 80, 2)
        objects = [right, left, up]
        self.assertEqual(get_game_objects_in_cone(
            100, 100, 50, 0, .2, objects), [right])
        self.assertEqual(get_game_objects_in_cone(
            100, 100, 50, math.pi, .1, objects), [left])
        self.assertEqual(get_game_objects_in_cone(
            100, 100, 50, -math.pi, .1, objects), [left])

    def test_girder_circle_skips_source_tag_and_uses_groundshift(self):
        ignored = self._unit(100, 100)
        tagged = self._unit(100, 100)
        shifted = self._unit(140, 100, 2)
        shifted.ground_shift_x = -40
        objects = [ignored, tagged, shifted]
        self.assertTrue(girder_check_game_objects_in_circle(
            100, 100, 10, objects, lambda obj: obj is tagged))
        self.assertFalse(girder_check_game_objects_in_circle(
            100, 100, 10, [tagged], lambda obj: obj is tagged))

    def test_get_ground_diff_returns_last_free_pixel_or_fallback(self):
        ground = lambda x, y: y >= 50
        self.assertEqual(get_ground_diff(0, 46, ground), -3)
        self.assertEqual(get_ground_diff(0, 55, ground), 6)
        self.assertEqual(get_ground_diff(0, 55, lambda *_: True, 3), 10)
        self.assertEqual(get_ground_diff(0, 5, lambda *_: False, 3), 0)

    def test_get_normal_in_point_uses_two_three_px_horizontal_ground_diffs(self):
        ground = lambda x, y: y >= 50 + x
        expected_l = get_ground_diff(7, 50, ground)
        expected_r = get_ground_diff(13, 50, ground)
        angle = math.atan2(expected_l - expected_r, 4)
        if angle < 0: angle += math.pi
        expected = angle + math.pi / 2 if angle < math.pi / 2 else angle - math.pi / 2
        self.assertAlmostEqual(get_normal_in_point(10, 50, ground), expected)

    def test_get_normal_uses_exact_128_points_and_fallback_angle(self):
        calls = []
        result = get_normal(100, 100, lambda x, y: calls.append((x, y)) or False)
        self.assertEqual(len(calls), 128)
        self.assertEqual(result, math.pi / 2)
        angle = get_normal(100, 100, lambda x, y: x < 100, radius=20)
        self.assertGreater(abs(angle), math.pi / 2)

    def test_nearest_free_point_square_spiral_order(self):
        looked = []
        def occupied(x, y):
            looked.append((x, y))
            return not (x == 1 and y == -1)
        result = Point(-1, -1)
        self.assertTrue(nearest_free_point(0, 0, occupied, 4, result))
        self.assertEqual((result.x, result.y), (1, -1))
        self.assertEqual(looked[:2], [(0, 0), (-1, -1)])
        self.assertEqual(len(looked), 4)
        self.assertFalse(nearest_free_point(0, 0, lambda *_: True, 2))


class Pass5GenericCollisionTests(unittest.TestCase):
    def test_constructor_and_ground_shifted_pixel(self):
        p = PhysParams(0)
        scene = SceneState(600, 400)
        model = GenericCollisionAPI(p, lambda x, y: (x, y) == (13, 24),
                                    scene)
        # PhysParams.setGroundShift re-bases the stored integer coords,
        # so apply it BEFORE setting the current game-space position.
        p.set_ground_shift(3, 4)
        model.x = 10
        model.y = 20
        self.assertFalse(model.hit_test_ground(0, 0))
        p.collides_with = COLLIDES_WITH_GROUND
        self.assertTrue(model.hit_test_ground(0, 0))

    def test_bounds_water_and_outside_events(self):
        calls = []
        p = PhysParams(0)
        model = GenericCollisionAPI(p, lambda *_: False,
                                    SceneState(600, 400, 50, True),
                                    lambda a, b: calls.append((a, b)))
        model.x, model.y = 100, 350
        p.sinkable = True
        model.check_bounds()
        self.assertEqual(calls, [])
        model.y = 351
        model.check_bounds()
        self.assertEqual(calls, [(True, False)])
        p.sinkable = False
        model.x = -601
        model.check_bounds()
        self.assertEqual(calls[-1], (False, True))

    def test_base_ground_collision_stops_and_stabilizes_on_downward_impact(self):
        model = GenericCollisionAPI(
            PhysParams(0), lambda *_: False, SceneState(600, 400))
        model.x, model.y = 100, 101
        model.phys_params.dx = 4
        model.phys_params.dy = 2
        model.process_collision(None, 100, 100)
        self.assertEqual((model.x, model.y), (100, 100))
        self.assertEqual((model.speed_x, model.speed_y), (0, 0))
        self.assertTrue(model.stable)
        self.assertTrue(model.is_stoped)

    def test_base_collision_ceiling_reflects_y_and_reverses_x(self):
        model = GenericCollisionAPI(
            PhysParams(0), lambda *_: True, SceneState(600, 400))
        model.x, model.y = 101, 100
        model.phys_params.dx = 10
        model.phys_params.dy = -4
        model.process_collision(None, 100, 99)
        self.assertEqual((model.x, model.y), (100, 99))
        self.assertAlmostEqual(model.speed_x, -6)
        self.assertAlmostEqual(model.speed_y, 4)
        self.assertTrue(model.is_stoped)


class Pass5AmmoSourceTests(unittest.TestCase):
    def _unit(self, name, x, y, kind):
        return Obj(id=name, x=x, y=y, width=34, height=36,
                   disposed=False, physic_model=object(),
                   contains=lambda px, py: abs(px-x)<17 and abs(py-y)<18)

    def test_cached_get_hit_objects_identity_and_once(self):
        enemy = self._unit("e", 5, 5, 1)
        m = AmmoPhysicModelAPI(
            PhysParams(0), hit_test_object=lambda o: True)
        m.collision_pretenders = [enemy]
        hits = []
        m.get_hit_objects(hits)
        m.get_hit_objects(hits)
        self.assertEqual(hits, [enemy])

    def test_set_collision_pretenders_source_unit_ammo_other_query_order(self):
        m = AmmoPhysicModelAPI(PhysParams(0))
        m.x, m.y = 100, 100
        m.set_speed_xy(20, 0)
        m.phys_params.collides_with = COLLIDES_WITH_ALL
        u = self._unit("u", 140, 100, 1)
        a = self._unit("a", 110, 100, 2)
        o = self._unit("o", 120, 100, 3)
        called = []
        def query(kind):
            called.append(kind)
            return {1:[u], 2:[a], 3:[o]}[kind]
        m.set_collision_pretenders(query)
        self.assertEqual(called, [1, 2, 3])
        self.assertEqual(m.collision_pretenders, [u, a, o])

    def test_ammo_next_state_initializes_then_purges_then_calls_parent(self):
        p = PhysParams(0)
        a, b = self._unit("a", 100, 100, 1), self._unit("b", 200, 100, 1)
        current = {id(a)}
        m = AmmoPhysicModelAPI(p, hit_test_object=lambda obj: id(obj) in current)
        m.x, m.y = 100, 100
        p.collides_with = COLLIDES_WITH_UNIT
        order = []
        m.next_state(lambda: order.append("units") or [a,b],
                     lambda kind: order.append("query") or [a,b],
                     lambda: order.append("parent"))
        self.assertEqual(m.ignored_units, [a])
        # A UNIT-only flag still runs the OTHER broadphase branch:
        # setCollisionPretenders always queries OTHER unless collides
        # with NOTHING or GROUND only.
        self.assertEqual(order, ["units", "query", "query", "parent"])
        current.clear()
        m.next_state(lambda: self.fail("initialized twice"),
                     lambda kind: [a,b], lambda: None)
        self.assertEqual(m.ignored_units, [])

    def test_ammo_process_collision_restores_position_if_not_ignoring_terrain(self):
        m = AmmoPhysicModelAPI(PhysParams(0))
        m.x, m.y = 120, 120
        m.process_collision(None, 110, 115, {"stopObject":True})
        self.assertEqual((m.x, m.y), (110, 115))
        self.assertTrue(m.is_stoped)
        m.phys_params.stopped = False
        m.phys_params.ignores_terrain = True
        m.x = 120
        m.process_collision(None, 110, 115, {"stopObject":True})
        self.assertEqual(m.x, 120)
        self.assertFalse(m.is_stoped)


class Pass5NotStuckTests(unittest.TestCase):
    def test_constructor_and_ten_collisions_relocate_to_first_free_point(self):
        p = PhysParams(0)
        occupied = lambda x,y: (x,y) != (1, -1)
        m = NotStuckingEngineAPI(
            p, lambda *_: True, SceneState(600, 400),
            radius=12, move_limit=2, unit_occupied=occupied)
        self.assertEqual((m.radius, m.move_limit), (12, 2))
        m.x = m.y = 0
        for i in range(9):
            m.collide_with_ground(0, 0)
            self.assertFalse(m.stable)
        m.collide_with_ground(0, 0)
        self.assertTrue(m.stable)
        self.assertEqual((m.x, m.y), (1, -1))

    def test_changed_coordinates_reset_try_counter(self):
        m = NotStuckingEngineAPI(
            PhysParams(0), lambda *_: True, SceneState(600,400),
            unit_occupied=lambda *_: False)
        m.collide_with_ground(0,0)
        self.assertEqual(m.tries,1)
        m.x = 1
        m.collide_with_ground(0,0)
        self.assertEqual(m.tries,0)

    def test_collision_chains_super_before_unsticking_and_ignores_object(self):
        m = NotStuckingEngineAPI(
            PhysParams(0), lambda *_: True, SceneState(600,400),
            unit_occupied=lambda *_: True)
        m.x = m.y = 0
        m.process_collision(object(),0,0)
        self.assertEqual(m.tries,0)
        m.process_collision(None,0,0)
        self.assertEqual(m.tries,1)


class Pass5AnimalAndCatTests(unittest.TestCase):
    def _hit(self, predicate):
        return HitTestAPI(predicate, predicate)

    def test_animal_constructor_and_collision_narrow_v_large_jump(self):
        h = self._hit(lambda x,y: (x,y) == (104,100))
        a = AnimalEngineAPI(PhysParams(0), h, SceneState(600,400))
        self.assertEqual((a.crawl_height, a.half_height), (15,15))
        a.x = 100
        a.y = 100
        self.assertFalse(a.hit_test_ground(100,100))
        a.x = 103
        self.assertTrue(a.hit_test_ground(100,100))

    def test_animal_next_state_delegates_when_not_crawling(self):
        a = AnimalEngineAPI(PhysParams(0), self._hit(lambda *_:False),
                            SceneState(600,400))
        calls = []
        a.next_state(lambda x: calls.append(x) or True,
                     lambda: calls.append("parent"))
        self.assertEqual(calls,["parent"])
        a.crawling = -3
        a.x = 50
        a.next_state(lambda x: calls.append(x) or True,
                     lambda: self.fail("unexpected parent"))
        self.assertEqual(calls[-3:],[49,49,49])

    def test_animal_try_crawl_down_checks_sink_and_terrain_edge(self):
        h = self._hit(lambda x,y: y>=30)
        a = AnimalEngineAPI(PhysParams(0), h, SceneState(600,400),
                            crawl_height=10, half_height=15)
        a.x, a.y = 50, 20
        self.assertTrue(a.try_crawl_down(55,25))
        self.assertEqual(a.x,55)
        self.assertLessEqual(a.y,34)
        self.assertFalse(a.try_crawl_down(55,400))

    def test_cat_constructor_inherits_unit_height_and_stop_event(self):
        c = CatEngineAPI(PhysParams(0), self._hit(lambda *_:False),
                         SceneState(600,400))
        self.assertEqual((c.crawl_height, c.half_height), (10,18))
        self.assertAlmostEqual(c.slope_angle, math.pi/2)
        c.attach = 3
        c.set_speed_xy(4,0)
        c.stop_unit()
        self.assertEqual(c.attach,0)
        self.assertEqual(c.speed_x,0)
        self.assertTrue(c.stable)

    def test_cat_terrain_collision_uses_circle_edge_or_filled(self):
        h = self._hit(lambda x,y: (x,y)==(100,88))
        c = CatEngineAPI(PhysParams(0), h, SceneState(600,400))
        c.x = c.y = 100
        self.assertTrue(c.hit_test_ground(100,100))
        self.assertTrue(c.hit_test_ground(90,90))

    def test_cat_nearest_ground_follows_slope_and_truncates(self):
        h = self._hit(lambda x,y: y>=104)
        c = CatEngineAPI(PhysParams(0), h, SceneState(600,400))
        c.x = c.y = 100
        c.slope_angle = math.pi/2
        pos = c.nearest_ground_point()
        self.assertEqual((pos.x,pos.y),(100,104))

    def test_unit_stop_sound_is_conditional_on_speed_strictly_over_eight(self):
        calls = []
        unit = UnitEngineAPI(
            PhysParams(0), self._hit(lambda *_:False),
            SceneState(600,400), play_hard_land=lambda: calls.append("sound"))
        unit.set_speed_xy(6, 6)
        unit.stop_unit()
        self.assertEqual(calls,["sound"])
        self.assertTrue(unit.stable)
        self.assertEqual(unit.speed,0)


if __name__ == "__main__":
    unittest.main()
