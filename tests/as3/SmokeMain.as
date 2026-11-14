package {
    import flash.display.Sprite;
    import flash.display.StageScaleMode;
    import flash.events.Event;
    import flash.geom.Point;
    import ru.pragmatix.wormix.controller.Singletons;
    import ru.pragmatix.wormix.physics.Force;
    import ru.pragmatix.wormix.weapons.GroundBreaker;
    import starling.core.Starling;

    [SWF(width="900", height="500", frameRate="30", backgroundColor="#29343D")]
    public class SmokeMain extends Sprite {
        public function SmokeMain() {
            if (stage) start();
            else addEventListener(Event.ADDED_TO_STAGE, start);
        }
        private static function unit(id:String, x:Number, y:Number):Object {
            return {getId:function():String { return id; }, x:x, y:y, width:24, height:36,
                hp:100, speedX:0, speedY:0, disposed:false, stable:true, direction:1};
        }
        private function start(event:Event = null):void {
            stage.scaleMode = StageScaleMode.NO_SCALE;
            Singletons.getFlashStage = function():Object { return stage; };
            var shooter:Object = unit("shooter", 100, 150);
            var target:Object = unit("target", 400, 180);
            shooter.weapon = new GroundBreaker();
            var scene:Object = {sceneW:900, sceneH:300,
                gameObjectProcessor:{isSceneStable:function():Boolean { return true; }},
                getWaterLevel:function():Number { return 230; },
                hitTestPoint:function(x:int, y:int):Boolean {
                    return (x <= 180 && x >= 0 && y >= 168 && y < 300) ||
                        (x >= 350 && x <= 430 && y >= 198 && y <= 215);
                },
                hitTestPermanent:function(x:int, y:int):Boolean { return false; },
                stagePointToGroundPoint:function(p:Point):Point { return new Point(p.x, p.y); }};
            var master:Object = {localTurn:function():Boolean { return true; }, activeUnit:shooter,
                getTurnNumber:function():int { return 1; },
                getEnemies:function(u:Object):Array { return [target]; },
                getAllUnits:function():Array { return [shooter, target]; }};
            Singletons["_-t"] = {scene:scene, gameMaster:master};
            Starling.current = {stage:{stageWidth:900, stageHeight:500}, viewPort:{x:0, y:0, width:900, height:500}};
            Force.getWindPower(); // Keep the real reflection target in the SWF.
            FugasDiagnostics.attach(this);
            FugasDiagnostics.mark("test harness ready");
            FugasAimMod.bootstrap();
        }
    }
}
