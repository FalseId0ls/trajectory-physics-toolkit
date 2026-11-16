package {
    import flash.geom.Point;
    import flash.utils.getTimer;

    /**
     * Read-only, main-projectile-only GroundBreaker search inside AIR.
     *
     * Uses game getBarrelPoint(angle), game weapon power mapping, and
     * Scene.hitTestPoint; movement is a source-derived AVM2 stepping port,
     * NOT the game's GenericPhysicModel running against a cloned scene.
     * No explosions, shards, worm physics, drowning or final HP are simulated.
     *
     * Executes bounded substeps per frame. Never fires, changes an aim
     * control, mutates the stage/scene, or consumes the game's random seed.
     */
    public final class FugasNativeFlightSearch {
        private static const MAX_TICKS:int = 1200;
        private static const MAX_CANDIDATES:int = 8000;
        private static const SUBSTEPS_PER_PUMP:int = 128;
        private static const PRECISION:Number = 10000000.0;

        private static function precision(value:Number):Number {
            return Math.floor(value * PRECISION + 0.5) / PRECISION;
        }

        private static function finite(value:Number):Boolean {
            return !isNaN(value) && isFinite(value);
        }

        private static function validState(state:Object):Boolean {
            return state != null && state.weapon == "GroundBreaker" &&
                state.scene != null && state.unit != null &&
                state.unit.weapon != null &&
                state.scene.gameObjectProcessor.isSceneStable() &&
                finite(Number(state.current_angle)) &&
                finite(Number(state.angle_step)) &&
                Number(state.angle_step) > 0 &&
                (int(state.direction) == 1 || int(state.direction) == -1) &&
                state.worms is Array && state.shot_profiles is Array;
        }

        /** Construct the complete legal tap/charge candidate set. */
        public static function begin(state:Object, targetId:String):Object {
            try {
                if (!validState(state))
                    return {status:"unsupported", message:"Stable GroundBreaker turn required."};
                var target:Object = null;
                for each (var entry:Object in state.worms) {
                    if (entry.enemy === true && String(entry.id) == targetId &&
                        Number(entry.hp) > 0) { target = entry; break; }
                }
                if (target == null)
                    return {status:"unsupported", message:"Living enemy target not found."};
                var dir:int = int(state.direction);
                var lo:Number = dir == 1 ? -Math.PI / 2 : Math.PI / 2;
                var hi:Number = dir == 1 ? Math.PI / 2 : 3 * Math.PI / 2;
                var step:Number = Number(state.angle_step);
                var current:Number = Number(state.current_angle);
                var minTap:int = Math.ceil((lo - current - 0.000001) / step);
                var maxTap:int = Math.floor((hi - current + 0.000001) / step);
                if (maxTap < minTap || maxTap - minTap > 1000)
                    return {status:"unsupported", message:"Aim controls outside supported range."};

                var queue:Array = [];
                var powers:Object = {};
                var weapon:Object = state.unit.weapon;
                for (var charge:int = 1; charge <= 20; charge++) {
                    // Original GroundBreaker native charge-to-speed function.
                    var power:Number = Number(weapon["_-U1W"](charge));
                    if (!finite(power) || power <= 0 || power > 1000)
                        return {status:"unsupported", message:"Invalid native shot power."};
                    // Multiple charges can quantize to the same source speed.
                    // Preserve the lower tap count charge if speed duplicates.
                    if (powers.hasOwnProperty(String(power))) continue;
                    powers[String(power)] = true;
                    for (var tap:int = minTap; tap <= maxTap; tap++) {
                        queue.push({angle:current + tap * step, power:power,
                                    charge:charge, taps:tap * dir});
                    }
                }
                if (queue.length == 0 || queue.length > MAX_CANDIDATES)
                    return {status:"unsupported", message:"Too many native candidates."};
                return {status:"running", state:state, target:target,
                        target_id:targetId, queue:queue, next:0, active:null,
                        checked:0, unknown:0, hits:[], best:null, best_rank:-1,
                        start_time:getTimer(), complete:false,
                        original_angle:current, original_key:state.key};
            } catch (error:Error) {
                return {status:"unsupported", message:"Native preview init: " + error};
            }
            return {status:"unsupported", message:"Native preview initialization incomplete."};
        }

        private static function beginFlight(job:Object, candidate:Object):Object {
            // getBarrelPoint is the actual game API; no change to crosshair
            // angle or projectile instance is performed.
            var p:Point = job.state.unit.weapon.getBarrelPoint(candidate.angle);
            var ax:Number = precision(candidate.angle);
            var vx:Number = precision(Math.cos(ax) * candidate.power);
            var vy:Number = precision(Math.sin(ax) * candidate.power);
            if (!finite(p.x) || !finite(p.y) || !finite(vx) || !finite(vy))
                throw new Error("invalid native barrel or launch velocity");
            var x:int = Math.floor(p.x), y:int = Math.floor(p.y);
            var ignored:Object = {};
            for each (var worm:Object in job.state.worms) {
                if (contains(worm, x, y))
                    ignored[String(worm.id)] = true;
            }
            return {candidate:candidate, px:precision(p.x), py:precision(p.y),
                    x:x, y:y, dx:vx, dy:vy, tick:0, substep:-1,
                    count:0, sx:0, sy:0, finished:false,
                    impact:null, victim:null, unknown:false,
                    ignored:ignored, path:[[x,y]]};
        }

        private static function contains(unit:Object, x:int, y:int):Boolean {
            return Math.abs(int(x - Number(unit.x))) < Number(unit.width) / 2 &&
                   Math.abs(int(y - Number(unit.y))) < Number(unit.height) / 2;
        }

        /** Main projectile contact with real game hit-test, never with a
         * copied Python occupancy bitset. */
        private static function contact(job:Object, flight:Object):void {
            var scene:Object = job.state.scene;
            if (Boolean(scene.hitTestPoint(flight.x, flight.y))) {
                flight.impact = [flight.x, flight.y];
                flight.finished = true;
                return;
            }
            if (flight.substep % 4 != 0) return;
            for each (var unit:Object in job.state.worms) {
                var id:String = String(unit.id);
                if (!contains(unit, flight.x, flight.y)) {
                    delete flight.ignored[id];
                } else if (!flight.ignored[id]) {
                    flight.impact = [flight.x, flight.y];
                    flight.victim = id;
                    flight.finished = true;
                    return;
                }
            }
        }

        private static function isOutside(state:Object, flight:Object):Boolean {
            return flight.y > int(state.height) ||
                flight.y < -1.2 * int(state.height) ||
                flight.x < -int(state.width) ||
                flight.x > 2 * int(state.width);
        }

        /**
         * One bounded work pump; returns after <= SUBSTEPS_PER_PUMP substeps.
         * Original GenericPhysicModel: int(max(|dx|,|dy|)) substeps using
         * untruncated denominator, terrain before unit, force after movement.
         */
        private static function advance(job:Object, flight:Object):void {
            var work:int = 0;
            while (!flight.finished && work < SUBSTEPS_PER_PUMP) {
                if (flight.substep < 0) {
                    if (flight.tick >= MAX_TICKS || isOutside(job.state, flight)) {
                        flight.finished = true;
                        flight.unknown = true;
                        break;
                    }
                    var longest:Number = Math.max(Math.abs(flight.dx), Math.abs(flight.dy));
                    flight.count = int(longest);
                    flight.sx = longest > 0 ? flight.dx / longest : 0;
                    flight.sy = longest > 0 ? flight.dy / longest : 0;
                    flight.substep = 0;
                }
                if (flight.substep < flight.count) {
                    flight.px = precision(flight.px + flight.sx);
                    flight.py = precision(flight.py + flight.sy);
                    flight.x = Math.floor(flight.px);
                    flight.y = Math.floor(flight.py);
                    if (isOutside(job.state, flight)) {
                        flight.unknown = true;
                        flight.finished = true;
                        break;
                    }
                    contact(job, flight);
                    flight.substep++;
                    work++;
                    if (flight.finished) break;
                } else {
                    // The game applies forces after all movement substeps.
                    if (Math.abs(Number(job.state.wind_ax)) > 0.000001)
                        flight.dx = precision(flight.dx + Number(job.state.wind_ax));
                    if (Math.abs(Number(job.state.gravity)) > 0.000001)
                        flight.dy = precision(flight.dy + Number(job.state.gravity));
                    flight.tick++;
                    flight.substep = -1;
                    if (flight.path.length < MAX_TICKS + 2)
                        flight.path.push([flight.x, flight.y]);
                    // Zero-speed ticks still take no substep work, but
                    // eventually terminate at MAX_TICKS.
                }
            }
            if (flight.finished && flight.impact != null &&
                flight.path.length < MAX_TICKS + 2)
                flight.path.push(flight.impact);
        }

        private static function estimateDamage(job:Object, flight:Object):Number {
            if (flight.impact == null) return 0;
            var target:Object = job.target;
            var damage:Number = Number(job.state.damage);
            var radius:Number = Number(job.state.damage_radius);
            if (!finite(damage) || !finite(radius) || radius <= 0) return 0;
            if (flight.victim === String(target.id)) return Math.min(damage, Number(target.hp));
            var y:Number = Number(target.y);
            if (flight.impact[1] > y + 18) y += 18;
            else if (flight.impact[1] < y - 18) y -= 18;
            var dx:Number = int(Math.abs(flight.impact[0] - Number(target.x)));
            var dy:Number = int(Math.abs(flight.impact[1] - y));
            return Math.min(Number(target.hp),
                Math.max(0, damage * (1 - (dx * dx + dy * dy) / (radius * radius))));
        }

        private static function finishCandidate(job:Object, flight:Object):void {
            job.checked++;
            if (flight.unknown) job.unknown++;
            var damage:Number = estimateDamage(job, flight);
            if (flight.impact != null) {
                // ALL known main-projectile impacts, including zero direct HP:
                // a distant crater/shard can still cause target drowning.
                // Never prune full-shot candidates using nominal damage.
                job.hits.push({candidate:flight.candidate,
                    impact:[flight.impact[0], flight.impact[1]],
                    velocity:[flight.dx, flight.dy],
                    victim:flight.victim, main_damage:damage});
            }
            // Comparison covers main-shell nominal damage only, before
            // armor, shards, blast knockback, falling or drowning.
            var rank:Number = damage;
            // The best MAIN preview may have zero direct HP. Preserve
            // any known impact so the full ten-shard search can still run.
            if (flight.impact != null && (job.best == null ||
                rank > Number(job.best_rank) + 0.0000001 ||
                (Math.abs(rank - Number(job.best_rank)) < 0.0000001 &&
                 Math.abs(int(flight.candidate.taps)) <
                 Math.abs(int(job.best.candidate.taps))))) {
                job.best_rank = rank;
                job.best = flight;
            }
        }

        public static function pump(job:Object, milliseconds:int = 4):Object {
            if (job == null || job.status != "running") return job;
            var started:int = getTimer();
            var budget:int = Math.max(1, Math.min(8, milliseconds));
            try {
                while (getTimer() - started < budget) {
                    if (job.next >= job.queue.length) {
                        job.complete = true;
                        job.status = "complete";
                        return job;
                    }
                    if (job.active == null)
                        job.active = beginFlight(job, job.queue[job.next]);
                    advance(job, job.active);
                    if (job.active.finished) {
                        finishCandidate(job, job.active);
                        job.active = null;
                        job.next++;
                    }
                }
            } catch (error:Error) {
                job.status = "unsupported";
                job.message = "Native preview failed closed: " + error;
                job.active = null;
            }
            return job;
        }

        /** Reconstruct only the selected shot's flight path on demand.
         * Keeping all 8K trajectories would consume excessive AIR memory. */
        public static function traceCandidate(state:Object, hit:Object):Array {
            if (state == null || hit == null || hit.candidate == null) return [];
            var flight:Object = beginFlight({state:state}, hit.candidate);
            var pumps:int = 0;
            while (!flight.finished && pumps++ < MAX_TICKS * 4)
                advance({state:state}, flight);
            return flight.finished && flight.impact != null ?
                flight.path : [];
        }

        public static function report(job:Object):Object {
            if (job == null || job.status != "complete")
                return {status:"unsupported", message:"Native search has not completed."};
            if (job.best == null)
                return {status:"unsupported", message:
                    "Native preview: no direct main-shell damage found. " +
                    "Indirect shard/drowning shots have NOT been evaluated.",
                    angles_checked:job.checked,
                    complete_angle_search:job.checked == job.queue.length &&
                        job.unknown == 0};
            var f:Object = job.best;
            return {status:"native_main_only", version:2,
                angle:Number(f.candidate.angle), charge:int(f.candidate.charge),
                power:Number(f.candidate.power),
                taps_up:Math.max(0,-int(f.candidate.taps)),
                taps_down:Math.max(0,int(f.candidate.taps)),
                target:String(job.target_id), impact:f.impact,
                impact_velocity:[f.dx,f.dy], impact_victim:f.victim,
                trajectory:f.path, fall_path:[],
                estimated_main_damage:Number(job.best_rank),
                angles_checked:int(job.checked),
                complete_angle_search:job.checked == job.queue.length &&
                    job.unknown == 0,
                native_battle_physics_verified:false,
                native_shards_verified:false,
                native_drowning_verified:false,
                game_rng_unchanged_by_solver:true,
                analysis_ms:getTimer() - int(job.start_time),
                message:"NATIVE MAIN-SHELL PREVIEW ONLY: direct explosion " +
                    "damage before armor ~" + Number(job.best_rank).toFixed(1) +
                    " HP. Does NOT predict shards, character falls or drowning. " +
                    "Do not treat as best full-shot trajectory."};
        }
    }
}
