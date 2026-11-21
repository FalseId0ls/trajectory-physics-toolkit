"""Production GroundBreaker adapter to the uploaded AIR-validated UnitModel.

The bridge still advances original worm objects before shards and Scene.FRAME
fuses through avm2_scene_schedule. Only worm dynamics are delegated here.

This is source-shaped but NOT proof of complete shot parity: original scene
listeners, undisclosed effects, FIRE-time RNG and AIR craters remain uncertain.
"""
from __future__ import annotations

from unit_physics import UnitModel


class UnitWorld:
    """Adapt the existing mutable bridge world to UnitModel's HitTest API."""

    def __init__(self, ground):
        self.ground = ground
        self.water_level = int(ground.water_y)
        self.scene_w = ground.width
        self.scene_h = ground.height
        self.unknown_query = False

    def hit(self, x: int, y: int) -> bool:
        if not self.ground.covered(x, y):
            self.unknown_query = True
        return self.ground.solid(x, y)

    def hit_perm(self, x: int, y: int) -> bool:
        if not self.ground.covered(x, y):
            self.unknown_query = True
        return self.ground.permanent_solid(x, y)

    def erase(self, x: int, y: int, radius: int) -> None:
        if not self.ground.covered(x, y, margin=radius):
            self.unknown_query = True
        self.ground.carve(x, y, radius)


def attach_source_units(ground, worms, shooter_id, gravity: float) -> None:
    """One exact UnitModel per replay WormState, without touching live game."""
    ground.source_unit_world = UnitWorld(ground)
    for worm in worms:
        model = UnitModel(uid=str(worm.ident))
        # Initial game snapshot units are stable. Never infer a hidden
        # nonzero motion state from a current-position-only snapshot.
        model._px, model._py = float(worm.px), float(worm.py)
        model._dx, model._dy = float(worm.dx), float(worm.dy)
        model._x, model._y = int(worm.x), int(worm.y)
        model.stable = worm.state == "standing"
        model.gravity = float(gravity)
        model.is_active_unit = worm.ident == shooter_id
        model.rolling = int(worm.rolling)
        model.rollable = bool(worm.rollable)
        model.roll_distance = int(worm.roll_distance)
        model.crawling = int(worm.crawling)
        model.walk_energy = int(worm.walk_energy)
        model.on_custom_damage = ground.source_unit_world.erase
        worm.source_unit_model = model


def _sync(model, worm) -> None:
    worm.px, worm.py = model.px, model.py
    worm.x, worm.y = model.x, model.y
    worm.dx, worm.dy = model.dx, model.dy
    worm.rolling = model.rolling
    worm.rollable = model.rollable
    worm.roll_distance = model.roll_distance
    worm.crawling = model.crawling
    worm.walk_energy = model.walk_energy
    if model.drowned:
        worm.state = "drowned"
    elif model.disposed:
        worm.state = "lost"
    elif model.rolling:
        worm.state = "rolling"
    elif model.crawling and model.stable:
        worm.state = "crawling"
    elif model.stable:
        worm.state = "standing"
    else:
        worm.state = "falling"
    if not worm.path or worm.path[-1] != [worm.x, worm.y]:
        worm.path.append([worm.x, worm.y])


def apply_source_knockback(worm, bx: int, by: int, power: float) -> None:
    model = worm.source_unit_model
    model.on_damaged(int(bx), int(by), float(power))
    _sync(model, worm)


def advance_source_unit(ground, worm, gravity: float,
                        trace_out: dict | None = None,
                        frame_tick: int = -1) -> None:
    if worm.state in ("dead", "lost", "drowned"):
        return
    model = worm.source_unit_model
    model.gravity = float(gravity)
    # Unaffected units standing outside the target ROI must stay
    # standing; don't manufacture an unknown-terrain failure just
    # because their (unqueried) location is outside the capture window.
    if model.stable and not model.rolling and not model.crawling:
        return
    scene = ground.source_unit_world
    # Source UnitModel queries world.water_level; set the exact original
    # per-unit getSinkLevel, not a single ordinary waterline for demons.
    # Siege and GroundBreaker share this adapter. Legacy Siege WormState
    # instances do not carry a per-unit sink_level; retain their original
    # world-waterline behavior rather than introducing an AttributeError.
    sink_level = getattr(worm, "sink_level", None)
    scene.water_level = int(sink_level if sink_level is not None
                            else ground.water_y)
    if not ground.covered(worm.x, worm.y, margin=18):
        worm.state = "lost"
        if trace_out is not None:
            trace_out["incomplete_roi"] = True
        return
    before_events = len(model.events)
    # Keep ROI uncertainty scoped to this worm's individual frame, not
    # inherited from earlier iterations of another unit.
    scene.unknown_query = False
    try:
        model.next_state(scene, [s.source_unit_model for s in ground.siege_worms
                                 if hasattr(s, "source_unit_model")])
    except Exception:
        # Propagate simulation errors: do not report an invented drowning.
        raise
    _sync(model, worm)
    if scene.unknown_query or not ground.covered(worm.x, worm.y, margin=18):
        worm.state = "lost"
        if trace_out is not None:
            trace_out["incomplete_roi"] = True
    if trace_out is not None and len(model.events) > before_events:
        rows = trace_out.setdefault("source_unit_events", [])
        for event in model.events[before_events:]:
            if len(rows) < 256:
                rows.append({"frame": frame_tick, "unit": worm.ident,
                             "event": list(event)})
