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

    def test_target_click_retains_callback_before_hiding_panel(self):
        # Regression: hideTargets() clears targetCallback. The previous
        # implementation checked targetCallback after hiding and silently
        # ignored every tapped enemy.
        self.assertIn("var callback:Function = targetCallback;", UI)
        mouse = UI.split("private static function onTargetClick(", 1)[1].split(
            "private static function chooseTarget(", 1)[0]
        self.assertIn("chooseTarget(Sprite(event.currentTarget).name);", mouse)
        shared = UI.split("private static function chooseTarget(", 1)[1].split(
            "public static function selectTargetSlot(", 1)[0]
        self.assertLess(shared.index("var callback:Function = targetCallback;"),
                        shared.index("hideTargets();"))
        self.assertLess(shared.index("hideTargets();"),
                        shared.index("callback(id);"))
        self.assertIn("chooseTarget(String(targetIds[slot - 1]));", UI)
        self.assertIn("item.addEventListener(MouseEvent.CLICK, onTargetClick)", UI)
        self.assertNotIn("item.addEventListener(MouseEvent.MOUSE_DOWN, onTargetClick)", UI)

    def test_one_living_enemy_bypasses_second_menu(self):
        request = MOD.split(
            "public static function requestAnalysis(alwaysShowTargets:Boolean = false)",
            1)[1].split("private static function onTargetSelected", 1)[0]
        self.assertIn("livingEnemies.length == 1 && !alwaysShowTargets", request)
        self.assertIn("requestAnalysis(true);", MOD)
        self.assertIn("onTargetSelected(String(onlyEnemy.id));", request)
        self.assertLess(request.index("livingEnemies.length == 1"),
                        request.index("FugasDiagnostics.showTargets"))
        self.assertIn("livingEnemies.length == 0", request)

    def test_target_panel_stays_on_top_and_absorbs_game_taps(self):
        self.assertIn("layer.setChildIndex(targetPanel, layer.numChildren - 1)", UI)
        self.assertIn("targetPanel.mouseChildren = true", UI)
        self.assertIn("item.mouseChildren = false", UI)
        self.assertIn("MouseEvent.MOUSE_DOWN, blockTargetPanelInput", UI)

    def test_unsafe_and_low_confidence_shots_retain_aim_in_ui(self):
        self.assertIn('result.status == "unsafe"', MOD)
        self.assertIn('result.status == "low_confidence"', MOD)
        self.assertIn('shotSummary(state, result, firstTaps)', MOD)
        self.assertIn('result.hasOwnProperty("estimated_damage")', MOD)
        self.assertIn('Math.ceil(Number(result.estimated_damage))', MOD)
        self.assertIn('result.hasOwnProperty("analysis_ms")', MOD)
        self.assertIn('previous aim may be STALE', MOD)
        self.assertNotIn('shown = null; FugasDiagnostics.clearPaths();', MOD)

    def test_conditional_seed_result_is_distinct_from_random_probability(self):
        self.assertIn('result.status == "conditional"', MOD)
        self.assertIn('CAPTURED-SEED MODEL (NOT FIRE-VERIFIED)', MOD)
        self.assertIn('result.rng_replay == "monte_carlo"', MOD)
        self.assertIn('RNG CHANGED SINCE CAPTURE!', MOD)
        self.assertIn('pending = {state:state, id:serial, rng_state:snapshot.rng_state}', MOD)
        self.assertIn('mismatchFrames >= 15', MOD)
        # The old SWF literally displayed backslash-n between the result
        # fields. Newlines must be escaped exactly once in AS3 source.
        self.assertIn('return prefix + "' + chr(92) + 'n" + String(result.message);', MOD)
        self.assertNotIn('return prefix + "' + chr(92) * 2 + 'n" + String(result.message);', MOD)

    def test_rng_state_is_saved_without_consuming_random_numbers(self):
        self.assertIn("private static function captureRngState()", MOD)
        self.assertIn("singletons.randomSeed", MOD)
        self.assertIn("Number(rng.seed)", MOD)
        self.assertIn("int(rng.counter)", MOD)
        self.assertIn("snapshot.rng_state = captureRngState();", MOD)
        self.assertIn("snapshot.rng_at_request = rngAtRequest;", MOD)
        self.assertIn("snapshot.rng_counter_drift =", MOD)
        # Never advance the live game's RNG just to gather diagnostics.
        self.assertNotIn("rng.getRandom()", MOD)
        self.assertNotIn("rng.getIntInRange(", MOD)

    def test_real_shot_rng_trace_is_nonmutating_and_separately_sent(self):
        self.assertIn("private static function observeShotFrame()", MOD)
        self.assertIn("private static function sendShotTrace(", MOD)
        self.assertIn('type:"shot_trace"', MOD)
        self.assertIn("fire_time_rng_verified:false", MOD)
        self.assertIn("trigger_elapsed_ms:trace.triggerMs", MOD)
        self.assertIn("rng:captureRngState()", MOD)
        self.assertIn("event_reason:trace.reason", MOD)
        self.assertIn("elapsed - int(trace.triggerMs) >= 6000", MOD)
        self.assertIn('SNAPSHOT-SEED AIM INVALIDATED before observed shot.', MOD)
        self.assertIn("FugasDiagnostics.clearPaths()", MOD)

    def test_runtime_oracle_records_actual_ammo_and_physics_callbacks(self):
        self.assertIn('processor.cache.getAllObjects()', MOD)
        self.assertNotIn('var source:Object = processor.getAllObjects();', MOD)
        self.assertIn('getQualifiedClassName(gameObject)', MOD)
        self.assertIn('gameObject.getPhysicModel()', MOD)
        self.assertIn('model.addEventListener("bounce", onGamePhysicsEvent)', MOD)
        self.assertIn('model.addEventListener("hit_wall", onGamePhysicsEvent)', MOD)
        self.assertIn('model.addEventListener("stop_moving", onGamePhysicsEvent)', MOD)
        self.assertIn('private static function stopWatchingPhysics():void', MOD)
        self.assertIn('physics_events:trace.events', MOD)
        self.assertIn('sampleTerrainProbes(trace, sample)', MOD)
        self.assertIn('scene.hitTestPoint(', MOD)
        self.assertIn('object_cap_exceeded:trace.object_cap_exceeded', MOD)
        self.assertNotIn('Event.CONNECT, function(event:Event)', MOD)

    def test_power_profiles(self):
        self.assertIn('weapon["_-U1W"](0)', MOD)
        self.assertIn('weapon["_-U1W"](20)', MOD)
        self.assertIn("power:30", MOD)
        self.assertIn("shot_profiles:profiles", MOD)

    def test_mortar_exact_barrel_origin_is_transmitted(self):
        self.assertIn("state.unit.weapon.getBarrelPoint(angle)", MOD)
        self.assertIn("snapshot.launch_origins = origins", MOD)

    def test_existing_drawing_and_capture_are_kept(self):
        self.assertIn("FugasDiagnostics.draw", MOD)
        self.assertIn("snapshot.terrain =", MOD)
        self.assertIn("roi:{left:capture.left", MOD)


if __name__ == "__main__":
    unittest.main()
