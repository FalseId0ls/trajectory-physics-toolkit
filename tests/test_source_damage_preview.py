"""Focused source and full-hit damage regression checks."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from source_damage_preview import analyze_full_hit
from game_damage import adjust_physical_damage
ROOT=Path(__file__).resolve().parents[1]

def stats(attack=0, armor=0, fire_bonus=0, fire_resistance=0,
          shock_bonus=0, shock_resistance=0, penetration=0):
    return dict(valid=True, level=10, max_level=100, attack=attack,
        armor=armor, penetration_percent=penetration,
        offensive_buff_active=False, offensive_buff_capture_valid=True,
        hp_dodge_mode=False, hp_dodge_capture_valid=True,
        physical_block_buff_active=False, physical_block_capture_valid=True,
        fire_bonus=fire_bonus, fire_resistance=fire_resistance,
        shock_bonus=shock_bonus, shock_resistance=shock_resistance)

def snapshot(weapon, count, raw, atk=None, defense=None, reduction=None):
    return dict(version=2,id=5,weapon=weapon,damage=raw,
        weapon_hit_count=count,weapon_armor_reduction=reduction,
        laser_burning=(weapon=="LaserGun"),
        target_id="t",shooter=dict(id="s",damage_stats=atk or stats()),
        worms=[dict(id="t",enemy=True,hp=600,
                    damage_stats=defense or stats())])

class FullHitTests(unittest.TestCase):
    def test_physical_shotgun_and_belt(self):
        r=analyze_full_hit(snapshot("Shotgun",6,14))
        self.assertEqual(r["weapon_hit_count"],12)
        self.assertEqual((r["weapon_damage"],r["kamikaze_damage"],
                          r["weapon_plus_kamikaze_damage"]),(168,70,238))
        self.assertIn("weapon+kamikaze: 238 |         kamikaze damage:70",
                      r["message"])

    def test_assault_rifle_per_bullet(self):
        r=analyze_full_hit(snapshot("Kalash",3,18,reduction=30))
        self.assertEqual((r["weapon_hit_count"],r["weapon_damage"]), (9,162))
        self.assertEqual(r["damage_components"][0]["armor_reduction_percent"],30)

    def test_energy_ignores_attack_armor_but_uses_shock_modifiers(self):
        d=analyze_full_hit(snapshot("ElectroGun",1,45,
               atk=stats(attack=9000,shock_bonus=20),
               defense=stats(armor=9000,shock_resistance=10)))
        self.assertEqual(d["weapon_damage"],49+3*33)
        self.assertEqual(d["weapon_hit_count"],4)
        self.assertEqual(d["damage_components"][1]["hits"],3)

    def test_incinerator_ignores_attack_armor_and_rounds_per_tick(self):
        d=analyze_full_hit(snapshot("LaserGun",32,5,
               atk=stats(attack=9000,fire_bonus=20),
               defense=stats(armor=9000,fire_resistance=10)))
        self.assertEqual(d["weapon_damage"],192)

    def test_missing_elemental_stat_refuses_to_guess(self):
        a=stats();a.pop("shock_bonus")
        self.assertEqual(analyze_full_hit(snapshot("ElectroGun",1,45,atk=a))
                         ["status"],"unsupported")

    def test_wrong_laser_upgrade_is_unsupported(self):
        s=snapshot("LaserGun",32,5);s["laser_burning"]=False
        self.assertEqual(analyze_full_hit(s)["status"],"unsupported")

    def test_damage_only_skips_terrain(self):
        r=analyze_full_hit(snapshot("Shotgun",6,14))
        self.assertEqual(r["status"],"damage_prediction")

    def test_armored_kalash_uses_original_temporary_bullet_reduction(self):
        attacker=stats(attack=7,penetration=15)
        defender=stats(armor=101)
        shot=analyze_full_hit(snapshot("Kalash",3,18,atk=attacker,
                                       defense=defender,reduction=30))
        # Source Bullet temporarily subtracts Math.round(101*.30)=30,
        # then normal shooter penetration applies in adjustDamage.
        reduced=adjust_physical_damage(18,attacker,{**defender,"armor":71})
        ordinary=adjust_physical_damage(18,attacker,defender)
        self.assertEqual(shot["weapon_damage"],9*reduced.hp_loss)
        self.assertGreater(reduced.power,ordinary.power)

    def test_mismatched_upgrades_are_refused(self):
        self.assertEqual(analyze_full_hit(snapshot("Shotgun",9,14))["status"],
                         "unsupported")
        self.assertEqual(analyze_full_hit(snapshot("Kalash",3,18))["status"],
                         "unsupported")
        self.assertEqual(analyze_full_hit(snapshot("ElectroGun",1,44))["status"],
                         "unsupported")

    def test_energy_unmodified_attacker_base_is_135(self):
        d=analyze_full_hit(snapshot("ElectroGun",1,45))
        self.assertEqual(d["weapon_damage"],135)
        self.assertEqual(d["weapon_plus_kamikaze_damage"],205)

    def test_aim_menu_keeps_siege_instructions(self):
        s=(ROOT/"mod/v5/FugasAimMod.as").read_text()
        self.assertIn('prefix += " | FROM SNAPSHOT: UP "',s)
        self.assertIn('Number(result.snapshot_seed_damage).toFixed(0)',s)
        self.assertNotIn('" (modeled average, not guaranteed)"',s)
        self.assertIn('state.weapon_hit_count > 0',s)
        self.assertIn('"weapon_armor_reduction"',s)

if __name__=="__main__":unittest.main()
