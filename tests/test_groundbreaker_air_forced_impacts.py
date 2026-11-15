"""GroundBreaker real explosion injection separates projectile from worm physics.

Important: this is a DIAGNOSTIC, NOT a production prediction and NOT
evidence that AIR damage/scene dynamics have been cloned. It deliberately
supplies the actual original-game impact positions for the ten shards
while keeping the Python world, collisions, HP, knockback, and motion.

If the final target still differs from AIR under perfect impact inputs,
further correction must target terrain drawing, contact responses, or
event side effects, rather than adjusting shard trajectories alone.
"""
import json
from pathlib import Path
from unittest.mock import patch
import unittest

import shards
from bridge import Terrain, Worm, Impact
from game_rng import GameRNG


BASE=Path(__file__).parent / "fixtures" / "groundbreaker_live"


def load(shot):
    snap=json.loads((BASE/f"shot{shot}_snapshot.json").read_text())
    trace=json.loads((BASE/f"shot{shot}_trace_compact.json").read_text())
    terrain=Terrain.from_snapshot(snap["terrain"])
    pd=dict(snap["terrain"]);pd["data"]=pd["permanent_data"]
    permanent=Terrain.from_snapshot(pd)
    worms=[Worm.from_snapshot(w,terrain) for w in snap["worms"]]
    shooter=next(w for w in worms if w.id==str(snap["shooter"]["id"]))
    target=next(w for w in worms if w.id==str(trace["target_id"]))
    main=trace["terrain_damage_events"][0]
    impact=Impact(main["x"],main["y"],None,
                  main["source_physics"]["dx"],main["source_physics"]["dy"])
    return snap,trace,terrain,permanent,worms,shooter,target,impact


class AIRForcedExplosionIsolation(unittest.TestCase):
    def test_worm_terrain_after_original_game_shard_impacts(self):
        for shot in (1,2,4,6):
            with self.subTest(shot=shot):
                snap,trace,terrain,perm,worms,shooter,target,impact=load(shot)
                coords=[(e["x"],e["y"]) for e in trace["terrain_damage_events"][1:]]
                self.assertEqual(len(coords),10)
                def spawn(_impact, _angle, _rng):
                    # Reproduce the source 40+6*i on-frame fuse cadence,
                    # but lock *positions* to the actual AIR observations.
                    return [shards.ShardState(float(x),float(y),x,y,
                                              0.0,0.0,40+6*i)
                            for i,(x,y) in enumerate(coords)]
                def no_movement(_world,_shard,_gravity,
                                _trace=None,_frame=-1,_index=-1):
                    pass
                report={"include_frames":True}
                with patch.object(shards,"spawn_shards",spawn),patch.object(
                        shards,"step_shard",no_movement):
                    drowned,_,_=shards.run_sample(
                        terrain,perm,impact,target,worms,snap["gravity"],
                        snap["explosion_radius"]-1,snap["damage"],
                        snap["damage_radius"],GameRNG.from_snapshot(snap),
                        trace_out=report,shooter=shooter)
                if "original_target_frames" in trace:
                    actual=trace["original_target_frames"][-1]["unit"]
                else:
                    actual=next(w for w in trace["samples"][-1]["units"]
                                if str(w["id"])==target.id)
                modeled=next(w for w in report["final_worms"] if w["id"]==target.id)
                ticks=[38,44,50,56,62,68,74,80,86,87,88,89,90,91,92,93,94,95]
                rows=[]
                for tick in ticks:
                    if tick < len(report["frames"]):
                        f=report["frames"][tick]
                        state=next(w for w in f["worms"] if w["id"]==target.id)
                        rows.append([tick,state["x"],state["y"],state["hp"],
                                     round(state["vx"],3),round(state["vy"],3),
                                     state["state"]])
                print("GROUND_BREAKER_FORCED_AIR_IMPACTS",json.dumps({
                    "shot":shot,"actual":{k:actual[k] for k in ("x","y","hp")},
                    "model":modeled,"drowned":drowned,"ticks":rows,
                    "model_damage":[[e["frame"],e["source_x"],e["source_y"],
                                      e["hp_loss"]]
                                    for e in report["damage_events"]
                                    if e["worm"]==target.id],
                    "unmodeled":report.get("unsupported_unit_contacts",[])
                },separators=(",",":")),flush=True)
                self.assertEqual(
                    [(e["x"],e["y"]) for e in report["explosions"][1:]],
                    coords)
                if shot != 1:
                    self.assertFalse(drowned, (shot,modeled))
                if shot == 4:
                    # With all ten *observed AIR* shard contact locations
                    # supplied instead of Python's final 6px-high miss,
                    # the real worm's rightward landing AND final HP match
                    # precisely; no conditional worm-motion fudge applied.
                    self.assertEqual(
                        (modeled["x"],modeled["y"],modeled["hp"],
                         modeled["state"]),
                        (1734,1289,455,"standing"))


if __name__=="__main__":
    unittest.main()
