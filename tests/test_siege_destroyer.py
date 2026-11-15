"""Source-derived Siege Destroyer total-damage regression coverage."""
import copy
import math
from unittest import TestCase
from unittest.mock import patch

from game_rng import GameRNG
from siege_destroyer import (
    _barrel, _check_profile, _clever_shards, _evaluate,
    _seed_variants, _shot, maximize_mortar_damage,
    ENSEMBLE_SIZE, SHELL_POWER, SHARDS_PER_SHELL, SIEGE_DESTROYER_CONFIG,
    SIEGE_DESTROYER_RADIUS_CONFIG,
)
from bridge import Impact
from test_multi_weapon import MultiWeaponTests
from weapon_analysis import analyze_weapon


def upgrade():
    return {
        "valid": True, "barrel_geometry_valid": True,
        "barrel_center": [100, 150], "barrel_x": 0, "barrel_y": 0,
        "clever_shards": True, "extra_missiles": 2,
        "shard_params_valid": True, "shard_damage": 12,
        "shard_damage_radius": 65, "shard_explosion_radius": 30,
    }


def stats(armor=0):
    return {
        "valid": True, "level": 30, "max_level": 30,
        "attack": 0, "armor": armor, "penetration_percent": 0,
        "offensive_buff_active": False, "offensive_buff_capture_valid": True,
        "hp_dodge_mode": False, "hp_dodge_capture_valid": True,
        "physical_block_buff_active": False,
        "physical_block_capture_valid": True,
    }


def snapshot():
    d = MultiWeaponTests().mortar_snapshot()
    d["mortar_variant"] = "siege_destroyer"
    d["weapon_display"] = "Siege Destroyer"
    # Actual fixed damage/radii are taken from original game pcode, not
    # the synthetic generic Mortar main-shell values of the fixture.
    d["damage"] = 45
    d["damage_radius"] = 80
    d["explosion_radius"] = 50
    d["rng_state"] = {"seed": 12345, "counter": 6}
    d["terrain"]["permanent_data"] = d["terrain"]["data"]
    # Empty fixture's permanent layer must be empty, as its data is.
    for w in d["worms"]:
        w["damage_stats"] = stats()
    d["shooter"]["damage_stats"] = stats()
    return d


class SiegeDestroyerPortTests(TestCase):
    def test_siege_uses_isolated_pr18_terrain_and_unit_physics(self):
        # Restoring the PR18 main script was insufficient: later shared
        # shards.py introduced a different circle raster, rolling states
        # and a changed fast-oblique collision branch. Siege must retain
        # its ORIGINAL PR18 helper implementation without reverting
        # the current GroundBreaker helpers.
        import inspect
        import shards as modern
        import siege_pr18_shards as original
        import siege_pr18_drown
        import siege_destroyer as siege
        self.assertIs(siege.World, original.World)
        self.assertIs(siege.WormState, original.WormState)
        self.assertIs(siege.explode, original.explode)
        self.assertIs(siege.step_worm, original.step_worm)
        self.assertIsNot(siege.World, modern.World)
        self.assertIsNot(siege.WormState, modern.WormState)
        self.assertNotIn("scene_ground_half_pixel_y",
                         inspect.signature(original.World.__init__).parameters)
        self.assertNotIn("use_source_rolling",
                         original.WormState.__dataclass_fields__)
        self.assertIn("siege_pr18_drown", inspect.getsource(original))
        self.assertNotIn("siege_unit_roll", inspect.getsource(original))
        self.assertIn("elif not supported:",
                      inspect.getsource(siege_pr18_drown.worm_collide))
        self.assertIn("use_source_rolling", inspect.getsource(modern))

    def test_mortar_source_constants(self):
        self.assertEqual(SHELL_POWER, 30)
        self.assertEqual(SHARDS_PER_SHELL, 5)
        self.assertEqual(ENSEMBLE_SIZE, 8)
        p = SIEGE_DESTROYER_CONFIG
        self.assertEqual(p["source_weapon_id"], 304)
        self.assertEqual((p["main_damage"], p["main_damage_radius"],
                          p["main_explosion_radius"]), (45, 80, 50))
        self.assertEqual((p["shard_damage"], p["shard_damage_radius"],
                          p["shard_explosion_radius"]), (25, 40, 20))
        self.assertTrue(p["clever_shards"])
        self.assertEqual(p["extra_missiles"], 0)
        large = SIEGE_DESTROYER_RADIUS_CONFIG
        self.assertEqual(large["source_weapon_id"], 305)
        self.assertEqual((large["main_damage"], large["main_damage_radius"],
                          large["main_explosion_radius"]), (50, 90, 65))
        self.assertEqual((large["shard_damage"], large["shard_damage_radius"],
                          large["shard_explosion_radius"]), (35, 50, 30))
        self.assertTrue(large["clever_shards"])
        self.assertEqual(large["extra_missiles"], 0)

    def test_exact_offgrid_barrel_geometry(self):
        d = upgrade()
        d.update(barrel_center=[300, 200], barrel_x=21, barrel_y=7)
        angle = 0.147
        x, y = _barrel(angle, d, -1)
        self.assertAlmostEqual(x, 300 + 21*math.cos(angle)
                               + 7*math.sin(angle))
        self.assertAlmostEqual(y, 200 + 21*math.sin(angle)
                               - 7*math.cos(angle))

    def test_original_draw_damage_uses_full_crater_radius_edge(self):
        # Original §_-Z1C§.drawGroundDamage forwards
        # int(Math.round(explosionRadius)) to SceneGround.drawDamage,
        # NOT radius-1. Real shot A hits a solid boundary at (938,934)
        # only after (937,934) is erased by radius=65.
        import json
        from bridge import Terrain
        from shards import World
        from siege_destroyer import _permanent
        from pathlib import Path
        file = (Path(__file__).parent / "fixtures" / "siege_live" /
                "shotA_snapshot.json")
        d = json.loads(file.read_text())
        terrain = Terrain.from_snapshot(d["terrain"])
        permanent = _permanent(d, terrain)
        old = World(terrain, permanent)
        self.assertTrue(old.solid(937, 934))
        old.carve(873, 935, 64)
        self.assertTrue(old.solid(937, 934))
        updated = World(terrain, permanent)
        updated.carve(873, 935, 65)
        self.assertFalse(updated.solid(937, 934))
        self.assertTrue(updated.solid(938, 934))
        # This checks the actual saved terrain at the disputed boundary.
        # Flash's image rasterization still requires fuller live probes.

    def test_air_mortar_constructor_truncates_fractional_barrel_origin(self):
        # §_-SU§(owner, int x, int y, ...) and initialize(Point)
        # both assign via GameObject.set x/y(int), which also changes
        # PhysParams.px/py. This matters at 1-pixel collision edges.
        from siege_destroyer import _spawn
        shell = _spawn("shell", -0.43633231299858233,
                       (688.7544721513524, 1002.1805172328185), 30, -1)
        self.assertEqual((shell.body.x, shell.body.y), (688, 1002))
        self.assertEqual((shell.body.px, shell.body.py), (688.0, 1002.0))
        shard = _spawn("shard", 2.8, (-2.8, 12.9), 15, 7)
        self.assertEqual((shard.body.x, shard.body.y), (-2, 12))
        self.assertEqual((shard.body.px, shard.body.py), (-2.0, 12.0))

    def test_actor_adapter_satisfies_source_spatial_query(self):
        # Regression for the original live crash:
        # AttributeError: '_Actor' object has no attribute 'x'
        from siege_destroyer import _Actor
        from shards import WormState
        from avm2_ammo_motion import AmmoUnitTracker
        from avm2_physics_queries import get_game_objects_in_zone
        state = WormState("enemy", True, 500, 130, 150, 130, 150)
        actor = _Actor(state, 34, 36)
        self.assertEqual((actor.x, actor.y), (130, 150))
        self.assertEqual(get_game_objects_in_zone(110, 135, 135, 170,
                                                   [actor]), [actor])
        ammo = AmmoUnitTracker()
        ammo.prepare(100, 150, 30.0, 0.0, [actor])
        self.assertEqual(ammo.candidates, [actor])
        self.assertEqual(ammo.get_hits(130, 150), [actor])
        # A shell knocks the unit back; the adapter must then expose
        # its NEW physical coordinates, not a stale cached snapshot.
        state.x, state.y = 220, 170
        self.assertEqual((actor.x, actor.y), (220, 170))
        self.assertEqual(get_game_objects_in_zone(110, 135, 135, 170,
                                                   [actor]), [])
        self.assertEqual(get_game_objects_in_zone(210, 160, 230, 180,
                                                   [actor]), [actor])

    def test_live_mortar_projectile_unit_collision(self):
        # Exercise the actual MotionBody -> AmmoUnitTracker ->
        # Physics.getGameObjectsInZone path, not a mocked _step_ammo.
        from siege_destroyer import _Actor, _spawn, _step_ammo
        from shards import WormState, World
        from bridge import Terrain
        d = snapshot()
        terrain = Terrain.from_snapshot(d["terrain"])
        world = World(terrain, terrain)
        state = WormState("enemy", True, 500, 130, 150, 130, 150)
        actor = _Actor(state, 34, 36)
        shell = _spawn("shell", 0.0, (100.0, 150.0), 30, -1)
        impact = _step_ammo(shell, world, [actor])
        self.assertIsNotNone(impact)
        self.assertEqual(impact.victim, "enemy")
        self.assertFalse(shell.live)

    def test_clever_shards_use_first_in_radius_not_arbitrary_target(self):
        # AIR MathUtil.PI_ONE_48 = PI/48 and RNG.getNumInRange
        # spans (hi-lo+1), even for floating angle ranges.
        from siege_destroyer import _Actor
        from shards import WormState
        near = _Actor(WormState("first", True, 100, 10, 20, 10, 20), 34, 36)
        other = _Actor(WormState("second", True, 100, 20, 10, 20, 10), 34, 36)
        a = GameRNG(12345, 6)
        b = GameRNG(12345, 6)
        hit = Impact(10, 10, None, 0, 0)
        darts = _clever_shards(hit, 0, True, [near, other], 90, a, 0)
        self.assertEqual(len(darts), 5)
        self.assertEqual(a.counter - b.counter, 10)
        for dart in darts:
            generated = b.get_num_in_range(math.pi/2-math.pi/48,
                                           math.pi/2+math.pi/48)
            self.assertAlmostEqual(dart.angle, generated)
            self.assertAlmostEqual(math.hypot(dart.body.dx, dart.body.dy), 15, places=5)

    def test_fixed_scenario_seed_set_is_repeatable_and_does_not_mutate_capture(self):
        d = snapshot()
        original = copy.deepcopy(d["rng_state"])
        a = [(g.seed, g.counter) for g in _seed_variants(d)]
        b = [(g.seed, g.counter) for g in _seed_variants(d)]
        self.assertEqual(a, b)
        self.assertEqual(len(set(a)), ENSEMBLE_SIZE)
        self.assertEqual(d["rng_state"], original)
        self.assertEqual(a[0], (12345., 6))

    def test_swf_no_longer_reads_fragile_runtime_upgrade_params(self):
        from pathlib import Path
        client = (Path(__file__).parents[1] / "mod/v5/FugasAimMod.as").read_text()
        self.assertIn("snapshot.mortar_variant = state.mortar_variant", client)
        self.assertIn("mortarVariant = \"siege_destroyer\"", client)
        self.assertNotIn("describeMortarUpgrade(", client)
        self.assertNotIn("getWeaponById", client)
        self.assertNotIn("paramSetEx", client)
        self.assertNotIn("snapshot.mortar_upgrade", client)

    def test_static_secondary_ammo_independent_of_failed_legacy_capture(self):
        d = snapshot()
        expected = _check_profile(d)
        # Older builds send a failed protected trait capture. It must not
        # override the source's fixed weapon ID304 parameters.
        d["mortar_upgrade"] = {
            "valid": False, "shard_params_valid": False,
            "secondary_error": "paramSetEx unavailable",
            "shard_damage": 99999, "extra_missiles": 12
        }
        self.assertEqual(_check_profile(d), expected)
        self.assertEqual(expected["shard_damage"], 25)
        self.assertEqual(expected["extra_missiles"], 0)

    def test_variant_id_or_legacy_siege_display_is_required(self):
        d = snapshot()
        del d["mortar_variant"]
        self.assertEqual(_check_profile(d)["source_weapon_id"], 304)
        del d["weapon_display"]
        with self.assertRaisesRegex(ValueError, "unsupported Mortar upgrade"):
            _check_profile(d)

    def test_siege_destroyer_radius_upgrade_305_from_real_snapshot(self):
        d = snapshot()
        d.update(damage=50, damage_radius=90, explosion_radius=65)
        # The old 304-only implementation wrongly called this an error.
        self.assertEqual(_check_profile(d), SIEGE_DESTROYER_RADIUS_CONFIG)
        self.assertEqual(_check_profile(d)["shard_damage"], 35)
        self.assertEqual(_check_profile(d)["shard_damage_radius"], 50)
        self.assertEqual(_check_profile(d)["shard_explosion_radius"], 30)
        self.assertEqual(_check_profile(d)["extra_missiles"], 0)
        # The optional failed legacy SWF reflection cannot override
        # source-derived ID 305 secondary damage.
        d["mortar_upgrade"] = {"valid": False,
                               "shard_damage": 9999, "extra_missiles": 12}
        self.assertEqual(_check_profile(d), SIEGE_DESTROYER_RADIUS_CONFIG)
        self.assertEqual(d["damage"], 50)  # never change live input

    def test_inconsistent_primary_params_fail_closed(self):
        d = snapshot()
        d["damage"] = 50  # 305's damage but 304's radii: unrecognized.
        with self.assertRaisesRegex(ValueError, "matches neither"):
            _check_profile(d)

    def test_swf_uses_same_420_radius_for_mortar_and_groundbreaker(self):
        from pathlib import Path
        client = (Path(__file__).parents[1] / "mod/v5/FugasAimMod.as").read_text()
        self.assertIn("private static const TERRAIN_RADIUS:int = 420;", client)
        self.assertIn("radius:TERRAIN_RADIUS", client)
        self.assertNotIn("radius = int(Math.ceil", client)
        self.assertNotIn("right = state.width - 1; bottom = state.height - 1;", client)

    def test_selected_enemy_uses_source_level_and_armor(self):
        d = snapshot()
        for w in d["worms"]:
            w["damage_stats"]["armor"] = 35
        from game_damage import adjust_physical_damage
        result = adjust_physical_damage(30, d["shooter"]["damage_stats"],
                                         d["worms"][1]["damage_stats"])
        self.assertLess(result.power, 30)
        self.assertTrue(result.stats_verified)

    def test_deterministic_optimizer_selects_one_max_mean_damage(self):
        d = snapshot()
        # Constrain legal tap angles using the fixture origins only: the
        # mocked candidate evaluator returns complete results for those.
        def mocked(args):
            _, angle, taps = args
            score = 75 if taps == 0 else 25
            return {
                "complete": True, "taps": taps, "angle": angle,
                "mean_damage": score, "minimum_damage": score-5,
                "maximum_damage": score+5, "snapshot_seed_damage": score,
            }
        with patch("siege_destroyer._evaluate", side_effect=mocked), \
                patch("siege_destroyer.aim_candidates",
                      return_value=[0.0]), \
                patch("bridge.simulate", return_value=Impact(210, 165)) as preview:
            a = maximize_mortar_damage(d)
            b = maximize_mortar_damage(d)
        self.assertEqual(preview.call_count, 2)
        self.assertEqual(a, b)
        self.assertEqual(a["expected_damage"], 75)
        self.assertEqual(a["angle"], 0)
        self.assertEqual(a["status"], "predicted")
        self.assertEqual(a["total_damage_scenarios"], ENSEMBLE_SIZE)
        self.assertFalse(a["physics_verified"])
        self.assertFalse(a["fire_time_rng_verified"])
        self.assertIsInstance(a["trajectory"], list)
        self.assertEqual(a["impact"], [210, 165])
        self.assertEqual(a["explosion_radius"], 50)
        self.assertEqual(a["impact_preview_source"], "single_main_shell_static_terrain")

    def test_siege_pr17_ignores_new_rgb_occupancy_mismatch(self):
        # The new SWF captures RGB tiles for detailed GroundBreaker probes.
        # PR #17's Siege model used ONLY Scene.hitTestPoint bitset +
        # permanent_data. The later decoder's optional RGB cross-check
        # must not reject Siege before its 8-seed angle calculation.
        import base64
        import os
        import zlib
        from bridge import Terrain

        d = snapshot()
        t = d["terrain"]
        t["roi"] = dict(left=0, top=0, right=511, bottom=299,
                        cx=220, cy=150, radius=420)
        # Synthetic disagreement: every RGB pixel is nonzero, while
        # the original occupancy bitset in this fixture is all empty.
        raw_rgb = bytes([255]) * (512 * 300 * 3)
        t.update({
            "rgb_encoding": "zlib-base64-rgb24-roi-row-major",
            "rgb_source": "original TileData.bitmapData.getPixel",
            "rgb_data": base64.b64encode(
                zlib.compress(raw_rgb)).decode("ascii"),
            "rgb_tile_bounds": [
                dict(x=0, y=0, width=512, height=300,
                     tile_x=0, tile_y=0, bd_x=0, bd_y=0),
            ],
        })
        with self.assertRaisesRegex(ValueError, "original RGB/occupancy mismatch"):
            Terrain.from_snapshot(t)

        called = []
        def fake_shot(snap, angle, taps, rng):
            # Execute the SAME public Siege scorer and eight-scenario
            # evaluator; assert that both receive PR17 occupancy only.
            called.append((angle, taps, rng.seed))
            self.assertFalse(any(key.startswith("rgb_")
                                 for key in snap["terrain"]))
            Terrain.from_snapshot(snap["terrain"])
            self.assertEqual(snap["terrain"]["data"], t["data"])
            self.assertEqual(snap["terrain"]["permanent_data"],
                             t["permanent_data"])
            self.assertEqual(snap["terrain"]["roi"], t["roi"])
            return {"hp_loss": 40, "shells": 1, "shards": 5}

        with patch.dict(os.environ, {"WORMIX_DETERMINISTIC_WORKERS": "1"},
                        clear=True), \
                patch("siege_destroyer.aim_candidates",
                      return_value=[d["current_angle"]]), \
                patch("siege_destroyer._shot", side_effect=fake_shot), \
                patch("bridge.simulate", return_value=Impact(230, 150)):
            result = analyze_weapon(d)

        self.assertEqual(result["status"], "predicted")
        self.assertEqual(result["expected_damage"], 40)
        self.assertEqual(result["total_damage_scenarios"], ENSEMBLE_SIZE)
        self.assertEqual(len(called), ENSEMBLE_SIZE)
        self.assertEqual(result["angles_checked"], 1)
        self.assertIn("rgb_data", d["terrain"])  # original snapshot unchanged
        self.assertEqual(d["terrain"]["rgb_data"],
                         t["rgb_data"])

    def test_siege_pr17_still_rejects_corrupt_occupancy_bitset(self):
        # The RGB-only check is bypassed, NOT the original terrain
        # decoding/ROI validation or Siege's source-stat checks.
        import base64
        import zlib
        d = snapshot()
        d["terrain"]["data"] = base64.b64encode(
            zlib.compress(b"bad-bitset")).decode("ascii")
        d["terrain"]["rgb_capture_error"] = "diagnostic only"
        result = analyze_weapon(d)
        self.assertEqual(result["status"], "incomplete")
        self.assertIn("terrain length or zlib stream mismatch",
                      result["message"])

    def test_pr18_angle_jobs_preserve_serial_recommendation(self):
        # PR #18 inherited one angle per ProcessPoolExecutor.map task.
        # Restore that exact algorithm, including eight-worker maximum,
        # while retaining bridge.py's configured worker count.
        import os
        d = snapshot()
        calls = []
        seen = []

        class InlinePool:
            def __init__(self, max_workers):
                calls.append(max_workers)
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return False
            def map(self, fn, jobs):
                tasks = list(jobs)
                seen.append(tasks)
                return [fn(job) for job in tasks]

        def evaluate(job):
            _, angle, taps = job
            dmg = float(100 - abs(taps))
            return {"complete": True, "taps": taps, "angle": angle,
                    "mean_damage": dmg, "minimum_damage": dmg - 2,
                    "maximum_damage": dmg + 2,
                    "snapshot_seed_damage": dmg}

        step = d["angle_step"]
        current = d["current_angle"]
        direction = d["direction"]
        angles = [current + n * direction * step for n in range(-36, 37)]
        from contextlib import ExitStack

        def solve(workers):
            with ExitStack() as stack:
                stack.enter_context(patch.dict(
                    os.environ, {"WORMIX_DETERMINISTIC_WORKERS": str(workers)},
                    clear=True))
                stack.enter_context(patch("siege_destroyer.aim_candidates",
                                          return_value=angles))
                stack.enter_context(patch("siege_destroyer.ProcessPoolExecutor",
                                          InlinePool))
                stack.enter_context(patch("siege_destroyer._evaluate",
                                          side_effect=evaluate))
                stack.enter_context(patch("bridge.simulate",
                                          return_value=Impact(210, 165)))
                return maximize_mortar_damage(d)

        serial = solve(1)
        self.assertEqual(serial["angles_checked"], 73)
        self.assertEqual(serial["expected_damage"], 100)
        self.assertFalse(calls)
        for count in (4, 8, 12, 16):
            actual = solve(count)
            self.assertEqual(actual, serial)
            self.assertEqual(calls[-1], min(8, count))
            self.assertEqual(len(seen[-1]), len(angles))
            # PR18 sends (snapshot, angle, taps) for EACH angle, not batches.
            self.assertTrue(all(
                len(job) == 3 and job[0] is d for job in seen[-1]))
            self.assertEqual([job[2] for job in seen[-1]],
                             list(range(-36, 37)))

        # The bridge still sets the requested deterministic worker count;
        # PR #18's own max-eight clamp is preserved in the solver.
        bridge = (__import__("pathlib").Path(__file__).resolve().parents[1] /
                  "scripts" / "bridge.py").read_text()
        self.assertIn(
            'os.environ["WORMIX_DETERMINISTIC_WORKERS"] = str(args.workers)',
            bridge)
        self.assertNotIn("def _evaluate_angle_batch", 
                         (__import__("pathlib").Path(__file__).resolve()
                          .parents[1] / "scripts" /
                          "siege_destroyer.py").read_text())

    def test_preview_missing_impact_is_nullable_and_does_not_guess(self):
        d = snapshot()
        with patch("siege_destroyer._evaluate", return_value={
            "complete": True, "taps": 0, "angle": 0.0,
            "mean_damage": 30, "minimum_damage": 20,
            "maximum_damage": 40, "snapshot_seed_damage": 25
        }), patch("siege_destroyer.aim_candidates",
                  return_value=[0.0]), patch("bridge.simulate",
                                            return_value=None):
            result = maximize_mortar_damage(d)
        self.assertEqual(result["status"], "predicted")
        self.assertIsNone(result["impact"])
        self.assertEqual(result["explosion_radius"], 50)
        self.assertEqual(result["impact_preview_source"],
                         "not_observed_in_captured_terrain")

    def test_swf_render_guards_missing_impact_and_original_error_stack(self):
        from pathlib import Path
        root = Path(__file__).parents[1]
        client = (root / "mod/v5/FugasAimMod.as").read_text()
        diag = (root / "mod/v5/FugasDiagnostics.as").read_text()
        self.assertIn("if (result.impact is Array && result.impact.length == 2", client)
        self.assertIn('result.hasOwnProperty("explosion_radius")', client)
        self.assertIn("original.getStackTrace()", diag)
        self.assertNotIn("var stack:String = Error(error).getStackTrace()", diag)

    def test_old_mortar_snapshot_still_uses_explicit_main_shell_fallback(self):
        d = MultiWeaponTests().mortar_snapshot()
        out = analyze_weapon(d)
        self.assertEqual(out["status"], "predicted")
        self.assertIn("main", out["limitations"].lower())
        self.assertNotIn("expected_damage", out)

    def test_full_attack_event_wiring_is_deterministic(self):
        d = snapshot()
        def collide(ammo, world, actors):
            ammo.live = False
            worm = next(a for a in actors if a.id == "enemy")
            return Impact(worm.state.x, worm.state.y, "enemy",
                          ammo.body.dx, ammo.body.dy)
        with patch("siege_destroyer._step_ammo", side_effect=collide):
            a = _shot(d, 0.0, 0, GameRNG(12345, 6))
            b = _shot(d, 0.0, 0, GameRNG(12345, 6))
        self.assertEqual(a, b)
        # Actual clever-shard Mortar ID 304: one missile and five
        # shards, not the earlier speculative 2+10 barrage.
        self.assertEqual(a["shells"], 1)
        self.assertEqual(a["shards"], 5)
        self.assertGreater(a["hp_loss"], 0)
        self.assertLessEqual(a["hp_loss"], 500)

    def test_new_mortar_snapshot_dispatches_full_attack(self):
        d = snapshot()
        with patch("siege_destroyer.maximize_mortar_damage",
                   return_value={"status":"predicted","version":2,"id":8,
                                 "expected_damage":45.5}) as calc:
            out = analyze_weapon(d)
        calc.assert_called_once()
        self.assertEqual(out["expected_damage"], 45.5)


if __name__ == "__main__":
    import unittest
    unittest.main()
