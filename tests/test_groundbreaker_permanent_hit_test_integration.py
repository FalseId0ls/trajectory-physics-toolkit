"""Production HitTest.point flag chooses Scene.hitTestPermanent bitmap.

Original SceneGround can erase the destructible terrain while preserving
permanent pixels; source HitTestAPI must not silently read the union for
both permanent=False and permanent=True. Snapshot 2 gives a real map
pixel and validated negative permanent layer to exercise the adapter.
"""
import json
from pathlib import Path
import unittest

from bridge import Terrain
from shards import World
from avm2_hit_test_api import HitTestAPI
from siege_unit_roll import _engine
from shards import WormState

HERE=Path(__file__).parent/"fixtures"/"groundbreaker_live"

class SourcePermanentTerrainIntegration(unittest.TestCase):
    def test_observed_ground_vs_permanent_differ(self):
        snap=json.loads((HERE/"shot2_snapshot.json").read_text())
        terrain=Terrain.from_snapshot(snap["terrain"])
        perm=dict(snap["terrain"]);perm["data"]=perm["permanent_data"]
        world=World(terrain,Terrain.from_snapshot(perm))
        # AIR captured this ground pixel as destructible, not permanent.
        self.assertTrue(world.solid(1077,1157))
        self.assertFalse(world.permanent_solid(1077,1157))
        hit=HitTestAPI(world.solid,world.permanent_solid)
        self.assertTrue(hit.point(1077,1157,False))
        self.assertFalse(hit.point(1077,1157,True))
        state=WormState(
            ident="1",enemy=True,hp=540,px=1077.0,py=1138.0,
            x=1077,y=1138)
        engine=_engine(world,state)
        self.assertTrue(engine.hit.point(1077,1157,False))
        self.assertFalse(engine.hit.point(1077,1157,True))
        world.carve(1077,1157,10)
        self.assertFalse(world.solid(1077,1157))
        self.assertFalse(world.permanent_solid(1077,1157))

if __name__=="__main__":
    unittest.main()
