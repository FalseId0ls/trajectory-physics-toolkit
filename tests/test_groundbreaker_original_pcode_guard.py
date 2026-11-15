"""Source-anchored GroundBreaker constants and raster assumptions.

The ORIGINAL user-supplied scripts.zip is the authority; passing this
file does not imply complete physics or Flash compositor parity.
"""
from pathlib import Path
import unittest
import zipfile

from shards import (SHARDS_COUNT, SHARD_DAMAGE, SHARD_DAMAGE_RADIUS,
                    BOUNCE_COEFF, SHARD_CRATER)

ARCHIVE = Path(__file__).resolve().parents[1] / "download" / "scripts.zip"


def original(relative):
    with zipfile.ZipFile(ARCHIVE) as z:
        return z.read("scripts/ru/pragmatix/wormix/" + relative).decode()


class OriginalGroundBreakerPcodeTests(unittest.TestCase):
    def test_shard_constants_are_sourced_from_game_not_invented(self):
        src = original("weapons/ammo/BouncingShard.pcode")
        for text in ('private static const DAMAGE:uint = 10',
                     'private static const RADIUS:uint = 55',
                     'private static const DAMAGE_RADIUS:uint = 75',
                     'private static const bounceCoeff:Number = 0.5'):
            self.assertIn(text, src)
        self.assertEqual((SHARD_DAMAGE, SHARD_DAMAGE_RADIUS,
                          BOUNCE_COEFF, SHARDS_COUNT), (10, 75, .5, 10))
        # Default crater radius must equal the pcode's literal radius.
        self.assertEqual(SHARD_CRATER, 55)
        self.assertIn('callpropvoid QName(PackageNamespace(""),"inflictDamage"), 4',
                      src)

    def test_missile_source_uses_speed_vector_and_10_shards(self):
        src = original("weapons/ammo/GroundBreakerMissile.pcode")
        self.assertIn('SHARDS_COUNT', src)
        self.assertIn('pushbyte 10', src)
        self.assertIn('callpropvoid QName(PackageNamespace(""),"setSpeedVector"), 2',
                      src)
        self.assertIn('callpropvoid QName(PackageNamespace(""),"manage"), 1',
                      src)

    def test_default_main_crater_never_silently_subtracts_one(self):
        import inspect
        from deterministic_replay import ReplayPlan
        method = inspect.getsource(ReplayPlan.from_snapshot)
        self.assertIn('math.floor(radius), rng.seed, rng.counter', method)
        self.assertNotIn('math.floor(radius) - 1', method)

    def test_all_groundbreaker_paths_use_source_radius(self):
        from deterministic_replay import ReplayPlan
        import inspect
        self.assertIn(
            'math.floor(radius), rng.seed, rng.counter',
            inspect.getsource(ReplayPlan.from_snapshot))
        solver = (Path(__file__).resolve().parents[1] /
                  "scripts" / "drown_solver.py").read_text()
        oracle = (Path(__file__).resolve().parents[1] /
                  "scripts" / "physics_oracle.py").read_text()
        self.assertIn('math.floor(radius), damage, damage_radius', solver)
        self.assertIn('math.floor(radius) if weapon == "GroundBreaker"',
                      solver)
        self.assertIn(
            'math.floor(_num(snapshot, "explosion_radius"))', oracle)
        self.assertNotIn(
            'math.floor(_num(snapshot, "explosion_radius")) - 1', oracle)

    def test_flash_erase_receives_source_radius_and_rgb_hit_test(self):
        scene = original("scene/SceneGround.pcode")
        ground = original("scene/tile/GroundTile.pcode")
        draw = scene.split("public function drawDamage(", 1)[1].split(
            "public function drawRectDamage(", 1)[0]
        self.assertIn('getlocal3', draw)
        self.assertIn('setproperty QName(PackageNamespace(""),"scaleX")', draw)
        self.assertIn('setproperty QName(PackageNamespace(""),"scaleY")', draw)
        self.assertIn('callpropvoid QName(PackageNamespace(""),"drawWithQuality"), 7',
                      ground)
        self.assertIn('getproperty QName(PackageNamespace(""),"BEST")', ground)
        self.assertIn('getproperty QName(PackageNamespace(""),"ERASE")', ground)
        hit = ground.split("public function hitTest(", 1)[1].split(
            "public function get x()", 1)[0]
        self.assertIn('callproperty QName(PackageNamespace(""),"getPixel"), 2',
                      hit)
        self.assertIn('pushbyte 0', hit)


if __name__ == "__main__":
    unittest.main()
