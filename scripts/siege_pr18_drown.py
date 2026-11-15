"""Frozen original PR #18 worm-ground collision for Siege Destroyer only.

Source: fix/groundbreaker-live-diff-audit:scripts/drown_solver.py
Do not replace the newer GroundBreaker collision implementation.
"""
import math
from drown_solver import foot_points, side_points, diamond_solid

def worm_collide(solid, old_x: int, old_y: int, x: int, y: int,
                 dx: float, dy: float):
    """UnitPhysicModel.processCollision for a ground hit (param1 == null).

    Returns (x, y, dx, dy, stopped): ``stopped`` means the worm landed and
    stands (stopUnit). For a knockback fall (|dx| = 0.2) the landing branch's
    inner condition ``|dx/dy| < 0.1 || speed < 4`` always holds, and the roll
    branch (rollable && speed > 1) is not modeled by this helper;
    callers using rollable units require the original UnitEngineAPI and
    Scene callbacks. The unstick self-carve is also not modeled
    (it needs the previous pixel inside terrain).
    """
    if abs(dx) < 0.001:
        dx = 0.0
    if abs(dy) < 0.001:
        dy = 0.0
    # UnitPhysicModel.processCollision (original pcode ofs0064..ofs00d5):
    # Support below is NOT sufficient to land. The original attempts the
    # crawlHeight climb only when |dx/dy| < .1 OR speed < 4. A fast,
    # shallow-angle contact that is not rolling must take the bounce tail.
    # Previously every supported contact landed unconditionally, losing
    # horizontal momentum and potentially changing subsequent shard hits.
    supported = dy > 0 and diamond_solid(solid, x, y + 1)
    near_vertical_or_slow = supported and (
        abs(dx / dy) < 0.1 or math.hypot(dx, dy) < 4.0)
    if near_vertical_or_slow:
        pop = 0
        for i in range(1, 11):
            if not diamond_solid(solid, x, y - i):
                pop = i
                break
        if pop and pop < 10:
            # Landing: stand at the first free diamond row (<= 9 px up).
            return (x, y - pop, 0.0, 0.0, True)
    elif not supported:
        # This vertical reflection is the pcode ofs018a branch only.
        # It MUST NOT run for a supported but fast/oblique collision.
        dy *= -0.5
    # Bounce tail: restore x, settle one row lower if the feet are free,
    # otherwise stand still; bounce dx away from the wall.
    x = old_x
    if not any(solid(col, row) for col, row in foot_points(old_x, old_y + 1, False)):
        y = old_y + 1
        stopped = False
    else:
        y = old_y
        stopped = True
        # Original UnitPhysicModel.stopUnit() calls setSpeedXY(0, 0)
        # BEFORE the common -0.3 horizontal bounce tail. A standing
        # worm cannot carry residual impulse velocity into later blasts.
        dx = dy = 0.0
    dx *= -0.3
    if abs(dx) < 0.001:
        dx = 0.0
    if abs(dy) < 0.001:
        dy = 0.0
    return (x, y, dx, dy, stopped)
