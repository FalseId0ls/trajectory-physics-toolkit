"""Game-faithful stepping order from GenericPhysicModel.nextState pcode.

This is the *control-flow* of the recovered AVM2 method. Collisions,
bounds and game-object events are injected callbacks because their real
implementations depend on the mutable AIR Scene, object cache, damage
listeners and network state. This is NOT a complete cloned game world.

Original source: scripts/ru/pragmatix/wormix/physics/model/
GenericPhysicModel.pcode, nextState() [AVM2 offsets 0054..0446].
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Callable, Iterable

from physics_engine_core import as3_int, to_phys_precision
from avm2_forces import Force


@dataclass
class MotionBody:
    px: float
    py: float
    dx: float
    dy: float
    stable: bool = False
    disposed: bool = False
    stopped: bool = False
    collides: bool = True
    # The original PhysParams.forces Object may hold dynamic Force
    # instances. Tuple acceleration snapshots are supported for existing
    # bridge snapshots; both paths apply PhysParams precision after update.
    forces: list[tuple[float, float] | Force] = field(default_factory=list)
    x: int = field(init=False)
    y: int = field(init=False)
    last_travelled_distance: int = 0

    def __setattr__(self, name: str, value) -> None:
        # All four PhysParams dx/dy/px/py setters call
        # MathUtil.toPhysPrecision (1e-7) on EVERY assignment.
        # Applying this only to angle at firing is insufficient:
        # per-substep precision can change which terrain pixel is hit.
        if name in ("px", "py", "dx", "dy"):
            value = to_phys_precision(float(value))
        object.__setattr__(self, name, value)

    def __post_init__(self) -> None:
        self.x = math.floor(self.px)
        self.y = math.floor(self.py)


@dataclass
class MotionHooks:
    check_bounds: Callable[[MotionBody], None] = lambda body: None
    hit_ground: Callable[[MotionBody, int, int], bool] = (
        lambda body, old_x, old_y: False
    )
    get_hit_objects: Callable[[MotionBody], Iterable[object]] = (
        lambda body: ()
    )
    # Return True if an object's collision event cancels the contact.
    cancel_object_collision: Callable[[MotionBody, object], bool] = (
        lambda body, obj: False
    )
    process_collision: Callable[[MotionBody, object | None, int, int, bool], None] = (
        lambda body, other, old_x, old_y, stop_object: None
    )


def next_state(body: MotionBody, hooks: MotionHooks | None = None,
               epsilon: float = 0.000001,
               trace: list[dict] | None = None) -> MotionBody:
    """One original nextState tick with external game callbacks.

    Recovered AVM2 control-flow:
    * Skip if stable/disposed; call checkBounds at entry.
    * If COLLIDES_WITH_NOTHING, add dx/dy all at once.
    * Otherwise split by int(max(abs(dx),abs(dy))) using the unrounded
      max as denominator; test terrain at every substep, objects only
      when the zero-based substep number modulo four is zero.
    * Each ground contact dispatches the original callback and may
      stop. Object contact dispatch can cancel a collision, and at
      most one processCollision() callback fires per substep.
    * Record uint(distance of integer positions), then add all
      applicable forces to velocity AFTER movement.
    """
    if body.stable or body.disposed:
        return body
    hooks = hooks or MotionHooks()
    hooks.check_bounds(body)
    if body.disposed:
        return body
    initial_x, initial_y = body.x, body.y

    if not body.collides:
        body.px += body.dx
        body.py += body.dy
        body.x = math.floor(body.px)
        body.y = math.floor(body.py)
        if trace is not None:
            trace.append({"kind": "unobstructed", "x": body.x,
                          "y": body.y, "dx": body.dx, "dy": body.dy})
    else:
        longest = max(abs(body.dx), abs(body.dy))
        sx = body.dx / longest if longest else math.nan
        sy = body.dy / longest if longest else math.nan
        body.stopped = False
        for i in range(as3_int(longest)):
            old_x, old_y = body.x, body.y
            body.px += sx
            body.py += sy
            body.x = math.floor(body.px)
            body.y = math.floor(body.py)
            hooks.check_bounds(body)
            if trace is not None:
                trace.append({"kind": "substep", "i": i, "x": body.x,
                              "y": body.y, "old_x": old_x, "old_y": old_y})
            if body.disposed or body.stable or body.stopped:
                break
            if hooks.hit_ground(body, old_x, old_y):
                hooks.process_collision(body, None, old_x, old_y, False)
                if trace is not None:
                    trace.append({"kind": "ground", "i": i, "x": body.x,
                                  "y": body.y})
                if body.disposed or body.stable or body.stopped:
                    break
                continue
            if i % 4 == 0:
                collision_processed = False
                collision_cancelled = False
                for other in hooks.get_hit_objects(body):
                    if body.disposed or collision_cancelled:
                        break
                    if getattr(other, "disposed", False):
                        continue
                    if hooks.cancel_object_collision(body, other):
                        collision_cancelled = True
                        continue
                    if not collision_processed:
                        collision_processed = True
                        hooks.process_collision(
                            body, other, old_x, old_y, True)
                        if trace is not None:
                            trace.append({"kind": "object", "i": i,
                                          "x": body.x, "y": body.y})

    body.last_travelled_distance = as3_int(math.hypot(
        body.x - initial_x, body.y - initial_y)) % (1 << 32)
    if not body.stable:
        for force in body.forces:
            if isinstance(force, Force):
                ax, ay = force.ax, force.ay
            else:
                ax, ay = force
            if abs(ax) > epsilon:
                body.dx += ax  # PhysParams.dx setter quantizes to 1e-7
            if abs(ay) > epsilon:
                body.dy += ay  # PhysParams.dy setter quantizes to 1e-7
    return body
