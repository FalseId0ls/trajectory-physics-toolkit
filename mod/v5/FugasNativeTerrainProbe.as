package {
    import flash.display.BitmapData;
    import flash.display.BlendMode;
    import flash.display.Sprite;
    import flash.display.StageQuality;
    import flash.geom.Matrix;
    import flash.utils.getTimer;

    /**
     * EXPERIMENTAL native AIR crater/collision sandbox, NOT a whole-shot replay.
     *
     * Every TileData bitmap is cloned before any draw. The source tiles,
     * Scene, units, RNG and event queues are never mutated. The stencil is a
     * unit circle rendered by AIR at BEST quality; equivalence to the game's
     * original damageShape, transforms and scene scheduling is UNVERIFIED.
     *
     * Events are observed, externally supplied explosion centers, NOT
     * projectiles predicted by this class. No shooter/target HP or drowning
     * outcomes are claimed.
     */
    public final class FugasNativeTerrainProbe {
        private static function finiteNumber(value:*, field:String):Number {
            var n:Number = Number(value);
            if (value === null || !isFinite(n)) throw new Error("Invalid " + field);
            return n;
        }

        public static function replay(sourceTiles:Array, events:Array, probes:Array):Object {
            if (sourceTiles == null || sourceTiles.length == 0)
                return {status:"unsupported", reason:"original TileData bitmaps unavailable"};
            if (events == null || events.length == 0 || events.length > 64)
                return {status:"unsupported", reason:"expected 1..64 recorded crater events"};
            if (probes == null || probes.length == 0 || probes.length > 250000)
                return {status:"unsupported", reason:"expected 1..250000 oracle pixel probes"};

            var started:int = getTimer();
            var privateTiles:Array = [];
            var sourceFingerprints:Array = [];
            var tile:Object;
            var copy:BitmapData;
            try {
                for each (tile in sourceTiles) {
                    if (tile == null || !(tile.bitmap is BitmapData))
                        throw new Error("non-BitmapData original terrain tile");
                    var original:BitmapData = tile.bitmap as BitmapData;
                    if (original.width != int(tile.width) || original.height != int(tile.height))
                        throw new Error("tile geometry changed while capturing");
                    copy = original.clone();
                    privateTiles.push({x:int(tile.x), y:int(tile.y), bitmap:copy,
                                       original:original, source:tile});
                    // Fingerprint full source bytes, not simply a few selected pixels.
                    sourceFingerprints.push(original.getPixels(original.rect));
                }

                var stencil:Sprite = new Sprite();
                stencil.graphics.beginFill(0xFFFFFF, 1);
                stencil.graphics.drawCircle(0, 0, 1);
                stencil.graphics.endFill();
                var outputs:Array = [];
                var mismatches:int = 0, checked:int = 0;
                var event:Object, radius:Number, px:Number, py:Number;
                for (var eventIndex:int = 0; eventIndex < events.length; eventIndex++) {
                    event = events[eventIndex];
                    if (event == null) throw new Error("missing event " + eventIndex);
                    px = finiteNumber(event.x, "event.x");
                    py = finiteNumber(event.y, "event.y");
                    radius = finiteNumber(event.radius, "event.radius");
                    if (radius <= 0 || radius > 1000) throw new Error("invalid crater radius");
                    var touched:int = 0;
                    for each (tile in privateTiles) {
                        var x0:Number = Number(tile.x), y0:Number = Number(tile.y);
                        if (px + radius < x0 || px - radius >= x0 + tile.bitmap.width ||
                            py + radius < y0 || py - radius >= y0 + tile.bitmap.height)
                            continue;
                        // Apply AIR's native raster operation ONLY to private clones.
                        var matrix:Matrix = new Matrix(radius, 0, 0, radius, px - x0, py - y0);
                        tile.bitmap.drawWithQuality(stencil, matrix, null,
                                                    BlendMode.ERASE, null, true,
                                                    StageQuality.BEST);
                        touched++;
                    }
                    outputs.push({event_index:eventIndex, x:px, y:py, radius:radius,
                                  tiles_touched:touched});
                }

                var comparison:Array = [];
                for each (var p:Object in probes) {
                    if (p == null) throw new Error("null probe");
                    var x:int = int(finiteNumber(p.x, "probe.x"));
                    var y:int = int(finiteNumber(p.y, "probe.y"));
                    var found:Boolean = false, solid:Boolean = false;
                    for each (tile in privateTiles) {
                        if (x >= tile.x && y >= tile.y &&
                            x < tile.x + tile.bitmap.width &&
                            y < tile.y + tile.bitmap.height) {
                            // Original GroundTile.hitTest predicate: getPixel != 0.
                            solid = tile.bitmap.getPixel(x - tile.x, y - tile.y) != 0;
                            found = true;
                            break;
                        }
                    }
                    if (!found) throw new Error("probe outside captured tiles: " + x + "," + y);
                    var observed:Object = {x:x, y:y, solid:solid};
                    if (p.hasOwnProperty("expected_solid")) {
                        checked++;
                        observed.expected_solid = Boolean(p.expected_solid);
                        observed.matches = solid == observed.expected_solid;
                        if (!observed.matches) mismatches++;
                    }
                    comparison.push(observed);
                }

                // Restore nothing: source was never modified. Verify source
                // pixels remained identical across every tile.
                for (var i:int = 0; i < privateTiles.length; i++) {
                    var a:flash.utils.ByteArray = sourceFingerprints[i];
                    var b:flash.utils.ByteArray =
                        privateTiles[i].original.getPixels(privateTiles[i].original.rect);
                    if (a.length != b.length) throw new Error("source terrain changed length");
                    a.position = b.position = 0;
                    while (a.bytesAvailable) {
                        if (a.readUnsignedByte() != b.readUnsignedByte())
                            throw new Error("LIVE TERRAIN MUTATED during replay");
                    }
                }
                return {
                    status: "experimental_terrain_only",
                    native_air_raster: true,
                    native_game_damage_shape_verified: false,
                    native_game_physics_verified: false,
                    isolated_source_terrain: true,
                    event_count: events.length, tiles_cloned: privateTiles.length,
                    events: outputs, probes: comparison,
                    probes_compared: checked, mismatches: mismatches,
                    elapsed_ms: getTimer() - started
                };
            } catch (error:Error) {
                return {status:"unsupported", reason:String(error),
                        native_game_physics_verified:false,
                        isolated_source_terrain:false};
            } finally {
                for each (tile in privateTiles) {
                    try { tile.bitmap.dispose(); } catch (ignored:Error) {}
                }
            }
            return {status:"unsupported", reason:"Native terrain probe exited without a result",
                    native_game_physics_verified:false,
                    isolated_source_terrain:false};
        }
    }
}
