"""Original BouncingShard.onFrame clock transition, with uint semantics.

Decompiled AIR source:
  weapons/ammo/BouncingShard.pcode::onFrame
  if (!disposed) { --clock; if (clock == 0) {
      inflictDamage(null,10,75,55);
      disposed = true; ...removeEventListener(FRAME);
  }}
This is deliberately limited to the state transition. The caller
dispatches its original explosion/damage/Scene event effects in order.
"""
from __future__ import annotations


def shard_frame_tick(clock: int, disposed: bool = False) -> tuple[int, bool]:
    """Return (uint32 clock after original listener, explode this frame).

    The original clock is uint. Decrementing zero wraps to 0xffffffff;
    using <=0 instead of ==0 would explode at an impossible time.
    A disposed shard never decrements or produces an explosion.
    """
    clock = int(clock) & 0xffffffff
    if disposed:
        return clock, False
    clock = (clock - 1) & 0xffffffff
    return clock, clock == 0
