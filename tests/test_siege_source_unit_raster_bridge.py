"""Siege bridge smoke/regression tests; does not claim original AIR parity."""
from __future__ import annotations

import base64
import json
import math
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from game_rng import GameRNG
from groundbreaker_unit_adapter import attach_source_units
from siege_pr18_shards import World, WormState, knockback_pop, step_worm
from siege_raster_backend import Stencil, StencilSet, RasterOverlay, load_stencils
from siege_destroyer import _shot, _clever_shards, SHARDS_PER_SHELL


def _encode(blob):
    return base64.b64encode(zlib.compress(blob)).decode('ascii')


def _snapshot():
    width, height = 420, 320
    stride = (width + 7) // 8
    bits = b''.join((b'\xff' if y >= 250 else b'\x00') * stride
                    for y in range(height))
    perm = bytes(len(bits))
    stats = {'valid': True, 'level': 10, 'max_level': 10, 'attack': 10,
             'armor': 0, 'penetration_percent': 0,
             'offensive_buff_capture_valid': True,
             'hp_dodge_capture_valid': True,
             'physical_block_capture_valid': True}
    worms = [{'id':'shooter', 'x':75, 'y':229, 'width':20, 'height':36,
              'hp':600, 'enemy':False, 'damage_stats':stats},
             {'id':'enemy', 'x':220, 'y':229, 'width':20, 'height':36,
              'hp':600, 'enemy':True, 'damage_stats':stats}]
    return {'version':2, 'weapon':'Mortar',
            'weapon_display':'Siege Destroyer',
            'mortar_variant':'siege_destroyer',
            'damage':45, 'damage_radius':80, 'explosion_radius':50,
            'gravity':1, 'target_id':'enemy', 'shooter':worms[0],
            'worms':worms, 'launch_origins':{'0':[75,210]},
            'direction':1, 'current_angle':0,
            'angle_step':math.pi/180,
            'rng_state':{'seed':16000, 'counter':8},
            'terrain':{'width':width, 'height':height,
                       'water_y':290, 'encoding':'zlib-base64-bitset-msb',
                       'data':_encode(bits), 'permanent_data':_encode(perm)}}


class SiegeSourceIntegration(unittest.TestCase):
    def test_source_worm_physics_is_default_in_real_siege_shot(self):
        with patch.dict(os.environ, {'WORMIX_SIEGE_RASTER':'fitted'}, clear=False):
            result = _shot(_snapshot(), 0, 0, GameRNG(16000, 8))
        self.assertEqual(result['unit_physics'], 'uploaded_source_UnitModel')
        self.assertTrue(result['terrain_raster'].startswith('fitted-'))
        self.assertEqual(result['shards'], SHARDS_PER_SHELL)
        self.assertEqual(result['explosions'], 6)
        self.assertEqual(result['events'], 4)
        self.assertEqual(result['hp_loss'], 117)
        self.assertEqual(len(result['worms_final']), 2)

    def test_siege_original_projectile_and_shard_functions_unchanged(self):
        import inspect
        from siege_destroyer import _step_ammo
        self.assertIn('ammo.tracker.prepare', inspect.getsource(_step_ammo))
        self.assertIn('rng.get_num_in_range',inspect.getsource(_clever_shards))
        self.assertEqual(SHARDS_PER_SHELL, 5)

    def test_source_model_delegation_is_opt_in_per_worm_state(self):
        from bridge import Terrain
        fake = _snapshot()['terrain']
        source = Terrain.from_snapshot(fake)
        perm = Terrain.from_permanent_snapshot(fake)
        world = World(source, perm)
        w = WormState('enemy', True, 400, 95., 160., 95, 160)
        w.path.append([95,160]);world.siege_worms=[w]
        attach_source_units(world,[w],shooter_id='shooter',gravity=1.0)
        knockback_pop(w,50,160,24)
        self.assertIsNotNone(w.source_unit_model)
        self.assertEqual(w.state,'falling')
        for frame in range(2):
            step_worm(world,w,1.0,frame_tick=frame)
        self.assertEqual(w.x,w.source_unit_model.x)
        self.assertEqual(w.dy,w.source_unit_model.dy)

    def test_fitted_stencils_are_exactly_the_uploaded_kit_fits(self):
        sys.path.insert(0,str(ROOT/'reference'))
        # This checks the vendored data was generated correctly; the reference
        # requires numpy but the working bridge module itself does not.
        try:
            import flash_raster_original as raw
        except ImportError:
            self.skipTest('optional numpy unavailable')
        for radius in (19,20,30,50,65,70):
            s=load_stencils().stencils[radius]
            expected=raw.fitted_stencil(radius)
            self.assertEqual(s.coverage,expected.coverage.tobytes())

    def test_raster_respects_dark_rgb_8bit_quantization_and_overlap(self):
        class Tiny:
            width=4; height=2
            rows=[(1<<8)|(1<<9)|(1<<10)|(1<<11)]*2
            def carve_legacy(self,*args): raise AssertionError('legacy used')
        stencil=Stencil(1,1,0,b'\xfe',(0,),(((0,254),),))
        # First pixel is source RGB 1, second is white by default.
        import zlib
        src={'rgb_encoding':'zlib-base64-rgb24-roi-row-major',
             'rgb_data':_encode(bytes([1,1,1,255,255,255,255,255,255,255,255,255]*2)),
             'roi':{'left':0,'top':0,'right':3,'bottom':1}}
        w=Tiny();o=RasterOverlay(w,StencilSet('test',{1:stencil}),src)
        o.carve(0,0,1)
        self.assertFalse(bool(w.rows[0] & (1<<8)))
        o.carve(1,0,1)
        self.assertTrue(bool(w.rows[0] & (1<<9)))
        self.assertEqual(o.fringe[(1,0)], (1,1,1,1))
        o.carve(1,0,1)
        self.assertFalse(bool(w.rows[0] & (1<<9)))

    def test_calibration_loader_rejects_absent_file(self):
        with self.assertRaises(FileNotFoundError):
            load_stencils('/path/to/nonexistent/wormix-raster-calibration.json')

    def test_legacy_mode_remains_usable_for_delta_diagnostics(self):
        with patch.dict(os.environ, {'WORMIX_SIEGE_RASTER':'legacy'}, clear=False):
            result=_shot(_snapshot(),0,0,GameRNG(16000,8))
        self.assertEqual(result['unit_physics'],'uploaded_source_UnitModel')
        self.assertEqual(result['terrain_raster'],'legacy-analytic-circle')
        self.assertEqual(result['shards'],5)


if __name__=='__main__':
    unittest.main()
