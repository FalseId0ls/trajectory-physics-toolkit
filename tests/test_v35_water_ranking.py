"""Test conditional PvP map-submersion presentation, not AIR physics parity."""
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import deterministic_replay as d
from bridge import Terrain, Worm


class FakePlan:
    def __init__(self,outcome,water_scenario=False):
        self.terrain=Terrain(100,200,160,b'')
        self.target=Worm('enemy',10,155,30,36,500,True,sink_level=160)
        self.shooter=Worm('ally',20,80,30,36,500,False,sink_level=160)
        self.worms=(self.target,self.shooter)
        self.unit_motion_state_captured=True
        self.outcome=outcome
        self.water_scenario=water_scenario
    def candidate_inputs(self):
        yield (0.0,1,16)
        yield (0.5,20,45)
    def replay(self,angle,charge,power):
        return dict(angle=angle,charge=charge,power=power,
                    taps_up=0,taps_down=int(angle*2),
                    model_outcome=self.outcome,seeded_ally_drowned=False,
                    seeded_enemy_drowned=self.outcome=='modeled_drowned',
                    incomplete_roi=False,
                    final_worms=[{'id':'enemy','y':155,'state':'standing'},
                                 {'id':'ally','y':80,'state':'standing'}])

class WaterModelRegression(unittest.TestCase):
    def test_source_waterline_for_normal_and_scene_bottom_for_protected(self):
        terrain=Terrain(100,200,160,b'')
        attrs=dict(id='x',x=10,y=100,width=30,height=36,hp=100,enemy=True)
        normal=Worm.from_snapshot(attrs,terrain)
        demon=Worm.from_snapshot({**attrs,'sink_level':200,'sinkable':False},terrain)
        protected=Worm.from_snapshot({**attrs,'water_protection':True},terrain)
        self.assertEqual((normal.sink_level,demon.sink_level,protected.sink_level),
                         (160,200,200))

    def test_full_charge_preferred_when_both_drown_before_turn_shift(self):
        plan=FakePlan('modeled_drowned')
        with patch.object(d.ReplayPlan,'from_snapshot',return_value=plan):
            res=d.search_snapshot({'id':8,'worms':[{'id':'enemy'}],
                                   'target_id':'enemy','water_rise_next_turn_px':20})
        self.assertEqual(res['charge'],20)
        self.assertEqual(res['water_dependence'],'without_turn_shift')
        self.assertIn('WITHOUT',res['message'])

    def test_shift_only_marked_conditional_and_prefers_full_charge(self):
        plan=FakePlan('modeled_survived')
        plan.target=Worm('enemy',10,130,30,36,500,True,sink_level=160)
        plan.worms=(plan.target,plan.shooter)
        with patch.object(d.ReplayPlan,'from_snapshot',return_value=plan):
            res=d.search_snapshot({'id':8,'worms':[{'id':'enemy'}],
                                   'target_id':'enemy','water_rise_next_turn_px':20})
        self.assertEqual(res['charge'],20)
        self.assertEqual(res['status'],'conditional')
        self.assertEqual(res['water_dependence'],'requires_next_turn_ground_shift')
        self.assertIn('WATER-SHIFT-ONLY',res['message'])

    def test_nonsinkable_not_drowned_by_ordinary_water_threshold(self):
        plan=FakePlan('modeled_survived')
        plan.target=Worm('enemy',10,150,30,36,500,True,sink_level=200)
        plan.worms=(plan.target,plan.shooter)
        with patch.object(d.ReplayPlan,'from_snapshot',return_value=plan):
            res=d.search_snapshot({'id':8,'worms':[{'id':'enemy','sinkable':False}],
                                   'target_id':'enemy','water_rise_next_turn_px':20})
        self.assertEqual(res['water_dependence'],'no_modeled_drown')
        self.assertNotEqual(res.get('status'),'conditional')

    def test_no_shift_no_shift_only_promotion(self):
        plan=FakePlan('modeled_survived')
        with patch.object(d.ReplayPlan,'from_snapshot',return_value=plan):
            res=d.search_snapshot({'id':8,'worms':[{'id':'enemy'}],
                                   'target_id':'enemy','water_rise_next_turn_px':0})
        self.assertEqual(res['water_dependence'],'no_modeled_drown')

if __name__=='__main__':unittest.main()
