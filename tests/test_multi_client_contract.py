"""Static client contract checks; actual AVM2 compilation remains separate."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
MOD = (ROOT / "mod/v5/FugasAimMod.as").read_text()
UI = (ROOT / "mod/v5/FugasDiagnostics.as").read_text()


class ClientContractTests(unittest.TestCase):
    def test_weapon_runtime_dispatch(self):
        for name in ("GroundBreaker", "Mortar", "WatermelonBomb",
                     "WatermelonBombExplodable", "FoulWatermelon"):
            self.assertIn(name, MOD)

    def test_menu_uses_id_not_health_as_wire_identifier(self):
        self.assertIn("showTargets", UI)
        self.assertIn("onTargetClick", UI)
        self.assertIn('item.name = String(enemy.id)', UI)
        self.assertIn("snapshot.target_id = selectedTarget", MOD)
        self.assertIn("selectedTarget = id", MOD)

    def test_power_profiles(self):
        self.assertIn('weapon["_-U1W"](0)', MOD)
        self.assertIn('weapon["_-U1W"](20)', MOD)
        self.assertIn("power:30", MOD)
        self.assertIn("shot_profiles:profiles", MOD)

    def test_mortar_exact_barrel_origin_is_transmitted(self):
        self.assertIn("weapon.getBarrelPoint(angle)", MOD) if False else None
        self.assertIn("state.unit.weapon.getBarrelPoint(angle)", MOD)
        self.assertIn("snapshot.launch_origins = origins", MOD)

    def test_existing_drawing_and_capture_are_kept(self):
        self.assertIn("FugasDiagnostics.draw", MOD)
        self.assertIn("snapshot.terrain =", MOD)
        self.assertIn("roi:{left:capture.left", MOD)


if __name__ == "__main__":
    unittest.main()
