"""Cross-battlefield source-physics regression for three real false positives.

A single PhysParams fractional px/py adapter correction must preserve
all these observed AIR shots: #2, #4, #6. This test DOES NOT assert
100% parity of the entire game: shot #2 still has incorrect fragments
and subsequent HP/movement. It pins the corrected false-drowning
classification and the exact source-derived worm landing in shot #4.
"""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from bridge import Terrain, Worm, Impact
from game_rng import GameRNG
from shards import run_sample, WormState
from siege_unit_roll import _engine


BASE = Path(__file__).parent / "fixtures" / "groundbreaker_live"


def replay(shot, *, frames=False):
    snap=json.loads((BASE / f"shot{shot}_snapshot.json").read_text())
    trace=json.loads((BASE / f"shot{shot}_trace_compact.json").read_text())
    terrain=Terrain.from_snapshot(snap["terrain"])
    info=dict(snap["terrain"])
    info["data"]=info["permanent_data"]
    perm=Terrain.from_snapshot(info)
    worms=[Worm.from_snapshot(w,terrain) for w in snap["worms"]]
    shooter=next(w for w in worms if w.id==str(snap["shooter"]["id"]))
    target=next(w for w in worms if w.id==str(trace["target_id"]))
    blast=trace["terrain_damage_events"][0]
    impact=Impact(blast["x"],blast["y"],None,
                  blast["source_physics"]["dx"],
                  blast["source_physics"]["dy"])
    result={"include_frames":frames}
    drowned,ally,path=run_sample(
        terrain,perm,impact,target,worms,snap["gravity"],
        snap["explosion_radius"]-1,snap["damage"],snap["damage_radius"],
        GameRNG.from_snapshot(snap),trace_out=result,shooter=shooter)
    last=next(w for w in result["final_worms"] if w["id"]==target.id)
    return snap,trace,result,last,drowned,ally


class GroundBreakerCrossShotAIRRegression(unittest.TestCase):
    def test_all_three_real_false_positive_shots_now_survive(self):
        for shot in (2,4,6):
            with self.subTest(shot=shot):
                snap,trace,report,last,drowned,ally=replay(shot)
                print("GROUND_BREAKER_CROSS_SHOT",json.dumps({
                    "shot":shot,"model":last,"water_y":snap["terrain"]["water_y"],
                    "drowned":drowned,"air_events":len(trace["damage_events"])
                },separators=(",",":")),flush=True)
                self.assertFalse(drowned, (shot,last))
                self.assertFalse(ally, (shot,report["final_worms"]))
                self.assertEqual(last["state"],"standing", (shot,last))
                self.assertLess(last["y"],snap["terrain"]["water_y"])
                self.assertEqual(
                    (trace["terrain_damage_events"][0]["x"],
                     trace["terrain_damage_events"][0]["y"]),
                    tuple(trace["predicted_impact"]))
                self.assertEqual(len(report["explosions"]),11)

    def test_air_shot4_unit_positions_and_hp_match_until_last_shard(self):
        snap,trace,report,last,drowned,_=replay(4,frames=True)
        # Confirm every physics frame from AIR main explosion to scene
        # frame 613: original & model coordinates/HP match *exactly*.
        first=next(s for s in trace["samples"]
                   if s["units"] and s["units"][0]["hp"]<540)
        self.assertEqual(first["scene_frame"],521)
        observations={}
        for sample in trace["samples"]:
            if sample["units"] and 521<=sample["scene_frame"]<=613:
                observations.setdefault(sample["scene_frame"],
                                        sample["units"][0])
        for tick in range(92):
            with self.subTest(tick=tick):
                air=observations.get(522+tick)
                self.assertIsNotNone(air, f"missing AIR frame {522+tick}")
                predicted=next(w for w in report["frames"][tick]["worms"]
                               if w["id"]=="1")
                self.assertEqual(
                    (predicted["x"],predicted["y"],predicted["hp"]),
                    (air["x"],air["y"],air["hp"]))
        self.assertEqual((last["x"],last["y"]),(1734,1289))
        self.assertFalse(drowned)
        self.assertEqual(last["state"],"standing")
        # Python final shard y1332 vs AIR y1338 -> model 7HP vs 6HP.
        # Explicitly keep the remaining one-HP discrepancy visible,
        # not misleadingly marked as complete engine verification.
        self.assertEqual((last["hp"],trace["damage_events"][-1]["hp_at_event"]),
                         (454,455))

    def test_temporary_engine_preserves_physparams_subpixel_state(self):
        from types import SimpleNamespace
        source=WormState(
            ident="1",enemy=True,hp=498.0,
            px=1698.3430388,py=1142.0,
            x=1698,y=1142,dx=0,dy=0)
        world=SimpleNamespace(
            solid=lambda x,y:False,
            permanent_solid=lambda x,y:False,
            width=2780,height=1392)
        engine=_engine(world,source)
        self.assertEqual((engine.x,engine.y),(1698,1142))
        self.assertAlmostEqual(engine.phys_params.px,1698.3430388,places=7)
        self.assertAlmostEqual(engine.phys_params.py,1142.0,places=7)


if __name__=="__main__":
    unittest.main()
