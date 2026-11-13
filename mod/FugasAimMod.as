package {
    import flash.events.Event;
    import flash.events.IOErrorEvent;
    import flash.events.ProgressEvent;
    import flash.events.SecurityErrorEvent;
    import flash.net.Socket;
    import flash.utils.ByteArray;
    import flash.utils.Endian;
    import flash.utils.getDefinitionByName;
    import flash.utils.getQualifiedClassName;
    import flash.utils.getTimer;

    /** Live bridge for the supplied Wormix build. Never charges or fires. */
    public final class FugasAimMod {
        private static const PORT:int = 51337;
        private static const MAX_REPLY:int = 128;
        private static const MAX_REQUEST:int = 8 * 1024 * 1024;
        private static const MAX_PIXELS:int = 16 * 1024 * 1024;
        private static const RETRY_MS:int = 3000;
        private static const TIMEOUT_MS:int = 10000;
        private static const SNAPSHOT_MS:int = 2000;
        private static var bootstrapped:Boolean = false;
        private static var singletons:Object;
        private static var force:Object;
        private static var bridgeSocket:Socket;
        private static var connecting:Boolean = false;
        private static var retryAt:int = 0;
        private static var nextSend:int = 0;
        private static var replyLength:int = -1;
        private static var serial:uint = 0;
        private static var epoch:uint = 0;
        private static var cached:Object;
        private static var capture:Object;
        private static var pending:Object;
        private static var replyAngle:Number = NaN;
        private static var lastError:int = -10000;

        public static function bootstrap():void {
            if (bootstrapped) return;
            try {
                singletons = getDefinitionByName("ru.pragmatix.wormix.controller.Singletons");
                force = getDefinitionByName("ru.pragmatix.wormix.physics.Force");
                singletons.getFlashStage().addEventListener(Event.ENTER_FRAME, onEnterFrame);
                bootstrapped = true;
                trace("FugasAimMod v3: bridge ready; full-power GroundBreaker only");
            } catch (error:Error) { logError(error); }
        }

        private static function logError(error:Object):void {
            if (getTimer() - lastError >= RETRY_MS) {
                trace("FugasAimMod: " + error);
                lastError = getTimer();
            }
        }

        private static function disconnect():void {
            if (bridgeSocket) {
                bridgeSocket.removeEventListener(Event.CONNECT, onConnect);
                bridgeSocket.removeEventListener(Event.CLOSE, onSocketError);
                // Keep error listeners on the retiring socket to consume a
                // connection failure already queued before close().
                bridgeSocket.removeEventListener(ProgressEvent.SOCKET_DATA, onData);
                try { bridgeSocket.close(); } catch (ignored:Error) {}
            }
            bridgeSocket = null;
            connecting = false;
            pending = null;
            replyAngle = NaN;
            replyLength = -1;
            epoch++;
            cached = null;
            capture = null;
            retryAt = getTimer() + RETRY_MS;
        }

        private static function connect():void {
            try {
                bridgeSocket = new Socket();
                bridgeSocket.endian = Endian.BIG_ENDIAN;
                bridgeSocket.addEventListener(Event.CONNECT, onConnect);
                bridgeSocket.addEventListener(Event.CLOSE, onSocketError);
                bridgeSocket.addEventListener(IOErrorEvent.IO_ERROR, onSocketError);
                bridgeSocket.addEventListener(SecurityErrorEvent.SECURITY_ERROR, onSocketError);
                bridgeSocket.addEventListener(ProgressEvent.SOCKET_DATA, onData);
                connecting = true;
                retryAt = getTimer() + TIMEOUT_MS;
                bridgeSocket.connect("127.0.0.1", PORT);
            } catch (error:Error) { logError(error); disconnect(); }
        }

        private static function onConnect(event:Event):void {
            connecting = false;
            trace("FugasAimMod: bridge connected");
        }

        private static function onSocketError(event:Event):void {
            if (event.currentTarget !== bridgeSocket) return;
            logError(event);
            disconnect();
        }

        // A prefix may arrive separately from its body. Never block ENTER_FRAME.
        private static function onData(event:ProgressEvent):void {
            try {
                if (replyLength < 0) {
                    if (bridgeSocket.bytesAvailable < 4) return;
                    replyLength = bridgeSocket.readUnsignedInt();
                    if (replyLength < 1 || replyLength > MAX_REPLY) throw new Error("invalid reply length");
                }
                if (bridgeSocket.bytesAvailable < replyLength) return;
                var reply:* = JSON.parse(bridgeSocket.readUTFBytes(replyLength));
                replyLength = -1;
                if (!pending || !isNaN(replyAngle)) throw new Error("unsolicited reply");
                if (reply === null) {
                    trace("FugasAimMod: no supported shot at full power");
                    pending = null;
                } else {
                    if (!(reply is Number) || !isFinite(Number(reply))) throw new Error("invalid angle");
                    replyAngle = Number(reply);
                }
                if (bridgeSocket.bytesAvailable != 0) throw new Error("extra reply data");
            } catch (error:Error) { logError(error); disconnect(); }
        }

        private static function describeUnit(unit:Object, enemy:Boolean):Object {
            return {id:String(unit.getId()), x:Number(unit.x), y:Number(unit.y),
                width:Number(unit.width), height:Number(unit.height), hp:Number(unit.hp),
                speed_x:Number(unit.speedX), speed_y:Number(unit.speedY), enemy:enemy};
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
            if (getQualifiedClassName(weapon) != "ru.pragmatix.wormix.weapons::GroundBreaker") return null;
            var crosshair:Object = weapon.getCurrentCrosshair();
            if (!crosshair || !crosshair.isActive() || crosshair["_-q1G"]()) return null;
            var enemies:Object = master.getEnemies(unit);
            var all:Object = master.getAllUnits();
            var worms:Array = [];
            for each (var other:Object in all) {
                if (other && !other.disposed) worms.push(describeUnit(other, enemies.indexOf(other) >= 0));
            }
            var shooter:Object = describeUnit(unit, false);
            var direction:int = int(unit.direction);
            var angle:Number = Number(crosshair.getAngle());
            var step:Number = Number(crosshair.getAngleDelta());
            var charge:int = 20; // ChargingCrosshair.MAX_POWER, confirmed in this build.
            var power:Number = Number(weapon["_-U1W"](charge));
            var ammo:Object = weapon.getPrimaryAmmo();
            var width:int = int(scene.sceneW);
            var height:int = int(scene.sceneH);
            if (width <= 0 || height <= 0 || Number(width) * height > MAX_PIXELS ||
                !isFinite(angle) || !isFinite(step) || step <= 0 ||
                (direction != 1 && direction != -1) || power < 15 || power > 45) return null;
            var state:Object = {scene:scene, unit:unit, crosshair:crosshair,
                width:width, height:height, water_y:Number(scene.getWaterLevel()),
                turn:int(master.getTurnNumber()), shooter:shooter, worms:worms,
                wind_power:int(force.getWindPower()), gravity:Number(force.GRAVITY.ay),
                wind_ax:Number(force.WIND.ax), angle:angle, step:step,
                direction:direction, power:power, charge:charge,
                damage:Number(ammo.damage.value), damage_radius:Number(ammo.damageRadius.value),
                explosion_radius:Number(ammo.explosionRadius.value)};
            // Aim itself can change during terrain capture; all physical inputs must agree.
            state.key = JSON.stringify([epoch, state.turn, width, height, state.water_y,
                shooter, worms, direction, power, step, state.wind_power, state.gravity, state.wind_ax,
                state.damage, state.damage_radius, state.explosion_radius]);
            return state;
        }

        private static function base64(bytes:ByteArray):String {
            const alphabet:String = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
            var parts:Array = [];
            bytes.position = 0;
            while (bytes.bytesAvailable) {
                var remaining:int = bytes.bytesAvailable;
                var a:int = bytes.readUnsignedByte();
                var b:int = remaining > 1 ? bytes.readUnsignedByte() : 0;
                var c:int = remaining > 2 ? bytes.readUnsignedByte() : 0;
                parts.push(alphabet.charAt(a >> 2) + alphabet.charAt(((a & 3) << 4) | (b >> 4)) +
                    (remaining > 1 ? alphabet.charAt(((b & 15) << 2) | (c >> 6)) : "=") +
                    (remaining > 2 ? alphabet.charAt(c & 63) : "="));
            }
            return parts.join("");
        }

        private static function captureTerrain(state:Object):Boolean {
            if (cached && cached.scene === state.scene && cached.key == state.key) return true;
            if (!capture || capture.scene !== state.scene || capture.key != state.key) {
                capture = {scene:state.scene, key:state.key, x:0, y:0, byte:0, bits:0,
                    bytes:new ByteArray()};
            }
            var started:int = getTimer();
            var count:int = 0;
            // Full row-padded, MSB-first occupancy bitset, with a ~4 ms/frame budget.
            while (capture.y < state.height && count < 65536) {
                capture.byte = (capture.byte << 1) |
                    (state.scene.hitTestPoint(capture.x, capture.y) ? 1 : 0);
                capture.bits++;
                capture.x++;
                count++;
                if (capture.bits == 8 || capture.x == state.width) {
                    capture.bytes.writeByte(capture.byte << (8 - capture.bits));
                    capture.bits = 0;
                    capture.byte = 0;
                }
                if (capture.x == state.width) { capture.x = 0; capture.y++; }
                if ((count & 255) == 0 && getTimer() - started >= 4) break;
            }
            if (capture.y < state.height) return false;
            capture.bytes.compress();
            cached = {scene:state.scene, key:state.key, data:base64(capture.bytes)};
            capture = null;
            trace("FugasAimMod: terrain captured " + state.width + "x" + state.height);
            return true;
        }

        private static function sendSnapshot(state:Object):void {
            var snapshot:Object = {version:1, id:++serial, turn:state.turn,
                shooter:state.shooter, worms:state.worms, direction:state.direction,
                current_angle:state.angle, angle_step:state.step,
                weapon:"GroundBreaker", power:state.power, charge:state.charge,
                damage:state.damage, damage_radius:state.damage_radius, explosion_radius:state.explosion_radius,
                gravity:state.gravity, wind_power:state.wind_power, wind_ax:state.wind_ax,
                terrain:{width:state.width, height:state.height, water_y:state.water_y,
                    encoding:"zlib-base64-bitset-msb", data:cached.data}};
            var payload:ByteArray = new ByteArray();
            payload.writeUTFBytes(JSON.stringify(snapshot));
            if (payload.length > MAX_REQUEST) throw new Error("snapshot too large");
            pending = state;
            pending.sentAt = getTimer();
            pending.applyAt = 0;
            bridgeSocket.writeUnsignedInt(payload.length);
            bridgeSocket.writeBytes(payload);
            bridgeSocket.flush();
            nextSend = getTimer() + SNAPSHOT_MS;
        }

        private static function tryApply(state:Object):void {
            if (!pending || isNaN(replyAngle)) return;
            var saved:Object = pending;
            if (!state || state.scene !== saved.scene || state.unit !== saved.unit ||
                state.crosshair !== saved.crosshair || state.key != saved.key ||
                Math.abs(state.angle - saved.angle) > 0.000001) {
                pending = null; replyAngle = NaN;
                trace("FugasAimMod: discarded stale aim");
                return;
            }
            var localAngle:Number = state.direction == 1 ? replyAngle : Math.PI - replyAngle;
            var steps:Number = (replyAngle - saved.angle) / state.step;
            if (Math.abs(localAngle) > Math.PI / 2 + 0.000001 ||
                Math.abs(steps - Math.round(steps)) > 0.00001) throw new Error("unreachable angle");
            if (saved.applyAt == 0) saved.applyAt = getTimer();
            state.crosshair.setAngle(replyAngle);
            if (Math.abs(Number(state.crosshair.getAngle()) - replyAngle) < 0.000001) {
                trace("FugasAimMod: applied full-power angle " + replyAngle);
                pending = null; replyAngle = NaN;
            } else if (getTimer() - saved.applyAt > 500) {
                pending = null; replyAngle = NaN;
                trace("FugasAimMod: setter did not accept angle");
            }
        }

        private static function onEnterFrame(event:Event):void {
            try {
                if (!bridgeSocket) {
                    if (getTimer() >= retryAt) connect();
                    return;
                }
                if (!bridgeSocket.connected) {
                    if (connecting && getTimer() >= retryAt) disconnect();
                    return;
                }
                var state:Object = readState();
                if (!state) { epoch++; cached = null; capture = null; }
                tryApply(state);
                if (pending) {
                    if (getTimer() - pending.sentAt > TIMEOUT_MS) {
                        logError("bridge response timeout"); disconnect();
                    }
                    return;
                }
                if (!state || getTimer() < nextSend) return;
                if (captureTerrain(state)) sendSnapshot(state);
            } catch (error:Error) {
                logError(error);
                cached = null; capture = null;
                disconnect();
            }
        }
    }
}
