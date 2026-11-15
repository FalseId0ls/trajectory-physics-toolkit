"""Temporary experimental audit: source-stamped bitmap edge tolerance.

This does not modify production behavior. It replays original AIR cases
through a family of possible Flash antialias-coverage thresholds and
prints the resulting contacts; a shot-specific correction is forbidden.
"""
import json
import math
from pathlib import Path
from unittest.mock import patch
import unittest

from shards import World, PAD
from siege_live_diff import replay


F = Path(__file__).parent / "fixtures" / "siege_live"


def policy_carve(tolerance):
    def carve(self, cx, cy, radius):
        r2=radius*radius
        for dy in range(-radius,radius+1):
            y=cy+dy
            if y<0 or y>=self.height: continue
            if radius >= 50:
                ymax=max(dy*dy,(dy+1)**2)
                rem=(radius+tolerance)**2-ymax
                if rem<0:continue
                half=math.floor(math.sqrt(rem))
                left=max(0,cx-half)
                right=min(self.width-1,cx+half-1)
            else:
                rem4=4*r2-(2*dy+1)**2
                if rem4<0:continue
                half=math.isqrt(rem4)//2
                left=max(0,cx-half)
                right=min(self.width-1,cx+half)
            if right>=left:
                self.rows[y] &= ~(((1<<(right-left+1))-1) << (left+PAD))
    return carve


class PixelBoundaryAudit(unittest.TestCase):
    def test_tolerances_against_existing_real_shots(self):
        cases=[]
        for name in ["shotA","shot7","shot8"]:
            snap=json.loads((F/(name+"_snapshot.json")).read_text())
            tr=json.loads((F/(name+("_trace_compact.json" if name in ("shot7","shot8") else "_trace.json"))).read_text())
            cases.append((name,snap,tr))
        for eps in [0.0,0.05,0.1,0.2,0.3,0.35,0.38]:
            with patch.object(World,"carve",policy_carve(eps)):
                for name,snap,tr in cases:
                    r=replay(snap,tr)
                    row=next(x for x in r["all_unit_differences"] if x["id"]==str(snap["target_id"]))
                    print("RASTER_SWEEP",json.dumps({
                        "eps":eps,"name":name,
                        "real":r["actual_loss"],"model":r["model"]["hp_loss"],
                        "hp_diff":row["hp_delta_model_minus_game"],
                        "xy_diff":[row["x_delta_model_minus_game"],row["y_delta_model_minus_game"]],
                        "impact_errors":[p["impact_error_px"] for p in r["nearest_hit_pairs"]],
                        "crater_matches":sum(x["match"] for x in r["ordered_ground_damage_pairs"])
                    },separators=(",",":")))
        self.assertTrue(True)


if __name__=="__main__":
    unittest.main()
