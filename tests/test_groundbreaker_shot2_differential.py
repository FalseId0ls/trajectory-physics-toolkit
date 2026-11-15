"""Original AIR GroundBreaker shot 2: main path confirmed, post-blast not verified.

A grounded, NON-XFAIL differential. Deliberately does not assert that model
damage/position is correct; prints every source+model explosion and damage
event to identify first divergence before changing shared physics code.
"""
import json
from pathlib import Path
import unittest

from bridge import Terrain, Worm, Impact
from shards import run_sample
from game_rng import GameRNG

ROOT=Path(__file__).parent/"fixtures"/"groundbreaker_live"


class GroundBreakerShot2Differential(unittest.TestCase):
    def test_real_air_trace_and_current_source_integrated_model(self):
        snap=json.loads((ROOT/"shot2_snapshot.json").read_text())
        trace=json.loads((ROOT/"shot2_trace_compact.json").read_text())
        self.assertEqual(snap["id"],trace["snapshot_id"])
        terrain=Terrain.from_snapshot(snap["terrain"])
        t=dict(snap["terrain"]);t["data"]=t["permanent_data"]
        permanent=Terrain.from_snapshot(t)
        worms=[Worm.from_snapshot(w,terrain) for w in snap["worms"]]
        shooter=next(w for w in worms if w.id==str(snap["shooter"]["id"]))
        target=next(w for w in worms if w.id==str(snap["target_id"]))
        main=trace["terrain_damage_events"][0]
        impact=Impact(main["x"],main["y"],None,
                      main["source_physics"]["dx"],main["source_physics"]["dy"])
        report={"include_frames":True}
        drowned,_,path=run_sample(
            terrain,permanent,impact,target,worms,snap["gravity"],
            snap["explosion_radius"]-1,snap["damage"],snap["damage_radius"],
            GameRNG.from_snapshot(snap),trace_out=report,shooter=shooter)
        last=next(w for w in report["final_worms"] if w["id"]==target.id)
        real_craters=[(e["source_trace_uid"],e["x"],e["y"])
                      for e in trace["terrain_damage_events"]]
        modeled_craters=[(i,e["x"],e["y"])
                         for i,e in enumerate(report["explosions"])]
        model_hits=[(e["frame"],e["source_x"],e["source_y"],e["hp_loss"])
                    for e in report["damage_events"] if e["worm"]==target.id]
        real_hits=[(e["source_trace_uid"],*e["source_position"],round(e["event_power"],2))
                   for e in trace["damage_events"] if e["victim_id"]==target.id]
        frames=[]
        for n in [0,38,43,44,49,50,55,56,61,62,67,68,73,74,79,80,85,86,91,92,96,100,105,110,120]:
            if n>=len(report["frames"]):continue
            u=next(w for w in report["frames"][n]["worms"] if w["id"]==target.id)
            frames.append((n,u["x"],u["y"],u["hp"],u["state"]))
        # Per-AIR physics frame alignment: the first observed frame is
        # scene frame 844 immediately after the launch; scene frame 845
        # is the state after model physics tick 0. Compare exact x/y,
        # followed by velocity, reporting the *first* deviation per shard.
        ammo_frames=trace.get("ammo_frames",[])
        first_bad={}
        checked={}
        if ammo_frames:
            frame0=ammo_frames[0]["scene_frame"]
            for f in ammo_frames:
                index=f["scene_frame"]-frame0-1
                if index<0 or index>=len(report["frames"]):continue
                model=report["frames"][index]["shards"]
                for uid,x,y,vx,vy in f["ammo"]:
                    sid=uid-2
                    if sid<0 or sid>=len(model):continue
                    predicted=model[sid]
                    checked[sid]=checked.get(sid,0)+1
                    error=abs(x-predicted["x"])+abs(y-predicted["y"])
                    if error and sid not in first_bad:
                        first_bad[sid]={
                            "tick":index,"scene_frame":f["scene_frame"],
                            "original":[x,y,round(vx,4),round(vy,4)],
                            "python":[predicted["x"],predicted["y"],
                                      round(predicted["vx"],4),
                                      round(predicted["vy"],4)],
                            "distance_L1":error}
        print("GROUND_BREAKER_SHOT2_SHARD_FIRST_DIFF",
              json.dumps({"checked":checked,"first_bad":first_bad},
                         separators=(",",":")),flush=True)
        print("GROUND_BREAKER_SHOT2_DIFF",json.dumps({
            "game_target": {"x":1094,"y":1282,"hp":444,"drowned":False},
            "model_target":last,"model_drowned":drowned,
            "game_craters":real_craters,"model_craters":modeled_craters,
            "game_hits":real_hits,"model_hits":model_hits,
            "model_frames":frames},separators=(",",":")),flush=True)
        self.assertEqual((impact.x,impact.y),(1107,900))
        self.assertEqual(len(report["explosions"]),11)
        self.assertEqual(len(real_craters),11)
        self.assertEqual(len(real_hits),7)
        self.assertEqual(snap["rng_state"],trace["rng_at_snapshot"])
        self.assertFalse(report["damage_inputs_captured"] is False)
        self.assertTrue(path)


if __name__ == "__main__":
    unittest.main()
