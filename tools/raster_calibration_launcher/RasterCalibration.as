package {
    import flash.display.BitmapData;
    import flash.display.BlendMode;
    import flash.display.Shape;
    import flash.display.Sprite;
    import flash.display.StageQuality;
    import flash.events.Event;
    import flash.events.MouseEvent;
    import flash.geom.Matrix;
    import flash.geom.Rectangle;
    import flash.net.FileReference;
    import flash.system.Capabilities;
    import flash.text.TextField;
    import flash.text.TextFormat;
    import flash.utils.ByteArray;
    import flash.utils.getTimer;

    /**
     * Launcher-loadable SWF adaptation of the user's Wormix raster kit.
     * No game modification, no sockets and no AIR desktop File dependency.
     * A click on Save JSON exports EXACTLY the schema consumed by
     * flash_raster.Calibration.load(). Use the GAME's AIR runtime.
     */
    public final class RasterCalibration extends Sprite {
        private static const MIN_RADIUS:int = 1;
        private static const MAX_RADIUS:int = 200;
        private static const PER_FRAME:int = 3;
        private static const PAD:int = 4;
        private static const DETAIL_RADII:Array = [20,30,50,55,65,70];
        private static const DETAIL_COLORS:Array =
            [0xFFFFFFFF,0xFF8B5A2B,0xFF404040,0xFF101010,0xFF040404,0xFF010101];
        private static const ALPHABET:String =
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        private var shape:Shape;
        private var report:Object;
        private var stencils:Array = [];
        private var radius:int = MIN_RADIUS;
        private var phase:int = 0;
        private var started:int;
        private var label:TextField;
        private var status:TextField;
        private var saveButton:Sprite;
        private var savedFile:FileReference;

        public function RasterCalibration() {
            graphics.beginFill(0x182735);
            graphics.drawRect(0,0,780,330);
            graphics.endFill();
            label = field(21,0xFFFFFF,10,10,760,35);
            label.text = "Wormix AIR crater raster calibration";
            status = field(14,0xDFE7ED,12,55,752,195);
            status.text = "Measure original AIR unit-circle BEST-quality ERASE behavior.\n" +
                "Run inside the SAME AIR runtime as Wormix; do not fire a weapon.\n" +
                "The generated JSON can be checked with your flash_raster.py kit.";
            saveButton = new Sprite();
            saveButton.buttonMode = true;
            saveButton.mouseChildren = false;
            saveButton.graphics.beginFill(0x218364);
            saveButton.graphics.drawRoundRect(0,0,230,44,9);
            saveButton.graphics.endFill();
            saveButton.x = 12;
            saveButton.y = 267;
            var saveLabel:TextField = field(17,0xFFFFFF,9,8,220,30);
            saveLabel.text = "Save calibration JSON";
            saveButton.addChild(saveLabel);
            saveButton.addEventListener(MouseEvent.CLICK, saveJson);
            saveButton.visible = false;
            addChild(saveButton);
            started = getTimer();
            shape = new Shape();
            shape.graphics.beginFill(0);
            shape.graphics.drawCircle(0,0,1);
            shape.graphics.endFill();
            report = {
                format:"wormix-raster-calibration-v1",
                environment:{
                    version:Capabilities.version, os:Capabilities.os,
                    manufacturer:Capabilities.manufacturer,
                    player_type:Capabilities.playerType,
                    debugger:Capabilities.isDebugger,
                    built_for:"standalone launcher SWF; export via FileReference.save",
                    source:"user-supplied wormix-raster-kit.zip"
                },
                unit_shape:{bounds:[-1,-1,2,2],
                    graphics_data_error:"Graphics.readGraphicsData not required for calibration output"},
                pad:PAD, stencils:stencils
            };
            progress("Measuring 200 actual AIR raster stencils...");
            addEventListener(Event.ENTER_FRAME, onFrame);
        }

        private function field(size:int,color:uint,x:int,y:int,w:int,h:int):TextField {
            var f:TextField = new TextField();
            f.defaultTextFormat = new TextFormat("_sans",size,color);
            f.x=x; f.y=y; f.width=w; f.height=h;
            f.multiline=true; f.wordWrap=true;
            f.mouseEnabled=false;
            addChild(f);
            return f;
        }

        private function progress(line:String):void {
            status.text = line + "\n" +
                "Runtime: " + Capabilities.version +
                "\nThis reads pixels from private bitmaps, not Wormix's live terrain.";
        }

        private function onFrame(e:Event):void {
            try {
                if (phase == 0) {
                    for (var i:int=0; i<PER_FRAME && radius<=MAX_RADIUS; i++) {
                        stencils.push(stencilRecord(radius));
                        radius++;
                    }
                    progress("Stencil " + (radius-1) + "/" + MAX_RADIUS +
                             ": unit Shape + pixel ARGB, no circle approximation");
                    if (radius>MAX_RADIUS) phase=1;
                } else if (phase == 1) {
                    progress("Measuring tile offset and boundary invariance...");
                    report.position_tests = positionTests();
                    phase=2;
                } else if (phase == 2) {
                    progress("Measuring Flash ERASE / RGB and alpha arithmetic...");
                    report.erase_table = eraseTable();
                    phase=3;
                } else if (phase == 3) {
                    progress("Measuring sequential overlapping craters...");
                    report.composition_tests = compositionTests();
                    phase=4;
                } else {
                    done();
                }
            } catch (err:Error) {
                report.fatal_error = String(err.getStackTrace() || err.message);
                progress("CALIBRATION ERROR: " + String(err) +
                         "\nSave the partial JSON to diagnose runtime support.");
                done();
            }
        }

        private function done():void {
            removeEventListener(Event.ENTER_FRAME,onFrame);
            report.elapsed_ms = getTimer()-started;
            progress((report.hasOwnProperty("fatal_error") ?
                "Partial calibration; runtime error recorded." :
                "Calibration complete: 200 radii, ERASE table, offsets, overlaps.") +
                "\nClick SAVE below and send the JSON file back for parity testing.");
            saveButton.visible=true;
        }

        private function eraseCrater(bd:BitmapData,cx:int,cy:int,r:int,
                                     offX:int=0,offY:int=0,mode:String=null):void {
            // Exact original draw sequence; private vector Shape.
            shape.scaleY = r;
            shape.scaleX = r;
            shape.x = cx;
            shape.y = cy;
            var m:Matrix = new Matrix();
            m.copyFrom(shape.transform.matrix);
            m.translate(-offX,-offY);
            // playerglobal 11.1 lacks the newer AIR static declaration.
            // AIR's real drawWithQuality implementation runs at runtime.
            Object(bd)["drawWithQuality"](
                shape,m,null,mode==null?BlendMode.ERASE:mode,
                null,true,StageQuality.BEST);
        }

        private function stencilRecord(r:int):Object {
            var n:int=2*r+1+2*PAD, center:int=r+PAD;
            var rec:Object={radius:r,size:n,center:center};
            var bd:BitmapData=new BitmapData(n,n,true,0xFFFFFFFF);
            eraseCrater(bd,center,center,r);
            var after:ByteArray=bd.getPixels(bd.rect);
            rec.erase_white_alpha=pack(channel(after,0));
            rec.erase_white_rgb_changed=rgbChanged(after,0xFFFFFF);
            bd.dispose();
            bd=new BitmapData(n,n,true,0x00000000);
            eraseCrater(bd,center,center,r,0,0,BlendMode.NORMAL);
            rec.coverage_alpha=pack(channel(bd.getPixels(bd.rect),0));
            bd.dispose();
            if (DETAIL_RADII.indexOf(r)>=0) {
                rec.detail=[];
                for each (var color:uint in DETAIL_COLORS) {
                    bd=new BitmapData(n,n,true,color);
                    eraseCrater(bd,center,center,r);
                    rec.detail.push({fill:color,argb:pack(bd.getPixels(bd.rect))});
                    bd.dispose();
                }
            }
            return rec;
        }

        private function positionTests():Array {
            var output:Array=[];
            var cases:Array=[[256,256,128,128,0,0],
                [256,256,4,6,0,0],[256,256,252,230,0,0],
                [300,200,2900,1450,2800,1400]];
            for each (var rad:int in [55,70]) {
                var n:int=2*rad+1+2*PAD;
                var center:int=rad+PAD;
                var ref:BitmapData=new BitmapData(n,n,true,0xFFFFFFFF);
                eraseCrater(ref,center,center,rad);
                var expected:ByteArray=channel(ref.getPixels(ref.rect),0);
                ref.dispose();
                for each (var cs:Array in cases) {
                    var bd:BitmapData=new BitmapData(int(cs[0]),int(cs[1]),true,0xFFFFFFFF);
                    eraseCrater(bd,int(cs[2]),int(cs[3]),rad,int(cs[4]),int(cs[5]));
                    var lx:int=int(cs[2])-int(cs[4]),ly:int=int(cs[3])-int(cs[5]);
                    var mism:int=0, checked:int=0, maxDiff:int=0;
                    for (var dy:int=-rad-PAD;dy<=rad+PAD;dy++) {
                        if (ly+dy<0||ly+dy>=bd.height) continue;
                        for (var dx:int=-rad-PAD;dx<=rad+PAD;dx++) {
                            if (lx+dx<0||lx+dx>=bd.width) continue;
                            var got:int=(bd.getPixel32(lx+dx,ly+dy)>>>24)&255;
                            var want:int=expected[(dy+center)*n+dx+center];
                            checked++;
                            if (got!=want) {
                                mism++;
                                maxDiff=Math.max(maxDiff,Math.abs(got-want));
                            }
                        }
                    }
                    output.push({radius:rad,bitmap:[cs[0],cs[1]],
                        world:[cs[2],cs[3]],offset:[cs[4],cs[5]],
                        checked:checked,mismatches:mism,max_alpha_diff:maxDiff});
                    bd.dispose();
                }
            }
            return output;
        }

        private function eraseTable():Object {
            var dstAlphas:Array=[255,254,240,200,128,100,64,32,16,8,4,2,1];
            var dstColors:Array=[0x010101,0x020202,0x030303,0x040404,
                0x080808,0x0F0F0F,0x101010,0x1F1F1F,0x202020,
                0x404040,0x7F7F7F,0x808080,0xFFFFFF,0x010000,
                0x000100,0x000001,0xFF0000,0x8B5A2B];
            var rows:int=dstAlphas.length*dstColors.length;
            var bd:BitmapData=new BitmapData(256,rows,true,0);
            var meta:Array=[];
            var row:int=0,k:int=0;
            for each (var alpha:int in dstAlphas) {
                for each (var color:uint in dstColors) {
                    var v:uint=(uint(alpha)<<24)|color;
                    for (k=0;k<256;k++) bd.setPixel32(k,row,v);
                    meta.push({alpha:alpha,rgb:color,set_value:v});
                    row++;
                }
            }
            var before:ByteArray=bd.getPixels(bd.rect);
            Object(bd)["drawWithQuality"](bars(rows),null,null,BlendMode.ERASE,
                                           null,true,StageQuality.BEST);
            var after:ByteArray=bd.getPixels(bd.rect);
            var spot:Array=[];
            for (row=0;row<rows;row+=7)
                for (k=0;k<256;k+=17)
                    spot.push([k,row,bd.getPixel32(k,row),bd.getPixel(k,row)]);
            bd.dispose();

            var lut:BitmapData=new BitmapData(256,256,true,0);
            for (row=0;row<256;row++) {
                var lv:uint=(uint(row)<<24)|0xFFFFFF;
                for (k=0;k<256;k++) lut.setPixel32(k,row,lv);
            }
            var lutBefore:ByteArray=channel(lut.getPixels(lut.rect),0);
            Object(lut)["drawWithQuality"](bars(256),null,null,BlendMode.ERASE,
                                            null,true,StageQuality.BEST);
            var lutAfter:ByteArray=channel(lut.getPixels(lut.rect),0);
            lut.dispose();
            var probe:BitmapData=new BitmapData(256,1,true,0);
            Object(probe)["drawWithQuality"](bars(1),null,null,BlendMode.NORMAL,
                                              null,true,StageQuality.BEST);
            var src:ByteArray=channel(probe.getPixels(probe.rect),0);
            probe.dispose();
            return {width:256,rows:meta,fill_alpha:"k/255 for column k",
                source_alpha:pack(src),before_argb:pack(before),
                after_argb:pack(after),getpixel_spot_checks:spot,
                alpha_lut_before:pack(lutBefore),
                alpha_lut_after:pack(lutAfter)};
        }

        private function bars(h:int):Shape {
            var s:Shape=new Shape();
            for (var k:int=0;k<256;k++) {
                s.graphics.beginFill(0,k/255);
                s.graphics.drawRect(k,0,1,h);
                s.graphics.endFill();
            }
            return s;
        }

        private function compositionTests():Array {
            var output:Array=[];
            var craters:Array=[[120,120,55],[160,130,55],
                               [140,190,70],[90,170,30],[120,120,55]];
            for each (var pattern:String in ["white","pattern"]) {
                var bd:BitmapData=new BitmapData(256,256,true,0xFFFFFFFF);
                if (pattern=="pattern") {
                    for (var y:int=0;y<256;y++) for (var x:int=0;x<256;x++) {
                        var rr:uint=(x*7)&255,gg:uint=(y*13)&255;
                        var bb:uint=((x+y)*5)&255;
                        bd.setPixel32(x,y,0xFF000000|(rr<<16)|(gg<<8)|bb);
                    }
                }
                var states:Array=[pack(bd.getPixels(bd.rect))];
                for each (var c:Array in craters) {
                    eraseCrater(bd,int(c[0]),int(c[1]),int(c[2]));
                    states.push(pack(bd.getPixels(bd.rect)));
                }
                output.push({fill:pattern,width:256,height:256,
                    craters:craters,states_argb:states});
                bd.dispose();
            }
            return output;
        }

        private function saveJson(e:MouseEvent):void {
            try {
                if (report == null || phase < 4) return;
                savedFile=new FileReference();
                var data:String=JSON.stringify(report);
                savedFile.save(data,"wormix-raster-calibration.json");
                progress("Save dialog opened for wormix-raster-calibration.json (" +
                         Math.round(data.length/1024) + " KiB).\n" +
                         "Send this JSON back with a game shot trace.");
            } catch (err:Error) {
                progress("Save failed: " + err.message + "\n" +
                         "Run the SWF in an AIR-capable launcher with file-save permission.");
            }
        }

        private static function channel(argb:ByteArray,offset:int):ByteArray {
            var out:ByteArray=new ByteArray();
            var n:int=argb.length>>2;
            for (var i:int=0;i<n;i++) out.writeByte(argb[(i<<2)+offset]);
            return out;
        }

        private static function rgbChanged(argb:ByteArray,rgb:uint):int {
            var changed:int=0,n:int=argb.length>>2;
            for (var i:int=0;i<n;i++) {
                var j:int=i<<2;
                if (argb[j]==0) continue;
                var got:uint=(uint(argb[j+1])<<16)|
                    (uint(argb[j+2])<<8)|uint(argb[j+3]);
                if (got!=rgb) changed++;
            }
            return changed;
        }

        private static function pack(b:ByteArray):String {
            var c:ByteArray=new ByteArray();
            c.writeBytes(b);
            c.compress();
            return b64(c);
        }

        private static function b64(src:ByteArray):String {
            var codes:Vector.<int>=new Vector.<int>(64,true);
            for (var k:int=0;k<64;k++) codes[k]=ALPHABET.charCodeAt(k);
            var out:ByteArray=new ByteArray(),n:int=src.length,i:int=0,v:int;
            while (i+2<n) {
                v=(src[i]<<16)|(src[i+1]<<8)|src[i+2];
                out.writeByte(codes[(v>>18)&63]);
                out.writeByte(codes[(v>>12)&63]);
                out.writeByte(codes[(v>>6)&63]);
                out.writeByte(codes[v&63]);
                i+=3;
            }
            if (n-i==1) {
                v=src[i]<<16;
                out.writeByte(codes[(v>>18)&63]);
                out.writeByte(codes[(v>>12)&63]);
                out.writeByte(61);out.writeByte(61);
            } else if (n-i==2) {
                v=(src[i]<<16)|(src[i+1]<<8);
                out.writeByte(codes[(v>>18)&63]);
                out.writeByte(codes[(v>>12)&63]);
                out.writeByte(codes[(v>>6)&63]);out.writeByte(61);
            }
            out.position=0;
            return out.readUTFBytes(out.length);
        }
    }
}
