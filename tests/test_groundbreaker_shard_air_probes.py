"""Read-only original AIR pixel sampling includes GroundBreaker shards.

Snapshot 2's first model-vs-AIR shard contact differs at tick 3/4.
The original SWF must supply the real destructible and permanent pixels
to distinguish a SceneGround bitmap mismatch from a substep algorithm
mismatch. This tests instrumentation/compilation contract, NOT physics.
"""
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]


class GroundBreakerAIRPixelProbeContract(unittest.TestCase):
    def test_probe_runs_for_both_weapons_and_both_shard_class_names(self):
        code=(ROOT/"mod"/"v5"/"FugasAimMod.as").read_text()
        i=code.index("private static function sampleShardGroundPixels")
        j=code.index("private static function sampleUnitPhysics",i)
        block=code[i:j]
        self.assertIn('shown.state.weapon != "GroundBreaker"',block)
        self.assertIn('shown.state.weapon != "Mortar"',block)
        self.assertIn('kind.indexOf("::BouncingShard")',block)
        self.assertIn('kind.indexOf("::Shard")',block)
        self.assertIn('shown.state.scene.hitTestPoint(sx, sy)',block)
        self.assertIn('shown.state.scene.hitTestPermanent(sx, sy)',block)
        self.assertIn('shown.state.weapon == "GroundBreaker" ? 6 : 4',block)
        self.assertIn('ground_bits:groundBits',block)
        self.assertIn('permanent_bits:permanentBits',block)


if __name__=="__main__":
    unittest.main()
