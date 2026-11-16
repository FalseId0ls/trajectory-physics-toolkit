import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class NativeGroundBreakerProbeSourceTests(unittest.TestCase):
    """Static safety contracts; NOT a substitute for AIR runtime testing."""

    @classmethod
    def setUpClass(cls):
        cls.probe = (ROOT / "mod/v5/FugasNativeTerrainProbe.as").read_text()
        cls.mod = (ROOT / "mod/v5/FugasAimMod.as").read_text()
        cls.builder = (ROOT / "scripts/build_v5.py").read_text()

    def test_build_includes_native_probe(self):
        self.assertIn('"FugasNativeTerrainProbe"', self.builder)
        self.assertIn('"FugasNativeFlightSearch"', self.builder)
        self.assertIn('FugasNativeFlightSearch.begin(', self.mod)
        self.assertIn('FugasNativeTerrainProbe.replay(', self.mod)

    def test_copy_before_native_erase_and_no_live_weapon_fire(self):
        code = self.probe
        self.assertIn('copy = original.clone()', code)
        self.assertIn('tile.bitmap.drawWithQuality(stencil', code)
        self.assertIn('BlendMode.ERASE', code)
        self.assertIn('StageQuality.BEST', code)
        self.assertIn('tile.bitmap.getPixel(', code)
        self.assertIn('sourceFingerprints', code)
        self.assertIn('LIVE TERRAIN MUTATED', code)
        self.assertIn('finally {', code)
        self.assertIn('tile.bitmap.dispose()', code)
        self.assertNotIn('scene.drawDamage(', code)
        self.assertNotIn('weapon.fire(', code)

    def test_never_claims_original_game_physics_verified(self):
        self.assertIn('native_game_physics_verified: false', self.probe)
        self.assertIn('native_game_damage_shape_verified: false', self.probe)
        self.assertIn('status: "experimental_terrain_only"', self.probe)
        self.assertNotIn('runNativeGroundBreakerTerrainProbe(',
                         self.mod.split('private static function onTargetSelected')[0])

    def test_native_preview_marks_unverified_full_physics(self):
        flight = (ROOT / "mod/v5/FugasNativeFlightSearch.as").read_text()
        diagnostics = (ROOT / "mod/v5/FugasDiagnostics.as").read_text()
        self.assertIn('native_drowning_verified:false', flight)
        self.assertIn('native_battle_physics_verified:false', flight)
        self.assertIn('source-derived AVM2 stepping port', flight)
        self.assertIn('Scene.hitTestPoint', flight)
        self.assertIn('getBarrelPoint(candidate.angle)', flight)
        self.assertIn('MAX_CANDIDATES', flight)
        self.assertIn('SUBSTEPS_PER_PUMP', flight)
        self.assertIn('setNativePreviewAction', diagnostics)
        self.assertIn('NATIVE MAIN-SHELL ONLY', self.mod)
        self.assertIn('FugasNativeFlightSearch.pump(', self.mod)
        self.assertNotIn('weapon.fire(', flight)


if __name__ == "__main__":
    unittest.main()
