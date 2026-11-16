package {
    import flash.display.BitmapData;
    import flash.utils.getTimer;

    /**
     * Bounded, cancellable search of EVERY captured GroundBreaker impact
     * using FugasNativeShotReplay (10 shards, live AIR bitmap clone, units,
     * source-conditioned RNG and water). Zero-main-damage shots are NOT
     * discarded: they may still drown with fragments.
     *
     * IMPORTANT: this is an unverified source-shaped model, NOT the original
     * game's private GenericPhysicModel/Scene event engine. Results are
     * exploratory and must not be shown as game-verified recommendations.
     * No Worker, threads, game RNG writes, weapon launching or scene writes.
     */
    public final class FugasNativeShotSearch {
        private static const MAX_HITS:int = 8000;
        private static const MAX_TERRAIN_PIXELS:int = 8 * 1024 * 1024;

        /** A named static comparator avoids unlinked anonymous AVM2
         * closure method IDs in the pinned RABCDAsm SWF patcher. */
        private static function compareMainDamage(a:Object,b:Object):Number {
            return Number(b.main_damage) - Number(a.main_damage);
        }

        public static function begin(state:Object, originalTiles:Array,
                                     hits:Array, targetId:String,
                                     rng:Object, totalMain:int,
                                     unresolvedMain:int):Object {
            if (state == null || state.weapon != "GroundBreaker" ||
                state.scene == null || originalTiles == null ||
                originalTiles.length == 0 || hits == null ||
                hits.length == 0 || hits.length > MAX_HITS ||
                rng == null || !isFinite(Number(rng.seed))) {
                return {status:"unsupported",message:
                    "No complete GroundBreaker snapshot, terrain or known impacts."};
            }
            // Validate all tile descriptors BEFORE running any candidate;
            // never accept an incomplete tile array as empty ground.
            var totalPixels:Number = 0;
            for each (var tile:Object in originalTiles) {
                if (tile == null || !(tile.bitmap is BitmapData) ||
                    tile.width != tile.bitmap.width ||
                    tile.height != tile.bitmap.height)
                    return {status:"unsupported",message:
                        "Original terrain TileData was not completely captured."};
                totalPixels += tile.bitmap.width * tile.bitmap.height;
                if (totalPixels > MAX_TERRAIN_PIXELS)
                    return {status:"unsupported",message:
                        "Native terrain exceeds safe bitmap clone budget."};
            }
            var ordering:Array = hits.concat();
            // Prioritize main hits for earlier provisional model feedback,
            // but evaluate EVERY known hit, including zero direct damage.
            ordering.sort(compareMainDamage);
            return {
                status:"running", state:state, tiles:originalTiles,
                hits:ordering, next:0, active:null, target_id:targetId,
                original_rng:{seed:Number(rng.seed),counter:int(rng.counter)},
                main_total:totalMain, main_unresolved:unresolvedMain,
                start_ms:getTimer(), completed:0, failed:0,
                unsafe_allies:0, uncertain_unit_physics:0,
                modeled_drowned:0, eligible:0,
                best_report:null, best_sample:null,
                best_tier:-1, best_hp_loss:-1,
                best_ally_damage:Number.POSITIVE_INFINITY,
                result:null
            };
        }

        private static function score(job:Object, sample:Object,
                                      result:Object):void {
            job.completed++;
            if (result == null ||
                result.status != "experimental_unverified_full_shot_model" ||
                result.battle_not_mutated !== true ||
                result.incomplete === true) {
                job.failed++;
                return;
            }
            if (result.unit_motion_unverified === true)
                job.uncertain_unit_physics++;
            if (result.ally_drowned_model === true) {
                job.unsafe_allies++;
                return;
            }
            job.eligible++;
            var hpLoss:Number = Number(job.state.shooter.hp);
            // Target HP comes from the selected target, not the shooter.
            for each (var unit:Object in job.state.worms) {
                if (String(unit.id) == String(job.target_id)) {
                    hpLoss = Number(unit.hp) - Number(result.target_final.hp);
                    break;
                }
            }
            if (!isFinite(hpLoss)) { job.failed++; return; }
            var tier:int = result.target_drowned_model === true ? 2 :
                           hpLoss > 0 ? 1 : 0;
            if (tier == 2) job.modeled_drowned++;
            var allyDamage:Number = 0;
            for each (unit in result.final_units) {
                if (unit.enemy) continue;
                for each (var before:Object in job.state.worms) {
                    if (String(before.id) == String(unit.id))
                        allyDamage += Math.max(0,
                            Number(before.hp) - Number(unit.hp));
                }
            }
            var better:Boolean = job.best_sample == null ||
                tier > int(job.best_tier) ||
                (tier == int(job.best_tier) &&
                 (hpLoss > Number(job.best_hp_loss) + 0.00001 ||
                  (Math.abs(hpLoss - Number(job.best_hp_loss)) < 0.00001 &&
                   (allyDamage < Number(job.best_ally_damage) - 0.00001 ||
                    (Math.abs(allyDamage - Number(job.best_ally_damage)) < 0.00001 &&
                     Math.abs(int(sample.candidate.taps)) <
                     Math.abs(int(job.best_sample.candidate.taps)))))));
            if (better) {
                job.best_tier = tier;
                job.best_hp_loss = hpLoss;
                job.best_ally_damage = allyDamage;
                job.best_report = result;
                job.best_sample = sample;
            }
        }

        /** One frame's worth of bounded processing. An in-progress shot
         * retains its private AIR bitmaps across pump calls, then disposes. */
        public static function pump(job:Object, milliseconds:int = 4):Object {
            if (job == null || job.status != "running") return job;
            var start:int = getTimer();
            var budget:int = Math.max(1,Math.min(8,milliseconds));
            try {
                while (getTimer() - start < budget) {
                    if (job.active == null) {
                        if (int(job.next) >= job.hits.length) {
                            finish(job);
                            break;
                        }
                        var sample:Object = job.hits[int(job.next)];
                        var impact:Object = {
                            x:int(sample.impact[0]), y:int(sample.impact[1]),
                            vx:Number(sample.velocity[0]),
                            vy:Number(sample.velocity[1]), victim:sample.victim
                        };
                        job.active = FugasNativeShotReplay.begin(
                            job.state, job.tiles, impact, String(job.target_id),
                            job.original_rng);
                        if (job.active.status != "running") {
                            job.failed++;
                            job.next++;
                            job.active = null;
                            continue;
                        }
                    }
                    FugasNativeShotReplay.pump(job.active, 4);
                    if (job.active.status != "running") {
                        score(job,job.hits[int(job.next)],job.active.result);
                        job.next++;
                        job.active = null;
                    }
                }
            } catch (error:Error) {
                cancel(job);
                job.status = "unsupported";
                job.message = "Native full-shot search failed safely: " + error;
            }
            return job;
        }

        private static function finish(job:Object):void {
            job.status = "complete";
            job.elapsed_ms = getTimer() - int(job.start_ms);
            job.complete_shot_coverage = job.failed == 0 &&
                job.completed == job.hits.length &&
                int(job.main_unresolved) == 0;
        }

        /** Abort and dispose ALL owned private bitmaps when battle changes. */
        public static function cancel(job:Object):void {
            if (job == null || job.status != "running") return;
            if (job.active != null && job.active.status == "running")
                FugasNativeShotReplay.cancel(job.active);
            job.active = null;
            job.status = "cancelled";
            job.message = "Native full-shot search cancelled; no prediction retained.";
        }

        public static function report(job:Object):Object {
            if (job == null || job.status != "complete")
                return {status:"unsupported",message:
                    "Native full-shot search is not complete."};
            if (job.best_report == null)
                return {status:"unsupported",message:
                    "No safely resolved modeled shot. Check snapshot, " +
                    "terrain/rolling state and AIR diagnostics.",
                    completed:job.completed,total:job.hits.length,
                    failed:job.failed};
            var best:Object = job.best_sample;
            var original:Object = job.best_report;
            var candidate:Object = best.candidate;
            var track:Array = FugasNativeFlightSearch.traceCandidate(
                job.state,best);
            if (track.length == 0)
                return {status:"unsupported",message:
                    "Could not reproduce the selected main trajectory."};
            return {
                status:"experimental_full_shot_search",version:2,
                angle:Number(candidate.angle),charge:int(candidate.charge),
                power:Number(candidate.power),
                taps_up:Math.max(0,-int(candidate.taps)),
                taps_down:Math.max(0,int(candidate.taps)),
                target:String(job.target_id),
                impact:best.impact,impact_velocity:best.velocity,
                trajectory:track,fall_path:original.target_path,
                estimated_main_damage:Number(best.main_damage),
                modeled:original,
                modeled_target_drowned:Boolean(original.target_drowned_model),
                modeled_ally_drowned:Boolean(original.ally_drowned_model),
                target_hp_after:Number(original.target_final.hp),
                search_hits:int(job.hits.length),
                completed:int(job.completed),
                failed:int(job.failed),
                candidate_count:int(job.main_total),
                unresolved_main:int(job.main_unresolved),
                modeled_drown_candidates:int(job.modeled_drowned),
                uncertain_unit_physics:int(job.uncertain_unit_physics),
                complete_angle_search:Boolean(job.complete_shot_coverage),
                physics_verified:false,
                native_game_physics_verified:false,
                native_shards_verified:false,
                native_drowning_verified:false,
                source_raster_verified:false,
                analysis_ms:int(job.elapsed_ms),
                message:"EXPERIMENTAL full-shot model only: " +
                    "all ten shards + modeled character movement/drowning. " +
                    "Original AIR physics and crater parity NOT VERIFIED."
            };
        }
    }
}
