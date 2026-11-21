package {
    import flash.events.Event;
    import flash.events.IOErrorEvent;
    import flash.events.ProgressEvent;
    import flash.events.SecurityErrorEvent;
    import flash.geom.Point;
    import flash.net.Socket;
    import flash.utils.ByteArray;
    import flash.utils.Dictionary;
    import flash.utils.Endian;
    import flash.utils.getDefinitionByName;
    import flash.utils.getQualifiedClassName;
    import flash.utils.getTimer;

    /** Button-triggered trajectory analysis. Never changes aim, charge or fires. */
    public final class FugasAimMod {
        private static const LIMIT:int = 16 * 1024 * 1024;
        private static const MAX_REPLY:int = 512 * 1024;
        // Hard-coded 15% radius of the 2800-pixel map.
        private static const TERRAIN_RADIUS:int = 420;
        private static const TIMEOUT:int = 15000;
        // ChargingCrosshair initializes at charge 1; GroundBreaker power is
        // uint(15 + 30 * charge / 20): one-tap=16, full charge=45.
        private static const GROUNDBREAKER_QUICK_TAP_CHARGE:int = 1;
        private static var initialized:Boolean;
        private static var singletons:Object;
        private static var force:Object;
        private static var socket:Socket;
        private static var requested:Boolean;
        private static var deadline:int;
        private static var replyLength:int = -1;
        private static var serial:uint;
        private static var capture:Object;
        private static var pending:Object;
        private static var shown:Object;
        private static var selectedTarget:String = "";
        private static var rngAtRequest:Object;
        // Experimental preview runs entirely inside AIR and never opens a socket.
        // This is source-shaped MAIN FLIGHT only, not native full shot physics.
        private static var nativePreviewRequested:Boolean = false;
        private static var nativeJob:Object;
        private static var nativeFullJob:Object;
        private static var nativeDisplay:Object;
        // Read-only real AIR target monitor persists after readState() is
        // invalidated by fire/turn transitions. No socket or game writes.
        private static var nativeObservation:Object;
        // Captured by a source-level hook in SceneGround.init BEFORE
        // repeatCall() pops its GeneratedTilesData.tileDataArray.
        // TileData.bitmapData is the ORIGINAL CPU bitmap GroundTile.hitTest
        // calls getPixel() on, not a screenshot or a reconstructed mask.
        private static var originalGroundLayer:Object;
        private static var originalGroundTileData:Array;
        private static var traceSocket:Socket;
        private static var tracePendingBytes:ByteArray;
        private static var traceReplyLength:int = -1;
        // Keys are real AIR physics model instances, not Python guesses.
        private static var watchedPhysics:Dictionary = new Dictionary(true);
        private static var watchedObjectIds:Dictionary = new Dictionary(true);
        private static var watchedDamageUnits:Dictionary = new Dictionary(true);
        // Source GameObject.getId() is NOT unique for Mortar Shards: all
        // five can report ID 0. This read-only weak-key dictionary labels
        // each REAL object instance across frames and damage events.
        private static var traceInstanceIds:Dictionary = new Dictionary(true);
        private static var tracePhysicsInstanceIds:Dictionary = new Dictionary(true);
        private static var nextTraceInstanceId:uint = 1;
        private static var unitDamageEventName:String = "";
        private static var terrainDamageEventName:String = "";
        private static var watchedTerrainScene:Object;

        public static function bootstrap():void {
            if (initialized) return;
            try {
                singletons = getDefinitionByName("ru.pragmatix.wormix.controller.Singletons");
                force = getDefinitionByName("ru.pragmatix.wormix.physics.Force");
                singletons.getFlashStage().addEventListener(Event.ENTER_FRAME, onFrame);
                FugasDiagnostics.setTargetPickerAction(openTargetPicker);
                FugasMapSync.bootstrap(singletons);
                initialized = true;
                FugasDiagnostics.mark("ü opponent list ready");
                FugasDiagnostics.setStatus("Press ü to choose an opponent; dodge counts refresh on reveal.");
            } catch (error:Error) { FugasDiagnostics.report(error); }
        }

        /**
         * Keyboard 5 explicitly opens the SAME enemy picker as Aim menu.
         * Unlike the one-enemy mouse shortcut, show the row even when
         * there is only one opponent so 6 can select it.
         * No game unit is activated or switched by any of these keys.
         */
        public static function openTargetPicker():void {
            requestAnalysis(true);
        }

        public static function requestAnalysis(alwaysShowTargets:Boolean = false):void {
            requestTargetSelection(alwaysShowTargets, false);
        }

        /**
         * First tap: main-flight search; second tap: full ten-shard search.
         * Tapping again while a full search is in progress CANCELS it.
         * After completion, another tap restarts with a fresh opponent.
         */
        public static function requestNativePreview():void {
            if (nativeObservation != null) {
                FugasDiagnostics.setStatus(
                    "Observing the real shot and target HP; no new " +
                    "prediction until this observation finishes.");
                return;
            }
            if (nativeFullJob != null) {
                FugasNativeShotSearch.cancel(nativeFullJob);
                nativeFullJob = null;
                if (nativeDisplay != null) nativeDisplay.modelReplayDone = false;
                FugasDiagnostics.setStatus(
                    "Native full-shot search cancelled. Tap again to restart.");
                return;
            }
            if (nativeDisplay != null && nativeDisplay.modelReplayDone !== true) {
                startNativeFullSearch();
                return;
            }
            nativeDisplay = null;
            requestTargetSelection(true, true);
        }

        /** Evaluate ALL known flight impacts, including zero direct damage.
         * No external socket, no live weapon launch or game RNG advance. */
        private static function startNativeFullSearch():void {
            if (nativeDisplay == null || nativeDisplay.hits == null) return;
            var live:Object = readState();
            if (live == null || live.scene !== nativeDisplay.state.scene ||
                live.unit !== nativeDisplay.state.unit ||
                live.key != nativeDisplay.state.key) {
                FugasDiagnostics.setStatus("Native snapshot stale; choose target again.");
                nativeDisplay = null;
                FugasDiagnostics.clearPaths();
                return;
            }
            var rng:Object = captureRngState();
            if (rng == null) {
                FugasDiagnostics.setStatus("Native search needs captured game RNG.");
                return;
            }
            var tiles:Array = rgbTileDescriptors();
            if (originalGroundTileData == null ||
                tiles.length != originalGroundTileData.length) {
                FugasDiagnostics.setStatus("Native search needs all original ground tiles.");
                return;
            }
            // A source RNG snapshot is not frozen until actual firing.
            nativeDisplay.modelRngState = {seed:Number(rng.seed),
                                           counter:int(rng.counter)};
            nativeFullJob = FugasNativeShotSearch.begin(
                live, tiles, nativeDisplay.hits,
                String(nativeDisplay.result.target), rng,
                int(nativeDisplay.mainTotal), int(nativeDisplay.mainUnknown));
            if (nativeFullJob.status != "running") {
                FugasDiagnostics.setStatus(String(nativeFullJob.message));
                nativeFullJob = null;
                return;
            }
            nativeDisplay.modelReplayDone = true;
            FugasDiagnostics.mark("Native all-shard model search started: " +
                nativeFullJob.hits.length + " known main impacts");
            FugasDiagnostics.setStatus("EXPERIMENTAL NATIVE FULL-SHOT SEARCH: " +
                nativeFullJob.hits.length + " candidates, ten shards each. " +
                "No Python; tap Native preview again to cancel.");
        }

        /**
         * Developer-only second-stage diagnostic. First use Native preview to
         * select a target and finish the main-flight scan, then tap it again.
         *
         * This is NOT an original PhysicModel clone or trusted shot scorer.
         * The active game, RNG, terrain and event queues are never advanced.
         */
        public static function runNativeGroundBreakerSingleShotDiagnostic():Object {
            var unsupported:Object = {status:"unsupported", message:
                "First complete a native main-shell preview."};
            if (nativeDisplay == null || nativeDisplay.result == null)
                return unsupported;
            var before:Object = readState();
            if (!before || before.scene !== nativeDisplay.state.scene ||
                before.unit !== nativeDisplay.state.unit ||
                before.key != nativeDisplay.state.key) {
                FugasDiagnostics.clearPaths();
                nativeDisplay = null;
                return {status:"unsupported", message:"Battle changed before native replay."};
            }
            var selected:Object = nativeDisplay.result;
            if (selected.impact == null || selected.impact_velocity == null)
                return {status:"unsupported", message:"Main projectile has no known impact."};
            var rng:Object = captureRngState();
            if (rng == null)
                return {status:"unsupported", message:"Native game RNG unavailable."};
            var impact:Object = {x:int(selected.impact[0]), y:int(selected.impact[1]),
                vx:Number(selected.impact_velocity[0]),
                vy:Number(selected.impact_velocity[1]),
                victim:selected.impact_victim};
            var tiles:Array = rgbTileDescriptors();
            if (originalGroundTileData == null ||
                tiles.length != originalGroundTileData.length)
                return {status:"unsupported", message:
                    "Original ground tiles missing: cannot create a complete sandbox."};
            var modeled:Object = FugasNativeShotReplay.run(
                before, tiles, impact, String(selected.target), rng);
            var after:Object = readState();
            var afterRng:Object = captureRngState();
            if (!after || after.scene !== before.scene || after.unit !== before.unit ||
                after.key != before.key ||
                afterRng == null || Number(afterRng.seed) != Number(rng.seed) ||
                int(afterRng.counter) != int(rng.counter)) {
                modeled.status = "unsupported";
                modeled.message = "Live state/RNG changed during native diagnostic.";
            }
            nativeDisplay.modelResult = modeled;
            if (modeled.status == "experimental_unverified_full_shot_model" &&
                modeled.target_path is Array)
                selected.fall_path = modeled.target_path;
            // The flight and target path are WORLD coordinates. Reuse the
            // bridge's world-to-native-stage projection (also after zoom/pan).
            renderNative();
            var updated:String = nativePreviewMessage(before, selected, modeled);
            nativeDisplay.lastMessage = updated;
            FugasDiagnostics.setStatus(updated);
            FugasDiagnostics.mark("Native one-shot model status " + modeled.status);
            return modeled;
        }

        /**
         * The real crosshair became inactive; a shot may have been fired.
         * Unlike readState(), this observer remains usable during real
         * physics/turn changes and can CONFIRM target survival.
         */
        private static function observeNativeShotTransition():void {
            var master:Object = null;
            try { master = singletons["_-t"].gameMaster; }
            catch (ignoredMaster:Error) {}
            var watch:Object = FugasNativeShotObserver.begin(
                nativeDisplay, master);
            FugasDiagnostics.clearPaths();
            nativeDisplay = null;
            if (watch == null) {
                FugasDiagnostics.setStatus(
                    "Native aim became inactive. Real shot observation " +
                    "unavailable; no drowning outcome has been validated.");
                return;
            }
            nativeObservation = watch;
            FugasDiagnostics.mark("Native model: real crosshair deactivated; " +
                "collecting actual target HP and position.");
            FugasDiagnostics.setStatus(
                "Real shot transition observed. Comparing target survival " +
                "with experimental native model. Do not assume drowning.");
        }

        private static function requestTargetSelection(
                alwaysShowTargets:Boolean, useNativePreview:Boolean):void {
            if (requested || pending || nativeJob != null ||
                nativeFullJob != null) {
                FugasDiagnostics.setStatus("Analysis already in progress.");
                return;
            }
            nativePreviewRequested = useNativePreview;
            nativeDisplay = null;
            try {
                // Discard the previous target before choosing a new one. The
                // selected target also defines the local terrain scan circle.
                selectedTarget = "";
                var state:Object = readState();
                if (!state) {
                    var unavailable:String = "Current weapon unsupported or turn not ready.";
                    try {
                        var master:Object = singletons["_-t"].gameMaster;
                        if (master != null && master.activeUnit != null &&
                            master.activeUnit.weapon != null)
                            unavailable = "Unsupported weapon or unstable turn: " +
                                getQualifiedClassName(master.activeUnit.weapon);
                    } catch (unavailableError:Error) {}
                    FugasDiagnostics.setStatus(unavailable);
                    return;
                }
                var livingEnemies:Array = [];
                for each (var enemy:Object in state.worms) {
                    if (enemy.enemy && Number(enemy.hp) > 0) livingEnemies.push(enemy);
                }
                if (livingEnemies.length == 0) {
                    FugasDiagnostics.hideTargets();
                    FugasDiagnostics.setStatus("No living enemy remains to analyze.");
                    return;
                }
                if (livingEnemies.length == 1 && !alwaysShowTargets) {
                    // Skip the second menu entirely when there is only one
                    // possible target. This also provides a reliable way to
                    // exercise the bridge even if an Android skin intercepts
                    // the menu's touch events.
                    var onlyEnemy:Object = livingEnemies[0];
                    FugasDiagnostics.hideTargets();
                    FugasDiagnostics.mark("auto-selecting only enemy: HP " +
                                          int(onlyEnemy.hp) + ", ID " + onlyEnemy.id);
                    onTargetSelected(String(onlyEnemy.id));
                    return;
                }
                // More than one opponent: display the HP selector, but use
                // stable IDs to handle equal-health enemies correctly.
                FugasDiagnostics.showTargets(livingEnemies, state.weapon_display, onTargetSelected);
                FugasDiagnostics.setStatus(
                    "Select enemy by 6-9 or touch. Dodge counts eligible game frames; " +
                    "same-frame hits can count only once. N/A = counter unavailable or gated.");
            } catch (error:Error) { fail(error); }
        }

        /** Developer-only read-only audit of original native physics classes.
         * Use AIR trace/logcat to inspect the resulting JSON. */
        public static function auditNativePhysicsBindings():Object {
            var result:Object = FugasNativePhysicsAudit.inspect(readState());
            trace("FUGAS NATIVE PHYSICS AUDIT " + JSON.stringify(result));
            FugasDiagnostics.mark("Native original-class inventory captured (no simulation).");
            return result;
        }

        private static function onTargetSelected(id:String):void {
            try {
                selectedTarget = id;
                var state:Object = readState();
                rngAtRequest = captureRngState();
                var found:Boolean = false;
                if (state) {
                    for each (var candidate:Object in state.worms) {
                        if (candidate.enemy && candidate.id == id && candidate.hp > 0) {
                            found = true;
                            break;
                        }
                    }
                }
                if (!found) {
                    FugasDiagnostics.setStatus("Target or battle changed. Press ü twice to refresh.");
                    return;
                }
                if (nativePreviewRequested) {
                    nativePreviewRequested = false;
                    stopWatchingPhysics();
                    capture = null; shown = null;
                    FugasDiagnostics.clearPaths();
                    nativeJob = FugasNativeFlightSearch.begin(state, selectedTarget);
                    if (nativeJob.status != "running") {
                        FugasDiagnostics.setStatus(String(nativeJob.message));
                        nativeJob = null;
                    } else {
                        FugasDiagnostics.mark("Native AIR main-shell preview began for target " + selectedTarget);
                        FugasDiagnostics.setStatus("NATIVE MAIN-SHELL ONLY: scanning legal angles and charges; no bridge.");
                    }
                    return;
                }
                requested = true;
                stopWatchingPhysics();
                capture = null; shown = null;
                FugasDiagnostics.clearPaths();
                FugasDiagnostics.mark("analysis requested: target " + id + " / " + state.weapon_display);
                if (!socket || !socket.connected) connect();
            } catch (error:Error) { fail(error); }
        }

        private static function connect():void {
            socket = new Socket();
            socket.endian = Endian.BIG_ENDIAN;
            socket.addEventListener(Event.CONNECT, onConnect);
            socket.addEventListener(Event.CLOSE, onError);
            socket.addEventListener(IOErrorEvent.IO_ERROR, onError);
            socket.addEventListener(SecurityErrorEvent.SECURITY_ERROR, onError);
            socket.addEventListener(ProgressEvent.SOCKET_DATA, onData);
            deadline = getTimer() + TIMEOUT;
            FugasDiagnostics.setStatus("Connecting to bridge at 127.0.0.1:51337...");
            socket.connect("127.0.0.1", 51337);
        }

        private static function onConnect(event:Event):void {
            FugasDiagnostics.mark("bridge connected");
        }

        private static function disconnect():void {
            if (socket) {
                socket.removeEventListener(Event.CONNECT, onConnect);
                socket.removeEventListener(Event.CLOSE, onError);
                socket.removeEventListener(ProgressEvent.SOCKET_DATA, onData);
                // Leave error listeners to consume any already queued failure.
                try { socket.close(); } catch (ignored:Error) {}
            }
            socket = null;
            requested = false; pending = null; capture = null; replyLength = -1;
        }

        private static function fail(error:*):void {
            disconnect();
            shown = null;
            FugasDiagnostics.clearPaths();
            FugasDiagnostics.report(error);
        }

        private static function onError(event:Event):void {
            if (event.currentTarget !== socket) return;
            fail("Bridge unavailable. Run bridge.py and adb reverse, then tap again. " + event);
        }

        /** Source RPG attributes used by §_-Z1C§.adjustDamage. */
        private static function describeDamageStats(unit:Object):Object {
            var s:Object = {valid:false, offensive_buff_capture_valid:false,
                            hp_dodge_capture_valid:false,
                            physical_block_capture_valid:false};
            try {
                s.level = int(unit.record.getLevel());
                s.attack = int(unit.attributes.attack.value);
                s.armor = int(unit.attributes.armor.value);
                // AlchemistFlask places debuff._-l8; its _-G1R swaps
                // attack.getBase() with armor.getBase() only. Save both
                // sources independently from hats/artifact modifiers.
                s.attack_base = int(unit.attributes.attack.getBase());
                s.armor_base = int(unit.attributes.armor.getBase());
                var levels:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.settings::_-AO");
                s.max_level = int(levels.getMaxLevel());
                var types:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.model.bonus::_-ot");
                s.penetration_percent = int(
                    unit.bonuses.getStatValue(types.PENETRATION, 100));
                s.valid = s.level > 0 && s.max_level > 0;
            } catch (e:Error) { s.error = String(e); }
            // §_-O1Z§ may modify the blast power BEFORE attack and armor.
            try {
                var offenseType:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.objects.buffs.buff::_-O1Z");
                var offense:Object = unit.buffs.getBuff(offenseType.NAME);
                s.offensive_buff_active = offense != null && Boolean(offense["_-hO"]);
                if (s.offensive_buff_active) {
                    s.offensive_buff_mode = "percentage";
                    s.offensive_buff_value = Number(offense.getValue());
                }
                s.offensive_buff_capture_valid = true;
            } catch (e1:Error) { s.offensive_buff_error = String(e1); }
            try {
                s.hp_dodge_mode = Boolean(unit.attributes.hp.dodgeMode);
                if (s.hp_dodge_mode) {
                    var dodgeType:Object = getDefinitionByName(
                        "ru.pragmatix.wormix.objects.buffs.buff::_-814");
                    s.hp_dodge_multiplier = Number(dodgeType["_-N1M"]);
                }
                s.hp_dodge_capture_valid = true;
            } catch (e2:Error) { s.hp_dodge_error = String(e2); }
            try {
                var shieldType:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.model.bonus.buff::_-81Q");
                var shield:Object = unit.buffs.getBuff(shieldType.NAME);
                s.physical_block_buff_active = shield != null;
                if (shield != null)
                    s.physical_block_value = Number(shield.getValue());
                s.physical_block_capture_valid = true;
            } catch (e3:Error) { s.physical_block_error = String(e3); }
            // Elemental AIR damage uses separate bonus/defense channels;
            // unlike PHYSICAL it does NOT apply attack level or armor.
            // getStatValue(..., 100) uses the same source defense cap as
            // weapons.damage::_-Z1C.adjustDamage, not a default 100% resist.
            try {
                var elementalTypes:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.model.bonus::_-ot");
                s.fire_bonus = Number(unit.bonuses.getStatValue(
                    elementalTypes["_-X1T"]));
                s.fire_resistance = Number(unit.bonuses.getStatValue(
                    elementalTypes["_-L1O"], 100));
                s.shock_bonus = Number(unit.bonuses.getStatValue(
                    elementalTypes["_-K11"]));
                s.shock_resistance = Number(unit.bonuses.getStatValue(
                    elementalTypes["_-X1H"], 100));
                s.frost_bonus = Number(unit.bonuses.getStatValue(
                    elementalTypes.FROST_DAMAGE));
                s.frost_resistance = Number(unit.bonuses.getStatValue(
                    elementalTypes["_-L17"], 100));
            } catch (elementError:Error) {
                s.elemental_capture_error = String(elementError);
            }
            return s;
        }

        /**
         * Read-only Dodge buff snapshot. The original game's private
         * dodgeCounter slot is exposed by the matching v36 SWF patcher as
         * a public QName on the SAME existing slot. This never invokes the
         * dodge check, consumes RNG, or changes any counter.
         *
         * The original -814._-314 check accepts no more than one activation
         * opportunity per scene frame and triggers on counter > 100, NOT >=.
         * If the sealed private slot is still inaccessible or the state is
         * gated, do not invent a count.
         */
        private static function readDodgeHitsRemaining(unit:Object):Object {
            var out:Object = {hits:null, reason:"N/A"};
            try {
                if (unit == null || unit.buffs == null || !Boolean(unit.canDodge) ||
                    Boolean(unit.attributes.hp.dodgeMode))
                    return out;
                var buff:Object = unit.buffs.getBuff("DODGE");
                var cat:Boolean = false;
                if (buff == null) {
                    buff = unit.buffs.getBuff("CAT_DODGE");
                    cat = buff != null;
                }
                if (buff == null) return out;
                // A pre-v36 SWF deliberately raises #1069 here because the
                // counter is private. Preserve N/A on those clients.
                var current:Number = Number(buff["dodgeCounter"]);
                var increment:Number = Number(buff.getValue());
                if (!isFinite(current) || !isFinite(increment) ||
                    current < 0 || current >= 100 ||
                    increment <= 0 || increment > 100)
                    return out;
                if (cat) {
                    // Cat race -FY._-314 only counts attempts below
                    // max(30 HP, thresholdPercent * maximum HP).
                    // _-H1C is exposed read-only by the patcher too.
                    var threshold:Number = Number(buff["_-H1C"]);
                    var maxHP:Number = Number(unit.attributes.hp.getMaxHp());
                    if (!isFinite(threshold) || threshold < 0 ||
                        threshold > 100 || !isFinite(maxHP) || maxHP <= 0 ||
                        Number(unit.hp) >= Math.max(30, threshold * maxHP / 100))
                        return out;
                }
                var hits:Number = Math.floor((100 - current) / increment) + 1;
                if (!isFinite(hits) || hits < 1 || hits > 10001) return out;
                out.hits = int(hits);
                out.reason = "read from live Dodge counter";
            } catch (unavailable:Error) {
                out.reason = "private counter inaccessible: " + String(unavailable);
            }
            return out;
        }

        // Siege Destroyer (Mortar upgrade ID 304) damage, explosion radii,
        // clever-shard count/power and additional-missile count are now
        // defined in Python directly from the original game config pcode.
        // The SWF supplies only the variant name and dynamic scene state.

        private static function describeUnit(unit:Object, enemy:Boolean):Object {
            var result:Object = {
                id:String(unit.getId()), x:Number(unit.x), y:Number(unit.y),
                width:Number(unit.width), height:Number(unit.height),
                hp:Number(unit.hp), speed_x:Number(unit.speedX),
                speed_y:Number(unit.speedY), enemy:enemy,
                stable:Boolean(unit.stable),
                damage_stats:describeDamageStats(unit),
                hits_before_dodge:null,
                physics_state_valid:false,
                water_protection:false
            };
            // Re-evaluate on every ü reveal, not from a cached snapshot.
            var dodgeEstimate:Object = readDodgeHitsRemaining(unit);
            result.hits_before_dodge = dodgeEstimate.hits;
            // Do not transmit private implementation details in the menu;
            // retain reason in the optional bridge snapshot for diagnostics.
            result.dodge_count_reason = dodgeEstimate.reason;
            // The actual UnitPhysicModel publicly exposes rolling,
            // crawling and rollable. Zero speed alone does not mean
            // the unit is standing still: nextState() may crawl/roll
            // without having nonzero speedX or speedY.
            try {
                var model:Object = unit.getPhysicModel();
                if (model != null) {
                    result.rolling = int(model.rolling);
                    result.crawling = int(model.crawling);
                    result.rollable = Boolean(model.rollable);
                    result.physics_stable = Boolean(model.stable);
                    result.physics_state_valid = true;
                    // GenericPhysicModel.getSinkLevel returns waterline for
                    // ordinary sinkable units, scene bottom for nonsinkable
                    // races (demon included). This is game source itself.
                    result.sink_level = Number(model.getSinkLevel());
                    result.sinkable = Boolean(model.physParams.sinkable);
                }
            } catch (readError:Error) {
                result.physics_state_error = String(readError);
            }
            try {
                var freezeType:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.objects.buffs.debuff::_-W19");
                var slowType:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.objects.buffs.debuff::_-kM");
                result.frozen = Boolean(unit.buffs.hasBuff(freezeType.NAME));
                result.slowed = Boolean(unit.buffs.hasBuff(slowType.NAME));
            } catch (statusError:Error) {
                result.debuff_capture_error = String(statusError);
            }
            try {
                var waterType:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.objects.buffs.buff::_-m1C");
                result.water_protection =
                    Boolean(unit.buffs.hasBuff(waterType.NAME));
                var bonuses:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.model.bonus::_-ot");
                if (Number(unit.bonuses.getStatValue(
                        bonuses.WATER_PROTECTION)) > 0)
                    result.water_protection = true;
            } catch (breathError:Error) {
                result.water_protection_capture_error = String(breathError);
            }
            return result;
        }

        private static function readState():Object {
            var controller:Object = singletons["_-t"];
            if (!controller || !controller.gameMaster || !controller.scene) return null;
            var master:Object = controller.gameMaster;
            var scene:Object = controller.scene;
            if (!master.localTurn() || !scene.gameObjectProcessor.isSceneStable()) return null;
            var unit:Object = master.activeUnit;
            if (!unit || unit.disposed || !unit.stable || !unit.weapon) return null;
            var weapon:Object = unit.weapon;
            var className:String = getQualifiedClassName(weapon);
            var weaponName:String;
            var modeName:String = "drown";
            var displayName:String = "";
            var profiles:Array = [];
            var ammoName:String = "";
            var mortarVariant:String = "";
            var hitCount:int = 0;
            var armorReduction:int = 0;
            var sensoryUpgrade:Boolean = false;
            var laserBurning:Boolean = false;
            if (className == "ru.pragmatix.wormix.weapons::GroundBreaker") {
                weaponName = "GroundBreaker";
                displayName = "Fugas";
                profiles = [{charge:GROUNDBREAKER_QUICK_TAP_CHARGE,
                             power:Number(weapon["_-U1W"](GROUNDBREAKER_QUICK_TAP_CHARGE))},
                            {charge:20, power:Number(weapon["_-U1W"](20))}];
            } else if (className == "ru.pragmatix.wormix.weapons::Mortar") {
                weaponName = "Mortar";
                displayName = "Mortar";
                try {
                    // Only identify the equipped variant. The numeric
                    // parameters are fixed in siege_destroyer.py, extracted
                    // from WeaponsConfig + WeaponUpgradeConfig (ID 304).
                    if (Boolean(weapon.getProperty("cleverShards"))) {
                        displayName = "Siege Destroyer";
                        mortarVariant = "siege_destroyer";
                    }
                } catch (ignoredMortar:Error) {}
                modeName = "hit";
                profiles = [{charge:0, power:30}];
            } else if (className == "ru.pragmatix.wormix.weapons::Shotgun") {
                weaponName = "Shotgun";
                displayName = "Jackhammer";
                modeName = "hit";
                // Jackhammer shoots 2 times, 6 pellets each, each for 14.
                // quantityBullets describes ONE trigger, not the full turn.
                try {
                    hitCount = int(weapon.getPropertyProtIntSafe("quantityBullets"));
                } catch (shotgunError:Error) { hitCount = 0; }
                profiles = [{charge:0, power:1}];
            } else if (className == "ru.pragmatix.wormix.weapons::Kalash") {
                weaponName = "Kalash";
                displayName = "Assault Rifle";
                modeName = "hit";
                // Assault Rifle: 3 bullets per burst, 3 bursts per turn.
                // getPropertyProtIntSafe returns the equipped bullet profile;
                // the bullet itself uses armorReductionPc=30 for its own
                // temporary victim-armor reduction before damage events.
                try {
                    hitCount = int(weapon.getPropertyProtIntSafe("bullets"));
                    armorReduction = int(weapon.getPropertyProtIntSafe("armorReduction"));
                } catch (assaultError:Error) {
                    hitCount = 0;
                    armorReduction = 0;
                }
                profiles = [{charge:0, power:80}];
            } else if (className == "ru.pragmatix.wormix.weapons::ElectroGun") {
                weaponName = "ElectroGun";
                displayName = "Energy Rifle";
                modeName = "hit";
                hitCount = 1;
                profiles = [{charge:0, power:1}];
            } else if (className == "ru.pragmatix.wormix.weapons::LaserGun") {
                weaponName = "LaserGun";
                displayName = "Incinerator";
                modeName = "hit";
                try { laserBurning = Boolean(weapon.getPropertyProtBoolSafe("burning")); }
                catch (fireError:Error) { laserBurning = false; }
                // The original LaserGun static -d1 sets 32 beam-contact
                // frames unless the upgrade explicitly overrides bullets.
                hitCount = 32;
                try {
                    var laserBullets:int = int(weapon.getPropertyProtIntSafe("bullets"));
                    if (laserBullets > 0) hitCount = laserBullets;
                } catch (laserError:Error) {}
                profiles = [{charge:0, power:1}];
            } else if (className == "ru.pragmatix.wormix.weapons::SniperRifle") {
                weaponName = "SniperRifle";
                displayName = "Anti-tank rifle";
                modeName = "hit";
                hitCount = 1;
                try { armorReduction = int(weapon.getPropertyProtIntSafe("armorReduction")); }
                catch (sniperError:Error) { armorReduction = 0; }
                profiles = [{charge:0, power:1}];
            } else if (className == "ru.pragmatix.wormix.weapons::HomingBazooka") {
                weaponName = "HomingBazooka";
                displayName = "Infrared missile";
                modeName = "hit";
                hitCount = 1;
                profiles = [{charge:0, power:1}];
            } else if (className == "ru.pragmatix.wormix.weapons::MineWeapon") {
                weaponName = "MineWeapon";
                displayName = "Destruction mine";
                modeName = "hit";
                hitCount = 1;
                profiles = [{charge:0, power:1}];
            } else if (className == "ru.pragmatix.wormix.weapons::DrillGun" ||
                       className == "ru.pragmatix.wormix.weapons::Drill" ||
                       className == "ru.pragmatix.wormix.weapons::Auger") {
                weaponName = className.substring(className.lastIndexOf("::") + 2);
                displayName = "Drill rocket";
                modeName = "hit";
                hitCount = 1;
                profiles = [{charge:0, power:1}];
            } else if (className == "ru.pragmatix.wormix.weapons::ClusterGrenade") {
                weaponName = "ClusterGrenade";
                displayName = "Sensory grenade";
                modeName = "hit";
                hitCount = 1;
                try {
                    var clusterName:String = String(weapon.getProperty("ammoClass"));
                    sensoryUpgrade = clusterName.indexOf("Sensory") >= 0;
                } catch (clusterError:Error) {}
                profiles = [{charge:0, power:1}];
            } else if (className == "ru.pragmatix.wormix.weapons::FreezingBazooka") {
                weaponName = "FreezingBazooka";
                displayName = "Ice spike";
                modeName = "hit";
                hitCount = 1;
                profiles = [{charge:0, power:1}];
            } else if (className == "ru.pragmatix.wormix.weapons::BunkerBuster" ||
                       className == "ru.pragmatix.wormix.weapons::SuperBunkerBuster") {
                weaponName = className.substring(className.lastIndexOf("::") + 2);
                displayName = "Concussive bunker crusher";
                modeName = "hit";
                hitCount = 1;
                try { armorReduction = int(weapon.getPropertyProtIntSafe("armorReduction")); }
                catch (busterError:Error) { armorReduction = 0; }
                profiles = [{charge:0, power:1}];
            } else if (className == "ru.pragmatix.wormix.weapons::WatermelonBomb" ||
                       className == "ru.pragmatix.wormix.weapons::WatermelonBombExplodable") {
                weaponName = "WatermelonBomb";
                displayName = "Hellmelon";
                try { ammoName = String(weapon.getProperty("ammoClass")); }
                catch (ignore:Error) { ammoName = ""; }
                if (ammoName.indexOf("FoulWatermelon") < 0) {
                    FugasDiagnostics.setStatus("Choose Hellmelon (FoulWatermelon upgrade).");
                    return null;
                }
                profiles = [{charge:0, power:Number(weapon["_-U1W"](0))}];
            } else return null;
            var crosshair:Object = weapon.getCurrentCrosshair();
            // Damages-only targets are not aimed and some weapons (mines)
            // have no active charging crosshair. Never require one here.
            var damageOnly:Boolean = hitCount > 0;
            if (!damageOnly &&
                (!crosshair || !crosshair.isActive() || crosshair["_-q1G"]()))
                return null;
            var enemies:Object = master.getEnemies(unit);
            var worms:Array = [];
            for each (var other:Object in master.getAllUnits()) {
                if (other && !other.disposed) worms.push(describeUnit(other, enemies.indexOf(other) >= 0));
            }
            var ammo:Object = weapon.getPrimaryAmmo();
            var riseNext:int = 0;
            var riseVerified:Boolean = false;
            try {
                // Source game.settings._-Mf.PVP = (20 pixels, turn 7, -1).
                // _-aF uses currentTurn >= water._-t18 before calling
                // Scene.increaseWaterHeight(water._-91n). Scene shifts
                // ground AND all worms, not the water's absolute y.
                var rules:Object = master.getSettings();
                var waterRules:Object = rules.water;
                var mapRecord:Object = scene.getMapRecord();
                var upcomingTurn:int = int(master.getTurnNumber()) + 1;
                var startTurn:int = int(waterRules["_-t18"]);
                var endTurn:int = int(waterRules["_-uE"]);
                var perTurn:int = int(waterRules["_-91n"]);
                riseVerified = true;
                if (mapRecord != null && Boolean(mapRecord["_-f1M"]) &&
                    startTurn >= 0 && perTurn > 0 &&
                    upcomingTurn >= startTurn &&
                    (endTurn < 0 || upcomingTurn < endTurn))
                    riseNext = perTurn;
            } catch (waterScheduleError:Error) {
                FugasDiagnostics.mark("PvP water schedule unknown: " + waterScheduleError);
            }
            var state:Object = {scene:scene, unit:unit, width:int(scene.sceneW), height:int(scene.sceneH),
                water_y:Number(scene.getWaterLevel()), turn:int(master.getTurnNumber()),
                shooter:describeUnit(unit, false), worms:worms, direction:int(unit.direction),
                current_angle:damageOnly ? 0 : Number(crosshair.getAngle()),
                angle_step:damageOnly ? Math.PI/180 : Number(crosshair.getAngleDelta()),
                gravity:Number(force.GRAVITY.ay), wind_power:int(force.getWindPower()), wind_ax:Number(force.WIND.ax),
                weapon:weaponName, weapon_display:displayName,
                mortar_variant:mortarVariant,
                weapon_hit_count:hitCount,
                water_rise_next_turn_px:riseVerified ? riseNext : null,
                weapon_armor_reduction:armorReduction,
                sensory_upgrade:sensoryUpgrade,
                laser_burning:laserBurning,
                mode:modeName, ammo_name:ammoName,
                shot_profiles:profiles, charge:int(profiles[0].charge), power:Number(profiles[0].power),
                damage:Number(ammo.damage.value), damage_radius:Number(ammo.damageRadius.value),
                explosion_radius:Number(ammo.explosionRadius.value)};
             if (state.width <= 0 || state.height <= 0 || Number(state.width) * state.height > LIMIT ||
                !isFinite(state.current_angle) || !isFinite(state.angle_step) || state.angle_step <= 0 ||
                (state.direction != 1 && state.direction != -1) ||
                !isFinite(state.power) || state.power <= 0) return null;
            // Before opening the menu, use the nearest enemy. Once chosen,
            // only the selected enemy defines the 420px scan circle.
            var nearest:Object = null;
            var nearestDist:Number = Number.POSITIVE_INFINITY;
            for each (var subject:Object in worms) {
                if (!subject.enemy || subject.hp <= 0) continue;
                var distance:Number = Math.pow(subject.x - unit.x, 2) +
                                      Math.pow(subject.y - unit.y, 2);
                if (selectedTarget != "" && subject.id == selectedTarget) {
                    nearest = subject; break;
                }
                if (distance < nearestDist) { nearest = subject; nearestDist = distance; }
            }
            if (!nearest) return null;
            var left:int = Math.max(0, int(nearest.x) - TERRAIN_RADIUS) & ~7;
            var right:int = Math.min(state.width - 1, (int(nearest.x) + TERRAIN_RADIUS) | 7);
            var top:int = Math.max(0, int(nearest.y) - TERRAIN_RADIUS);
            var bottom:int = Math.min(state.height - 1, int(nearest.y) + TERRAIN_RADIUS);
            // Same 420px target-centered circular capture for Siege
            // Destroyer as for Ground Breaker. An unobserved projectile
            // path MUST remain "unknown", never falsely treated as
            // empty space or zero damage in the Python solver.
            state.roi = {left:left, right:right, top:top, bottom:bottom,
                         cx:int(nearest.x), cy:int(nearest.y),
                         radius:TERRAIN_RADIUS};
            state.key = JSON.stringify([state.turn, state.width, state.height, state.water_y,
                state.shooter, worms, state.direction, state.weapon,
                state.weapon_display, state.mode,
                state.shot_profiles, selectedTarget, state.angle_step,
                state.wind_power, state.gravity, state.wind_ax, state.damage,
                state.damage_radius, state.explosion_radius,
                state.mortar_variant, state.weapon_hit_count,
                state.weapon_armor_reduction, state.sensory_upgrade,
                state.laser_burning]);
            return state;
        }

        /**
         * Read-only hook for SceneGround.init(sceneTiles).
         * Clone the array before the original juggler progressively pops it;
         * keep references to the live mutable TileData bitmap objects.
         */
        public static function registerOriginalGroundTiles(layer:Object, tiles:Array):void {
            if (layer == null || tiles == null) return;
            originalGroundLayer = layer;
            originalGroundTileData = tiles.concat();
            FugasMapSync.registerGround(layer, tiles);
            FugasDiagnostics.mark("Original RGB ground tiles registered: " +
                                  originalGroundTileData.length);
        }

        private static function rgbTileDescriptors():Array {
            var result:Array = [];
            if (originalGroundTileData == null) return result;
            for each (var d:Object in originalGroundTileData) {
                try {
                    if (d == null || d.bitmapData == null) continue;
                    var bitmap:Object = d.bitmapData;
                    var tx:int = int(d.xWithOffset), ty:int = int(d.yWithOffset);
                    var tw:int = int(bitmap.width), th:int = int(bitmap.height);
                    if (tw > 0 && th > 0 && tw < 4096 && th < 4096) {
                        result.push({tile:d, bitmap:bitmap, x:tx, y:ty,
                                     width:tw, height:th});
                    }
                } catch (ignoredTile:Error) {}
            }
            return result;
        }

        /**
         * Explicit developer-only experiment: replay recorded crater events on
         * cloned ORIGINAL terrain bitmaps. Does NOT fire or step game physics.
         * Probe schema: {x:int, y:int, expected_solid:Boolean}.
         * This entry point is deliberately not connected to the Aim button.
         */
        public static function runNativeGroundBreakerTerrainProbe(
                recordedExplosions:Array, groundPixelProbes:Array):Object {
            if (originalGroundTileData == null)
                return {status:"unsupported", reason:"ground tile hook not initialized"};
            return FugasNativeTerrainProbe.replay(
                rgbTileDescriptors(), recordedExplosions, groundPixelProbes);
        }

        private static function originalRgbAt(c:Object, x:int, y:int):uint {
            var current:Object = c.rgbCurrentTile;
            if (current == null || x < current.x || x >= current.x + current.width ||
                y < current.y || y >= current.y + current.height) {
                current = null;
                for each (var tile:Object in c.rgbTiles) {
                    if (x >= tile.x && x < tile.x + tile.width &&
                        y >= tile.y && y < tile.y + tile.height) {
                        current = tile;
                        break;
                    }
                }
                c.rgbCurrentTile = current;
            }
            if (current == null) return 0;
            return uint(current.bitmap.getPixel(x - current.x, y - current.y)) & 0xFFFFFF;
        }

        private static function encode(bytes:ByteArray):String {
            const alphabet:String = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
            var parts:Array = [];
            bytes.compress(); bytes.position = 0;
            while (bytes.bytesAvailable) {
                var left:int = bytes.bytesAvailable;
                var a:int = bytes.readUnsignedByte();
                var b:int = left > 1 ? bytes.readUnsignedByte() : 0;
                var c:int = left > 2 ? bytes.readUnsignedByte() : 0;
                parts.push(alphabet.charAt(a >> 2) + alphabet.charAt(((a & 3) << 4) | (b >> 4)) +
                    (left > 1 ? alphabet.charAt(((b & 15) << 2) | (c >> 6)) : "=") +
                    (left > 2 ? alphabet.charAt(c & 63) : "="));
            }
            return parts.join("");
        }

        private static function scan(state:Object):Boolean {
            if (!capture || capture.scene !== state.scene || capture.key != state.key) {
                var roi:Object = state.roi;
                var stride:int = (state.width + 7) >> 3;
                var bytes:ByteArray = new ByteArray();
                var permanentBytes:ByteArray = new ByteArray();
                // Preallocate original full-sized bitsets as zero. The ROI
                // marks unscanned pixels UNKNOWN, never known-empty.
                bytes.length = stride * state.height;
                permanentBytes.length = stride * state.height;
                var rgbTiles:Array = rgbTileDescriptors();
                var rgbBytes:ByteArray = new ByteArray();
                var rgbWidth:int = roi.right - roi.left + 1;
                var rgbHeight:int = roi.bottom - roi.top + 1;
                if (rgbTiles.length > 0)
                    rgbBytes.length = rgbWidth * rgbHeight * 3;
                capture = {scene:state.scene, key:state.key, x:roi.left, y:roi.top,
                    left:roi.left, right:roi.right, top:roi.top, bottom:roi.bottom,
                    cx:roi.cx, cy:roi.cy, radius:roi.radius,
                    stride:stride, value:0, permanent:0,
                    bits:0, bytes:bytes, permanentBytes:permanentBytes,
                    rgbTiles:rgbTiles, rgbBytes:rgbBytes, rgbWidth:rgbWidth,
                    rgbHeight:rgbHeight, rgbCurrentTile:null,
                    rgbAvailable:rgbTiles.length > 0, rgbError:null,
                    rgbChecked:0, rgbDisagreements:0};
            }
            var began:int = getTimer();
            var count:int = 0;
            while (capture.y <= capture.bottom && count < 32768) {
                var relX:int = capture.x - capture.cx;
                var relY:int = capture.y - capture.cy;
                var inside:Boolean = relX * relX + relY * relY <=
                                     capture.radius * capture.radius;
                var solid:Boolean = inside &&
                    Boolean(state.scene.hitTestPoint(capture.x, capture.y));
                var permanent:Boolean = inside &&
                    Boolean(state.scene.hitTestPermanent(capture.x, capture.y));
                capture.value = (capture.value << 1) | (solid ? 1 : 0);
                capture.permanent = (capture.permanent << 1) | (permanent ? 1 : 0);
                if (capture.rgbAvailable && inside) {
                    try {
                        var rgb:uint = originalRgbAt(capture, capture.x, capture.y);
                        var pos:int = ((capture.y - capture.top) * capture.rgbWidth +
                                       capture.x - capture.left) * 3;
                        capture.rgbBytes.position = pos;
                        capture.rgbBytes.writeByte((rgb >> 16) & 255);
                        capture.rgbBytes.writeByte((rgb >> 8) & 255);
                        capture.rgbBytes.writeByte(rgb & 255);
                        capture.rgbChecked++;
                        // Scene.hitTestPoint = GroundTile.getPixel()!=0 OR
                        // Scene.hitTestPermanent, per the original pcode.
                        if (solid != (rgb != 0 || permanent))
                            capture.rgbDisagreements++;
                    } catch (rgbError:Error) {
                        capture.rgbAvailable = false;
                        capture.rgbError = String(rgbError);
                    }
                }
                capture.x++; capture.bits++; count++;
                if (capture.bits == 8 || capture.x > capture.right) {
                    // x begins on an eight-pixel boundary.
                    var byteOffset:int = capture.y * capture.stride + ((capture.x - 1) >> 3);
                    capture.bytes.position = byteOffset;
                    capture.bytes.writeByte(capture.value << (8 - capture.bits));
                    capture.permanentBytes.position = byteOffset;
                    capture.permanentBytes.writeByte(capture.permanent << (8 - capture.bits));
                    capture.bits = 0; capture.value = 0; capture.permanent = 0;
                }
                if (capture.x > capture.right) { capture.x = capture.left; capture.y++; }
                if ((count & 255) == 0 && getTimer() - began >= 4) break;
            }
            FugasDiagnostics.setStatus("Scanning " +
                (state.weapon == "Mortar" ? "full battlefield" : "local terrain") +
                " (" + capture.radius + "px radius): " +
                int(100 * (capture.y - capture.top) /
                (capture.bottom - capture.top + 1)) + "%");
            return capture.y > capture.bottom;
        }

        // The recovered game exposes its seeded RNG as a public singleton.
        // Read it without calling getRandom(), which would advance the game.
        // This is an observation, NOT a frozen RNG clone for all future shots.
        private static function captureRngState():Object {
            try {
                var rng:Object = singletons.randomSeed;
                if (!rng) return null;
                var seed:Number = Number(rng.seed);
                var counter:int = int(rng.counter);
                if (!isFinite(seed)) return null;
                return {seed:seed, counter:counter};
            } catch (rngError:Error) {
                FugasDiagnostics.mark("RNG capture unavailable: " + rngError);
            }
            return null;
        }

        private static function send(state:Object):void {
            var snapshot:Object = {};
            for each (var key:String in ["turn", "shooter", "worms", "direction", "current_angle", "angle_step",
                "weapon", "weapon_display", "charge", "power",
                "shot_profiles", "ammo_name", "damage",
                "weapon_hit_count", "weapon_armor_reduction",
                "sensory_upgrade", "laser_burning",
                "damage_radius", "explosion_radius", "gravity", "wind_power", "wind_ax"]) {
                snapshot[key] = state[key];
            }
            snapshot.version = 2; snapshot.mode = state.mode;
            if (state.mortar_variant != "")
                snapshot.mortar_variant = state.mortar_variant;
            if (state.water_rise_next_turn_px !== null)
                snapshot.water_rise_next_turn_px = state.water_rise_next_turn_px;
            if (state.weapon_hit_count > 0) {
                for each (var candidate:Object in state.worms) {
                    if (candidate.id == selectedTarget && candidate.enemy) {
                        if (candidate.hasOwnProperty("frozen"))
                            snapshot.target_frozen = Boolean(candidate.frozen);
                        if (candidate.hasOwnProperty("slowed"))
                            snapshot.target_slowed = Boolean(candidate.slowed);
                        break;
                    }
                }
            }
            snapshot.target_id = selectedTarget; snapshot.id = ++serial;
            // Save the precise RNG state present at snapshot SEND time.
            // Gameplay may consume more draws before the actual weapon fires,
            // so this MUST NOT be used to promise exact impact predictions.
            snapshot.rng_state = captureRngState();
            // This is a read-only source game frame counter, useful for
            // checking whether the world continued ticking between
            // analysis and the actual firing. It does not pause gameplay.
            try {
                snapshot.scene_frame = int(state.scene.gameObjectProcessor.getFrameCounter());
            } catch (frameError:Error) {
                snapshot.scene_frame_error = String(frameError);
            }
            if (rngAtRequest != null) {
                snapshot.rng_at_request = rngAtRequest;
                if (snapshot.rng_state != null)
                    snapshot.rng_counter_drift = int(snapshot.rng_state.counter) -
                                                 int(rngAtRequest.counter);
            }
            // Mortar uses a muzzle spawn offset that depends on the angle.
            // Send exact getBarrelPoint(angle) positions, not a guessed offset.
            if (state.weapon == "Mortar") {
                var origins:Object = {};
                var lower:Number = state.direction == 1 ? -Math.PI / 2 : Math.PI / 2;
                var upper:Number = state.direction == 1 ? Math.PI / 2 : 3 * Math.PI / 2;
                var minTap:int = Math.ceil((lower - state.current_angle - .000001) / state.angle_step);
                var maxTap:int = Math.floor((upper - state.current_angle + .000001) / state.angle_step);
                for (var tap:int = minTap; tap <= maxTap; tap++) {
                    var angle:Number = state.current_angle + tap * state.angle_step;
                    var point:Point = state.unit.weapon.getBarrelPoint(angle);
                    origins[String(int(Math.round(tap / state.direction)))] =
                        [Number(point.x), Number(point.y)];
                }
                snapshot.launch_origins = origins;
            }
            if (state.weapon_hit_count > 0) {
                // Full-hit damage preview does not inspect terrain.
                // Do not upload any map or waste 420px raster scan time.
                snapshot.terrain = null;
            } else if (FugasMapSync.isReady(state.scene)) {
                snapshot.terrain = FugasMapSync.reference();
                snapshot.terrain_source = "confirmed_full_map_cached_revision";
                // Map cache only stores original static ground. This is a
                // read-only live list of crates/units/objects, not a claim
                // that all their physics are implemented in Python.
                snapshot.dynamic_objects = FugasMapSync.dynamicObjects(state.scene);
            } else {
            snapshot.terrain = {width:state.width, height:state.height, water_y:state.water_y,
                encoding:"zlib-base64-bitset-msb", data:encode(capture.bytes),
                permanent_data:encode(capture.permanentBytes),
                roi:{left:capture.left, right:capture.right,
                     top:capture.top, bottom:capture.bottom,
                     cx:capture.cx, cy:capture.cy, radius:capture.radius}};
            // Capture the actual original BitmapData RGB24 bytes within the
            // same target ROI. These preserve pre-shot anti-aliased colors
            // erased to zero by later drawWithQuality(..., ERASE, BEST).
            // No invented black/white pixels or guessed raster thresholds.
            if (capture.rgbAvailable && capture.rgbDisagreements == 0) {
                snapshot.terrain.rgb_encoding = "zlib-base64-rgb24-roi-row-major";
                snapshot.terrain.rgb_data = encode(capture.rgbBytes);
                snapshot.terrain.rgb_source = "original TileData.bitmapData.getPixel";
                snapshot.terrain.rgb_checked_pixels = capture.rgbChecked;
                snapshot.terrain.rgb_tile_bounds = [];
                for each (var tile:Object in capture.rgbTiles) {
                    snapshot.terrain.rgb_tile_bounds.push({
                        x:tile.x, y:tile.y,
                        width:tile.width, height:tile.height,
                        tile_x:Number(tile.tile.tileBounds.x),
                        tile_y:Number(tile.tile.tileBounds.y),
                        bd_x:Number(tile.tile.bdBounds.x),
                        bd_y:Number(tile.tile.bdBounds.y)
                    });
                }
            } else {
                snapshot.terrain.rgb_capture_error = capture.rgbError != null ?
                    capture.rgbError :
                    (capture.rgbTiles.length == 0 ?
                     "original SceneGround TileData not registered" :
                     "RGB/Scene.hitTestPoint disagreement: " + capture.rgbDisagreements);
            }
            }
            var bytes:ByteArray = new ByteArray();
            bytes.writeUTFBytes(JSON.stringify(snapshot));
            if (bytes.length > 8 * 1024 * 1024) throw new Error("snapshot too large");
            pending = {state:state, id:serial, rng_state:snapshot.rng_state};
            capture = null;
            socket.writeUnsignedInt(bytes.length); socket.writeBytes(bytes); socket.flush();
            // Full-map Mortar scoring covers every legal tap and eight
            // reproducible multi-projectile RNG scenarios per angle.
            deadline = getTimer() + (state.weapon == "Mortar" ? 60000 : TIMEOUT);
            FugasDiagnostics.mark("snapshot " + serial + " sent; game RNG " +
                (snapshot.rng_state == null ? "unavailable" :
                 ("seed " + snapshot.rng_state.seed + ", counter " +
                  snapshot.rng_state.counter + ", request drift " +
                  snapshot.rng_counter_drift)));
            FugasDiagnostics.setStatus("Analyzing " + state.weapon_display + " versus enemy " + selectedTarget + "...");
        }

        private static function shotSummary(state:Object, result:Object, taps:int):String {
            var powerText:String = state.weapon == "Mortar" ? "FIXED POWER 30" :
                (state.weapon == "GroundBreaker" ?
                 (int(result.charge) == 20 ? "FULL CHARGE" :
                  "ONE-TAP (POWER " + int(result.power) + ")") :
                 (int(result.charge) == 0 ? "ONE-TAP" : "FULL CHARGE"));
            var prefix:String = String(state.weapon_display) + " | UP " +
                Math.max(0, -taps) + " / DOWN " + Math.max(0, taps) +
                " | " + powerText;
            if (state.weapon == "WatermelonBomb")
                prefix = "HELLMELON MAIN BLAST ONLY (approximate) | " + prefix;
            if (state.weapon == "Mortar" &&
                result.hasOwnProperty("taps_up") &&
                result.hasOwnProperty("taps_down")) {
                // This line reports taps from the LIVE crosshair angle at
                // reply time. If the user changed aim while the solver was
                // working, LIVE 0/0 does not mean that the snapshot-based
                // optimizer selected its original angle. Show both.
                var capturedTaps:int = int(result.taps_down) -
                                       int(result.taps_up);
                if (capturedTaps != taps)
                    prefix += " | FROM SNAPSHOT: UP " +
                        Math.max(0, -capturedTaps) + " / DOWN " +
                        Math.max(0, capturedTaps) +
                        " (aim changed during analysis)";
            }
            if (state.weapon == "Mortar" &&
                result.hasOwnProperty("snapshot_seed_damage")) {
                // Preserve both LIVE and FROM SNAPSHOT UP/DOWN instructions.
                // Hide the distracting eight-scenario average/range; show
                // ONLY the recorded-snapshot RNG replay's predicted HP loss.
                prefix += " | CAPTURED-SEED DAMAGE " +
                    Number(result.snapshot_seed_damage).toFixed(0) + " HP";
                if (result.complete_angle_search === false)
                    prefix = "PARTIAL ANGLE COVERAGE | " + prefix;
            } else if (state.weapon == "Mortar" &&
                       result.hasOwnProperty("estimated_damage")) {
                prefix += " | main shell ~" + Math.ceil(Number(result.estimated_damage)) +
                    " HP before armor";
            }
            if (result.physics_verified === false)
                prefix = "PHYSICS NOT VALIDATED | " + prefix;
            if (result.hasOwnProperty("analysis_ms"))
                prefix += " | " + int(result.analysis_ms) + "ms";
            if (result.rng_replay == "snapshot_conditioned" &&
                shown != null && shown.rng_state != null) {
                var liveRng:Object = captureRngState();
                if (liveRng == null || liveRng.seed != shown.rng_state.seed ||
                    liveRng.counter != shown.rng_state.counter)
                    prefix = "RNG CHANGED SINCE CAPTURE! " + prefix;
            } else if (result.rng_replay == "monte_carlo") {
                prefix = "RNG NOT CAPTURED: MONTE CARLO | " + prefix;
            }
            if (result.status == "unsafe") prefix = "ALLY DROWNING RISK! " + prefix;
            if (result.status == "conditional")
                prefix = "CAPTURED-SEED MODEL (NOT FIRE-VERIFIED) | " + prefix;
            else if (result.status == "low_confidence")
                prefix = "LOW-CONFIDENCE SHARD SHOT! " + prefix;
            if (state.weapon == "Mortar" &&
                result.hasOwnProperty("snapshot_seed_damage"))
                return prefix;
            return prefix + "\n" + String(result.message);
        }

        private static function onData(event:ProgressEvent):void {
            try {
                if (replyLength < 0) {
                    if (socket.bytesAvailable < 4) return;
                    replyLength = socket.readUnsignedInt();
                    if (replyLength < 1 || replyLength > MAX_REPLY) throw new Error("invalid response length");
                }
                if (socket.bytesAvailable < replyLength) return;
                var result:Object = JSON.parse(socket.readUTFBytes(replyLength));
                replyLength = -1;
                if (!pending || result.version != 2 || result.id != pending.id || socket.bytesAvailable != 0) throw new Error("unexpected response");
                var state:Object = readState();
                if (!state || state.scene !== pending.state.scene || state.unit !== pending.state.unit || state.key != pending.state.key) {
                    FugasDiagnostics.setStatus("Battle changed. Tap again for a fresh trajectory.");
                } else if ((result.status == "predicted" || result.status == "unsafe" ||
                            result.status == "low_confidence" || result.status == "conditional") &&
                           isFinite(Number(result.angle)) &&
                           result.trajectory is Array && result.fall_path is Array) {
                    // Unsafe, low-confidence and conditional outcomes still
                    // provide modeled aiming instructions. Never present
                    // captured-send-time RNG as verified fire-time RNG.
                    shown = {state:state, result:result, rng_state:pending.rng_state,
                             mismatchFrames:0, shotTrace:{
                                 startMs:getTimer(), samples:[], triggerMs:-1,
                                 reason:"", sawCrosshair:false, unstableFrames:0,
                                 sent:false, events:[], damage_events:[],
                                 terrain_damage_events:[],
                                 ammo_seen:{}, object_cap_exceeded:false
                             }};
                    startWatchingDamage(shown.shotTrace);
                    startWatchingTerrainDamage(shown.shotTrace);
                    FugasDiagnostics.mark(result.status + " " + pending.state.weapon +
                        " shot: target " + result.target);
                    var firstTaps:int = int(Math.round((Number(result.angle) - state.current_angle) /
                        (state.direction * state.angle_step)));
                    FugasDiagnostics.setStatus(shotSummary(state, result, firstTaps));
                    render();
                } else {
                    FugasDiagnostics.mark(String(result.message));
                    FugasDiagnostics.setStatus(String(result.message));
                }
                disconnect();
            } catch (error:Error) { fail(error); }
        }

        /** Show usable tap counts from the LIVE crosshair, not snapshot taps.
         * Main-only preview remains explicitly unverified for shards/drowning. */
        private static function nativePreviewMessage(state:Object, result:Object,
                                                     modeled:Object = null):String {
            var taps:Number = (Number(result.angle) - Number(state.current_angle)) /
                              (Number(state.direction) * Number(state.angle_step));
            if (!isFinite(taps) || Math.abs(taps) > 10000)
                return "NATIVE PREVIEW: current aim is invalid; refresh analysis.";
            var signed:int = int(Math.round(taps));
            var full:Boolean = result.status == "experimental_full_shot_search";
            var message:String = (full ?
                "EXPERIMENTAL ALL-SHARD MODEL" : "NATIVE MAIN ONLY") +
                " | FROM CURRENT AIM: UP " +
                Math.max(0, -signed) + " / DOWN " + Math.max(0, signed) +
                " | CHARGE " + int(result.charge) + "/20 (power " +
                Number(result.power).toFixed(1) + ")" +
                " | ANGLE " + (Number(result.angle) * 180 / Math.PI).toFixed(1) + " deg";
            var captured:int = int(result.taps_down) - int(result.taps_up);
            if (captured != signed)
                message += "\nAim moved since snapshot: SNAPSHOT UP " +
                    Math.max(0, -captured) + " / DOWN " + Math.max(0, captured);
            if (modeled != null) {
                if (modeled.status == "experimental_unverified_full_shot_model") {
                    message += "\nUNVERIFIED 11-blast model: target " +
                        String(modeled.target_final.state) + ", HP " +
                        Number(modeled.target_final.hp).toFixed(1) +
                        (modeled.target_drowned_model === true ?
                         " | MODELED DROWNING (NOT VERIFIED)" :
                         " | not drowned in model") +
                        ". NOT a validated drowning recommendation.";
                    if (full) {
                        message += "\nRNG sampled BEFORE firing, not locked to " +
                            "fire-time. This drowning hypothesis is NOT guaranteed.";
                        message += "\nAll-shard models " + int(result.completed) +
                            "/" + int(result.search_hits) +
                            ", modeled drown candidates " +
                            int(result.modeled_drown_candidates) +
                            ", unresolved/unsafe " +
                            int(result.failed + result.unresolved_main +
                                result.uncertain_unit_physics + result.modeled_ally_drowned);
                    }
                } else {
                    message += "\nSingle-shot model unavailable: " + String(modeled.message);
                }
            } else {
                message += "\nMain blast before armor ~" +
                    Number(result.estimated_main_damage).toFixed(1) +
                    " HP; ignores shards/falls/drowning. NOT best full-shot." +
                    "\nTap Native preview again to search ALL known impacts " +
                    "with ten shards and character falls (slow, cancellable).";
            }
            if (result.complete_angle_search !== true)
                message = "INCOMPLETE MAIN TRAJECTORY COVERAGE | " + message;
            return message;
        }

        private static function render():void {
            if (!shown) return;
            renderProjected(shown.state, shown.result);
        }

        private static function renderNative():void {
            if (!nativeDisplay) return;
            renderProjected(nativeDisplay.state, nativeDisplay.result);
        }

        /** Convert WORLD ground pixels into the actual native Stage viewport.
         * The previous native path drew scene x/y directly into Stage pixels,
         * causing the cyan line to appear at an unrelated screen location. */
        private static function renderProjected(state:Object, result:Object):void {
            var scene:Object = state.scene;
            var origin:Point = scene.stagePointToGroundPoint(new Point(0, 0));
            var ux:Point = scene.stagePointToGroundPoint(new Point(1, 0));
            var uy:Point = scene.stagePointToGroundPoint(new Point(0, 1));
            var a:Number = ux.x - origin.x, b:Number = ux.y - origin.y;
            var c:Number = uy.x - origin.x, d:Number = uy.y - origin.y;
            var det:Number = a * d - b * c;
            if (Math.abs(det) < .000000001) return;
            var starling:Object = getDefinitionByName("starling.core.Starling").current;
            var view:Object = starling.viewPort;
            var map:Object = {x:origin.x, y:origin.y, a:a, b:b, c:c, d:d, det:det,
                view:view, stageWidth:starling.stage.stageWidth, stageHeight:starling.stage.stageHeight};
            var circle:Array = [];
            // Siege Destroyer returns the expected TOTAL HP score even
            // when the static-terrain main-shell preview leaves the
            // sampled region. Never index an absent result.impact:
            // AVM2 throws TypeError #1010 and removes the recommendation.
            if (result.impact is Array && result.impact.length == 2 &&
                isFinite(Number(result.impact[0])) &&
                isFinite(Number(result.impact[1])) &&
                result.hasOwnProperty("explosion_radius") &&
                isFinite(Number(result.explosion_radius)) &&
                Number(result.explosion_radius) >= 0) {
                var xImpact:Number = Number(result.impact[0]);
                var yImpact:Number = Number(result.impact[1]);
                var radius:Number = Number(result.explosion_radius);
                for (var i:int = 0; i <= 48; i++) {
                    var t:Number = i * Math.PI / 24;
                    circle.push([xImpact + Math.cos(t) * radius,
                                 yImpact + Math.sin(t) * radius]);
                }
            }
            FugasDiagnostics.draw(project(result.trajectory, map),
                                  project(result.fall_path, map),
                                  project(circle, map));
        }

        private static function project(points:Array, map:Object):Array {
            var output:Array = [];
            for each (var point:Array in points) {
                var x:Number = Number(point[0]) - map.x;
                var y:Number = Number(point[1]) - map.y;
                output.push([map.view.x + (map.d * x - map.c * y) / map.det * map.view.width / map.stageWidth,
                    map.view.y + (map.a * y - map.b * x) / map.det * map.view.height / map.stageHeight]);
            }
            return output;
        }

        /**
         * Observe a real shot without consuming its RNG or mutating the
         * game world. The first detected event is only FRAME-RESOLUTION,
         * not an atomic hook into the weapon's fire method. This trace
         * is diagnostic evidence; it cannot certify exact fire-time RNG.
         */
        /**
         * Read real engine objects, including the main GroundBreaker missile
         * and BouncingShard instances, before their disposed flags erase them.
         * This is a state sample, not a fabricated collision event.
         */
        private static function traceInstanceId(object:Object):uint {
            if (object == null) return 0;
            try {
                if (traceInstanceIds[object] === undefined)
                    traceInstanceIds[object] = nextTraceInstanceId++;
                return uint(traceInstanceIds[object]);
            } catch (ignored:Error) { return 0; }
            return 0;
        }

        private static function readOriginalPhysParams(object:Object):Object {
            // PUBLIC in source: GameObject.physParams and
            // PhysParams.px,py,dx,dy getters. The integer game x/y
            // otherwise lose the subpixel precision needed to identify
            // the FIRST divergent physics substep.
            try {
                if (object == null) return null;
                var p:Object = object.physParams;
                if (p == null) return null;
                var px:Number = Number(p.px), py:Number = Number(p.py);
                var dx:Number = Number(p.dx), dy:Number = Number(p.dy);
                if (!isFinite(px) || !isFinite(py) ||
                    !isFinite(dx) || !isFinite(dy)) return null;
                return {px:px, py:py, dx:dx, dy:dy};
            } catch (ignored:Error) { return null; }
            return null;
        }

        private static function sampleGameObjects(trace:Object, sample:Object):void {
            sample.objects = [];
            sample.game_object_cache = [];
            try {
                var processor:Object = shown.state.scene.gameObjectProcessor;
                // Source: Scene.gameObjectProcessor returns _-O1n,
                // whose 'cache' property is _-Za. getAllObjects()
                // belongs to _-Za, not the processor itself.
                // Both actual AIR traces reported #1069 on the old call.
                var source:Object = processor.cache.getAllObjects();
                var recorded:int = 0;
                var cacheSlot:int = 0;
                for each (var gameObject:Object in source) {
                    var slot:int = cacheSlot++;
                    if (!gameObject || Boolean(gameObject.disposed)) continue;
                    var name:String = getQualifiedClassName(gameObject);
                    // AIR GameObjectProcessor walks this exact cache vector
                    // before Scene.FRAME dispatch. Read-only source order.
                    if (sample.game_object_cache.length < 96) {
                        var cacheId:String = "";
                        try { cacheId = String(gameObject.getId()); }
                        catch (ignoredCacheId:Error) {}
                        sample.game_object_cache.push({
                            slot:slot, kind:name, id:cacheId
                        });
                    } else {
                        trace.object_cache_cap_exceeded = true;
                    }
                    if (name.indexOf("weapons.ammo::") < 0 &&
                        name.indexOf("watermelon::") < 0) continue;
                    var ident:String = String(gameObject.getId());
                    if (recorded >= 64) {
                        trace.object_cap_exceeded = true;
                        break;
                    }
                    var uid:uint = traceInstanceId(gameObject);
                    var entry:Object = {
                        id:ident, trace_uid:uid, cache_slot:slot, kind:name,
                        x:Number(gameObject.x), y:Number(gameObject.y),
                        vx:Number(gameObject.speedX), vy:Number(gameObject.speedY),
                        physics:readOriginalPhysParams(gameObject),
                        stable:Boolean(gameObject.stable)
                    };
                    sample.objects.push(entry);
                    recorded++;
                    trace.ammo_seen[ident] = name;
                    // Subscribe only to the original engine's real physics
                    // dispatchers; do not modify game object's physics state.
                    try {
                        var model:Object = gameObject.getPhysicModel();
                        if (model && watchedPhysics[model] !== true) {
                            watchedPhysics[model] = true;
                            watchedObjectIds[model] = ident;
                            tracePhysicsInstanceIds[model] = uid;
                            model.addEventListener("bounce", onGamePhysicsEvent);
                            model.addEventListener("hit_wall", onGamePhysicsEvent);
                            model.addEventListener("stop_moving", onGamePhysicsEvent);
                        }
                    } catch (ignoredModel:Error) { }
                }
            } catch (objectsError:Error) {
                if (!trace.hasOwnProperty("object_sample_error"))
                    trace.object_sample_error = String(objectsError);
            }
        }

        /** The ORIGINAL processor frame when a live callback fires. */
        private static function gameSceneFrameAtEvent():Object {
            try {
                return int(singletons["_-t"].scene.gameObjectProcessor.getFrameCounter());
            } catch (ignoredCounter:Error) {
                return null;
            }
            // Flex's flow analysis does not prove catch/try return exhaustively.
            return null;
        }

        // This callback is dispatched by the actual AIR physics object.
        // Hooked event names were checked against the game's §_-61b§ class.
        private static function onGamePhysicsEvent(event:*):void {
            if (!shown || !shown.shotTrace) return;
            var trace:Object = shown.shotTrace;
            try {
                var physics:Object = event.currentTarget;
                trace.events.push({
                    elapsed_ms:getTimer() - int(trace.startMs),
                    scene_frame:gameSceneFrameAtEvent(),
                    type:String(event.type),
                    object_id:watchedObjectIds[physics],
                    trace_uid:tracePhysicsInstanceIds[physics],
                    rng:captureRngState(),
                    physics_x:Number(physics.x),
                    physics_y:Number(physics.y),
                    physics_vx:Number(physics.speedX),
                    physics_vy:Number(physics.speedY)
                });
                if (trace.events.length > 2000) {
                    trace.events.shift();
                    trace.events_truncated = true;
                }
            } catch (eventError:Error) {
                trace.event_capture_error = String(eventError);
            }
        }

        /**
         * Observe the original §_-U1b§.§_-VZ§ event carrying §_-E11§.
         * Its power is the already adjusted floating-point damage event
         * dispatched BEFORE AttributeHitPoint updates its HP.
         */
        private static function startWatchingDamage(trace:Object):void {
            try {
                var eventsClass:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.events::_-U1b");
                unitDamageEventName = String(eventsClass["_-VZ"]);
                var master:Object = singletons["_-t"].gameMaster;
                for each (var unit:Object in master.getAllUnits()) {
                    if (!unit || unit.disposed || watchedDamageUnits[unit] === true)
                        continue;
                    unit.addEventListener(unitDamageEventName, onUnitDamage);
                    watchedDamageUnits[unit] = true;
                }
            } catch (e:Error) {
                trace.damage_event_capture_error = String(e);
            }
        }

        /**
         * Original §_-Z1C§.drawGroundDamage emits the public scene event
         * §_-U1b§.§_-IH§ after every Scene.drawDamage, including Shards
         * which hit empty terrain and never dispatch an HP damage event.
         * It contains §_-E11§(source, null, radius). Passive observer.
         */
        private static function startWatchingTerrainDamage(trace:Object):void {
            try {
                var eventClass:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.events::_-U1b");
                terrainDamageEventName = String(eventClass["_-IH"]);
                watchedTerrainScene = singletons["_-t"].scene;
                watchedTerrainScene.addEventListener(
                    terrainDamageEventName, onSceneTerrainDamage);
            } catch (e:Error) {
                trace.terrain_damage_capture_error = String(e);
                watchedTerrainScene = null;
            }
        }

        private static function onSceneTerrainDamage(event:*,
                                                      payload:* = null):void {
            if (!shown || !shown.shotTrace) return;
            var trace:Object = shown.shotTrace;
            try {
                var data:Object = payload;
                if (data == null && event != null) data = event.data;
                if (data == null || data.source == null) return;
                var source:Object = data.source;
                var radius:Number = Number(data.power);
                trace.terrain_damage_events.push({
                    elapsed_ms:getTimer() - int(trace.startMs),
                    scene_frame:gameSceneFrameAtEvent(),
                    source_kind:getQualifiedClassName(source),
                    source_object_id:String(source.getId()),
                    source_trace_uid:traceInstanceId(source),
                    x:Number(source.x), y:Number(source.y),
                    radius:isFinite(radius) ? radius : null,
                    source_physics:readOriginalPhysParams(source)
                });
                if (trace.terrain_damage_events.length > 256) {
                    trace.terrain_damage_events.shift();
                    trace.terrain_damage_events_truncated = true;
                }
            } catch (err:Error) {
                trace.terrain_damage_capture_error = String(err);
            }
        }

        private static function onUnitDamage(event:*, payload:* = null):void {
            if (!shown || !shown.shotTrace) return;
            var trace:Object = shown.shotTrace;
            try {
                var data:Object = payload;
                if (data == null && event != null) data = event.data;
                if (data == null) return;
                var target:Object = data.victim;
                if (target == null && event != null)
                    target = event.currentTarget;
                var source:Object = data.source;
                var attacker:String = "";
                var sourceId:String = "";
                var sourcePosition:Array = null;
                var victimPosition:Array = null;
                try {
                    if (source != null && source.owner != null)
                        attacker = String(source.owner.getId());
                } catch (ignoredAttacker:Error) { }
                // Event-source identity + real position help distinguish
                // MortarMissile's main blast from the 5 clever Shards.
                // Not all original AIR damage sources expose these fields:
                // absence must never discard the observed damage event.
                try {
                    if (source != null)
                        sourceId = String(source.getId());
                } catch (ignoredSourceId:Error) { }
                try {
                    if (source != null && isFinite(Number(source.x)) &&
                        isFinite(Number(source.y)))
                        sourcePosition = [Number(source.x), Number(source.y)];
                } catch (ignoredSourcePosition:Error) { }
                try {
                    if (target != null && isFinite(Number(target.x)) &&
                        isFinite(Number(target.y)))
                        victimPosition = [Number(target.x), Number(target.y)];
                } catch (ignoredVictimPosition:Error) { }
                trace.damage_events.push({
                    elapsed_ms:getTimer() - int(trace.startMs),
                    scene_frame:gameSceneFrameAtEvent(),
                    victim_id:target != null ? String(target.getId()) : "",
                    attacker_id:attacker,
                    source_kind:source != null ? getQualifiedClassName(source) : "",
                    source_object_id:sourceId,
                    source_trace_uid:traceInstanceId(source),
                    source_position:sourcePosition,
                    source_physics:readOriginalPhysParams(source),
                    victim_position:victimPosition,
                    victim_physics:readOriginalPhysParams(target),
                    event_power:Number(data.power),
                    hp_at_event:target != null ? Number(target.hp) : null
                });
                if (trace.damage_events.length > 256) {
                    trace.damage_events.shift();
                    trace.damage_events_truncated = true;
                }
            } catch (e:Error) {
                trace.damage_event_capture_error = String(e);
            }
        }

        private static function stopWatchingPhysics():void {
            if (watchedTerrainScene != null && terrainDamageEventName != "") {
                try {
                    watchedTerrainScene.removeEventListener(
                        terrainDamageEventName, onSceneTerrainDamage);
                } catch (ignoredTerrain:Error) { }
                watchedTerrainScene = null;
                terrainDamageEventName = "";
            }
            for (var model:Object in watchedPhysics) {
                try {
                    model.removeEventListener("bounce", onGamePhysicsEvent);
                    model.removeEventListener("hit_wall", onGamePhysicsEvent);
                    model.removeEventListener("stop_moving", onGamePhysicsEvent);
                } catch (ignored:Error) { }
            }
            watchedPhysics = new Dictionary(true);
            watchedObjectIds = new Dictionary(true);
            tracePhysicsInstanceIds = new Dictionary(true);
            traceInstanceIds = new Dictionary(true);
            nextTraceInstanceId = 1;
            for (var unit:Object in watchedDamageUnits) {
                try {
                    unit.removeEventListener(unitDamageEventName, onUnitDamage);
                } catch (ignoredDamage:Error) { }
            }
            watchedDamageUnits = new Dictionary(true);
        }

        /**
         * Sparse terrain probes around the predicted crater and selected
         * enemy: records *actual* AIR hitTestPoint results after any crater
         * updates, without a full-map scan every frame.
         */
        private static function sampleTerrainProbes(trace:Object, sample:Object):void {
            if (!shown || !shown.result || !shown.result.impact) return;
            var elapsed:int = int(sample.elapsed_ms);
            if (elapsed % 5 != 0 && trace.samples.length % 5 != 0) return;
            var centers:Array = [shown.result.impact];
            for each (var w:Object in shown.state.worms) {
                if (String(w.id) == String(shown.result.target)) {
                    centers.push([Number(w.x), Number(w.y)]);
                    break;
                }
            }
            sample.terrain_probes = [];
            for each (var center:Array in centers) {
                var cx:int = int(center[0]);
                var cy:int = int(center[1]);
                var bits:String = "";
                try {
                    for (var yy:int = -2; yy <= 2; yy++)
                        for (var xx:int = -2; xx <= 2; xx++)
                            bits += shown.state.scene.hitTestPoint(
                                cx + xx * 25, cy + yy * 25) ? "1" : "0";
                    sample.terrain_probes.push({
                        cx:cx, cy:cy, spacing:25, bits:bits
                    });
                } catch (probeError:Error) {
                    sample.terrain_probe_error = String(probeError);
                }
            }
        }

        /**
         * Compact pixel-accurate AIR ground/permanent masks ahead of each
         * Siege Shard. The model's remaining 3 HP error starts when a late
         * Shard meets terrain at (1811,887) instead of the AIR (1810,885).
         * A 9x9 raster near the next projected substep will distinguish
         * changed/anti-aliased ground from permanent pixels on later shots.
         * Read-only Scene.hitTestPoint / hitTestPermanent; no mutations.
         */
        private static function sampleShardGroundPixels(trace:Object, sample:Object):void {
            // Same Scene.hitTestPoint/HitTestPermanent calls can capture
            // exact AIR ground pixels for BOTH 5-shard Mortar and the 10
            // BouncingShard GroundBreaker explosion. The source model's
            // earliest GroundBreaker mismatch is a one-pixel bounce
            // at physics tick 3, which the existing fixed terrain probes
            // do not sample. Capture read-only local bitmaps to locate it.
            if (!shown || !sample.objects ||
                (shown.state.weapon != "Mortar" &&
                 shown.state.weapon != "GroundBreaker")) return;
            if (trace.samples.length > 0) {
                var previous:Object = trace.samples[trace.samples.length - 1];
                if (sample.scene_frame != null &&
                    previous.scene_frame === sample.scene_frame) return;
            }
            var probes:Array = [];
            try {
                for each (var obj:Object in sample.objects) {
                    var kind:String = String(obj.kind);
                    if (kind.indexOf("::Shard") < 0 &&
                        kind.indexOf("::BouncingShard") < 0) continue;
                    var px:int = int(Number(obj.x) + Number(obj.vx) * 0.6);
                    var py:int = int(Number(obj.y) + Number(obj.vy) * 0.6);
                    // BouncingShard's first hit differs by one AIR pixel;
                    // 13x13 contains projected substep contact and edges.
                    // Keep Mortar's previous 9x9 output contract.
                    var halfSize:int =
                        shown.state.weapon == "GroundBreaker" ? 6 : 4;
                    var groundBits:String = "";
                    var permanentBits:String = "";
                    for (var yy:int = -halfSize; yy <= halfSize; yy++) {
                        for (var xx:int = -halfSize; xx <= halfSize; xx++) {
                            var sx:int = px + xx, sy:int = py + yy;
                            groundBits += shown.state.scene.hitTestPoint(sx, sy) ? "1" : "0";
                            permanentBits += shown.state.scene.hitTestPermanent(sx, sy) ? "1" : "0";
                        }
                    }
                    probes.push({
                        trace_uid:obj.trace_uid, cx:px, cy:py,
                        spacing:1, width:(halfSize * 2 + 1),
                        height:(halfSize * 2 + 1),
                        ground_bits:groundBits, permanent_bits:permanentBits
                    });
                }
                if (probes.length > 0) sample.shard_ground_probes = probes;
            } catch (e:Error) {
                sample.shard_ground_probe_error = String(e);
            }
        }

        private static function sampleUnitPhysics(unit:Object):Object {
            // Source UnitPhysicModel.rolling and .rollable, and
            // AnimalPhysicModel.crawling, are public read-only accesses.
            // These reveal whether the game begins a post-collision
            // repositioning sequence after Python freezes a unit.
            var result:Object = {unit_stable:null, model_stable:null,
                                 rolling:null, rollable:null, crawling:null};
            try { result.unit_stable = Boolean(unit.stable); }
            catch (ignoredStable:Error) { }
            try {
                var model:Object = unit.getPhysicModel();
                if (model != null) {
                    if ("rolling" in model) result.rolling = int(model.rolling);
                    if ("rollable" in model) result.rollable = Boolean(model.rollable);
                    if ("crawling" in model) result.crawling = int(model.crawling);
                    if ("stable" in model) result.model_stable = Boolean(model.stable);
                }
            } catch (modelError:Error) {
                result.capture_error = String(modelError);
            }
            return result;
        }

        private static function sampleTargetGround(unit:Object, scene:Object):Object {
            // Nine source Scene.hitTestPoint pixel observations surrounding
            // the unit's feet and flanks. Unlike HitTest.unit(), these do
            // not write to battleLogger or change physics state. Querying
            // them cannot consume game RNG or move the worm.
            try {
                var x:int = int(unit.x), y:int = int(unit.y);
                return {
                    left_foot:Boolean(scene.hitTestPoint(x - 17, y + 18)),
                    left_inner:Boolean(scene.hitTestPoint(x - 8, y + 18)),
                    center_foot:Boolean(scene.hitTestPoint(x, y + 18)),
                    right_inner:Boolean(scene.hitTestPoint(x + 8, y + 18)),
                    right_foot:Boolean(scene.hitTestPoint(x + 17, y + 18)),
                    below:Boolean(scene.hitTestPoint(x, y + 19)),
                    left_flank:Boolean(scene.hitTestPoint(x - 17, y)),
                    right_flank:Boolean(scene.hitTestPoint(x + 17, y)),
                    above:Boolean(scene.hitTestPoint(x, y - 18))
                };
            } catch (terrainError:Error) {
                return {capture_error:String(terrainError)};
            }
            return null;
        }

        private static function observeShotFrame():Boolean {
            if (!shown || !shown.shotTrace) return false;
            var trace:Object = shown.shotTrace;
            if (trace.sent) return true;
            var elapsed:int = getTimer() - int(trace.startMs);
            if (elapsed > 30000 && int(trace.triggerMs) < 0) {
                stopWatchingPhysics();
                shown.shotTrace = null;
                FugasDiagnostics.mark("No firing transition detected within 30s.");
                return false;
            }
            var sample:Object = {elapsed_ms:elapsed, rng:captureRngState(),
                                 units:[], crosshair_active:null, angle:null,
                                 shooter_stable:null, scene_stable:null,
                                 scene_frame:null};
            try {
                sample.scene_stable = Boolean(
                    shown.state.scene.gameObjectProcessor.isSceneStable());
                sample.scene_frame = int(
                    shown.state.scene.gameObjectProcessor.getFrameCounter());
            } catch (ignoredScene:Error) { }
            try {
                var active:Object = shown.state.unit;
                sample.shooter_stable = Boolean(active.stable);
                var crosshair:Object = active.weapon.getCurrentCrosshair();
                if (crosshair) {
                    sample.crosshair_active = Boolean(crosshair.isActive());
                    sample.angle = Number(crosshair.getAngle());
                }
            } catch (ignoredAim:Error) { }
            try {
                var master:Object = singletons["_-t"].gameMaster;
                for each (var observed:Object in master.getAllUnits()) {
                    if (!observed || observed.disposed) continue;
                    var observedId:String = String(observed.getId());
                    var unitEntry:Object = {
                        id:observedId, x:Number(observed.x),
                        y:Number(observed.y), hp:Number(observed.hp),
                        speed_x:Number(observed.speedX),
                        speed_y:Number(observed.speedY),
                        physics:readOriginalPhysParams(observed)
                    };
                    if (observedId == String(shown.result.target)) {
                        unitEntry.model_state = sampleUnitPhysics(observed);
                        unitEntry.ground_probe = sampleTargetGround(
                            observed, shown.state.scene);
                    }
                    sample.units.push(unitEntry);
                }
            } catch (ignoredUnits:Error) { }
            sampleGameObjects(trace, sample);
            sampleTerrainProbes(trace, sample);
            sampleShardGroundPixels(trace, sample);
            trace.samples.push(sample);
            // Retain some PRE-fire frames even after a 6s observation.
            // The old 360-frame cap could discard the initial missile
            // launch (and its exact velocity) by the time we sent it.
            if (trace.samples.length > 540) trace.samples.shift();

            if (sample.crosshair_active === true)
                trace.sawCrosshair = true;
            if (trace.triggerMs < 0) {
                if (trace.sawCrosshair && sample.crosshair_active === false) {
                    trace.triggerMs = elapsed;
                    trace.reason = "crosshair_deactivated";
                } else if (sample.shooter_stable === false ||
                           sample.scene_stable === false) {
                    trace.unstableFrames = int(trace.unstableFrames) + 1;
                    if (int(trace.unstableFrames) >= 4) {
                        trace.triggerMs = elapsed;
                        trace.reason = "scene_or_shooter_unstable_4_frames";
                    }
                } else {
                    trace.unstableFrames = 0;
                }
                if (int(trace.triggerMs) >= 0) {
                    FugasDiagnostics.mark("Real shot transition observed: " +
                                          trace.reason + ", RNG is frame-sampled.");
                    FugasDiagnostics.clearPaths();
                    FugasDiagnostics.setStatus(
                        "Shot observed: recording REAL RNG and worm positions. " +
                        "Earlier prediction is not validated.");
                }
            }
            // Delayed shards and worm falls can resolve many game frames
            // after the original missile explosion.
            if (int(trace.triggerMs) >= 0 && elapsed - int(trace.triggerMs) >= 6000) {
                trace.sent = true;
                stopWatchingPhysics();
                sendShotTrace(shown, trace);
                shown = null;
                FugasDiagnostics.clearPaths();
                FugasDiagnostics.setStatus(
                    "Shot observation complete. Check bridge snapshots/shot-trace-*.json " +
                    "for RNG drift and actual HP/fall. Result was NOT guaranteed.");
                return true;
            }
            return int(trace.triggerMs) >= 0;
        }

        /** Separate local socket: never use the analysis socket after reply. */
        private static function sendShotTrace(previous:Object, trace:Object):void {
            try {
                var payload:Object = {
                    version:2, type:"shot_trace", snapshot_id:previous.result.id,
                    weapon:previous.state.weapon,
                    target_id:previous.result.target,
                    predicted_status:previous.result.status,
                    predicted_angle:previous.result.angle,
                    predicted_impact:previous.result.impact,
                    predicted_charge:previous.result.charge,
                     predicted_power:previous.result.power,
                    predicted_expected_damage:previous.result.expected_damage,
                    predicted_minimum_modeled_damage:
                        previous.result.minimum_modeled_damage,
                    predicted_maximum_modeled_damage:
                        previous.result.maximum_modeled_damage,
                    predicted_snapshot_seed_damage:
                        previous.result.snapshot_seed_damage,
                    predicted_source_weapon_id:previous.result.source_weapon_id,
                    predicted_seeded_enemy_drowned:previous.result.seeded_enemy_drowned,
                    predicted_ally_drowned:previous.result.seeded_ally_drowned,
                    water_y:previous.state.water_y,
                    initial_worms:previous.state.worms,
                    rng_at_snapshot:previous.rng_state,
                    event_reason:trace.reason,
                    trigger_elapsed_ms:trace.triggerMs,
                    fire_time_rng_verified:false,
                    samples:trace.samples,
                    physics_events:trace.events,
                    damage_events:trace.damage_events,
                    terrain_damage_events:trace.terrain_damage_events,
                    terrain_damage_capture_error:trace.terrain_damage_capture_error,
                    terrain_damage_events_truncated:
                        trace.terrain_damage_events_truncated,
                    damage_event_capture_error:trace.damage_event_capture_error,
                    damage_events_truncated:trace.damage_events_truncated,
                    ammo_seen:trace.ammo_seen,
                    object_cap_exceeded:trace.object_cap_exceeded,
                    object_cache_cap_exceeded:
                        trace.object_cache_cap_exceeded === true,
                    event_capture_error:trace.event_capture_error,
                    object_sample_error:trace.object_sample_error,
                    events_truncated:trace.events_truncated
                };
                var frame:ByteArray = new ByteArray();
                frame.writeUTFBytes(JSON.stringify(payload));
                if (frame.length > 8 * 1024 * 1024) {
                    FugasDiagnostics.mark("Shot trace too large to send.");
                    return;
                }
                closeTraceSocket();
                tracePendingBytes = frame;
                traceReplyLength = -1;
                traceSocket = new Socket();
                traceSocket.endian = Endian.BIG_ENDIAN;
                // Named handlers avoid anonymous AVM2 methods that this
                // RABCDAsm insertion pipeline cannot reassemble.
                traceSocket.addEventListener(Event.CONNECT, onTraceConnected);
                traceSocket.addEventListener(ProgressEvent.SOCKET_DATA, onTraceData);
                traceSocket.addEventListener(IOErrorEvent.IO_ERROR, onTraceIoError);
                traceSocket.addEventListener(SecurityErrorEvent.SECURITY_ERROR, onTraceSecurityError);
                traceSocket.connect("127.0.0.1", 51337);
            } catch (traceError:Error) {
                FugasDiagnostics.mark("Shot trace unavailable: " + traceError);
            }
        }

        private static function closeTraceSocket():void {
            if (!traceSocket) return;
            traceSocket.removeEventListener(Event.CONNECT, onTraceConnected);
            traceSocket.removeEventListener(ProgressEvent.SOCKET_DATA, onTraceData);
            traceSocket.removeEventListener(IOErrorEvent.IO_ERROR, onTraceIoError);
            traceSocket.removeEventListener(SecurityErrorEvent.SECURITY_ERROR, onTraceSecurityError);
            try { traceSocket.close(); } catch (ignoredClose:Error) { }
            traceSocket = null;
            tracePendingBytes = null;
            traceReplyLength = -1;
        }

        private static function onTraceConnected(event:Event):void {
            if (!traceSocket || !tracePendingBytes) return;
            try {
                traceSocket.writeUnsignedInt(tracePendingBytes.length);
                traceSocket.writeBytes(tracePendingBytes, 0, tracePendingBytes.length);
                traceSocket.flush();
            } catch (error:Error) {
                FugasDiagnostics.mark("Shot trace send failed: " + error);
                closeTraceSocket();
            }
        }

        /**
         * Same damage labels as PR #18: actual observed HP loss compared
         * against the eight-scenario mean, AND the captured-snapshot seed.
         * The bridge now sends this summary even without --dump-snapshots.
         * The snapshot seed is not verified to be the RNG at shot time.
         */
        private static function siegeDamageSummary(result:Object):String {
            if (result.observed_target_hp_loss == null ||
                !isFinite(Number(result.observed_target_hp_loss)))
                return "SIEGE: actual target HP loss unavailable. " +
                    "Last observed target frame is missing; do not infer damage.";
            var actualDamage:Number = Number(result.observed_target_hp_loss);
            var message:String = "SIEGE REAL HP LOSS " + actualDamage.toFixed(0);
            if (result.predicted_expected_damage != null &&
                isFinite(Number(result.predicted_expected_damage))) {
                var avg:Number = Number(result.predicted_expected_damage);
                var avgDelta:Number = actualDamage - avg;
                message += " | AVG " + avg.toFixed(1) +
                    " | DELTA(actual-avg) " + (avgDelta >= 0 ? "+" : "") +
                    avgDelta.toFixed(1) + " HP";
            } else {
                message += " | scenario average unavailable";
            }
            if (result.predicted_snapshot_seed_damage != null &&
                isFinite(Number(result.predicted_snapshot_seed_damage))) {
                var seeded:Number = Number(result.predicted_snapshot_seed_damage);
                var seedDelta:Number = actualDamage - seeded;
                message += "\nSEED " + seeded.toFixed(0) +
                    " | DELTA(actual-seed) " + (seedDelta >= 0 ? "+" : "") +
                    seedDelta.toFixed(1) + " HP";
            }
            if (result.damage_outside_modeled_range === true)
                message += "\nOUTSIDE MODELED DAMAGE RANGE.";
            message += "\nRNG at fire not verified. Physics not verified.";
            return message;
        }

        private static function onTraceData(event:ProgressEvent):void {
            if (!traceSocket) return;
            try {
                if (traceReplyLength < 0) {
                    if (traceSocket.bytesAvailable < 4) return;
                    traceReplyLength = traceSocket.readUnsignedInt();
                    if (traceReplyLength <= 0 || traceReplyLength > 1024)
                        throw new Error("invalid trace acknowledgment");
                }
                if (traceSocket.bytesAvailable < traceReplyLength) return;
                var result:Object = JSON.parse(traceSocket.readUTFBytes(traceReplyLength));
                if (result.status == "trace_saved") {
                    FugasDiagnostics.mark("Shot trace received by bridge.");
                    if (result.physics_diff_saved != null)
                        FugasDiagnostics.mark(
                            "Physics differential recorded (NOT engine verified).");
                    if (result.weapon == "Mortar") {
                        // Siege's real HP comparison must NOT depend on
                        // a saved physics-diff file or on RGB diagnostics.
                        FugasDiagnostics.setStatus(siegeDamageSummary(result));
                    } else if (result.prediction_contradicted === true) {
                        FugasDiagnostics.mark("GAME DISAGREES with modeled drowning!");
                        FugasDiagnostics.setStatus(
                            "GAME-OBSERVED FALSE POSITIVE: enemy survived. " +
                            "Physics validation report saved; model needs correction.");
                    }
                } else {
                    FugasDiagnostics.mark("Shot trace acknowledgment: " + result.status);
                }
                closeTraceSocket();
            } catch (error:Error) {
                FugasDiagnostics.mark("Shot trace acknowledgment failed: " + error);
                closeTraceSocket();
            }
        }

        private static function onTraceIoError(event:IOErrorEvent):void {
            FugasDiagnostics.mark("Shot trace socket error: " + event.text);
            closeTraceSocket();
        }

        private static function onTraceSecurityError(event:SecurityErrorEvent):void {
            FugasDiagnostics.mark("Shot trace permission error: " + event.text);
            closeTraceSocket();
        }

        private static function onFrame(event:Event):void {
            try {
                // Work on the map connection before unrelated native-search
                // and shot-observer early returns. Uploads run independently.
                FugasMapSync.pump();
                if (nativeObservation != null) {
                    var monitor:Object = nativeObservation;
                    var masterNow:Object = null;
                    try { masterNow = singletons["_-t"].gameMaster; }
                    catch (monitorError:Error) {}
                    if (masterNow !== monitor.master ||
                        singletons["_-t"].scene !== monitor.scene) {
                        nativeObservation = null;
                        FugasDiagnostics.setStatus(
                            "Actual shot verification stopped: game scene changed. " +
                            "Missing target is NOT proof of drowning.");
                    } else {
                        FugasNativeShotObserver.pump(monitor);
                        if (monitor.status == "complete" ||
                            monitor.status == "unsupported") {
                            nativeObservation = null;
                            FugasDiagnostics.setStatus(
                                String(monitor.result.message));
                            FugasDiagnostics.mark(
                                "Native vs real shot: " +
                                String(monitor.result.message));
                        }
                    }
                    return;
                }
                if (nativeFullJob != null) {
                    var currentFull:Object = readState();
                    var rngFull:Object = captureRngState();
                    if (!currentFull ||
                        currentFull.scene !== nativeFullJob.state.scene ||
                        currentFull.unit !== nativeFullJob.state.unit ||
                        currentFull.key != nativeFullJob.state.key ||
                        rngFull == null ||
                        Number(rngFull.seed) != Number(nativeFullJob.original_rng.seed) ||
                        int(rngFull.counter) != int(nativeFullJob.original_rng.counter)) {
                        FugasNativeShotSearch.cancel(nativeFullJob);
                        nativeFullJob = null;
                        nativeDisplay = null;
                        FugasDiagnostics.clearPaths();
                        FugasDiagnostics.setStatus(
                            "Native full-shot search invalidated: battle/RNG changed.");
                        return;
                    }
                    FugasNativeShotSearch.pump(nativeFullJob, 4);
                    if (nativeFullJob.status == "complete") {
                        var fullReport:Object =
                            FugasNativeShotSearch.report(nativeFullJob);
                        nativeFullJob = null;
                        if (fullReport.status == "experimental_full_shot_search") {
                            nativeDisplay.result = fullReport;
                            nativeDisplay.modelResult = fullReport.modeled;
                            nativeDisplay.modelReplayDone = true;
                            renderNative();
                            var fullInstructions:String = nativePreviewMessage(
                                currentFull, fullReport, fullReport.modeled);
                            nativeDisplay.lastMessage = fullInstructions;
                            FugasDiagnostics.setStatus(fullInstructions);
                            FugasDiagnostics.mark("Native model full-shot search done");
                        } else {
                            FugasDiagnostics.setStatus(String(fullReport.message));
                        }
                    } else if (nativeFullJob.status != "running") {
                        FugasDiagnostics.setStatus(String(nativeFullJob.message));
                        nativeFullJob = null;
                    } else {
                        if (int(nativeFullJob.completed) >=
                            int(nativeFullJob.lastReported) + 5) {
                            nativeFullJob.lastReported = int(nativeFullJob.completed);
                            FugasDiagnostics.setStatus(
                                "UNVERIFIED full-shot search (10 shards each) " +
                                int(nativeFullJob.completed) + "/" +
                                int(nativeFullJob.hits.length) +
                                " | modeled drowning candidates " +
                                int(nativeFullJob.modeled_drowned) +
                                " | tap Native preview to cancel.");
                        }
                        renderNative();
                    }
                    return;
                }
                if (nativeJob != null) {
                    var liveNative:Object = readState();
                    if (!liveNative || liveNative.scene !== nativeJob.state.scene ||
                        liveNative.unit !== nativeJob.state.unit ||
                        liveNative.key != nativeJob.original_key) {
                        nativeJob = null;
                        FugasDiagnostics.clearPaths();
                        FugasDiagnostics.setStatus("Native preview cancelled: battle changed.");
                    } else {
                        FugasNativeFlightSearch.pump(nativeJob, 4);
                        if (nativeJob.status == "complete") {
                            var preview:Object = FugasNativeFlightSearch.report(nativeJob);
                            var hitSamples:Array = nativeJob.hits;
                            var totalMain:int = nativeJob.queue.length;
                            var mainUnknown:int = nativeJob.unknown;
                            nativeJob = null;
                            if (preview.status == "native_main_only") {
                                nativeDisplay = {state:liveNative, result:preview,
                                    hits:hitSamples, mainTotal:totalMain,
                                    mainUnknown:mainUnknown,
                                    modelReplayDone:false,
                                    lastLiveAngle:Number(liveNative.current_angle),
                                    mismatchFrames:0};
                                renderNative();
                                var instruction:String =
                                    nativePreviewMessage(liveNative, preview);
                                nativeDisplay.lastMessage = instruction;
                                FugasDiagnostics.setStatus(instruction);
                            } else {
                                FugasDiagnostics.setStatus(String(preview.message));
                            }
                        } else if (nativeJob.status != "running") {
                            FugasDiagnostics.setStatus(String(nativeJob.message));
                            nativeJob = null;
                        } else if (int(nativeJob.checked) >=
                                   int(nativeJob.lastReported) + 25) {
                            nativeJob.lastReported = int(nativeJob.checked);
                            FugasDiagnostics.setStatus("Native main-shell preview only: " +
                                int(nativeJob.checked) + "/" + nativeJob.queue.length +
                                " candidates; not a drowning prediction.");
                        }
                    }
                }
                if (nativeDisplay != null && !requested && !shown) {
                    // readState() deliberately returns null after firing, so
                    // check the ORIGINAL crosshair before invalidating it.
                    // A stale battle key is NOT a real-shot outcome.
                    var activeAim:Boolean = true;
                    try {
                        var aimingCrosshair:Object =
                            nativeDisplay.state.unit.weapon.getCurrentCrosshair();
                        activeAim = aimingCrosshair != null &&
                            Boolean(aimingCrosshair.isActive());
                    } catch (aimReadError:Error) {
                        activeAim = false;
                    }
                    if (!activeAim) {
                        observeNativeShotTransition();
                        return;
                    }
                    // Do not show stale seeded-shard instructions if the
                    // game's RNG advances while the crosshair is still active.
                    if (nativeDisplay.modelRngState != null &&
                        nativeDisplay.modelResult != null &&
                        nativeDisplay.modelResult.status ==
                            "experimental_unverified_full_shot_model") {
                        var currentRng:Object = captureRngState();
                        if (currentRng == null ||
                            Number(currentRng.seed) !=
                                Number(nativeDisplay.modelRngState.seed) ||
                            int(currentRng.counter) !=
                                int(nativeDisplay.modelRngState.counter)) {
                            nativeDisplay = null;
                            FugasDiagnostics.clearPaths();
                            FugasDiagnostics.setStatus(
                                "NATIVE SHARD MODEL INVALIDATED: game RNG " +
                                "changed before firing. Re-run full search. " +
                                "No drowning prediction is reliable.");
                            return;
                        }
                    }
                    var previewState:Object = readState();
                    if (!previewState ||
                        previewState.scene !== nativeDisplay.state.scene ||
                        previewState.key != nativeDisplay.state.key) {
                        nativeDisplay.mismatchFrames =
                            int(nativeDisplay.mismatchFrames) + 1;
                        if (int(nativeDisplay.mismatchFrames) >= 15) {
                            nativeDisplay = null;
                            FugasDiagnostics.clearPaths();
                            FugasDiagnostics.setStatus(
                                "Native aiming snapshot changed without a " +
                                "confirmed shot. Refresh aim; this is NOT " +
                                "evidence of drowning or survival.");
                        }
                    } else {
                        nativeDisplay.mismatchFrames = 0;
                        nativeDisplay.lastLiveAngle =
                            Number(previewState.current_angle);
                        // Camera pan/zoom can change the viewport even while
                        // world state remains stable. Reproject every frame.
                        renderNative();
                        var liveMessage:String = nativePreviewMessage(
                            previewState, nativeDisplay.result,
                            nativeDisplay.modelResult);
                        if (liveMessage != nativeDisplay.lastMessage) {
                            nativeDisplay.lastMessage = liveMessage;
                            FugasDiagnostics.setStatus(liveMessage);
                        }
                    }
                    return;
                }
                if (!requested && !shown) return;
                // On an observed shot, stop showing any previous computed
                // angle as usable. Capture the real frame-by-frame evidence.
                if (shown && observeShotFrame()) return;
                var state:Object = readState();
                if (shown) {
                    if (!state || state.scene !== shown.state.scene || state.key != shown.state.key) {
                        // The AIR scene can report an unstable physics frame
                        // while nothing visible changed. Do not immediately
                        // invalidate aim for a one-frame animation transition.
                        shown.mismatchFrames = int(shown.mismatchFrames) + 1;
                        if (shown.mismatchFrames >= 15) {
                            FugasDiagnostics.clearPaths();
                            var oldTaps:int = int(Math.round(
                                (Number(shown.result.angle) - shown.state.current_angle) /
                                (shown.state.direction * shown.state.angle_step)));
                            FugasDiagnostics.setStatus(
                                "Battle state changed / unstable for 15 frames; previous aim may be STALE.\n" +
                                shotSummary(shown.state, shown.result, oldTaps));
                        }
                    } else {
                        shown.mismatchFrames = 0;
                        shown.state.current_angle = state.current_angle;
                        var taps:int = int(Math.round((Number(shown.result.angle) - state.current_angle) /
                            (state.direction * state.angle_step)));
                        var rngChanged:Boolean = false;
                        if (shown.result.rng_replay == "snapshot_conditioned" &&
                            shown.rng_state != null) {
                            var liveRng:Object = captureRngState();
                            rngChanged = liveRng == null ||
                                Number(liveRng.seed) != Number(shown.rng_state.seed) ||
                                int(liveRng.counter) != int(shown.rng_state.counter);
                        }
                        if (rngChanged) {
                            // Never keep a seed-conditioned aim painted as
                            // usable once the real generator has advanced.
                            FugasDiagnostics.clearPaths();
                            FugasDiagnostics.setStatus(
                                "SNAPSHOT-SEED AIM INVALIDATED before observed shot.\n" +
                                shotSummary(shown.state, shown.result, taps));
                        } else {
                            FugasDiagnostics.setStatus(shotSummary(shown.state, shown.result, taps));
                            render();
                        }
                    }
                }
                if (!requested) return;
                if (!state) {
                    disconnect();
                    FugasDiagnostics.setStatus("Battle is moving or weapon changed. Tap again when stable.");
                    return;
                }
                if (!socket || !socket.connected) {
                    if (getTimer() > deadline) fail("Bridge connection timed out.");
                    return;
                }
                if (pending) {
                    if (getTimer() > deadline) fail("Analysis timed out. Tap again to retry.");
                    return;
                }
                if (state.weapon_hit_count > 0 ||
                    state.weapon == "LaserGun" || state.weapon == "Shotgun") {
                    send(state);
                } else if (FugasMapSync.isReady(state.scene)) send(state);
                else if (scan(state)) send(state);
            } catch (error:Error) { fail(error); }
        }
    }
}
