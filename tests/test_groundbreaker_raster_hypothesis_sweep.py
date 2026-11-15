"""Temporary cross-shot crater-pixel hypothesis experiment, not production.

Source drawWithQuality(BEST,ERASE) antialias edges are not a binary
integer radius. Compare a small *global* effective circle edge shift
across ALL four grounded AIR GroundBreaker false-positive battles,
rather than tuning one snapshot. Also compares all ten shard explosion
coordinates. This experiment does not claim the float disk reproduces
Flash BEST antialiasing or that best-fit epsilon is transferable.
"""
import json
import math
from pathlib import Path
import unittest
from unittest.mock import patch
import shards
from bridge import Terrain, Worm, Impact
from game_rng import GameRNG
BASE=Path(__file__).parent/"fixtures"/"groundbreaker_live"

class GroundBreakerRasterHypothesisSweep(unittest.TestCase):
    def test_air_cross_shot_crater_edge_radius_sweep(self):
        for shot in (1,2,4,6):
            snap=json.loads((BASE/f"shot{shot}_snapshot.json").read_text())
            trace=json.loads((BASE/f"shot{shot}_trace_compact.json").read_text())
            terrain=Terrain.from_snapshot(snap["terrain"])
            p=dict(snap["terrain"]);p["data"]=p["permanent_data"]
            perm=Terrain.from_snapshot(p)
            worms=[Worm.from_snapshot(w,terrain) for w in snap["worms"]]
            shooter=next(w for w in worms if w.id==str(snap["shooter"]["id"]))
            target=next(w for w in worms if w.id==str(trace["target_id"]))
            main=trace["terrain_damage_events"][0]
            impact=Impact(main["x"],main["y"],None,
                main["source_physics"]["dx"],main["source_physics"]["dy"])
            actual={1:(1679,1232,470),2:(1094,1282,444),
                    4:(1734,1289,455),6:(1083,1303,506)}[shot]
            real_craters=[(e["x"],e["y"]) for e in trace["terrain_damage_events"]]
            for epsilon in (0,0.1,0.2,0.25,0.3,0.35,0.4,0.5):
                originalWorld=shards.World
                class FloatWorld(originalWorld):
                    def carve(self,cx,cy,radius):
                        r=float(radius)+epsilon
                        r2=r*r
                        start=max(0,int(cy-math.ceil(r)))
                        stop=min(self.height,int(cy+math.ceil(r))+1)
                        for yy in range(start,stop):
                            dy=yy-cy
                            remain=r2-dy*dy
                            if remain < 0:continue
                            half=math.floor(math.sqrt(remain)+1e-10)
                            left=max(0,cx-half);right=min(self.width-1,cx+half)
                            if right>=left:
                                self.rows[yy]&=~(((1<<(right-left+1))-1)<<(left+shards.PAD))
                report={"include_frames":False}
                with patch.object(shards,"World",FloatWorld):
                    drowned,ally,_=shards.run_sample(
                        terrain,perm,impact,target,worms,snap["gravity"],
                        snap["explosion_radius"]-1,snap["damage"],
                        snap["damage_radius"],GameRNG.from_snapshot(snap),
                        trace_out=report,shooter=shooter)
                model=next(w for w in report["final_worms"] if w["id"]==target.id)
                craters=[(e["x"],e["y"]) for e in report["explosions"]]
                exactly=sum(x==y for x,y in zip(craters,real_craters))
                print("GB_RASTER_CROSS_SHOT",json.dumps({
                    "shot":shot,"eps":epsilon,"actual":actual,
                    "model":[model["x"],model["y"],model["hp"],model["state"]],
                    "drowned":drowned,"ally":ally,"craters_exact":exactly,
                    "craters":craters if epsilon in (0,0.3) else None
                },separators=(",",":")),flush=True)
            self.assertEqual(len(real_craters),11)
if __name__=="__main__":
    unittest.main()
