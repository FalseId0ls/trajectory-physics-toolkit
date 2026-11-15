"""Original AIR shot #4 worm landing differential, non-claiming evidence test.

This is not an expected-failure test: it prints the first exact target
state difference and pinpoints whether a change regresses earlier hits.
Real data from user's uploaded shot trace, not independently simulated.
"""
import json
from pathlib import Path
import unittest

from bridge import Terrain, Worm, Impact
from shards import run_sample
from game_rng import GameRNG

ROOT=Path(__file__).parent / "fixtures" / "groundbreaker_live"


def reproduce():
    snap=json.loads((ROOT/"shot4_snapshot.json").read_text())
    trace=json.loads((ROOT/"shot4_trace_compact.json").read_text())
    ground=Terrain.from_snapshot(snap["terrain"])
    p=dict(snap["terrain"]);p["data"]=p["permanent_data"]
    perm=Terrain.from_snapshot(p)
    units=[Worm.from_snapshot(w,ground) for w in snap["worms"]]
    victim=next(w for w in units if w.id=="1")
    shooter=next(w for w in units if w.id==str(snap["shooter"]["id"]))
    main=trace["terrain_damage_events"][0]
    impact=Impact(main["x"],main["y"],None,main["source_physics"]["dx"],main["source_physics"]["dy"])
    report={"include_frames":True}
    drowned,ally,_=run_sample(ground,perm,impact,victim,units,snap["gravity"],
        snap["explosion_radius"]-1,snap["damage"],snap["damage_radius"],
        GameRNG.from_snapshot(snap),trace_out=report,shooter=shooter)
    return snap,trace,report,drowned,ally


class OriginalAIRShot4CollisionDifferential(unittest.TestCase):
    def test_first_worm_physics_divergence_without_fudging_damage(self):
        snap,trace,report,drowned,ally=reproduce()
        target=next(w for w in report["final_worms"] if w["id"]=="1")
        # GroundBreaker main event is AIR frame 521; frame 522 equals
        # the first ordinary model update (index 0).
        # Scene frame counter resets to zero AFTER the battle ends.
        # The old min() incorrectly selected that reset as the shot's
        # initial damage frame, aligning model tick 0 with AIR frame 1.
        # Select the first *chronological* HP-drop observation instead.
        first_main=next(s for s in trace["samples"]
                        if s["units"] and s["units"][0]["hp"]<540)
        mainframe=first_main["scene_frame"]
        by_frame={}
        for sample in trace["samples"]:
            if sample["units"] and sample["scene_frame"]>=mainframe:
                by_frame.setdefault(sample["scene_frame"],sample["units"][0])
        prior_stage=None
        first=None
        checkpoints=[]
        for idx,fr in enumerate(report["frames"]):
            air=by_frame.get(mainframe+1+idx)
            if air is None:continue
            model=next(w for w in fr["worms"] if w["id"]=="1")
            real=(air["x"],air["y"],air["hp"])
            predicted=(model["x"],model["y"],model["hp"])
            if first is None and real!=predicted:
                first={"tick":idx,"airframe":mainframe+1+idx,
                       "game":real,"model":predicted,
                       "actual_velocity":[air["speed_x"],air["speed_y"]],
                       "model_velocity":[model["vx"],model["vy"]],
                       "actual_fractional":[air["physics"]["px"],air["physics"]["py"]],
                       "model_fractional":[model["px"],model["py"]]}
            stage=(real[2],predicted[2])
            if stage!=prior_stage or idx in (0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,40,44,48,49,50,51,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,74,75,80,84,85,86,87,88,89,90,91,92,93,94,95,96,100):
                checkpoints.append({
                    "tick":idx,"airframe":mainframe+1+idx,
                    "game":real,"model":predicted,
                    "actual_velocity":[air["speed_x"],air["speed_y"]],
                    "model_velocity":[model["vx"],model["vy"]],
                    "actual_fractional":[air["physics"]["px"],air["physics"]["py"]],
                    "model_fractional":[model["px"],model["py"]],
                    "actual_stable":air.get("model_state",{}).get("model_stable"),
                    "model_state":model["state"]})
            prior_stage=stage
        print("GROUND_BREAKER_SHOT4_WORM_FIRST_DIFF",json.dumps({
            "main_frame":mainframe,"first":first,"checkpoint":checkpoints[:115],
            "model_final":target,"drowned":drowned,
            "game_final":{"x":1734,"y":1289,"hp":455},
            "modeled_target_hits":[[x["frame"],x["source_x"],x["source_y"],x["hp_loss"]]
                  for x in report["damage_events"] if x["worm"]=="1"],
            "real_target_hits":[[d["source_trace_uid"],*d["source_position"],d["hp_at_event"]]
                  for d in trace["damage_events"]],
            "model_craters":[[e["frame"],e["x"],e["y"]] for e in report["explosions"]],
            "game_craters":[[e["x"],e["y"]] for e in trace["terrain_damage_events"]],
            "unit_unsupported_contacts":report.get("unsupported_unit_contacts",[])
        },separators=(",",":")),flush=True)
        self.assertEqual(snap["rng_state"],trace["rng_at_snapshot"])
        self.assertEqual(
            (trace["terrain_damage_events"][0]["x"],
             trace["terrain_damage_events"][0]["y"]), (1726,1057))
        self.assertEqual(len(report["explosions"]),11)
        self.assertEqual(len(trace["terrain_damage_events"]),11)
        self.assertTrue(report["damage_inputs_captured"])
        self.assertTrue(first is not None)


if __name__=="__main__":
    unittest.main()
