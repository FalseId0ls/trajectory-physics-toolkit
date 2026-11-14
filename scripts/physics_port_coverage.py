#!/usr/bin/env python3
"""Conservative Wormix pcode method-coverage estimate.

Usage:
 python3 physics_port_coverage.py "scripts(2).zip" --output physics-coverage.json

Denominator: NAMED physics methods/accessors/constructors in the 17 pcode
files. This is NOT a percent of all game behavior or bytecode instructions.
Scene, weapon listeners and event scheduling are excluded from this count.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import zipfile
from physics_source_inventory import inventory


def keys(spec: str) -> set[tuple[str, str]]:
    return set(tuple(value.split(":", 1)) for value in spec.split()
               if value.strip())


# Listed entries have source-translated callable logic with Python
# source-derived tests. None has yet been verified against the live AIR game.
SOURCE_PORTED = {
    "Force.pcode": keys(
        "constructor:Force method:setWind method:getWindPower "
        "getter:ax setter:ax getter:ay setter:ay "
        "getter:angle setter:angle getter:module setter:module method:toString"),
    "ComponentForce.pcode": keys(
        "constructor:ComponentForce setter:xPos setter:yPos "
        "setter:xNeg setter:yNeg method:recalc"),
    "model/PhysParams.pcode": keys(
        "constructor:PhysParams method:addForce method:hasForce "
        "method:removeForce method:removeAllForces getter:forces "
        "method:epsilonSpeedCheck getter:collidesWith setter:collidesWith "
        "getter:collideType setter:collideType "
        "getter:ignoresTerrain setter:ignoresTerrain "
        "getter:collidesWithGround getter:collidesWithUnit "
        "getter:collidesWithAmmo getter:sinkable setter:sinkable "
        "getter:groundShiftX getter:groundShiftY method:setGroundShift "
        "getter:disposed setter:disposed getter:dx setter:dx "
        "getter:dy setter:dy getter:px setter:px getter:py setter:py method:toString"),
    "Physics.pcode": keys(
        "constructor:Physics "
        "method:nearestObject method:nearestObjectToPoint "
        "method:getGameObjectsInCircle method:isGameObjectsInCircle "
        "method:isGameObjectInZone method:isGameObjectInRectZone "
        "method:getGameObjectsInZone "
        "method:teleportUnit method:processEachUnitCollidingUnits "
        "method:getUnitsInCircle method:getGameObjectsInCone "
        "method:girderCheckGameObjectsInCircle method:getGroundDiff "
        "method:getNormalInPoint method:getNormal method:nearestFreePoint "
        "method:isGobjInRadius "
        "method:isGobjInRadiusFast method:isPointInCircle method:distance"),
    "model/GenericPhysicModel.pcode": keys(
        "constructor:GenericPhysicModel "
        "method:checkBounds method:hitTestGround method:processCollision "
        "method:getSinkLevel method:hitTestObject method:getHitObjects "
        "method:setSpeedVector method:addSpeedVector "
        "method:setSpeedXY method:addSpeedXY method:clear method:stop "
        "getter:lastTravelledDistance getter:isStoped getter:speed "
        "getter:speedX getter:speedY getter:angle "
        "getter:x setter:x getter:y setter:y "
        "getter:keepUnstable setter:keepUnstable getter:stable setter:stable"),
    "model/AmmoPhysicModel.pcode": keys(
        "constructor:AmmoPhysicModel setter:stopOnCollision "
        "method:checkHitObject method:initIgnored "
        "method:getHitObjects method:setCollisionPretenders "
        "method:nextState method:processCollision method:hitTestGround "
        "method:checkEnemiesOnStart method:addToIgnored "
        "method:checkAndAddToIgnored method:isObjectIgnored "
        "method:clear method:setDefault"),
    "CollideType.pcode": keys("constructor:CollideType"),
    "Joint.pcode": keys("constructor:Joint"),
    "GameObjectUtils.pcode": keys(
        "constructor:GameObjectUtils "
        "method:updateTracePointsPosition "
        "method:spliceDisposedObjects method:spliceDisposedUnits "
        "method:updateTracePointsPosition"),
    "HitTest.pcode": keys(
        "constructor:HitTest method:unit method:point "
        "method:castRayVec method:castRay "
        "method:gameObject method:gobjUpDown method:gobjLeftRight "
        "method:circle"),
    "model/RopePhysicModel.pcode": keys(
        "constructor:RopePhysicModel method:work method:renderRope "
        "method:reset method:totalLength getter:angle method:getJoints "
        "method:isBetween method:testJoint method:normalizeAngle "
        "method:clear method:setLength"),
    "model/GrenadePhysicModel.pcode": keys(
        "constructor:GrenadePhysicModel "
        "method:hitTestGround method:processCollision "
        "method:stabilityCheck method:stabilize method:lifeTimeExpired"),
    "model/NotStuckingPhysicModel.pcode": keys(
        "constructor:NotStuckingPhysicModel method:processCollision "
        "method:collideWithGround getter:radius setter:radius "
        "getter:moveLimit setter:moveLimit"),
    "model/AnimalPhysicModel.pcode": keys(
        "constructor:AnimalPhysicModel method:hitTestGround "
        "method:nextState method:tryCrawlDown "
        "method:tryWallCrawl method:nextCrawlPos method:processCollision"),
    "model/UnitPhysicModel.pcode": keys(
        "constructor:UnitPhysicModel method:stopUnit "
        "method:processUnit method:nextRollPos method:processCollision"),
    "model/CatPhysicModel.pcode": keys(
        "constructor:CatPhysicModel method:stopUnit "
        "method:hitTestGround method:nearestGroundPoint "
        "method:nextCrawlPos method:nextCrawlStep method:processCollision"),
}

# Do not count control-flow or reconstructed-callback work as fully ported.
PARTIAL = {
    "model/GenericPhysicModel.pcode": keys(
        "method:nextState"),
    "model/UnitPhysicModel.pcode": keys("method:nextState"),
}


def coverage(archive: zipfile.ZipFile) -> dict:
    result = inventory(archive)
    remaining_ported = {k: set(v) for k, v in SOURCE_PORTED.items()}
    remaining_partial = {k: set(v) for k, v in PARTIAL.items()}
    counts = {"source_ported": 0, "partially_ported": 0, "unported": 0}
    for file in result["source_files"]:
        for method in file["members"]:
            source_key = (method["kind"], method["name"])
            name = file["source"]
            if source_key in remaining_ported.get(name, set()):
                status = "source_ported"
                remaining_ported[name].remove(source_key)
            elif source_key in remaining_partial.get(name, set()):
                status = "partially_ported"
                remaining_partial[name].remove(source_key)
            else:
                status = "unported"
            method["port_status"] = status
            method["verified_against_live_AIR"] = False
            counts[status] += 1

    unresolved = [
        (name, sorted(values))
        for mapping in (remaining_ported, remaining_partial)
        for name, values in mapping.items() if values
    ]
    if unresolved:
        raise ValueError("Declared method mapping not present in ZIP: "
                         + repr(unresolved))
    total = sum(counts.values())
    assert total == result["physics_named_entries"]
    result["port_coverage"] = {
        "denominator_named_physics_members": total,
        "source_ported_members": counts["source_ported"],
        "partially_ported_members": counts["partially_ported"],
        "unported_members": counts["unported"],
        "not_fully_source_ported_members": (
            counts["partially_ported"] + counts["unported"]),
        "source_ported_pct": round(100 * counts["source_ported"] / total, 2),
        "still_to_port_pct": round(
            100 * (counts["partially_ported"] + counts["unported"]) / total, 2),
        "full_game_logic_percentage_is_known": False,
        "live_engine_verification": "NOT VERIFIED",
        "scope_note": (
            "Counts NAMED members in 17 physics pcode files, not lines of "
            "logic or behavior complexity. Excludes all external game "
            "classes, weapon event listeners, original ABC closures, "
            "mutable world state and runtime parity testing."),
    }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path,
                        default=Path("physics-port-coverage.json"))
    args = parser.parse_args()
    with zipfile.ZipFile(args.archive) as archive:
        report = coverage(archive)
    args.output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8")
    s = report["port_coverage"]
    print(f"Translated source members: {s['source_ported_members']}/"
          f"{s['denominator_named_physics_members']}; "
          f"{s['still_to_port_pct']}% not fully source-ported.")
    print("Full engine logic coverage and live AIR parity: unknown.")


if __name__ == "__main__":
    main()
