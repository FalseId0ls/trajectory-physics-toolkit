package {
    import flash.utils.getTimer;

    /**
     * EXPERIMENTAL complete single GroundBreaker shot in isolated AIR data.
     *
     * Native bitmap clones + source-shaped projectile/shard/unit equations.
     * This still does NOT instantiate original AIR PhysicModel or Scene and
     * cannot claim parity with real event receivers, Unit rolling/crawling,
     * fire-time RNG, buffs or original damageShape. Diagnostic only.
     *
     * Input impact and its source flight velocity must have been determined
     * before this replay. No methods here call fire(), modify aim, or touch
     * original game unit physics. This is intentionally NOT the Aim scorer.
     */
    public final class FugasNativeShotReplay {
        private static const EPS:Number = 0.000001;
        private static const P:Number = 10000000.0;
        private static const SHARDS:int = 10;
        private static const MAX_FRAMES:int = 250;

        private static function precise(n:Number):Number {
            return Math.floor(n * P + 0.5) / P;
        }

        private static function valid(n:Number):Boolean {
            return !isNaN(n) && isFinite(n);
        }

        private static function tick(rng:Object):void {
            rng.counter = int(rng.counter + 1);
        }

        private static function random(rng:Object):Number {
            tick(rng);
            rng.seed = (Number(rng.seed) * 9301 + 49297) % 233280;
            return Number(rng.seed) / 233280;
        }

        private static function rangeNumber(rng:Object, low:Number, high:Number):Number {
            tick(rng);
            return low + (high - low + 1) * random(rng);
        }

        private static function rangeInt(rng:Object, low:int, high:int):int {
            tick(rng);
            return Math.floor(low + (high - low + 1) * random(rng));
        }

        private static function createUnits(state:Object):Array {
            var units:Array = [];
            for each (var w:Object in state.worms) {
                if (!valid(Number(w.x)) || !valid(Number(w.y)) ||
                    !valid(Number(w.hp)) || Number(w.hp) < 0 ||
                    Math.abs(Number(w.speed_x)) > EPS ||
                    Math.abs(Number(w.speed_y)) > EPS ||
                    w.physics_state_valid !== true ||
                    int(w.rolling) != 0 || int(w.crawling) != 0 ||
                    w.stable !== true || w.physics_stable !== true)
                    throw new Error("unit not fully stationary or physics state unknown");
                units.push({id:String(w.id), enemy:Boolean(w.enemy), hp:Number(w.hp),
                            px:precise(Number(w.x)), py:precise(Number(w.y)),
                            x:Math.floor(Number(w.x)), y:Math.floor(Number(w.y)),
                            dx:0.0, dy:0.0, state:"standing",
                            stats:w.damage_stats,
                            rollable:false, path:[[Math.floor(Number(w.x)),
                                                    Math.floor(Number(w.y))]]});
            }
            if (!units.length) throw new Error("missing unit state");
            return units;
        }

        private static function spawn(impact:Object, rng:Object):Array {
            var shards:Array = [];
            var a:Number = Math.atan2(Number(impact.vy), Number(impact.vx));
            for (var i:int = 0; i < SHARDS; i++) {
                var theta:Number = Math.PI + rangeNumber(
                    rng, a - Math.PI / 4, a + Math.PI / 4);
                var power:Number = rangeInt(rng, 9, 20);
                var x:int = int(int(impact.x) + Math.cos(theta) * 10);
                var y:int = int(int(impact.y) + Math.sin(theta) * 10);
                var angle:Number = precise(-Math.PI / 2 +
                                            theta * (i % 2 == 0 ? 1 : -1));
                shards.push({index:i, x:x, y:y, px:Number(x), py:Number(y),
                             dx:precise(Math.cos(angle) * power),
                             dy:precise(Math.sin(angle) * power),
                             fuse:40 + 6 * i, live:true});
            }
            return shards;
        }

        private static function adjustDamage(raw:Number, attack:Object,
                                             defend:Object):Object {
            var p:Number = raw, hpPower:Number = raw, verified:Boolean = true;
            var issues:Array = [];
            if (attack == null || defend == null ||
                attack.valid !== true || defend.valid !== true) {
                return {power:raw, hp_loss:Math.ceil(raw),
                        verified:false, reason:"missing character damage statistics"};
            }
            if (attack.offensive_buff_active === true) {
                if (attack.offensive_buff_mode == "percentage")
                    p += p * Number(attack.offensive_buff_value) / 100;
                else { verified = false; issues.push("offensive buff unresolved"); }
            } else if (attack.offensive_buff_capture_valid !== true) {
                verified = false; issues.push("offensive buff unknown");
            }
            var level:Number = Math.min(Number(attack.level),
                                        Number(attack.max_level));
            if (!(level > 0)) throw new Error("invalid attacker level");
            var limited:Number = Math.min(3 * level, Number(attack.attack));
            var over:Number = Math.max(0, Number(attack.attack) - limited);
            var coeff:Number = Math.floor((0.036 -
                0.012 * Math.log(0.13 * level)) * 100000 + 0.5) / 100000;
            p *= 1 + limited * coeff + over * 0.01;
            var armor:Number = Number(defend.armor);
            var penetration:Number = Number(attack.penetration_percent);
            if (armor > 0 && penetration > 0)
                armor = int(Math.max(0, armor -
                    Math.min(100, penetration) * armor / 100));
            p *= 1 - 0.05 * armor / (1 + 0.067 * Math.abs(armor));
            hpPower = p;
            if (defend.hp_dodge_mode === true) {
                if (defend.hp_dodge_multiplier == null) {
                    verified = false; issues.push("dodge multiplier unknown");
                } else {
                    hpPower *= Number(defend.hp_dodge_multiplier);
                }
            } else if (defend.hp_dodge_capture_valid !== true) {
                verified = false; issues.push("hp dodge unknown");
            }
            if (defend.physical_block_buff_active === true ||
                defend.physical_block_capture_valid !== true) {
                verified = false; issues.push("physical block unresolved");
            }
            if (!valid(p) || !valid(hpPower))
                throw new Error("nonfinite damage result");
            return {power:p, hp_loss:Math.ceil(hpPower),
                    verified:verified, reason:issues.join("; ")};
        }

        private static function falloff(cx:int, cy:int, unit:Object,
                                        radius:Number):Number {
            if (!(radius > 0)) return 0;
            var wy:int = int(unit.y);
            if (cy > wy + 18) wy += 18;
            else if (cy < wy - 18) wy -= 18;
            var dx:Number = int(Math.abs(int(unit.x) - cx));
            var dy:Number = int(Math.abs(wy - cy));
            if (dx <= radius && dy <= radius &&
                radius * radius - dx * dx - dy * dy > EPS)
                return 1 - (dx * dx + dy * dy) / (radius * radius);
            return 0;
        }

        private static function knockback(unit:Object, cx:int, cy:int,
                                          power:Number):void {
            var ix:int = int(unit.x - cx), iy:int = int(unit.y - cy);
            var angle:Number = precise(ix == 0 ? -Math.PI / 2 : Math.atan2(iy, ix));
            var push:Number = Math.max(2, power / 6);
            unit.dx = precise(Number(unit.dx) + Math.cos(angle) * push);
            unit.dy = precise(Number(unit.dy) + Math.sin(angle) * push);
            if (Number(unit.dy) > -2 + EPS) unit.dy = -2;
            if (Math.abs(Number(unit.dx)) < 0.2 + EPS)
                unit.dx = Number(unit.dx) < 0 ? -0.2 : 0.2;
            if (Math.sqrt(unit.dx * unit.dx + unit.dy * unit.dy) > 3)
                unit.rollable = true;
            if (unit.state == "standing" || unit.state == "rolling")
                unit.state = "falling";
        }

        private static function explode(replay:Object, cx:int, cy:int,
                                        radius:int, damage:Number,
                                        damageRadius:Number, victim:String,
                                        frame:int):void {
            FugasNativeWorld.carve(replay.world, cx, cy, radius);
            replay.explosions.push({frame:frame, x:cx, y:cy, radius:radius});
            for each (var w:Object in replay.units) {
                if (w.state == "drowned" || w.state == "dead" || w.state == "lost")
                    continue;
                var raw:Number = damage * falloff(cx, cy, w, damageRadius);
                if (victim != null && String(w.id) == victim) raw = damage;
                if (raw <= EPS) continue;
                var result:Object = adjustDamage(
                    raw, replay.attacker_stats, w.stats);
                replay.all_damage_verified =
                    replay.all_damage_verified && result.verified;
                w.hp -= Number(result.hp_loss);
                replay.damage_events.push({frame:frame, worm:String(w.id),
                    x:cx, y:cy, power:Number(result.power),
                    hp_loss:int(result.hp_loss), verified:Boolean(result.verified)});
                if (w.hp <= 0) w.state = "dead";
                else knockback(w, cx, cy, Number(result.power));
            }
        }

        private static function hitSides(world:Object, x:int, y:int):int {
            var hit:int = 0;
            for (var row:int = y - 2; row <= y + 2; row++) {
                if (FugasNativeWorld.solid(world, x - 2, row)) hit |= 1;
                if (FugasNativeWorld.solid(world, x + 2, row)) hit |= 4;
            }
            for (var col:int = x - 2; col <= x + 2; col++) {
                if (FugasNativeWorld.solid(world, col, y - 2)) hit |= 2;
                if (FugasNativeWorld.solid(world, col, y + 2)) hit |= 8;
            }
            return hit;
        }

        private static function stepShard(replay:Object, s:Object):void {
            if (!s.live) return;
            var world:Object = replay.world;
            if (s.x < -world.width || s.x > 2 * world.width ||
                s.y < -1.2 * world.height || s.y > world.height) {
                s.live = false;
                replay.incomplete = true;
                return;
            }
            var longest:Number = Math.max(Math.abs(s.dx), Math.abs(s.dy));
            var sx:Number = longest > 0 ? s.dx / longest : 0;
            var sy:Number = longest > 0 ? s.dy / longest : 0;
            for (var i:int = 0; i < int(longest); i++) {
                var oldx:int = s.x, oldy:int = s.y;
                s.px = precise(s.px + sx);
                s.py = precise(s.py + sy);
                s.x = Math.floor(s.px);
                s.y = Math.floor(s.py);
                if (s.x < -world.width || s.x > 2 * world.width ||
                    s.y < -1.2 * world.height || s.y > world.height) {
                    replay.incomplete = true;
                    s.live = false;
                    return;
                }
                var mask:int = hitSides(world, s.x, s.y);
                if (!mask) continue;
                if (Math.abs(s.dx) < EPS) s.dx = 0;
                if (Math.abs(s.dy) < EPS) s.dy = 0;
                var speed:Number = Math.sqrt(s.dx * s.dx + s.dy * s.dy);
                if (!(Math.abs(s.dx) < 0.2 && speed < 3 && (mask & 8) != 0)) {
                    var xsign:int = int((mask & 1) != 0) - int((mask & 4) != 0);
                    var ysign:int = int((mask & 2) != 0) - int((mask & 8) != 0);
                    if (xsign) s.dx = Math.abs(s.dx) * xsign;
                    if (ysign) s.dy = Math.abs(s.dy) * ysign;
                    s.dx = precise(s.dx * 0.5);
                    s.dy = precise(s.dy * 0.5);
                } else {
                    s.dx = 0;
                    s.dy = 0;
                }
                s.x = oldx; s.y = oldy;
                s.px = Number(oldx); s.py = Number(oldy);
                break;
            }
            s.dy = precise(s.dy + replay.gravity);
        }

        private static function foot(world:Object, x:int, y:int, up:Boolean):Boolean {
            var row:int = y + (up ? -14 : 14);
            var step:int = up ? -1 : 1;
            for (var d:int = -4; d <= 4; d++) {
                if (FugasNativeWorld.solid(world, x - d, row)) return true;
                if (d == 0) step = -step;
                row += step;
            }
            return false;
        }

        private static function side(world:Object, x:int, y:int, left:Boolean):Boolean {
            var direction:int = left ? -1 : 1;
            for (var off:int = -18; off <= 18; off++) {
                var col:int = x + direction * Math.min(4, 18 - Math.abs(off));
                if (FugasNativeWorld.solid(world, col, y + off)) return true;
            }
            return false;
        }

        private static function diamond(world:Object, x:int, y:int):Boolean {
            for (var dx:int = -4; dx <= 4; dx++) {
                for (var row:int = y - 18 + Math.abs(dx);
                     row < y + 19 - Math.abs(dx); row++) {
                    if (FugasNativeWorld.solid(world, x + dx, row)) return true;
                }
            }
            return false;
        }

        private static function collideUnit(world:Object, w:Object, oldx:int,
                                            oldy:int):void {
            if (Math.abs(w.dx) < 0.001) w.dx = 0;
            if (Math.abs(w.dy) < 0.001) w.dy = 0;
            if (w.dy > 0 && diamond(world, w.x, w.y + 1)) {
                if (Math.abs(w.dx / w.dy) < 0.1 ||
                    Math.sqrt(w.dx * w.dx + w.dy * w.dy) < 4) {
                    var pop:int = 0;
                    for (var i:int = 1; i <= 10; i++) {
                        if (!diamond(world, w.x, w.y - i)) {
                            pop = i;
                            break;
                        }
                    }
                    if (pop > 0 && pop < 10) {
                        w.y -= pop; w.px = Number(w.x); w.py = Number(w.y);
                        w.dx = w.dy = 0;
                        w.state = "standing";
                        return;
                    }
                }
            } else {
                w.dy = precise(w.dy * -0.5);
            }
            w.x = oldx;
            if (!foot(world, oldx, oldy + 1, false)) {
                w.y = oldy + 1;
                w.state = "falling";
            } else {
                w.y = oldy;
                w.dx = w.dy = 0;
                w.state = "standing";
            }
            w.px = Number(w.x);
            w.py = Number(w.y);
            w.dx = precise(w.dx * -0.3);
            if (Math.abs(w.dx) < 0.001) w.dx = 0;
            if (Math.abs(w.dy) < 0.001) w.dy = 0;
        }

        private static function stepUnit(replay:Object, w:Object):void {
            if (w.state != "falling") return;
            var world:Object = replay.world;
            var longest:Number = Math.max(Math.abs(w.dx), Math.abs(w.dy));
            var sx:Number = longest > 0 ? w.dx / longest : 0;
            var sy:Number = longest > 0 ? w.dy / longest : 0;
            for (var i:int = 0; i < int(longest); i++) {
                var oldx:int = w.x, oldy:int = w.y;
                w.px = precise(w.px + sx);
                w.py = precise(w.py + sy);
                w.x = Math.floor(w.px);
                w.y = Math.floor(w.py);
                if (w.y > world.water_y) {
                    w.state = "drowned";
                    break;
                }
                if (w.x < -world.width || w.x > 2 * world.width ||
                    w.y < -1.2 * world.height) {
                    w.state = "lost";
                    replay.incomplete = true;
                    break;
                }
                var dxstep:int = w.x - oldx;
                var dystep:int = w.y - oldy;
                if ((dystep != 0 && foot(world, w.x, w.y, dystep < 0)) ||
                    (dxstep != 0 && side(world, w.x, w.y, dxstep < 0))) {
                    collideUnit(world, w, oldx, oldy);
                    break;
                }
                if (w.path.length < 1024 &&
                    (w.path.length == 0 || w.path[w.path.length - 1][0] != w.x ||
                     w.path[w.path.length - 1][1] != w.y))
                    w.path.push([w.x,w.y]);
            }
            if (w.state == "falling") w.dy = precise(w.dy + replay.gravity);
            if (w.path.length < 1024 &&
                (w.path[w.path.length - 1][0] != w.x ||
                 w.path[w.path.length - 1][1] != w.y))
                w.path.push([w.x,w.y]);
        }

        private static function sceneFrame(replay:Object, frame:int):Boolean {
            var alive:Boolean = false;
            for each (var s:Object in replay.shards) {
                if (!s.live) continue;
                alive = true;
                s.fuse = int(s.fuse) - 1;
                if (s.fuse <= 0) {
                    // Original onFrame: inflictDamage before disposal.
                    explode(replay, int(s.x), int(s.y), 55, 10, 75, null, frame);
                    s.live = false;
                }
            }
            return alive;
        }

        /**
         * Start one shot without touching live actors, game RNG or shot
         * callbacks. World bitmap clones remain private until finish/cancel.
         * Original AIR physics + Scene listener parity remains UNVERIFIED.
         */
        public static function begin(state:Object, originalTiles:Array,
                                     impact:Object, targetId:String,
                                     rngState:Object, trace:Boolean = false):Object {
            var started:int = getTimer();
            var world:Object = null;
            try {
                if (state == null || state.weapon != "GroundBreaker" ||
                    impact == null || rngState == null ||
                    !valid(Number(rngState.seed)) ||
                    !valid(Number(impact.x)) || !valid(Number(impact.y)) ||
                    !valid(Number(impact.vx)) || !valid(Number(impact.vy)))
                    throw new Error("missing GroundBreaker impact/RNG");
                if (state.scene == null ||
                    !state.scene.gameObjectProcessor.isSceneStable())
                    throw new Error("original game scene is not stable");
                var units:Array = createUnits(state);
                var target:Object = null;
                for each (var u:Object in units) {
                    if (u.id == targetId && u.enemy && u.hp > 0) {
                        target = u; break;
                    }
                }
                if (target == null) throw new Error("target not found");
                world = FugasNativeWorld.create(originalTiles, state.scene,
                    int(state.width), int(state.height), Number(state.water_y));
                var rng:Object = {seed:Number(rngState.seed),
                                  counter:int(rngState.counter)};
                var originalCounter:int = rng.counter;
                var shards:Array = spawn(impact, rng);
                if (int(rng.counter - originalCounter) != SHARDS * 4)
                    throw new Error("shard RNG must advance exactly 40 ticks");
                var launches:Array = [];
                for each (var s:Object in shards)
                    launches.push({index:s.index,x:s.x,y:s.y,
                                   vx:s.dx,vy:s.dy,fuse:s.fuse});
                var job:Object = {
                    status:"running", world:world, units:units,
                    target:target, target_id:targetId, rng:rng,
                    source_counter:originalCounter,
                    shards:shards, shard_spawns:launches, state:state,
                    attacker_stats:state.shooter.damage_stats,
                    gravity:Number(state.gravity), frame:0, trace:trace,
                    incomplete:false, all_damage_verified:true,
                    damage_events:[], explosions:[], frames:[],
                    started_ms:started, result:null
                };
                // Source order: spawn shards, main blast, Scene.FRAME tick.
                explode(job, int(impact.x), int(impact.y),
                        int(state.explosion_radius), Number(state.damage),
                        Number(state.damage_radius),
                        impact.victim == null ? null : String(impact.victim), -1);
                sceneFrame(job,-1);
                return job;
            } catch (error:Error) {
                if (world != null) FugasNativeWorld.close(world);
                return {status:"unsupported", result:{
                    status:"unsupported", message:"Native shot init: " + error,
                    native_game_physics_verified:false,
                    native_original_raster_verified:false,
                    fire_time_rng_verified:false}};
            }
            return {status:"unsupported", result:{
                status:"unsupported", message:"Native shot init incomplete."}};
        }

        /** Run at most the requested number of simulated Scene frames. */
        public static function pump(job:Object, frameBudget:int = 1):Object {
            if (job == null || job.status != "running") return job;
            var steps:int = Math.max(1, Math.min(32, frameBudget));
            try {
                for (var n:int=0; n<steps; n++) {
                    if (int(job.frame) >= MAX_FRAMES) {
                        job.incomplete = true;
                        finish(job);
                        break;
                    }
                    var tickNumber:int = int(job.frame);
                    // GameObjectProcessor source order: units, then shards,
                    // then synchronous SceneEvent.FRAME callbacks.
                    for each (var u:Object in job.units) stepUnit(job, u);
                    for each (var s:Object in job.shards) stepShard(job, s);
                    var stillLive:Boolean = sceneFrame(job, tickNumber);
                    if (job.trace) {
                        var positions:Array = [];
                        for each (s in job.shards)
                            positions.push({index:s.index,x:s.x,y:s.y,
                                            vx:s.dx,vy:s.dy,live:s.live});
                        job.frames.push({frame:tickNumber,shards:positions,
                            target:[job.target.x,job.target.y,
                                    job.target.hp,job.target.state]});
                    }
                    job.frame = tickNumber + 1;
                    var moving:Boolean = false;
                    for each (u in job.units) {
                        if (u.state == "falling") { moving = true; break; }
                    }
                    if (!stillLive && !moving) {
                        finish(job);
                        break;
                    }
                }
                if (job.status == "running" && int(job.frame) >= MAX_FRAMES) {
                    job.incomplete = true;
                    finish(job);
                }
            } catch (error:Error) {
                abort(job, "Native shot frame failed: " + error);
            }
            return job;
        }

        private static function release(job:Object):Boolean {
            if (job.world == null) return false;
            var unchanged:Boolean = FugasNativeWorld.close(job.world);
            job.world = null;
            return unchanged;
        }

        private static function finish(job:Object):void {
            var allUnits:Array = [];
            var unverifiedUnitEvents:Boolean = false;
            var anyAllyDrowned:Boolean = false;
            for each (var u:Object in job.units) {
                if (u.rollable || u.state == "lost" || u.state == "falling" ||
                    u.state == "rolling" || u.state == "crawling")
                    unverifiedUnitEvents = true;
                if (!u.enemy && u.state == "drowned") anyAllyDrowned = true;
                allUnits.push({id:u.id,x:u.x,y:u.y,hp:u.hp,
                               vx:u.dx,vy:u.dy,state:u.state,enemy:u.enemy});
            }
            var target:Object = job.target;
            var result:Object = {
                status:"experimental_unverified_full_shot_model",
                native_air_sandbox:true,
                native_game_physics_verified:false,
                native_original_raster_verified:false,
                fire_time_rng_verified:false,
                damage_stats_verified:Boolean(job.all_damage_verified) &&
                    job.damage_events.length > 0,
                unit_motion_unverified:unverifiedUnitEvents,
                incomplete:Boolean(job.incomplete),
                target:String(job.target_id),
                target_drowned_model:target.state == "drowned",
                ally_drowned_model:anyAllyDrowned,
                target_final:{x:target.x,y:target.y,hp:target.hp,
                              state:target.state},
                final_units:allUnits,target_path:target.path,
                shard_spawns:job.shard_spawns,
                rng_after:{seed:job.rng.seed,counter:job.rng.counter},
                rng_counter_delta:int(job.rng.counter - job.source_counter),
                explosion_count:job.explosions.length,
                explosions:job.explosions,
                damage_events:job.damage_events,
                frames_simulated:int(job.frame),
                frames:job.trace ? job.frames : [],
                message:"Private AIR bitmap shot model; original game "+
                        "Physics/Scene parity NOT VERIFIED."
            };
            result.battle_not_mutated = release(job);
            if (!result.battle_not_mutated) {
                result.status = "unsupported";
                result.message = "Native terrain integrity changed during shot.";
            }
            result.elapsed_ms = getTimer() - int(job.started_ms);
            job.result = result;
            job.status = result.status == "unsupported" ? "unsupported" : "complete";
        }

        private static function abort(job:Object, reason:String):void {
            var unchanged:Boolean = release(job);
            job.status = "unsupported";
            job.result = {status:"unsupported",message:reason,
                battle_not_mutated:unchanged,
                native_game_physics_verified:false,
                native_original_raster_verified:false,
                fire_time_rng_verified:false};
        }

        /** Dispose private bitmaps promptly if the real battle changes. */
        public static function cancel(job:Object):void {
            if (job == null || job.status != "running") return;
            abort(job, "Native shot cancelled.");
        }

        /** Synchronous compatibility entry point for developer diagnostics. */
        public static function run(state:Object, originalTiles:Array,
                                   impact:Object, targetId:String,
                                   rngState:Object, trace:Boolean = false):Object {
            var job:Object = begin(state,originalTiles,impact,targetId,
                                   rngState,trace);
            while (job.status == "running") pump(job,16);
            return job.result is Object ? job.result :
                {status:"unsupported", message:"No native model result.",
                 native_game_physics_verified:false};
        }

    }
}
