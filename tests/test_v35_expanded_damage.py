"""Coverage of full-hit damage and Flask scenarios in the v35 bridge."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from source_damage_preview import analyze_full_hit


def stats(attack=0, armor=0, attack_base=0, armor_base=0, frost_bonus=0,
          frost_resistance=0):
    return dict(valid=True, level=10, max_level=100, attack=attack,
                armor=armor, attack_base=attack_base, armor_base=armor_base,
                penetration_percent=0, offensive_buff_active=False,
                offensive_buff_capture_valid=True, hp_dodge_mode=False,
                hp_dodge_capture_valid=True, physical_block_buff_active=False,
                physical_block_capture_valid=True,
                fire_bonus=0, fire_resistance=0, shock_bonus=0,
                shock_resistance=0, frost_bonus=frost_bonus,
                frost_resistance=frost_resistance)


def make(weapon, damage, n=1, target=None, shooter=None, **kwargs):
    data=dict(id=7, version=2, weapon=weapon, damage=damage,
              weapon_hit_count=n, weapon_armor_reduction=None,
              target_id='target', shooter={'id':'me','damage_stats': shooter or stats()},
              worms=[{'id':'target','enemy':True,'hp':1000,
                      'damage_stats':target or stats()}],**kwargs)
    return data

class FullHitV35(unittest.TestCase):
    def test_all_weapon_baselines(self):
        cases=[('Shotgun',14,6,168,{}), ('Kalash',18,3,162,{'weapon_armor_reduction':30}),
               ('ElectroGun',45,1,135,{}), ('SniperRifle',110,1,110,{'weapon_armor_reduction':40}),
               ('MineWeapon',50,1,50,{}), ('ClusterGrenade',45,1,180,{'sensory_upgrade':True}),
               ('FreezingBazooka',80,1,80,{'target_frozen':False,'target_slowed':False}),
               ('BunkerBuster',60,1,60,{'weapon_armor_reduction':50})]
        for name,raw,n,wanted,extra in cases:
            with self.subTest(name=name):
                inp=make(name,raw,n)
                inp.update(extra)
                out=analyze_full_hit(inp)
                self.assertEqual(out['status'],'damage_prediction',out)
                self.assertEqual(out['weapon_damage'],wanted)
                self.assertIn('flask on opp. d.:',out['message'])
                self.assertIn('flask on you d.:',out['message'])
                self.assertIn('flask on opp. w+k:',out['message'])
                self.assertIn('flask on you w+k:',out['message'])
                self.assertEqual(out['weapon_plus_kamikaze_damage'],wanted+70)

    def test_ice_spike_frozen_50pct_and_frost_resistance(self):
        info=make('FreezingBazooka',80,target=stats(frost_resistance=25),
                  shooter=stats(frost_bonus=20),
                  target_frozen=True,target_slowed=False)
        result=analyze_full_hit(info)
        self.assertEqual(result['status'],'damage_prediction',result)
        self.assertEqual(result['weapon_damage'],108)  # 120->144->108

    def test_flask_base_only_hats_bonuses_preserved(self):
        # Base attack/armor swap does not exchange artifacts, or max_level.
        # Target's armor 30 consists of BASE 20 + artifact +10; after
        # swapping target base (20 armor, 4 attack), armor is 14, not 4.
        enemy=stats(attack=4,attack_base=4, armor=30,armor_base=20)
        me=stats(attack=8,attack_base=8,armor=40,armor_base=20)
        inp=make('SniperRifle',110,target=enemy,shooter=me)
        inp['weapon_armor_reduction']=40
        out=analyze_full_hit(inp)
        self.assertEqual(out['status'],'damage_prediction',out)
        self.assertEqual(out['flask_variants']['opponent']['kamikaze_damage'] > 0,True)
        self.assertNotEqual(out['flask_variants']['opponent']['weapon_damage'],out['weapon_damage'])
        self.assertNotEqual(out['flask_variants']['you']['weapon_damage'],out['weapon_damage'])

    def test_without_base_capture_shows_question_marks(self):
        defender=stats();defender.pop('armor_base')
        data=make('MineWeapon',50,target=defender)
        out=analyze_full_hit(data)
        self.assertEqual(out['status'],'damage_prediction')
        self.assertIn('flask on opp. d.: ?',out['message'])

    def test_infrared_range_not_precise_point(self):
        out=analyze_full_hit(make('HomingBazooka',60))
        self.assertEqual(out['damage_range'],[60,140])
        self.assertIn('60–140',out['message'])

    def test_drill_rocket_direct_enemy_collision_is_one_main_hit(self):
        out=analyze_full_hit(make('DrillGun',25))
        self.assertEqual(out['status'],'damage_prediction',out)
        self.assertEqual(out['weapon_damage'],25)
        self.assertEqual(out['preview_metadata']['assumption'],
                         'DrillMissile directly collides with selected enemy')
        self.assertEqual(analyze_full_hit(make('Auger',25))['status'],'unsupported')

    def test_source_sink_level_and_pvp_schedule_documented(self):
        swf=(Path(__file__).resolve().parents[1]/'mod/v5/FugasAimMod.as')
        if not swf.exists():
            self.skipTest('separate SWF source not present in bridge-only distribution')
        source=swf.read_text()
        self.assertIn('model.getSinkLevel()',source)
        self.assertIn('result.water_protection',source)
        self.assertIn('water_rise_next_turn_px',source)

if __name__=='__main__':unittest.main()
