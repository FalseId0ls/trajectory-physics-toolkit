"""Source-ordered scene-frame dispatcher for the GroundBreaker replay.

Original AIR objects/§_-O1n§.pcode::process:
    1. Game-object cache: each GameObject.nextState() in cached vector order
    2. remove disposed GameObjects
    3. Scene.updateWeather()
    4. Scene.dispatchEventWith(SceneEvent.FRAME)
    5. update scene.stable / dispatch SCENE_STABLE if stable

GroundBreaker replays the known, mutable UnitObject and BouncingShard subset
in their source cache insertion order (units existed before shards). Its
listeners are registered by the main collision and fire on that SAME frame.
The renderer, weather, uncaptured objects and generic Scene event listeners
remain outside this adapter: it is not a full AIR scene clone.

Crucially, listeners execute synchronously in registration order. Their
explosions mutate terrain and worm state before subsequent callbacks fire.
"""
from __future__ import annotations

from typing import Callable, Sequence


class GroundBreakerSceneScheduler:
    """Replay only original source-ordered Unit/Shard/FRAME callbacks.

    Supply callbacks once; no per-frame function creation or ProcessPool
    cross-worker state. Optional trace records the actual executed order,
    not a reconstructed order after the shot.
    """

    def __init__(
        self, units: Sequence, shards: Sequence,
        next_unit: Callable[[object, int], None],
        next_shard: Callable[[int, object, int], None],
        on_frame: Callable[[int, object, int], None],
        trace_out: dict | None = None,
    ):
        self.units = units
        self.shards = shards
        self.next_unit = next_unit
        self.next_shard = next_shard
        self.on_frame = on_frame
        self.trace_out = trace_out

    def _record(self, frame: int, phase: str, kind: str, ident) -> None:
        trace = self.trace_out
        if trace is not None and trace.get("include_event_order"):
            trace.setdefault("source_event_order", []).append({
                "frame": frame, "phase": phase,
                "kind": kind, "id": ident,
            })

    def _scene_frame(self, frame: int) -> bool:
        """Scene.FRAME listeners run AFTER all object nextState calls."""
        live = False
        for i, shard in enumerate(self.shards):
            if not shard.live:
                continue
            live = True
            self._record(frame, "scene.FRAME", "BouncingShard", i)
            self.on_frame(i, shard, frame)
        return live

    def main_collision_spawn_frame(self) -> None:
        """New shard FRAME handlers fire in the original collision frame.

        Their object.nextState() is not advanced again after registration
        in the same cache iteration; only the Scene.FRAME event is fired.
        """
        self._scene_frame(-1)

    def advance_frame(self, frame: int) -> bool:
        """One source-ordered GameObjectProcessor frame for known objects."""
        for unit in self.units:
            self._record(frame, "GameObject.nextState", "UnitObject",
                         unit.ident)
            self.next_unit(unit, frame)
        for index, shard in enumerate(self.shards):
            if not shard.live:
                continue
            self._record(frame, "GameObject.nextState",
                         "BouncingShard", index)
            self.next_shard(index, shard, frame)
        return self._scene_frame(frame)
