package {
    import flash.events.Event;
    import flash.events.IOErrorEvent;
    import flash.events.ProgressEvent;
    import flash.events.SecurityErrorEvent;
    import flash.geom.Rectangle;
    import flash.net.Socket;
    import flash.utils.ByteArray;
    import flash.utils.Endian;
    import flash.utils.getDefinitionByName;
    import flash.utils.getTimer;

    /**
     * One-time original AIR terrain export + versioned live crater patches.
     *
     * This is an optional/background transport. FugasAimMod only sends a
     * cache reference after *every* server-side map update is acknowledged.
     * Failure or missing original ground tiles preserves the original
     * target-ROI snapshot protocol. Never mutates game BitmapData or RNG.
     */
    public final class FugasMapSync {
        private static const B64:String =
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        private static const MAP_PORT:int = 51337;
        private static const ROWS:int = 8;
        private static const TILE_BYTES:int = 65536;
        private static const PATCH_ROWS:int = 32;
        private static var singletons:Object;
        private static var scene:Object;
        private static var tiles:Array = [];
        private static var witnesses:Array = [];
        private static var mapId:String = "";
        private static var sessionId:String = "";
        private static var width:int;
        private static var height:int;
        private static var waterY:Number;
        private static var tilePos:int;
        private static var tileY:int;
        private static var baseY:int;
        private static var hash1:uint = 2166136261;
        private static var hash2:uint = 0x9e3779b9;
        private static var phase:String = "idle";
        private static var conn:Socket;
        private static var waiting:Boolean;
        private static var sentAction:String = "";
        private static var replySize:int = -1;
        private static var revision:int = 0;
        private static var pendingRects:Array = [];
        private static var damageEvent:String = "";
        private static var listenerScene:Object;
        private static var age:int = 0;
        private static var lastPingMs:int = 0;
        private static var currentRect:Object;
        private static var staleReason:String = "";
        private static var initReady:Boolean;

        public static function bootstrap(s:Object):void {
            singletons = s;
            initReady = true;
        }

        public static function registerGround(layer:Object, raw:Array):void {
            // A new original SceneGround.init means a NEW match/map. Do not
            // carry a previous match's patches into this mutable battle.
            stop();
            if (raw == null || raw.length == 0) return;
            tiles = [];
            for each (var tile:Object in raw) {
                try {
                    if (!tile || !tile.bitmapData) continue;
                    var b:Object = tile.bitmapData;
                    var w:int = int(b.width), h:int = int(b.height);
                    if (w < 1 || h < 1 || w > 4096 || h > 4096) continue;
                    tiles.push({bitmap:b, x:int(tile.xWithOffset),
                                y:int(tile.yWithOffset), width:w, height:h});
                } catch (ignored:Error) {}
            }
            if (!tiles.length || tiles.length > 256) {
                phase = "disabled";
                return;
            }
            hash1 = 2166136261;
            hash2 = 0x9e3779b9;
            witnesses = [];
            tilePos = 0;
            phase = "fingerprint";
            age = 0;
        }

        private static function stop():void {
            if (listenerScene != null && damageEvent != "") {
                try { listenerScene.removeEventListener(damageEvent, onGroundDamage); }
                catch (ignoredListener:Error) {}
            }
            listenerScene = null;
            damageEvent = "";
            if (conn != null) {
                try { conn.close(); } catch (ignoredClose:Error) {}
            }
            conn = null;
            waiting = false;
            sentAction = "";
            replySize = -1;
            scene = null;
            tiles = [];
            witnesses = [];
            pendingRects = [];
            currentRect = null;
            mapId = "";
            sessionId = "";
            revision = 0;
            phase = "idle";
            staleReason = "";
        }

        private static function disable(reason:String):void {
            staleReason = reason;
            phase = "disabled";
            waiting = false;
            if (conn != null) {
                try { conn.close(); } catch (ignoredClose:Error) {}
                conn = null;
            }
            FugasDiagnostics.mark("Map cache disabled (ROI fallback): " + reason);
        }

        private static function feed(n:int):void {
            var v:uint = uint(n & 255);
            hash1 ^= v;
            // FNV-1a multiplication modulo 2^32 without FP precision loss.
            hash1 += (hash1 << 1) + (hash1 << 4) +
                     (hash1 << 7) + (hash1 << 8) + (hash1 << 24);
            hash2 ^= (v + (hash2 << 6) + (hash2 >> 2));
            hash2 += (hash2 << 3) + (hash2 << 10);
        }

        private static function feedInt(n:int):void {
            feed(n); feed(n >> 8); feed(n >> 16); feed(n >> 24);
        }

        private static function encodePacked(data:ByteArray):String {
            data.position = 0;
            data.compress();  // Flash zlib default, same as original bridge
            data.position = 0;
            var output:String = "";
            while (data.bytesAvailable > 0) {
                var a:int = data.readUnsignedByte();
                var haveB:Boolean = data.bytesAvailable > 0;
                var b:int = haveB ? data.readUnsignedByte() : 0;
                var haveC:Boolean = data.bytesAvailable > 0;
                var c:int = haveC ? data.readUnsignedByte() : 0;
                output += B64.charAt(a >> 2) +
                          B64.charAt(((a & 3) << 4) | (b >> 4)) +
                          (haveB ? B64.charAt(((b & 15) << 2) | (c >> 6)) : "=") +
                          (haveC ? B64.charAt(c & 63) : "=");
            }
            return output;
        }

        private static function connect():void {
            try {
                conn = new Socket();
                conn.endian = Endian.BIG_ENDIAN;
                conn.addEventListener(Event.CONNECT, onConnect);
                conn.addEventListener(ProgressEvent.SOCKET_DATA, onData);
                conn.addEventListener(IOErrorEvent.IO_ERROR, onError);
                conn.addEventListener(SecurityErrorEvent.SECURITY_ERROR, onError);
                conn.addEventListener(Event.CLOSE, onError);
                conn.connect("127.0.0.1", MAP_PORT);
                phase = "connecting";
            } catch (err:Error) {
                disable("socket: " + err);
            }
        }

        private static function onConnect(e:Event):void {
            if (phase == "connecting") phase = "hello";
        }

        private static function onError(e:Event):void {
            if (e.currentTarget !== conn) return;
            if (phase != "disabled" && phase != "idle")
                disable("connection lost; cannot trust partial map");
        }

        private static function sendPacket(action:String, fields:Object):void {
            if (!conn || !conn.connected || waiting) return;
            try {
                var payload:Object = {type:"map_v1", action:action,
                    map_id:mapId, session_id:sessionId};
                for (var key:String in fields) payload[key] = fields[key];
                var msg:ByteArray = new ByteArray();
                msg.writeUTFBytes(JSON.stringify(payload));
                if (msg.length > 8 * 1024 * 1024)
                    throw new Error("map packet larger than bridge limit");
                conn.writeUnsignedInt(msg.length);
                conn.writeBytes(msg);
                conn.flush();
                waiting = true;
                sentAction = action;
                replySize = -1;
            } catch (err:Error) { disable("send: " + err); }
        }

        private static function onData(e:ProgressEvent):void {
            if (conn == null || !waiting) return;
            try {
                if (replySize < 0) {
                    if (conn.bytesAvailable < 4) return;
                    replySize = conn.readUnsignedInt();
                    if (replySize < 1 || replySize > 65536)
                        throw new Error("invalid map reply length");
                }
                if (conn.bytesAvailable < replySize) return;
                var answer:Object = JSON.parse(conn.readUTFBytes(replySize));
                var sent:String = sentAction;
                waiting = false;
                sentAction = "";
                replySize = -1;
                if (answer.status == "error" ||
                    answer.status == "revision_mismatch" ||
                    answer.status == "map_identity_mismatch") {
                    disable(String(answer.status) + ": " + String(answer.message));
                    return;
                }
                if (sent == "hello") {
                    if (answer.status == "known" && int(answer.revision) == 0) {
                        revision = 0;
                        phase = "ready";
                        lastPingMs = getTimer();
                        FugasDiagnostics.mark("Fixed map reused from Python library: " + mapId);
                    } else if (answer.status == "need_base") {
                        phase = "base_rows";
                        baseY = 0;
                    } else disable("unexpected hello reply " + answer.status);
                } else if (sent == "base_rows") {
                    if (answer.status != "received") disable("base row rejected");
                } else if (sent == "tile_rows") {
                    if (answer.status != "received") disable("ARGB tile rejected");
                } else if (sent == "base_done") {
                    if (answer.status == "ready" && int(answer.revision) == 0) {
                        revision = 0;
                        phase = "ready";
                        lastPingMs = getTimer();
                        FugasDiagnostics.mark("Complete fixed map registered in Python: " + mapId);
                    } else disable("base finalization rejected");
                } else if (sent == "ping") {
                    if (answer.status != "pong" ||
                        int(answer.revision) != revision)
                        disable("map heartbeat did not confirm battle revision");
                    else lastPingMs = getTimer();
                } else if (sent == "patch") {
                    if (answer.status == "patched" &&
                        int(answer.revision) == revision + 1) {
                        revision++;
                        lastPingMs = getTimer();
                        currentRect = null;
                        phase = "ready";
                    } else disable("terrain patch acknowledgment differs");
                }
            } catch (err:Error) { disable("reply: " + err); }
        }

        private static function installDamageHook():Boolean {
            try {
                var klass:Object = getDefinitionByName(
                    "ru.pragmatix.wormix.events::_-U1b");
                damageEvent = String(klass["_-IH"]);
                if (damageEvent == null || damageEvent == "") return false;
                scene.addEventListener(damageEvent, onGroundDamage);
                listenerScene = scene;
                return true;
            } catch (err:Error) {
                FugasDiagnostics.mark("Map event hook unavailable: " + err);
                return false;
            }
            // Flex flow analysis does not infer that try/catch exhausts
            // every execution path.
            return false;
        }

        private static function onGroundDamage(event:*, payload:* = null):void {
            // The original event may be sent BEFORE the AIR ERASE draw.
            // Patches are sampled two ENTER_FRAME ticks later, from the
            // original game bitmap/Scene.hitTestPoint state.
            if (phase == "idle" || phase == "disabled") return;
            if (phase != "ready" && phase != "patching") {
                disable("terrain changed during base map capture");
                return;
            }
            try {
                var data:Object = payload != null ? payload : event.data;
                if (!data || !data.source) return;
                var source:Object = data.source;
                var r:Number = Number(data.power);
                if (!isFinite(r) || r < 0 || r > 1000) {
                    disable("unknown terrain damage radius");
                    return;
                }
                var cx:int = int(Math.round(Number(source.x)));
                var cy:int = int(Math.round(Number(source.y)));
                var left:int = Math.max(0, cx - int(Math.ceil(r)) - 4);
                var top:int = Math.max(0, cy - int(Math.ceil(r)) - 4);
                var right:int = Math.min(width, cx + int(Math.ceil(r)) + 5);
                var bottom:int = Math.min(height, cy + int(Math.ceil(r)) + 5);
                if (left >= right || top >= bottom) return;
                for (var y:int = top; y < bottom; y += PATCH_ROWS)
                    pendingRects.push({x:left, y:y, w:right-left,
                                       h:Math.min(PATCH_ROWS,bottom-y), delay:2});
                if (pendingRects.length > 256)
                    disable("too many pending terrain patches");
            } catch (err:Error) { disable("unreadable terrain damage: " + err); }
        }

        private static function scanBits(x:int, y:int, w:int, h:int):ByteArray {
            var occ:ByteArray = new ByteArray();
            var permanent:ByteArray = new ByteArray();
            for (var yy:int = y; yy < y + h; yy++) {
                var a:int = 0;
                var b:int = 0;
                var bits:int = 0;
                for (var xx:int = x; xx < x + w; xx++) {
                    a = (a << 1) | (Boolean(scene.hitTestPoint(xx, yy)) ? 1 : 0);
                    b = (b << 1) | (Boolean(scene.hitTestPermanent(xx, yy)) ? 1 : 0);
                    bits++;
                    if (bits == 8) {
                        occ.writeByte(a); permanent.writeByte(b);
                        a = 0; b = 0; bits = 0;
                    }
                }
                if (bits != 0) {
                    occ.writeByte(a << (8 - bits));
                    permanent.writeByte(b << (8 - bits));
                }
            }
            occ.writeBytes(permanent);
            occ.position = 0;
            return occ;
        }

        private static function patchTilePixels(rect:Object):Array {
            var out:Array = [];
            for (var i:int = 0; i < tiles.length; i++) {
                var t:Object = tiles[i];
                var x0:int = Math.max(int(rect.x), int(t.x));
                var y0:int = Math.max(int(rect.y), int(t.y));
                var x1:int = Math.min(int(rect.x)+int(rect.w), int(t.x)+int(t.width));
                var y1:int = Math.min(int(rect.y)+int(rect.h), int(t.y)+int(t.height));
                if (x0 >= x1 || y0 >= y1) continue;
                var pixels:ByteArray = t.bitmap.getPixels(
                    new Rectangle(x0-int(t.x), y0-int(t.y), x1-x0, y1-y0));
                out.push({index:i, x:x0-int(t.x), y:y0-int(t.y),
                          width:x1-x0, height:y1-y0,
                          data:encodePacked(pixels)});
            }
            return out;
        }

        public static function pump():void {
            if (!initReady || phase == "idle" || phase == "disabled") return;
            try {
                if (phase == "fingerprint") {
                    var controller:Object = singletons["_-t"];
                    if (!controller || !controller.scene) return;
                    if (scene == null) {
                        scene = controller.scene;
                        width = int(scene.sceneW);
                        height = int(scene.sceneH);
                        waterY = Number(scene.getWaterLevel());
                        if (width < 1 || height < 1 ||
                            Number(width)*height > 16000000 ||
                            !installDamageHook()) {
                            disable("scene geometry or damage hook unsupported");
                            return;
                        }
                        feedInt(width); feedInt(height); feedInt(tiles.length);
                    } else if (scene !== controller.scene) {
                        disable("new scene without ground init");
                        return;
                    }
                    // Initial ground generation runs asynchronously
                    // through the original juggler. A baseline captured
                    // before Scene settles can be blank or incomplete.
                    // Do not fingerprint/export until the original scene
                    // reports a stable, fully initialized frame.
                    try {
                        if (!Boolean(scene.gameObjectProcessor.isSceneStable()))
                            return;
                    } catch (unstable:Error) { return; }
                    if (tilePos < tiles.length) {
                        var t:Object = tiles[tilePos];
                        feedInt(int(t.x)); feedInt(int(t.y));
                        feedInt(int(t.width)); feedInt(int(t.height));
                        var raw:ByteArray = t.bitmap.getPixels(
                            new Rectangle(0, 0, int(t.width), int(t.height)));
                        raw.position = 0;
                        while (raw.bytesAvailable > 0) feed(raw.readUnsignedByte());
                        if (witnesses.length < 256) {
                            var ix:int = int(t.width) >> 1;
                            var iy:int = int(t.height) >> 1;
                            witnesses.push({tile:tilePos, x:ix, y:iy,
                                argb:uint(t.bitmap.getPixel32(ix, iy))});
                        }
                        tilePos++;
                        return;
                    }
                    mapId = "map_" + hash1.toString(16) + "_" +
                            hash2.toString(16) + "_" + tiles.length.toString(16);
                    sessionId = "battle_" + new Date().time.toString(16) +
                                "_" + getTimer().toString(16);
                    tilePos = 0;
                    baseY = 0;
                    connect();
                    return;
                }
                if (scene == null || singletons["_-t"].scene !== scene) {
                    disable("battle scene changed");
                    return;
                }
                if (!conn || !conn.connected || waiting) return;
                if (phase == "hello") {
                    var specs:Array = [];
                    for each (var tile:Object in tiles)
                        specs.push({x:int(tile.x), y:int(tile.y),
                                    width:int(tile.width), height:int(tile.height)});
                    sendPacket("hello", {width:width, height:height, water_y:waterY,
                                         witnesses:witnesses, tiles:specs,
                                         objects:dynamicObjects(scene)});
                } else if (phase == "base_rows") {
                    if (baseY >= height) {
                        phase = "tile_rows";
                        tilePos = 0; tileY = 0;
                    } else {
                        var count:int = Math.min(ROWS, height - baseY);
                        var rows:ByteArray = scanBits(0, baseY, width, count);
                        sendPacket("base_rows", {y:baseY, rows:count,
                                                  data:encodePacked(rows)});
                        baseY += count;
                    }
                } else if (phase == "tile_rows") {
                    if (tilePos >= tiles.length) {
                        phase = "base_done";
                    } else {
                        var current:Object = tiles[tilePos];
                        if (tileY >= int(current.height)) {
                            tilePos++; tileY = 0;
                        } else {
                            var tileRows:int = Math.max(1, Math.min(
                                32, int(TILE_BYTES / (int(current.width)*4))));
                            tileRows = Math.min(tileRows, int(current.height)-tileY);
                            var pixels:ByteArray = current.bitmap.getPixels(
                                new Rectangle(0, tileY, int(current.width), tileRows));
                            sendPacket("tile_rows", {index:tilePos, y:tileY,
                                                      rows:tileRows,
                                                      data:encodePacked(pixels)});
                            tileY += tileRows;
                        }
                    }
                } else if (phase == "base_done") {
                    sendPacket("base_done", {});
                } else if (phase == "ready") {
                    if (pendingRects.length != 0) {
                        // Wait until all queued AIR rendering has completed.
                        var first:Object = pendingRects[0];
                        if (int(first.delay) > 0) {
                            for each (var p:Object in pendingRects)
                                p.delay = Math.max(0, int(p.delay)-1);
                            return;
                        }
                        currentRect = pendingRects.shift();
                        var changes:ByteArray = scanBits(
                            int(currentRect.x), int(currentRect.y),
                            int(currentRect.w), int(currentRect.h));
                        phase = "patching";
                        sendPacket("patch", {revision:revision+1,
                            rect:[currentRect.x,currentRect.y,
                                  currentRect.w,currentRect.h],
                            data:encodePacked(changes),
                            tile_patches:patchTilePixels(currentRect)});
                    } else if (getTimer() - lastPingMs > 3000) {
                        // Detect bridge restarts or lost sessions before
                        // any cached Aim request is permitted.
                        sendPacket("ping", {revision:revision});
                    }
                }
            } catch (err:Error) { disable("terrain scan: " + err); }
        }

        public static function isReady(expectedScene:Object):Boolean {
            return phase == "ready" && conn != null && conn.connected &&
                   !waiting && pendingRects.length == 0 &&
                   scene === expectedScene;
        }

        /**
         * Dynamic game-object observations are sent with EACH Aim request.
         * A library map describes terrain, not crates, mines or movable
         * pickups. Generic objects are diagnostic-only until the Python
         * model includes their collision/activation rules.
         */
        public static function dynamicObjects(expectedScene:Object):Array {
            var result:Array = [];
            if (scene == null || scene !== expectedScene) return result;
            try {
                var cache:Object = scene.gameObjectProcessor.cache;
                var objects:Object = cache.getAllObjects();
                var slot:int = 0;
                for each (var obj:Object in objects) {
                    var idx:int = slot++;
                    if (!obj || Boolean(obj.disposed)) continue;
                    var name:String = String(
                        flash.utils.getQualifiedClassName(obj));
                    var id:String = "";
                    try { id = String(obj.getId()); }
                    catch (ignoredId:Error) {}
                    var x:Number = Number(obj.x), y:Number = Number(obj.y);
                    if (!isFinite(x) || !isFinite(y)) continue;
                    result.push({slot:idx, id:id, kind:name,
                        x:x, y:y, width:Number(obj.width),
                        height:Number(obj.height)});
                    if (result.length >= 256) break;
                }
            } catch (error:Error) {
                FugasDiagnostics.mark("Map dynamic object scan: " + error);
            }
            return result;
        }

        public static function reference():Object {
            return {encoding:"map-library-ref-v1",
                    map_id:mapId, session_id:sessionId, revision:revision};
        }

        public static function status():String {
            return phase + (staleReason != "" ? " / " + staleReason : "");
        }
    }
}