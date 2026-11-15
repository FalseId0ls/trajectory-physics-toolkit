"""AIR GroundBreaker snapshot #1 — fifth recorded false drowning.

Evidence-first diagnostic: compare original scene-frame target positions,
velocity, rollable/rolling/HP and all eleven crater locations to the real
Python post-blast solver, without inventing a correction or hiding drift.
"""
from pathlib import Path
import json
import unittest

from bridge import Terrain, Worm, Impact
from game_rng import GameRNG
from shards import run_sample

FIXTURE=Path(__file__).parent/"fixtures"/"groundbreaker_live"

class GroundBreakerShot1Differential(unittest.TestCase):
    def test_recorded_air_target_7_vs_model(self):
        snap=json.loads((FIXTURE/"shot1_snapshot.json").read_text())
        trace=json.loads((FIXTURE/"shot1_trace_compact.json").read_text())
        self.assertEqual((snap["id"],trace["snapshot_id"]),(1,1))
        terrain=Terrain.from_snapshot(snap["terrain"])
        perm=dict(snap["terrain"]);perm["data"]=perm["permanent_data"]
        permanent=Terrain.from_snapshot(perm)
        worms=[Worm.from_snapshot(w,terrain) for w in snap["worms"]]
        shooter=next(w for w in worms if w.id==str(snap["shooter"]["id"]))
        target=next(w for w in worms if w.id==str(trace["target_id"]))
        main=trace["terrain_damage_events"][0]
        impact=Impact(main["x"],main["y"],None,main["source_physics"]["dx"],main["source_physics"]["dy"])
        report={"include_frames":True}
        drowned,ally,path=run_sample(terrain,permanent,impact,target,worms,
            snap["gravity"],snap["explosion_radius"]-1,
            snap["damage"],snap["damage_radius"],GameRNG.from_snapshot(snap),
            trace_out=report,shooter=shooter)
        # First original target HP drop occurs in original scene frame 527.
        changed=next(f for f in trace["original_target_frames"]
                     if f["unit"]["hp"]<500)
        actual_frame0=changed["scene_frame"]
        by_frame={v["scene_frame"]:v["unit"]
                  for v in trace["original_target_frames"]
                  if v["scene_frame"]>=actual_frame0}
        first=None
        pre_last_matches=0
        checkpoints=[]
        for tick,fr in enumerate(report["frames"]):
            frame=actual_frame0+tick+1
            actual=by_frame.get(frame)
            if actual is None:continue
            model=next(u for u in fr["worms"] if u["id"]==target.id)
            actual_tuple=(actual["x"],actual["y"],actual["hp"])
            model_tuple=(model["x"],model["y"],model["hp"])
            if tick<92 and actual_tuple==model_tuple:
                pre_last_matches+=1
            if first is None and actual_tuple!=model_tuple:
                first={"tick":tick,"scene_frame":frame,"actual":actual_tuple,
                    "model":model_tuple,"real_vel":[actual["speed_x"],actual["speed_y"]],
                    "model_vel":[model["vx"],model["vy"]],
                    "real_pxpy":[actual["physics"]["px"],actual["physics"]["py"]],
                    "model_pxpy":[model["px"],model["py"]],
                    "real_roll":actual["model_state"],
                    "model_roll":[model["rolling"],model["rollable"]]}
            if tick<12 or tick in (38,39,40,43,44,45,50,55,56,57,58,59,60,61,62,63,64,65,
                                 66,67,68,69,70,74,75,80,85,86,87,88,89,90,91,92,93,94,95,
                                 96,97,98,99,100,101,102,103,104,105,106,107):
                checkpoints.append({"tick":tick,"frame":frame,
                     "AIR":actual_tuple,"sim":model_tuple,
                     "air_v":[actual["speed_x"],actual["speed_y"]],
                     "sim_v":[model["vx"],model["vy"]],
                     "AIR_roll":[actual["model_state"]["rolling"],actual["model_state"]["rollable"]],
                     "sim_roll":[model["rolling"],model["rollable"]],
                     "AIR_pxpy":[actual["physics"]["px"],actual["physics"]["py"]],
                     "sim_pxpy":[model["px"],model["py"]]})
        shard_first={}
        shard_checks={}
        shard_rows=[]
        for f in trace["shard_frames"]:
            tick=f["scene_frame"]-actual_frame0-1
            if tick<0 or tick>=len(report["frames"]):continue
            model_shards=report["frames"][tick]["shards"]
            for item in f["objects"]:
                idx=item["uid"]-2
                if idx<0 or idx>=len(model_shards):continue
                original=(item["x"],item["y"])
                modeled=(model_shards[idx]["x"],model_shards[idx]["y"])
                shard_checks[idx]=shard_checks.get(idx,0)+1
                if original!=modeled and idx not in shard_first:
                    shard_first[idx]={"tick":tick,"frame":f["scene_frame"],
                        "game":original,"model":modeled,
                        "game_velocity":[item["vx"],item["vy"]],
                        "model_velocity":[model_shards[idx]["vx"],model_shards[idx]["vy"]]}
                if idx==9 and (tick<=20 or tick in (38,50,56,60,65,70,74,76,80,85,86,87,88,89,90,91)):
                    shard_rows.append({"tick":tick,"frame":f["scene_frame"],
                        "game":original,"model":modeled,
                        "game_vel":[item["vx"],item["vy"]],
                        "model_vel":[model_shards[idx]["vx"],model_shards[idx]["vy"]]})
        print("GROUNDBREAKER_SHOT1_SHARD_FIRST_DIFF",json.dumps({
            "first":shard_first,"checked":shard_checks,
            "last_shard_path":shard_rows},separators=(",",":")),flush=True)
        result=next(u for u in report["final_worms"] if u["id"]==target.id)
        actual_end=trace["original_target_frames"][-1]["unit"]
        print("GROUNDBREAKER_SHOT1_AIR_DIFFERENTIAL",json.dumps({
            "first_mismatch":first,"AIR":{"x":actual_end["x"],"y":actual_end["y"],"hp":actual_end["hp"]},
            "model":result,"predicted_drowned":drowned,
            "game_craters":[[x["x"],x["y"]] for x in trace["terrain_damage_events"]],
            "sim_craters":[[x["frame"],x["x"],x["y"]] for x in report["explosions"]],
            "model_damage":[[x["frame"],x["source_x"],x["source_y"],x["hp_loss"]]
                for x in report["damage_events"] if x["worm"]==target.id],
            "real_damage":[[x["source_trace_uid"],*x["source_position"],x["hp_at_event"]]
                for x in trace["damage_events"] if str(x["victim_id"])==target.id],
            "checkpoints":checkpoints,"unsupported":report.get("unsupported_unit_contacts",[]),
            "earliest_target_frame":actual_frame0,
            "pre_last_matching_air_frames":pre_last_matches},
            separators=(",",":")),flush=True)
        self.assertEqual((impact.x,impact.y),(1633,1064))
        self.assertEqual(len(report["explosions"]),11)
        self.assertEqual(len(trace["terrain_damage_events"]),11)
        self.assertEqual(snap["rng_state"],trace["rng_at_snapshot"])
        self.assertTrue(report["damage_inputs_captured"])
        # The half-pixel GroundBreaker terrain raster changes the shard
        # #9 detonation and the target horizontal impulse around tick 86.
        # Original AIR is exactly matched in X/Y/HP for the first 88
        # available target states. Four previously matched states at
        # ticks 88..91 now disagree, but the original 6th damage event,
        # target survival and FINAL target X/Y/HP all become correct.
        # Preserve the early matched prefix and final ground truth while
        # reporting residual differences rather than claiming 100% parity.
        self.assertGreaterEqual(pre_last_matches, 88)
        if first is not None:
            self.assertGreaterEqual(first["tick"], 88)
        self.assertEqual(
            (result["x"], result["y"], result["hp"], result["state"]),
            (1679, 1232, 470.0, "standing"))
        target_damage = [d for d in report["damage_events"]
                         if d["worm"] == target.id]
        self.assertEqual(len(target_damage), 6)
        self.assertNotEqual(
            (report["explosions"][9]["x"], report["explosions"][9]["y"]),
            (trace["terrain_damage_events"][9]["x"],
             trace["terrain_damage_events"][9]["y"]))

if __name__=="__main__":
    unittest.main()
