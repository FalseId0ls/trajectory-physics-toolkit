"""Temporary differential experiment for user AIR GroundBreaker shot #6.

This remains an isolated diagnostic: no GroundBreaker production changes.
"""
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import shards
from bridge import Terrain, Worm, Impact
from game_rng import GameRNG

BASE=Path(__file__).parent / "fixtures" / "groundbreaker_live"

class GroundBreakerSourceUnitExperiment(TestCase):
    def test_capture6_roll_model_variants(self):
        s=json.loads((BASE/"shot6_snapshot.json").read_text())
        trace=json.loads((BASE/"shot6_trace_compact.json").read_text())
        t=Terrain.from_snapshot(s["terrain"])
        d=dict(s["terrain"]); d["data"]=d["permanent_data"]
        permanent=Terrain.from_snapshot(d)
        worms=[Worm.from_snapshot(w,t) for w in s["worms"]]
        shooter=next(w for w in worms if w.id==str(s["shooter"]["id"]))
        enemy=next(w for w in worms if w.id=="5")
        original_from=shards.WormState.from_worm.__func__
        real_craters=[(int(e["x"]),int(e["y"])) for e in trace["terrain_damage_events"]]
        for source_units, main_crater, bitmap in [
                (False,69,"legacy"),(True,69,"legacy"),
                (True,70,"legacy"),(True,70,"siege"),
                (True,69,"siege")]:
            def factory(cls, w):
                out=original_from(cls,w)
                if source_units:
                    source=next(u for u in s["worms"] if str(u["id"])==w.id)
                    out.use_source_rolling=True
                    out.rollable=bool(source.get("rollable",False))
                    out.rolling=int(source.get("rolling",0))
                return out
            original_world=shards.World
            class ConfigWorld(original_world):
                def __init__(self, terrain,perm):
                    super().__init__(terrain,perm,
                        scene_ground_half_pixel_y=bitmap=="siege",
                        scene_ground_opaque_pixels=bitmap=="siege")
            report={"include_frames":True}
            with patch.object(shards.WormState,"from_worm",classmethod(factory)),patch.object(shards,"World",ConfigWorld):
                drowned,allies,path=shards.run_sample(t,permanent,
                    Impact(935,1210,None,-37.6505794,23.2207533),
                    enemy,worms,1.0,main_crater,50.0,90.0,
                    GameRNG.from_snapshot(s),trace_out=report,shooter=shooter)
            target=next(w for w in report["final_worms"] if w["id"]=="5")
            explosions=[(e["x"],e["y"]) for e in report["explosions"]]
            damage=[(x["frame"],x["source_x"],x["source_y"],x["hp_loss"])
                    for x in report.get("damage_events",[]) if x["worm"]=="5"]
            movement=[]
            frames=report["frames"]
            for tick in [0,5,10,49,50,51,55,56,60,61,62,66,70,75,80,85,86,90,92,95,100,105,110,120]:
                if tick<len(frames):
                    x=next(z for z in frames[tick]["worms"] if z["id"]=="5")
                    movement.append((tick,x["x"],x["y"],round(x["vx"],2),round(x["vy"],2),x["state"],x["hp"]))
            print("GROUND_BREAKER_SOURCE_DIFF",json.dumps({"source_units":source_units,
                "main_crater":main_crater,"bitmap":bitmap,"drowned":drowned,
                "final":target,"damage":damage,"explosions":explosions,
                "path":movement,"real_craters":real_craters},separators=(",",":")))
        self.assertTrue(True)
