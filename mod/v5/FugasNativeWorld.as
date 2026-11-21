package {
    import flash.display.BitmapData;
    import flash.display.BlendMode;
    import flash.display.Shape;
    import flash.display.StageQuality;
    import flash.geom.Matrix;
    import flash.utils.ByteArray;

    /**
     * Private, one-shot AIR bitmap world. No live ground or unit writes.
     * Uses live Scene.hitTestPermanent ONLY as a read-only permanent layer.
     *
     * Rebuilds the same original *unit* vector damageShape and applies
     * shape.scaleX/Y + transform.matrix.translate(tile-local offsets)
     * before AIR's BEST-quality ERASE. The original full ARGB tile content
     * is preserved in our clone. The resulting ground collision remains
     * BitmapData.getPixel()!=0, exactly as original GroundTile.hitTest.
     *
     * Actual game/render-runtime stencil parity is NOT yet measured;
     * original Scene events / UnitPhysicModel remain unverified.
     */
    public final class FugasNativeWorld {
        public static function create(originalTiles:Array, scene:Object,
                                      width:int, height:int, waterY:Number):Object {
            if (originalTiles == null || originalTiles.length == 0 ||
                scene == null || width <= 0 || height <= 0 ||
                !isFinite(waterY))
                throw new Error("missing native terrain, permanent layer, or dimensions");
            var world:Object = {tiles:[], scene:scene,
                width:width, height:height, water_y:waterY,
                explosions:[], source_unchanged:false,
                native_original_stencil_verified:false};
            try {
                var totalPixels:Number = 0;
                for each (var tile:Object in originalTiles) {
                    if (tile == null || !(tile.bitmap is BitmapData))
                        throw new Error("invalid original TileData bitmap");
                    var src:BitmapData = tile.bitmap as BitmapData;
                    if (int(tile.width) != src.width || int(tile.height) != src.height)
                        throw new Error("terrain tile dimensions changed");
                    totalPixels += Number(src.width) * Number(src.height);
                    if (totalPixels > 8 * 1024 * 1024)
                        throw new Error("native clone would exceed 8M terrain pixels");
                    var pixels:ByteArray = src.getPixels(src.rect);
                    world.tiles.push({x:int(tile.x), y:int(tile.y),
                                      source:src, bitmap:src.clone(),
                                      saved:pixels});
                }
                return world;
            } catch (error:Error) {
                close(world);
                throw error;
            }
            // Flex 11.1 does not infer that a caught, rethrown Error exits.
            return null;
        }

        /** Original GroundTile.hitTest uses RGB getPixel()!=0. */
        public static function solid(world:Object, x:int, y:int):Boolean {
            if (x < 0 || y < 0 || x >= int(world.width) || y >= int(world.height))
                return false;
            for each (var tile:Object in world.tiles) {
                if (x >= tile.x && y >= tile.y &&
                    x < tile.x + tile.bitmap.width &&
                    y < tile.y + tile.bitmap.height &&
                    tile.bitmap.getPixel(x - tile.x, y - tile.y) != 0)
                    return true;
            }
            return Boolean(world.scene.hitTestPermanent(x, y));
        }

        /**
         * Source-shaped original SceneGround + GroundTile rendering on
         * PRIVATE copies only, never the actual game ground.
         *
         * The uploaded raster kit confirms the original Shape begins with
         * graphics.beginFill(0); drawCircle(0,0,1); endFill() and is later
         * scaled and translated BEFORE drawWithQuality. Preserve even the
         * original rendering call order; don't approximate as a circle mask.
         */
        public static function carve(world:Object, cx:int, cy:int, radius:Number):void {
            if (!isFinite(radius) || radius <= 0 || radius > 1000 ||
                radius != int(radius))
                throw new Error("invalid native integer crater radius");
            var shape:Shape = new Shape();
            shape.graphics.beginFill(0);
            shape.graphics.drawCircle(0, 0, 1);
            shape.graphics.endFill();
            shape.scaleY = radius;
            shape.scaleX = radius;
            shape.x = cx;
            shape.y = cy;
            for each (var tile:Object in world.tiles) {
                if (cx + radius < tile.x || cx - radius >= tile.x + tile.bitmap.width ||
                    cy + radius < tile.y || cy - radius >= tile.y + tile.bitmap.height)
                    continue;
                // Original GroundTile.drawObjectInBitmapData:
                // matrix.copyFrom(shape.transform.matrix);
                // matrix.translate(-xWithOffset, -yWithOffset);
                var transform:Matrix = new Matrix();
                transform.copyFrom(shape.transform.matrix);
                transform.translate(-int(tile.x), -int(tile.y));
                var bitmap:Object = tile.bitmap;
                // Keep this dynamic to compile against playerglobal 11.1.
                bitmap["drawWithQuality"](shape, transform, null,
                                           BlendMode.ERASE, null, true,
                                           StageQuality.BEST);
            }
            world.explosions.push({x:cx, y:cy, radius:radius});
        }

        /**
         * Always dispose private clones, even when source data has changed.
         * Returns true iff no original TileData bitmap changed since create.
         */
        public static function close(world:Object):Boolean {
            if (world == null || world.tiles == null) return false;
            var unchanged:Boolean = true;
            for each (var tile:Object in world.tiles) {
                try {
                    var bytes:ByteArray = tile.source.getPixels(tile.source.rect);
                    var saved:ByteArray = tile.saved as ByteArray;
                    if (saved == null || saved.length != bytes.length) {
                        unchanged = false;
                    } else {
                        saved.position = bytes.position = 0;
                        while (saved.bytesAvailable > 0) {
                            if (saved.readUnsignedByte() != bytes.readUnsignedByte()) {
                                unchanged = false;
                                break;
                            }
                        }
                    }
                } catch (error:Error) { unchanged = false; }
                try { tile.bitmap.dispose(); } catch (ignored:Error) {
                    unchanged = false;
                }
            }
            world.source_unchanged = unchanged;
            world.tiles = [];
            return unchanged;
        }
    }
}
