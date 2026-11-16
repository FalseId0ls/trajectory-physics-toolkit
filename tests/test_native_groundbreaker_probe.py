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


    def test_native_overlay_projects_ground_coordinates_and_shows_current_taps(self):
        aim = self.mod
        self.assertIn('renderProjected(shown.state, shown.result)', aim)
        self.assertIn('renderProjected(nativeDisplay.state, nativeDisplay.result)', aim)
        self.assertIn('scene.stagePointToGroundPoint(new Point(0, 0))', aim)
        self.assertIn('starling.viewPort', aim)
        self.assertIn('FugasDiagnostics.draw(project(result.trajectory, map)', aim)
        self.assertNotIn('FugasDiagnostics.draw(preview.trajectory, [], [])', aim)
        self.assertNotIn('FugasDiagnostics.draw(selected.trajectory,', aim)
        self.assertIn('renderNative();', aim)
        self.assertIn('FROM CURRENT AIM: UP ', aim)
        self.assertIn(' / DOWN ', aim)
        self.assertIn('CHARGE ', aim)
        self.assertIn('Number(state.current_angle)', aim)
        self.assertIn('Number(state.direction) * Number(state.angle_step)', aim)
        self.assertIn('nativeDisplay.modelResult', aim)
        self.assertIn('previewState, nativeDisplay.result,', aim)
        self.assertIn('INCOMPLETE MAIN TRAJECTORY COVERAGE', aim)

    def test_native_full_search_stays_cancellable_and_unverified(self):
        shot = (ROOT / "mod/v5/FugasNativeShotReplay.as").read_text()
        search = (ROOT / "mod/v5/FugasNativeShotSearch.as").read_text()
        flight = (ROOT / "mod/v5/FugasNativeFlightSearch.as").read_text()
        self.assertIn('"FugasNativeShotSearch"', self.builder)
        self.assertIn('FugasNativeShotSearch.begin(', self.mod)
        self.assertIn('FugasNativeShotSearch.pump(', self.mod)
        self.assertIn('FugasNativeShotSearch.cancel(', self.mod)
        self.assertIn('FugasNativeShotSearch.report(', self.mod)
        self.assertIn('public static function begin(', shot)
        self.assertIn('public static function pump(job:Object', shot)
        self.assertIn('public static function cancel(job:Object)', shot)
        self.assertIn('FugasNativeWorld.close(job.world)', shot)
        self.assertIn('native_game_physics_verified:false', search)
        self.assertIn('native_drowning_verified:false', search)
        self.assertIn('source_raster_verified:false', search)
        self.assertIn('complete_shot_coverage', search)
        self.assertIn('result.ally_drowned_model === true', search)
        self.assertIn('result.incomplete === true', search)
        self.assertIn('sample.impact[0]', search)
        self.assertIn('sample.velocity[0]', search)
        self.assertIn('job.hits.push({', flight)
        self.assertIn('if (flight.impact != null && (job.best == null', flight)
        self.assertNotIn('if (rank > 0 && (job.best == null', flight)
        self.assertIn('including zero direct HP', flight)
        self.assertIn('traceCandidate(state:Object', flight)
        self.assertIn('FugasNativeFlightSearch.traceCandidate(', search)
        self.assertIn('MODELED DROWNING (NOT VERIFIED)', self.mod)
        self.assertIn('all ten shards + modeled character movement/drowning', search)
        self.assertNotIn('socket.connect(', search)
        self.assertNotIn('weapon.fire(', search)
        self.assertNotIn('scene.drawDamage(', search)

    def test_real_air_outcome_observer_does_not_confuse_stale_with_drowning(self):
        observer = (ROOT / "mod/v5/FugasNativeShotObserver.as").read_text()
        self.assertIn('"FugasNativeShotObserver"', self.builder)
        self.assertIn('FugasNativeShotObserver.begin(', self.mod)
        self.assertIn('FugasNativeShotObserver.pump(', self.mod)
        self.assertIn('observeNativeShotTransition()', self.mod)
        self.assertIn('nativeObservation', self.mod)
        self.assertIn('getCurrentCrosshair()', self.mod)
        self.assertIn('target_present:subject != null', observer)
        self.assertIn('job.master.getAllUnits()', observer)
        self.assertIn('gameObjectProcessor.cache.getAllObjects()', observer)
        self.assertIn('BouncingShard', observer)
        self.assertIn('GroundBreakerMissile', observer)
        self.assertIn('shot_evidence_observed:shotEvidence', observer)
        self.assertIn('MIN_OBSERVE_MS:int = 6000', observer)
        self.assertIn('MAX_OBSERVE_MS:int = 18000', observer)
        self.assertIn('shotEvidence && job.model_available === true', observer)
        self.assertIn('scene.gameObjectProcessor.isSceneStable()', observer)
        self.assertIn('job.model_available === true', observer)
        self.assertIn('job.modeled_drowned === true', observer)
        self.assertIn('NATIVE DROWNING MODEL DISAGREES', observer)
        self.assertIn('nativeDisplay.modelRngState', self.mod)
        self.assertIn('NATIVE SHARD MODEL INVALIDATED', self.mod)
        self.assertIn('RNG sampled BEFORE firing', self.mod)
        self.assertIn('Fire-time charge and RNG remain unverified.', observer)
        self.assertIn('cannot distinguish drowning, HP death, or removal', observer)
        self.assertIn('status:"observation_complete"', observer)
        self.assertIn('fugas_native_last_observation_v1', observer)
        self.assertNotIn('socket.connect(', observer)
        self.assertNotIn('weapon.fire(', observer)
        self.assertNotIn('scene.drawDamage(', observer)
        self.assertNotIn('Native preview stale: battle changed.', self.mod)
        self.assertIn('this is NOT', self.mod)
        self.assertIn('15)', self.mod)

    def test_native_full_shot_is_private_unverified_and_never_scores_aim(self):
        world = (ROOT / "mod/v5/FugasNativeWorld.as").read_text()
        shot = (ROOT / "mod/v5/FugasNativeShotReplay.as").read_text()
        aim = (ROOT / "mod/v5/FugasAimMod.as").read_text()
        self.assertIn('src.clone()', world)
        self.assertIn('getPixels(src.rect)', world)
        self.assertIn('source_unchanged', world)
        self.assertIn('Scene.hitTestPermanent', world)
        self.assertIn('tile.bitmap.dispose()', world)
        self.assertIn('world.explosions.push(', world)
        self.assertIn('FugasNativeWorld.create(', shot)
        self.assertIn('FugasNativeWorld.close(world)', shot)
        self.assertIn('rng_counter_delta', shot)
        self.assertIn('native_game_physics_verified:false', shot)
        self.assertIn('native_original_raster_verified:false', shot)
        self.assertIn('target_drowned_model', shot)
        self.assertIn('experimental_unverified_full_shot_model', shot)
        self.assertIn('runNativeGroundBreakerSingleShotDiagnostic()', aim)
        self.assertIn('NOT a validated drowning recommendation.', aim)
        self.assertNotIn('socket.connect(', shot)
        self.assertNotIn('SceneGround.drawDamage(', shot)
        self.assertNotIn('weapon.fire(', shot)
        # The full-shot model must never be ranked by the main-flight search.
        search = (ROOT / "mod/v5/FugasNativeFlightSearch.as").read_text()
        self.assertNotIn('FugasNativeShotReplay.run(', search)



if __name__ == "__main__":
    unittest.main()
