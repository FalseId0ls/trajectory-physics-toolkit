package {
    import flash.utils.describeType;
    import flash.utils.getDefinitionByName;
    import flash.utils.getQualifiedClassName;

    /**
     * Read-only runtime inventory for isolating ORIGINAL AIR physics classes.
     * This never constructs models, sets private game state, or dispatches a
     * Scene event. It identifies the public constructor/method surface that
     * must be adapted before original native PhysicModel can be replayed.
     */
    public final class FugasNativePhysicsAudit {
        private static const CLASSES:Array = [
            "ru.pragmatix.wormix.physics.model::GenericPhysicModel",
            "ru.pragmatix.wormix.physics.model::AmmoPhysicModel",
            "ru.pragmatix.wormix.physics.model::GrenadePhysicModel",
            "ru.pragmatix.wormix.physics.model::UnitPhysicModel",
            "ru.pragmatix.wormix.physics::Force",
            "ru.pragmatix.wormix.weapons::GroundBreaker",
            "ru.pragmatix.wormix.physics::Physics"
        ];

        private static function signature(type:*, label:String):Object {
            var info:Object = {name:label, available:false, methods:[],
                               accessors:[], constructors:[]};
            try {
                if (type == null) return info;
                info.runtime_class = getQualifiedClassName(type);
                var xml:XML = describeType(type);
                info.available = true;
                var method:XML;
                for each (method in xml..method) {
                    if (info.methods.length >= 160) break;
                    var params:Array = [];
                    for each (var param:XML in method.parameter) {
                        params.push({index:String(param.@index),
                                     type:String(param.@type),
                                     optional:String(param.@optional)});
                    }
                    info.methods.push({name:String(method.@name),
                                       returnType:String(method.@returnType),
                                       parameters:params});
                }
                for each (method in xml..accessor) {
                    if (info.accessors.length >= 160) break;
                    info.accessors.push({name:String(method.@name),
                        access:String(method.@access),
                        type:String(method.@type)});
                }
                for each (method in xml..constructor) {
                    var args:Array = [];
                    for each (param in method.parameter) {
                        args.push({type:String(param.@type),
                                   optional:String(param.@optional)});
                    }
                    info.constructors.push(args);
                }
            } catch (error:Error) {
                info.error = String(error);
            }
            return info;
        }

        public static function inspect(state:Object):Object {
            var results:Array = [];
            for each (var name:String in CLASSES) {
                try {
                    var definition:Object = getDefinitionByName(name);
                    results.push(signature(definition, name));
                } catch (error:Error) {
                    results.push({name:name, available:false,
                                  error:String(error)});
                }
            }
            var live:Array = [];
            if (state != null && state.unit != null) {
                try {
                    live.push(signature(state.unit.getPhysicModel(),
                                        "live shooter PhysicModel"));
                } catch (error1:Error) {
                    live.push({name:"live shooter PhysicModel",
                               available:false,error:String(error1)});
                }
                try {
                    live.push(signature(state.unit.weapon.getPrimaryAmmo().getPhysicModel(),
                                        "live primary ammo PhysicModel"));
                } catch (error2:Error) {
                    live.push({name:"live primary ammo PhysicModel",
                               available:false,error:String(error2)});
                }
            }
            return {status:"read_only_runtime_inventory",
                    mutated_game:false, isolated_model_executed:false,
                    original_native_physics_verified:false,
                    class_interfaces:results, live_models:live};
        }
    }
}
