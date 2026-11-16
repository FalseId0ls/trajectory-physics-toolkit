package {
    import flash.net.SharedObject;
    import flash.utils.getTimer;
    import flash.utils.getQualifiedClassName;

    /**
     * Read-only AIR post-shot observer for NATIVE previews.
     *
     * The normal readState() requires a stable LOCAL aiming turn and returns
     * null after firing. This observer deliberately reads the saved original
     * Scene and gameMaster instead, without a Python bridge.
     *
     * A missing target is NOT proof of drowning: units can be removed for
     * damage, disconnect, scene transition, or other events. A present,
     * stable, positive-HP target does establish observed SURVIVAL.
     *
     * Last sampled crosshair angle is NOT atomic fire-time evidence.
     * Charge and fire-time random seed cannot be verified by this helper.
     */
    public final class FugasNativeShotObserver {
        private static const MIN_OBSERVE_MS:int = 6000;
        private static const MAX_OBSERVE_MS:int = 18000;
        private static const STABLE_FRAMES:int = 18;
        private static const MAX_SAMPLES:int = 540;

        public static function begin(display:Object, master:Object):Object {
            if (display == null || display.state == null ||
                display.result == null || master == null ||
                display.state.scene == null) return null;
            var targetId:String = String(display.result.target);
            var before:Object = null;
            for each (var original:Object in display.state.worms) {
                if (String(original.id) == targetId) {
                    before = original;
                    break;
                }
            }
            if (before == null) return null;
            var model:Object = display.modelResult;
            var modeledDrowned:Boolean = model != null &&
                model.status == "experimental_unverified_full_shot_model" &&
                model.target_drowned_model === true;
            return {
                status:"observing", scene:display.state.scene,
                master:master, target_id:targetId,
                before_hp:Number(before.hp),
                before_x:Number(before.x), before_y:Number(before.y),
                last_aim_angle:Number(display.lastLiveAngle),
                modeled_angle:Number(display.result.angle),
                angle_step:Number(display.state.angle_step),
                model_available:display.result.status ==
                    "experimental_full_shot_search",
                modeled_drowned:modeledDrowned,
                modeled_hp:model == null ? null : model.target_final.hp,
                started_ms:getTimer(), stable_frames:0,
                saw_shot_object:false, saw_target_effect:false,
                total_frames:0, samples:[], last:null, result:null
            };
        }

        /** Sample actual AIR target directly while readState() is invalid. */
        public static function pump(job:Object):Object {
            if (job == null || job.status != "observing") return job;
            try {
                job.total_frames++;
                var elapsed:int = getTimer() - int(job.started_ms);
                var sceneStable:Boolean = false;
                try {
                    sceneStable = Boolean(
                        job.scene.gameObjectProcessor.isSceneStable());
                } catch (sceneError:Error) { sceneStable = false; }
                var subject:Object = null;
                var units:Object = job.master.getAllUnits();
                for each (var unit:Object in units) {
                    if (unit == null || unit.disposed) continue;
                    if (String(unit.getId()) == String(job.target_id)) {
                        subject = unit;
                        break;
                    }
                }
                var snap:Object = {elapsed_ms:elapsed,
                    scene_stable:sceneStable,
                    target_present:subject != null};
                var quiet:Boolean = sceneStable;
                // Public original game object cache, read-only. Crosshair
                // deactivation by itself is NOT proof a weapon fired.
                var shardCount:int = 0, missileCount:int = 0;
                snap.object_cache_available = false;
                try {
                    var objects:Object =
                        job.scene.gameObjectProcessor.cache.getAllObjects();
                    snap.object_cache_available = true;
                    for each (var object:Object in objects) {
                        if (object == null || object.disposed) continue;
                        var kind:String = getQualifiedClassName(object);
                        if (kind.indexOf("BouncingShard") >= 0) shardCount++;
                        if (kind.indexOf("GroundBreakerMissile") >= 0)
                            missileCount++;
                    }
                } catch (cacheError:Error) {
                    snap.object_cache_error = String(cacheError);
                }
                snap.active_shards = shardCount;
                snap.active_groundbreaker_missiles = missileCount;
                if (shardCount > 0 || missileCount > 0) {
                    job.saw_shot_object = true;
                    quiet = false;
                }
                if (subject != null) {
                    snap.x = Number(subject.x);
                    snap.y = Number(subject.y);
                    snap.hp = Number(subject.hp);
                    snap.target_stable = Boolean(subject.stable);
                    snap.vx = Number(subject.speedX);
                    snap.vy = Number(subject.speedY);
                    if (!isFinite(snap.x) || !isFinite(snap.y) ||
                        !isFinite(snap.hp) || !isFinite(snap.vx) ||
                        !isFinite(snap.vy)) {
                        throw new Error("nonfinite real target physics sample");
                    }
                    quiet = quiet && snap.target_stable &&
                        Math.abs(snap.vx) < 0.001 &&
                        Math.abs(snap.vy) < 0.001;
                    if (Math.abs(snap.x - Number(job.before_x)) > 0.5 ||
                        Math.abs(snap.y - Number(job.before_y)) > 0.5 ||
                        Math.abs(snap.hp - Number(job.before_hp)) > 0.01)
                        job.saw_target_effect = true;
                }
                job.last = snap;
                if (job.samples.length < MAX_SAMPLES)
                    job.samples.push(snap);
                if (quiet) job.stable_frames++;
                else job.stable_frames = 0;

                if (elapsed >= MIN_OBSERVE_MS &&
                    int(job.stable_frames) >= STABLE_FRAMES) {
                    finish(job, false);
                } else if (elapsed >= MAX_OBSERVE_MS) {
                    finish(job, true);
                }
            } catch (error:Error) {
                job.status = "unsupported";
                job.result = {status:"unsupported",
                    message:"Native real-shot observer could not read game: " +
                        error + ". No actual outcome verified."};
            }
            return job;
        }

        private static function finish(job:Object, timedOut:Boolean):void {
            var sample:Object = job.last;
            var alive:Boolean = sample != null &&
                sample.target_present === true &&
                Number(sample.hp) > 0;
            var settled:Boolean = !timedOut &&
                int(job.stable_frames) >= STABLE_FRAMES;
            var outcome:String = alive ?
                (settled ? "survived" : "alive_at_timeout") :
                "unknown";
            var radians:Number = Number(job.modeled_angle) -
                                 Number(job.last_aim_angle);
            var step:Number = Math.abs(Number(job.angle_step));
            var angleKnown:Boolean = isFinite(radians) && isFinite(step) &&
                step > 0;
            var angleMatched:Boolean = angleKnown &&
                Math.abs(radians) <= step * 0.51;
            var shotEvidence:Boolean = job.saw_shot_object === true ||
                job.saw_target_effect === true;
            // A cancelled crosshair with an unchanged target cannot be
            // used to convict a model of false-positive drowning.
            var disagrees:Boolean = settled && alive &&
                shotEvidence && job.model_available === true &&
                job.modeled_drowned === true;
            var note:String = "";
            if (outcome == "survived") {
                note = "REAL GAME: target SURVIVED at (" +
                    Number(sample.x).toFixed(0) + "," +
                    Number(sample.y).toFixed(0) + "), HP " +
                    Number(sample.hp).toFixed(0) +
                    " (initial HP " + Number(job.before_hp).toFixed(0) + ").";
                if (disagrees)
                    note += " NATIVE DROWNING MODEL DISAGREES with the game.";
            } else if (outcome == "alive_at_timeout") {
                note = "REAL GAME: target still alive, HP " +
                    Number(sample.hp).toFixed(0) +
                    ", but the scene did not settle before timeout. " +
                    "Final outcome not verified.";
            } else {
                note = "Real target is unavailable or scene unsettled; " +
                    "cannot distinguish drowning, HP death, or removal.";
            }
            if (!shotEvidence)
                note += " No missile, shard, target damage or movement " +
                    "was observed: cannot confirm a comparable shot fired.";
            if (job.model_available === true) {
                note += " Model predicted " +
                    (job.modeled_drowned ? "DROWNED" : "NOT drowned") +
                    " (unverified).";
            } else {
                note += " Only main-warhead preview was run; no full-shot " +
                    "drowning result exists.";
            }
            if (angleKnown) {
                note += angleMatched ?
                    " Last observed crosshair ANGLE matched model." :
                    " Last observed crosshair ANGLE differed from model.";
            } else {
                note += " Firing angle not confirmed.";
            }
            note += " Fire-time charge and RNG remain unverified.";
            job.result = {
                status:"observation_complete",
                outcome:outcome,
                target_id:job.target_id,
                target_present:sample != null && sample.target_present === true,
                actual:sample,
                before_hp:job.before_hp,
                last_aim_angle:job.last_aim_angle,
                modeled_angle:job.modeled_angle,
                last_angle_matches:angleMatched,
                fire_charge_verified:false,
                fire_rng_verified:false,
                modeled_drowned:job.modeled_drowned,
                model_available:job.model_available,
                shot_evidence_observed:shotEvidence,
                projectile_or_shard_observed:Boolean(job.saw_shot_object),
                target_effect_observed:Boolean(job.saw_target_effect),
                prediction_disagrees_with_observation:disagrees,
                settled:settled,
                elapsed_ms:getTimer() - int(job.started_ms),
                observations:job.samples,
                message:note
            };
            job.status = "complete";
            // Save a small data-only report for forensic comparison, not
            // live game objects or handles (which cannot be serialized).
            try {
                var saved:SharedObject = SharedObject.getLocal(
                    "fugas_native_last_observation_v1");
                saved.data.report = job.result;
                saved.flush();
            } catch (ignoredSave:Error) {}
        }
    }
}
