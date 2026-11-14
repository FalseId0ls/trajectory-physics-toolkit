"""Exact original pcode regressions for newly completed source methods.

Source: scripts(2).zip physics/model/GrenadePhysicModel,
AmmoPhysicModel and RopePhysicModel. Compare opcode event ordering and
observable state. No test here claims full live AIR world parity.
"""
from pathlib import Path
import math
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from avm2_grenade_events import GrenadeEventsAPI
from avm2_ammo_api import AmmoPhysicModelAPI
from avm2_misc_apis import Joint, RopeAPI
from avm2_phys_params import PhysParams, COLLIDES_WITH_GROUND
from physics_engine_core import HIT_LEFT, HIT_RIGHT, HIT_TOP, HIT_BOTTOM


class SourceGrenadeMethodTests(unittest.TestCase):
    def _g(self, scene_frame=100, fuse=0, bounce=.5):
        params = PhysParams(0)
        params.collides_with = COLLIDES_WITH_GROUND
        g = GrenadeEventsAPI(params, scene_frame, fuse, bounce_coeff=bounce)
        g.x, g.y = 50, 60
        return g

    def test_constructor_reads_frame_and_stores_bounce_coeff_and_lifetime(self):
        g = self._g(scene_frame=23, fuse=88, bounce=.35)
        self.assertEqual(g.init_time, 23)
        self.assertEqual(g.life_time, 88)
        self.assertEqual(g.bounce_coeff, .35)
        self.assertEqual((g.half_width, g.half_height), (2, 2))

    def test_hit_test_ground_reads_real_scene_four_perimeter_sides(self):
        g = self._g()
        solid = {(48, 60), (52, 59), (49, 58), (51, 62)}
        self.assertTrue(g.hit_test_ground(
            40, 40, lambda x, y: (x, y) in solid))
        self.assertEqual(g.hit_side,
                         HIT_LEFT | HIT_RIGHT | HIT_TOP | HIT_BOTTOM)
        self.assertFalse(g.hit_test_ground(
            40, 40, lambda *_: False))
        self.assertEqual(g.hit_side, 0)
        g.phys_params.collides_with = 16
        self.assertFalse(g.hit_test_ground(0, 0, lambda *_: True))

    def test_bounce_reflects_from_side_and_restores_previous_xy(self):
        g = self._g()
        g.hit_side = HIT_TOP | HIT_LEFT
        g.set_speed_xy(-8, -7)
        events = []
        g.add_listener(lambda kind, _m: events.append(kind))
        g.process_collision(None, 49, 59, current_frame=100)
        self.assertEqual((g.speed_x, g.speed_y), (4, 3.5))
        self.assertEqual((g.x, g.y), (49, 59))
        self.assertTrue(g.is_stoped)
        self.assertEqual(events, ["bounce"])

    def test_opposite_sides_cancel_before_rounding(self):
        g = self._g()
        g.hit_side = HIT_TOP | HIT_BOTTOM | HIT_LEFT | HIT_RIGHT
        g.set_speed_xy(5, -7)
        g.process_collision(None, 48, 58, current_frame=100)
        self.assertEqual((g.speed_x, g.speed_y), (2.5, -3.5))
        self.assertTrue(g.is_stoped)

    def test_stabilize_returns_early_without_bounce_event(self):
        g = self._g()
        g.hit_side = HIT_BOTTOM
        g.set_speed_xy(.1, 1)
        events = []
        g.add_listener(lambda kind, _: events.append(kind))
        g.process_collision(None, 49, 59, current_frame=100)
        self.assertEqual((g.x, g.y), (49, 59))
        self.assertEqual(events, ["stable", "stable"])
        self.assertTrue(g.stable)
        self.assertFalse(g.is_stoped)

    def test_non_ground_collisions_also_dispatch_bounce_event(self):
        g = self._g()
        g.hit_side = 0
        events = []
        g.add_listener(lambda kind, _: events.append(kind))
        g.process_collision(object(), 49, 59, current_frame=100)
        self.assertEqual(events, ["bounce"])
        self.assertEqual((g.x, g.y), (50, 60))

    def test_terrain_hit_without_bitmask_still_dispatches_bounce(self):
        g = self._g()
        g.hit_side = 0
        events = []
        g.add_listener(lambda kind, _: events.append(kind))
        g.process_collision(None, 49, 59, current_frame=100)
        self.assertEqual(events, ["bounce"])
        self.assertFalse(g.is_stoped)


class SourceAmmoMethodTests(unittest.TestCase):
    def test_center_pixel_when_old_coordinates_differ(self):
        m = AmmoPhysicModelAPI(PhysParams(0))
        m.x, m.y = 31, 55
        calls = []
        self.assertTrue(m.hit_test_ground(
            -100, 300, lambda x, y: calls.append((x, y)) or True))
        self.assertEqual(calls, [(31, 55)])

    def test_hit_ground_ignores_collides_with_ground_flag_in_direct_path(self):
        m = AmmoPhysicModelAPI(PhysParams(0))
        m.x, m.y = 30, 40
        self.assertTrue(m.hit_test_ground(0, 0, lambda *_: True))


class SourceRopeMethodTests(unittest.TestCase):
    def test_is_between_tiny_arc_special_case(self):
        r = RopeAPI()
        self.assertTrue(r.is_between(1.0, 1.0, 1.000001, .1))
        self.assertFalse(r.is_between(2.0, 1.0, 1.000001, .1))

    def test_is_between_normalizes_once_per_trial(self):
        r = RopeAPI()
        self.assertTrue(r.is_between(math.pi - .02,
                                     math.pi - .03, math.pi + .03, .01))
        self.assertFalse(r.is_between(0, 1.0, 1.5, .1))

    def test_test_joint_uses_game_velocity_not_endpoint_normalization(self):
        r = RopeAPI(x=10, y=0)
        joint = Joint(0, 0, 0, 0, 10)
        coordinates = []
        hit = r.test_joint(
            joint, dx=2, dy=0,
            scene_hit_test=lambda x, y:
                coordinates.append((x, y)) or (x == 6))
        self.assertTrue(hit)
        self.assertEqual(coordinates, [(0, 0), (2, 0), (4, 0), (6, 0)])
        self.assertFalse(r.test_joint(joint, 0, 0, lambda *_: False))


class SourceUnitProcessTests(unittest.TestCase):
    def _new(self):
        from avm2_unit_engine import UnitEngineAPI
        from avm2_hit_test_api import HitTestAPI
        from avm2_generic_collisions import SceneState
        from types import SimpleNamespace
        hit = HitTestAPI(lambda *_: False, lambda *_: False)
        source = UnitEngineAPI(PhysParams(0), hit, SceneState(500, 400))
        target = UnitEngineAPI(PhysParams(0), hit, SceneState(500, 400))
        other = SimpleNamespace(
            stable=True, get_physic_model=lambda: target)
        return source, target, other

    def test_process_unit_transfers_90_percent_rolling_and_retains_40(self):
        source, target, other = self._new()
        source.rolling = 11
        self.assertFalse(source.process_unit(other))
        self.assertTrue(source.has_unit_collision)
        self.assertFalse(other.stable)
        self.assertTrue(target.rollable)
        self.assertEqual(target.rolling, 9)  # int(11*.9)=9
        self.assertEqual(source.rolling, 4)  # int(11*.4)=4

    def test_active_unit_is_never_destabilized_or_given_roll_impulse(self):
        source, target, other = self._new()
        source.rolling = 10
        self.assertFalse(source.process_unit(other, active_unit=other))
        self.assertTrue(source.has_unit_collision)
        self.assertTrue(other.stable)
        self.assertEqual(target.rolling, 0)
        self.assertEqual(source.rolling, 10)

    def test_negative_rolling_uses_avm2_int_truncation(self):
        source, target, other = self._new()
        source.rolling = -11
        source.process_unit(other)
        self.assertEqual(target.rolling, -9)
        self.assertEqual(source.rolling, -4)


class SourcePhysicsTeleportTests(unittest.TestCase):
    def test_original_teleport_unit_orders_callback_speed_clip_event_stability(self):
        from avm2_physics_queries import teleport_unit
        events = []
        class Unit:
            x, y, stable = 10, 20, True
            def set_speed_xy(self, vx, vy):
                events.append(("speed", vx, vy, self.x, self.y))
            def set_clip_pos(self):
                events.append(("clip", self.x, self.y))
            def dispatch_event(self, event):
                events.append(("event", event))
        unit = Unit()
        def maker(old, new):
            events.append(("factory", old.x, old.y, new.x, new.y))
            return ("teleport", (old.x, old.y), (new.x, new.y))
        teleport_unit(
            unit, 35, -11, callback=lambda: events.append("callback"),
            make_event=maker)
        self.assertEqual((unit.x, unit.y, unit.stable), (35, -11, False))
        self.assertEqual(events, [
            "callback", ("speed", 0, 0, 35, -11),
            ("clip", 35, -11),
            ("factory", 10, 20, 35, -11),
            ("event", ("teleport", (10, 20), (35, -11)))
        ])

    def test_teleport_requires_original_event_factory(self):
        from avm2_physics_queries import teleport_unit
        from types import SimpleNamespace as Obj
        with self.assertRaisesRegex(RuntimeError, "event factory"):
            teleport_unit(Obj(x=1,y=2), 5, 6)


class SourceUnitRollPositionTests(unittest.TestCase):
    def _make(self, solid):
        from avm2_unit_engine import UnitEngineAPI
        from avm2_hit_test_api import HitTestAPI
        from avm2_generic_collisions import SceneState
        hit = HitTestAPI(solid, solid)
        unit = UnitEngineAPI(PhysParams(0), hit, SceneState(500, 400))
        unit.x, unit.y = 100, 100
        return unit

    def test_contact_with_other_unit_blocks_roll_before_terrain(self):
        unit = self._make(lambda *_: False)
        unit.rolling = 10
        def contact(model):
            model.has_unit_collision = True
        self.assertFalse(unit.next_roll_pos(
            101, contact, lambda *_: self.fail("unexpected climb")))
        self.assertEqual(unit.rolling, 10)
        self.assertEqual(unit.x, 100)

    def test_wall_contact_first_uphill_attempt_decelerates_nine_tenths(self):
        unit = self._make(lambda x, y: x >= 105)
        unit.rolling = 9
        calls = []
        def climb(x,y,up,left):
            calls.append((up,left))
            return not up
        self.assertTrue(unit.next_roll_pos(101, lambda _: None, climb))
        self.assertEqual(unit.rolling, 8)
        self.assertEqual(calls, [(False,False)])

    def test_wall_failed_both_climbs_halves_roll(self):
        unit = self._make(lambda x,y: x>=105)
        unit.rolling = 11
        calls = []
        self.assertFalse(unit.next_roll_pos(
            101, lambda _: None,
            lambda x,y,up,left: calls.append(up) or False))
        self.assertEqual(unit.rolling, 5)
        self.assertEqual(calls, [False,True])

    def test_empty_ground_transfers_half_roll_to_velocity_and_moves_x(self):
        unit = self._make(lambda *_: False)
        unit.rolling = -11
        self.assertFalse(unit.next_roll_pos(
            99, lambda _: None, lambda *_: False))
        self.assertEqual(unit.rolling, 0)
        self.assertEqual(unit.phys_params.dx, -5.5)
        self.assertEqual(unit.x, 99)
        self.assertFalse(unit.stable)

    def test_callbacks_are_required_until_original_world_is_cloned(self):
        unit = self._make(lambda *_: False)
        with self.assertRaisesRegex(RuntimeError, "callback required"):
            unit.next_roll_pos(101, None, None)


class SourceAnimalCrawlTests(unittest.TestCase):
    def _animal(self, hit):
        from avm2_animal_engine import AnimalEngineAPI
        from avm2_generic_collisions import SceneState
        if not hasattr(hit, "_point"):
            hit._point = lambda *_: False
        return AnimalEngineAPI(
            PhysParams(0), hit, SceneState(500, 400),
            crawl_height=5, half_height=15)

    def test_try_wall_crawl_uses_directional_probes_and_first_footing(self):
        calls = []
        class FakeHit:
            def gobj_up_down(self, x, y, half, permanent, up,
                             full_sweep=True):
                calls.append(("vertical", x, y, up, full_sweep))
                return bool(full_sweep and y == 102)
            def gobj_left_right(self, x, y, half, permanent, left):
                calls.append(("side", x, y, left))
                return False
        animal = self._animal(FakeHit())
        animal.x, animal.y = 100, 100
        self.assertTrue(animal.try_wall_crawl(101, 100, False, False))
        self.assertEqual((animal.x, animal.y), (101, 101))
        self.assertEqual(calls[:4], [
            ("vertical",101,100,False,False),
            ("vertical",101,101,False,False),
            ("side",101,101,False),
            ("vertical",101,102,False,True),
        ])

    def test_try_wall_crawl_stops_at_blocking_vertical_probe(self):
        class FakeHit:
            def gobj_up_down(self, x, y, h, p, up, full_sweep=True):
                return y == 99
            def gobj_left_right(self, *args):
                self_outer.fail("side should not run after blocking vertical")
        self_outer = self
        animal = self._animal(FakeHit())
        animal.x, animal.y = 100, 100
        self.assertFalse(animal.try_wall_crawl(101, 100, True, False))
        self.assertEqual((animal.x, animal.y), (100, 100))

    def test_next_crawl_pos_wall_climb_order_then_blocked_event(self):
        class FakeHit:
            def gobj_left_right(self, *args): return True
        animal = self._animal(FakeHit())
        animal.x, animal.y = 100, 100
        animal.crawling = 1
        calls, events = [], []
        def wall(x,y,up,left):
            calls.append((up,left))
            return up
        animal.try_wall_crawl = wall
        self.assertTrue(animal.next_crawl_pos(
            101, dispatch_event=events.append))
        self.assertEqual(calls, [(False,False),(True,False)])
        self.assertEqual(events, [])
        animal.try_wall_crawl = lambda *_: False
        self.assertFalse(animal.next_crawl_pos(
            101, dispatch_event=events.append))
        self.assertEqual(events, ["_-ez"])

    def test_next_crawl_pos_walk_off_ledge_updates_xy_and_event(self):
        class FakeHit:
            def gobj_left_right(self,*args): return False
        animal = self._animal(FakeHit())
        animal.x, animal.y = 100, 100
        animal.try_crawl_down = lambda *_: False
        events = []
        self.assertFalse(animal.next_crawl_pos(
            101, dispatch_event=events.append))
        self.assertEqual((animal.x,animal.y), (101,104))
        self.assertEqual(events, ["_-2E"])


class SourcePhysicsUnitCollisionScanTests(unittest.TestCase):
    def test_original_scan_filters_by_stable_disposed_self_and_16x36(self):
        from avm2_physics_queries import process_each_unit_colliding_units
        from types import SimpleNamespace as Obj
        player=Obj(x=100,y=100,stable=True)
        close=Obj(x=115,y=135,stable=True)
        too_far_x=Obj(x=116,y=100,stable=True)
        too_far_y=Obj(x=100,y=136,stable=True)
        unstable=Obj(x=101,y=101,stable=False)
        def unit(model, disposed=False):
            return Obj(get_physic_model=lambda:model,disposed=disposed)
        units=[unit(player),unit(close),unit(unstable),
               unit(too_far_x),unit(too_far_y),unit(close,True)]
        seen=[]
        handler=Obj(process_unit=lambda obj: seen.append(obj) or False)
        process_each_unit_colliding_units(player, handler, units)
        self.assertEqual(seen,[units[1]])

    def test_first_handler_true_short_circuits_cache_vector(self):
        from avm2_physics_queries import process_each_unit_colliding_units
        from types import SimpleNamespace as Obj
        player=Obj(x=100,y=100,stable=True)
        units=[Obj(disposed=False,get_physic_model=lambda:Obj(
            x=101,y=101,stable=True)) for _ in range(3)]
        seen=[]
        handler=Obj(process_unit=lambda obj: seen.append(obj) or True)
        process_each_unit_colliding_units(player,handler,units)
        self.assertEqual(seen,[units[0]])


class SourceUnitCollisionResponseTests(unittest.TestCase):
    def _unit(self, hit):
        from avm2_unit_engine import UnitEngineAPI
        from avm2_generic_collisions import SceneState
        from avm2_hit_test_api import HitTestAPI
        if not hasattr(hit, "_point"):
            hit._point = lambda *_: False
        return UnitEngineAPI(PhysParams(0), hit, SceneState(500,400))

    def test_main_ground_contact_stands_if_slow_and_short_pop_free(self):
        class H:
            def unit(self,x,y): return (x,y)==(100,102)
            def gobj_up_down(self,*args): return True
        u=self._unit(H())
        u.x,u.y=100,101
        u.set_speed_xy(.5,2)
        u.process_collision(None,100,100)
        self.assertEqual((u.x,u.y),(100,100))
        self.assertTrue(u.stable)
        self.assertTrue(u.is_stoped)
        self.assertEqual((u.speed_x,u.speed_y),(0,0))

    def test_nonlanding_side_contact_bounces_and_ends_tick(self):
        class H:
            def unit(self,x,y): return False
            def gobj_up_down(self,*args): return False
        u=self._unit(H());u.x,u.y=101,100
        u.set_speed_xy(10,-4)
        u.process_collision(None,100,99)
        self.assertEqual((u.x,u.y),(100,100))
        self.assertAlmostEqual(u.speed_x,-3)
        self.assertAlmostEqual(u.speed_y,2)
        self.assertTrue(u.is_stoped)

    def test_unit_previous_terrain_requires_original_custom_damage(self):
        class H:
            def unit(self,x,y): return True
            def gobj_up_down(self,*args): return False
        u=self._unit(H())
        u.x,u.y=100,100
        with self.assertRaisesRegex(RuntimeError,"customDamage"):
            u.process_collision(None,100,100)
        calls=[]
        u.process_collision(None,100,100,
                            custom_damage=lambda x,y,r:calls.append((x,y,r)))
        self.assertEqual(calls,[(100,100,19)])

    def test_fast_rollable_unit_uses_original_normal_callback(self):
        class H:
            def unit(self,x,y):
                return (x,y)==(100,102)
            def gobj_up_down(self,*args): return False
        u=self._unit(H());u.x,u.y=100,101
        u.rollable=True
        u.set_speed_xy(4,2)
        normals=[]
        u.process_collision(None,100,100,ground_normal=lambda x,y:
                            normals.append((x,y)) or .5)
        self.assertEqual(normals,[(100,u.y+u.half_height)])
        self.assertNotEqual(u.rolling,0)
        self.assertEqual((u.speed_x,u.speed_y),(0,0))
        self.assertTrue(u.is_stoped)

    def test_object_collision_base_ignores_nonnull_other(self):
        class H:
            def unit(self,*args): self_outer.fail("terrain test for object")
        self_outer=self
        u=self._unit(H())
        u.process_collision(object(),10,10)
        self.assertFalse(u.is_stoped)


class SourceTracePointPredictionTests(unittest.TestCase):
    def test_trace_points_follow_segment_motion_and_reverse_forces(self):
        from avm2_misc_apis import GameObjectUtils
        from avm2_forces import Force
        from types import SimpleNamespace as Obj
        points=[Obj(x=None,y=None) for _ in range(4)]
        wind=Force("wind",0,0)
        wind.ax=2
        gravity=Force("gravity",0,0)
        gravity.ay=1
        GameObjectUtils.update_trace_points_position(
            points, 10, 20, 0.0, 5.0,
            forces=[wind,gravity],segments=2,samples_per_segment=2)
        self.assertEqual([(p.x,p.y) for p in points],[
            (10.0,20.0),(12.5,20.0),(15.0,20.0),(18.5,20.5)])
        # x starts at int(10+5)=15, next segment vx=7 with 2xsteps.

    def test_trace_points_skip_null_entries_without_mutating_array(self):
        from avm2_misc_apis import GameObjectUtils
        from types import SimpleNamespace as Obj
        p=Obj(x=0,y=0)
        points=[None,p]
        GameObjectUtils.update_trace_points_position(
            points,2,3,0,4,segments=1,samples_per_segment=2)
        self.assertIsNone(points[0])
        self.assertEqual((p.x,p.y),(4,3))

class SourceRopeFullHelperTests(unittest.TestCase):
    def test_rope_constructor_inherits_phys_params_and_unstable_flag(self):
        from avm2_misc_apis import RopeAPI
        from avm2_phys_params import PhysParams
        p=PhysParams(0)
        r=RopeAPI(100,200,params=p)
        self.assertIs(r.phys_params,p)
        self.assertTrue(r.keep_unstable)
        self.assertEqual((r.x,r.y,r.max_length),(100,200,380))
        self.assertEqual(r.joints,[])

    def test_work_projected_endpoint_and_forces(self):
        from avm2_misc_apis import RopeAPI
        from avm2_forces import Force
        from avm2_misc_apis import Joint
        r=RopeAPI(10,0)
        r.joints=[Joint(0,0,0,0,0)]
        r.last_joint=0
        r.length=5
        r.phys_params.dx=0
        r.phys_params.dy=0
        wind=Force("wind",0,2)
        r.phys_params.add_force(wind)
        distance=r.work()
        self.assertEqual(distance,5)
        self.assertEqual((r.x,r.y),(5,0))
        self.assertEqual((r.phys_params.px,r.phys_params.py),(5,0))
        self.assertEqual((r.phys_params.dx,r.phys_params.dy),(-3,0))

    def test_render_creates_original_line_once_and_reuses(self):
        from avm2_misc_apis import RopeAPI,Joint
        r=RopeAPI(50,50)
        r.joints=[Joint(10,10,0,0,0),Joint(25,25,0,0,0)]
        r.last_joint=1
        events=[]
        class Line:
            def clear(self): events.append("clear")
            def begin_draw(self): events.append("begin")
            def move_to(self,x,y): events.append(("move",x,y))
            def line_to(self,x,y): events.append(("line",x,y))
            def end_draw(self): events.append("end")
        def factory(w,c):
            events.append(("factory",w,c))
            return Line()
        r.render_rope(factory,lambda line: events.append("scene"))
        r.render_rope()
        self.assertEqual(events[:4],
                         [("factory",4,16448250),"scene","clear","begin"])
        self.assertEqual(events.count("scene"),1)
        self.assertIn(("move",10,10),events)
        self.assertIn(("line",25,25),events)
        self.assertEqual(events.count("end"),2)

    def test_render_requires_real_scene_when_no_line_exists(self):
        from avm2_misc_apis import RopeAPI,Joint
        r=RopeAPI()
        r.joints=[Joint(0,0,0,0,0)]
        with self.assertRaisesRegex(RuntimeError,"BrokenLine"):
            r.render_rope()


class SourceAnimalCollisionResponseTests(unittest.TestCase):
    def _animal(self, hit):
        from avm2_animal_engine import AnimalEngineAPI
        from avm2_generic_collisions import SceneState
        if not hasattr(hit,"_point"):hit._point=lambda *_:False
        return AnimalEngineAPI(PhysParams(0),hit,SceneState(500,400))

    def test_animal_slow_downward_contact_stops_on_first_free_rise(self):
        class H:
            def game_object(self,x,y,half):
                return (x,y)==(100,102)
        a=self._animal(H());a.x,a.y=100,101
        a.set_speed_xy(1,3)
        a.process_collision(None,100,100)
        self.assertEqual((a.x,a.y),(100,100))
        self.assertTrue(a.stable)
        self.assertTrue(a.is_stoped)
        self.assertEqual((a.speed_x,a.speed_y),(0,0))

    def test_animal_nonlanding_wall_damps_horizontal_by_point_six(self):
        class H:
            def game_object(self,*args):return False
        a=self._animal(H());a.x,a.y=101,100
        a.set_speed_xy(10,-5)
        a.process_collision(None,100,99)
        self.assertEqual((a.x,a.y),(100,99))
        self.assertEqual((a.speed_x,a.speed_y),(-6,4))
        self.assertTrue(a.is_stoped)

    def test_animal_landing_no_space_uses_point_three_horizontal(self):
        class H:
            def game_object(self,x,y,half):
                # ground underfoot and all possible rise positions are
                # occupied, so a landing must restore previous XY.
                return y==102 or y in range(95,101)
        a=self._animal(H());a.x,a.y=100,101
        a.set_speed_xy(1,3)
        a.process_collision(None,100,100,
                            custom_damage=lambda *_:None)
        self.assertEqual((a.x,a.y),(100,100))
        self.assertEqual(a.speed_x,-.3)
        self.assertEqual(a.speed_y,3)

    def test_animal_obstructed_old_position_requires_damage_event(self):
        class H:
            def game_object(self,*args):return True
        a=self._animal(H());a.x,a.y=100,101
        with self.assertRaisesRegex(RuntimeError,"customDamage"):
            a.process_collision(None,100,100)
        calls=[]
        a.process_collision(None,100,100,
                            custom_damage=lambda x,y,rad:
                            calls.append((x,y,rad)))
        self.assertEqual(calls,[(100,100,18)])

    def test_animal_object_collision_is_noop(self):
        class H:
            def game_object(self,*args):
                self_outer.fail("unexpected terrain test")
        self_outer=self
        a=self._animal(H());a.x,a.y=50,70
        a.process_collision(object(),49,69)
        self.assertEqual((a.x,a.y),(50,70))
        self.assertFalse(a.is_stoped)


class SourceCatContactAndCrawlTests(unittest.TestCase):
    def _cat(self, predicate):
        from avm2_cat_engine import CatEngineAPI
        from avm2_hit_test_api import HitTestAPI
        from avm2_generic_collisions import SceneState
        return CatEngineAPI(PhysParams(0),HitTestAPI(predicate,predicate),
                            SceneState(500,400))

    def test_next_crawl_step_ground_moves_1_when_footing_continues(self):
        # Circle radius is 12. A floor at y=112 touches the
        # center's forward probe and correctly triggers wall-following,
        # moving the unit to y=99. Floor at y=113 supports the feet at
        # (x, y+1) WITHOUT obstructing the horizontal center probe.
        cat=self._cat(lambda x,y:y>=113)
        cat.x,cat.y=100,100
        self.assertTrue(cat.next_crawl_step(1))
        self.assertEqual((cat.x,cat.y,cat.attach),(101,100,0))

    def test_next_crawl_step_drops_to_unstable_if_no_ground_below(self):
        cat=self._cat(lambda *_:False)
        cat.x,cat.y=100,100
        cat.stable=True
        self.assertFalse(cat.next_crawl_step(1))
        self.assertFalse(cat.stable)

    def test_crawl_recursion_depth_bound_always_terminates(self):
        cat=self._cat(lambda *_:True)
        cat.x,cat.y=100,100
        self.assertFalse(cat.next_crawl_step(1,depth=5))
        self.assertFalse(cat.stable)

    def test_cat_collision_priority_first_down_probe_wins(self):
        # Dummy terrain probes allow us to verify AVM2 order, rather
        # than relying on generated semicircle contours.
        cat=self._cat(lambda *_:False)
        cat.x,cat.y=105,105
        probes=[]
        def circle(x,y,only_edge=True):
            probes.append((x,y,only_edge))
            return (x,y)==(100,101) or (x,y)==(99,100)
        cat.hit.circle=circle
        normals=[]
        cat.process_collision(
            None,100,100,get_normal=lambda x,y,r,angle:
                normals.append((x,y,r)) or .6)
        self.assertEqual(probes[:2],[(100,100,True),(100,101,False)])
        self.assertEqual((cat.x,cat.y,cat.attach),(100,100,0))
        self.assertEqual(normals,[(100,100,20)])
        self.assertTrue(cat.is_stoped)

    def test_cat_obstructed_prior_position_dispatches_damage_and_returns(self):
        cat=self._cat(lambda *_:False)
        cat.x,cat.y=102,103
        cat.hit.circle=lambda *_:True
        calls=[]
        cat.process_collision(
            None,100,100,custom_damage=lambda x,y,r:calls.append((x,y,r)))
        self.assertEqual(calls,[(102,103,19)])
        self.assertFalse(cat.is_stoped)

    def test_cat_angle_motion_requires_source_dependencies_not_guessed(self):
        cat=self._cat(lambda *_:False)
        cat.x,cat.y=100,100
        self.assertFalse(cat.next_crawl_pos(
            101,next_step=lambda d:False,
            get_normal=lambda *args:0.0))
        self.assertAlmostEqual(cat.slope_angle,math.pi/2-math.pi/16)


if __name__ == "__main__":
    unittest.main()
