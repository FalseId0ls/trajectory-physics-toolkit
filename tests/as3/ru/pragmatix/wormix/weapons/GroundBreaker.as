package ru.pragmatix.wormix.weapons {
    public dynamic class GroundBreaker {
        private var crosshair:Object;
        public function GroundBreaker() {
            this["_-U1W"] = function(charge:int):Number { return 15 + 30 * charge / 20; };
            crosshair = {isActive:function():Boolean { return true; },
                getAngle:function():Number { return 0; },
                getAngleDelta:function():Number { return Math.PI / 72; }};
            crosshair["_-q1G"] = function():Boolean { return false; };
        }
        public function getCurrentCrosshair():Object { return crosshair; }
        public function getPrimaryAmmo():Object {
            return {damage:{value:50}, damageRadius:{value:90}, explosionRadius:{value:70}};
        }
    }
}
