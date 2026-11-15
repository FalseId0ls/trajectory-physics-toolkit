"""Tests original AIR BouncingShard.onFrame from supplied pcode.

Source has disposed guard, an unsigned --clock, strict clock==0,
and calls inflictDamage before marking the object disposed. The
shard engine's 40+6*i fuse schedule invokes this listener on
the spawning scene frame before any movement.
"""
import unittest

from avm2_shard_events import shard_frame_tick


class OriginalShardFrameEvent(unittest.TestCase):
    def test_zero_explodes_once_not_per_frame(self):
        state=2
        state,first=shard_frame_tick(state)
        self.assertEqual((state,first),(1,False))
        state,second=shard_frame_tick(state)
        self.assertEqual((state,second),(0,True))
        state,third=shard_frame_tick(state,disposed=True)
        self.assertEqual((state,third),(0,False))

    def test_initial_40_fuse_explodes_after_39_movement_updates(self):
        clock,_=shard_frame_tick(40)  # spawning scene frame
        self.assertEqual(clock,39)
        for _ in range(38):
            clock,exploded=shard_frame_tick(clock)
            self.assertFalse(exploded)
        clock,exploded=shard_frame_tick(clock)
        self.assertEqual(clock,0)
        self.assertTrue(exploded)

    def test_uint_wrap_does_not_explode(self):
        self.assertEqual(shard_frame_tick(0),(0xffffffff,False))
        self.assertEqual(shard_frame_tick(0xffffffff),(0xfffffffe,False))

    def test_disposed_never_decrements_or_explodes(self):
        self.assertEqual(shard_frame_tick(50,disposed=True),(50,False))

if __name__=="__main__":
    unittest.main()
