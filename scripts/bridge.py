#!/usr/bin/env python3
"""FugasAimMod v5 loopback bridge (legacy v3 schema supported). Python 3.10+, stdlib only."""
from __future__ import annotations

import argparse
import base64
import binascii
from dataclasses import dataclass
import json
import logging
import math
import os
from pathlib import Path
import time
import socket
import socketserver
import struct
import zlib

MAX_FRAME = 8 * 1024 * 1024
MAX_PIXELS = 16 * 1024 * 1024
MAX_TICKS = 1200
EPSILON = 1e-6
LOG = logging.getLogger("fugas")


def number(value, name: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} is outside the supported range")
    return value


def integer(value, name: str, low: int, high: int) -> int:
    result = number(value, name, low, high)
    if result != int(result):
        raise ValueError(f"{name} must be an integer")
    return int(result)


@dataclass(frozen=True)
class Terrain:
    width: int
    height: int
    water_y: float
    bits: bytes
    # None means the legacy full-map snapshot; otherwise unscanned pixels
    # are UNKNOWN and no trajectory may leave this rectangle.
    roi: tuple[int, int, int, int] | None = None
    circle: tuple[int, int, int] | None = None
    # Exact ORIGINAL GroundTile BitmapData.getPixel 24-bit values, never
    # reconstructed from occupancy. Packed row-major RGB in ROI bounds.
    rgb24: bytes | None = None
    rgb_bounds: tuple[int, int, int, int] | None = None
    rgb_tile_bounds: tuple[dict, ...] = ()

    def rgb_at(self, x: int, y: int) -> int | None:
        """Original 0xRRGGBB or None for uncaptured/unknown terrain."""
        if self.rgb24 is None or self.rgb_bounds is None or not self.covered(x, y):
            return None
        left, top, right, bottom = self.rgb_bounds
        if not (left <= x <= right and top <= y <= bottom):
            return None
        offset = ((y - top) * (right - left + 1) + x - left) * 3
        return ((self.rgb24[offset] << 16) | (self.rgb24[offset + 1] << 8) |
                self.rgb24[offset + 2])

    def covered(self, x: int, y: int, margin: int = 0) -> bool:
        if self.roi is None:
            return True
        left, top, right, bottom = self.roi
        inside = (left <= x - margin and x + margin <= right and
                  top <= y - margin and y + margin <= bottom)
        if not inside or self.circle is None:
            return inside
        cx, cy, radius = self.circle
        r = radius - margin
        return r >= 0 and (x - cx) ** 2 + (y - cy) ** 2 <= r * r

    @classmethod
    def from_snapshot(cls, data: dict) -> Terrain:
        width = integer(data["width"], "width", 1, MAX_PIXELS)
        height = integer(data["height"], "height", 1, MAX_PIXELS)
        if width * height > MAX_PIXELS:
            raise ValueError("terrain exceeds pixel limit")
        water = number(data["water_y"], "water_y", 0, height)
        if data["encoding"] != "zlib-base64-bitset-msb":
            raise ValueError("unsupported terrain encoding")
        expected = ((width + 7) // 8) * height
        compressed = base64.b64decode(data["data"], validate=True)
        decoder = zlib.decompressobj()
        bits = decoder.decompress(compressed, expected + 1)
        if len(bits) != expected or not decoder.eof or decoder.unused_data:
            raise ValueError("terrain length or zlib stream mismatch")
        region = data.get("roi")
        if region is None:
            return cls(width, height, water, bits)
        if not isinstance(region, dict):
            raise ValueError("terrain.roi must be a rectangle")
        left = integer(region["left"], "roi.left", 0, width - 1)
        top = integer(region["top"], "roi.top", 0, height - 1)
        right = integer(region["right"], "roi.right", left, width - 1)
        bottom = integer(region["bottom"], "roi.bottom", top, height - 1)
        circle = None
        keys = {"cx", "cy", "radius"}
        if keys.intersection(region):
            if not keys.issubset(region):
                raise ValueError("terrain.roi circle requires cx, cy and radius")
            cx = integer(region["cx"], "roi.cx", 0, width - 1)
            cy = integer(region["cy"], "roi.cy", 0, height - 1)
            radius = integer(region["radius"], "roi.radius", 1, MAX_PIXELS)
            circle = (cx, cy, radius)
        rgb24 = None
        rgb_tile_bounds = ()
        has_rgb = "rgb_data" in data or "rgb_encoding" in data
        if has_rgb:
            if data.get("rgb_encoding") != "zlib-base64-rgb24-roi-row-major":
                raise ValueError("unsupported original terrain RGB encoding")
            if data.get("rgb_source") != "original TileData.bitmapData.getPixel":
                raise ValueError("unverified original terrain RGB source")
            if circle is None:
                raise ValueError("terrain RGB requires measured circular ROI")
            size = (right - left + 1) * (bottom - top + 1) * 3
            payload = base64.b64decode(data["rgb_data"], validate=True)
            rgb_decoder = zlib.decompressobj()
            rgb24 = rgb_decoder.decompress(payload, size + 1)
            if len(rgb24) != size or not rgb_decoder.eof or (
                    rgb_decoder.unused_data or rgb_decoder.unconsumed_tail):
                raise ValueError("terrain RGB length or zlib stream mismatch")
            tiles = data.get("rgb_tile_bounds")
            if not isinstance(tiles, list) or not tiles:
                raise ValueError("original terrain RGB requires real tile metadata")
            for tile in tiles:
                if not isinstance(tile, dict):
                    raise ValueError("invalid RGB tile descriptor")
                for field in ("x", "y", "width", "height"):
                    integer(tile[field], "rgb_tile." + field, -MAX_PIXELS, MAX_PIXELS)
                if tile["width"] <= 0 or tile["height"] <= 0:
                    raise ValueError("invalid RGB tile bitmap size")
                for field in ("tile_x", "tile_y", "bd_x", "bd_y"):
                    number(tile[field], "rgb_tile." + field, -MAX_PIXELS, MAX_PIXELS)
            rgb_tile_bounds = tuple(tiles)
            # Independently cross-check each real RGB pixel against the
            # original observed Scene.hitTestPoint occupancy. Permanent
            # terrain is OR'd in Scene.hitTestPoint but is not destructible.
            perm = data.get("permanent_data")
            if perm is None:
                raise ValueError("RGB terrain needs original permanent-data bitset")
            perm_compressed = base64.b64decode(perm, validate=True)
            perm_decoder = zlib.decompressobj()
            permanent = perm_decoder.decompress(perm_compressed, expected + 1)
            if (len(permanent) != expected or not perm_decoder.eof or
                    perm_decoder.unused_data or perm_decoder.unconsumed_tail):
                raise ValueError("invalid permanent terrain for RGB cross-check")
            cx, cy, radius = circle
            checked = 0
            row_stride = (width + 7) // 8
            rgb_stride = (right - left + 1) * 3
            for y in range(top, bottom + 1):
                ry = y - cy
                for x in range(left, right + 1):
                    if (x - cx) ** 2 + ry * ry > radius * radius:
                        continue
                    checked += 1
                    pixel_pos = (y - top) * rgb_stride + (x - left) * 3
                    rgb_solid = bool(rgb24[pixel_pos] | rgb24[pixel_pos + 1] |
                                     rgb24[pixel_pos + 2])
                    mask = 128 >> (x & 7)
                    pixel_pos_bits = y * row_stride + (x >> 3)
                    solid = bool(bits[pixel_pos_bits] & mask)
                    permanent_solid = bool(permanent[pixel_pos_bits] & mask)
                    if solid != (rgb_solid or permanent_solid):
                        raise ValueError(
                            f"original RGB/occupancy mismatch at ({x},{y})")
            if (data.get("rgb_checked_pixels") is not None and
                    integer(data["rgb_checked_pixels"], "rgb_checked_pixels",
                            0, MAX_PIXELS) != checked):
                raise ValueError("RGB coverage count does not match ROI")
        return cls(width, height, water, bits, (left, top, right, bottom),
                   circle, rgb24, (left, top, right, bottom) if rgb24 is not None else None,
                   rgb_tile_bounds)

    @classmethod
    def from_permanent_snapshot(cls, data: dict) -> "Terrain":
        """A permanent-layer bitset never carries destructible-layer RGB."""
        value = {k: v for k, v in data.items() if not k.startswith("rgb_")}
        value["data"] = data.get("permanent_data", data["data"])
        return cls.from_snapshot(value)

    def solid(self, x: int, y: int) -> bool:
        if x < 0 or x >= self.width or y < 0 or y >= self.height:
            return False
        if not self.covered(x, y):
            return True  # fail closed; unscanned terrain is not empty
        return bool(self.bits[y * ((self.width + 7) // 8) + (x >> 3)] & (128 >> (x & 7)))


@dataclass(frozen=True)
class Worm:
    id: str
    x: float
    y: float
    width: float
    height: float
    hp: float
    enemy: bool
    damage_stats: dict | None = None
    # Original GenericPhysicModel.getSinkLevel returns water_y for normal
    # units, sceneH for nonsinkable units. Water-breathing equipment is
    # evaluated conservatively using the scene-bottom sink threshold.
    sink_level: float | None = None
    water_resistant: bool = False

    @classmethod
    def from_snapshot(cls, data: dict, terrain: Terrain) -> Worm:
        if not isinstance(data["enemy"], bool):
            raise ValueError("enemy must be boolean")
        return cls(str(data["id"]),
                   number(data["x"], "worm.x", -terrain.width, 2 * terrain.width),
                   number(data["y"], "worm.y", -1.2 * terrain.height, terrain.height),
                   number(data["width"], "worm.width", 1, 1024),
                   number(data["height"], "worm.height", 1, 1024),
                   number(data["hp"], "worm.hp", 0, 1e9), data["enemy"],
                   data.get("damage_stats"),
                   float(terrain.height if data.get("water_protection") is True
                         else data.get("sink_level", terrain.water_y)),
                   data.get("water_protection") is True)

    def contains(self, x: int, y: int) -> bool:
        # GenericPhysicModel.hitTestObject converts coordinate differences to int.
        return abs(int(x - self.x)) < self.width / 2 and abs(int(y - self.y)) < self.height / 2


@dataclass(frozen=True)
class Impact:
    x: int
    y: int
    victim: str | None = None
    vx: float = 0.0  # current tick velocity at the hit (shard spread needs it)
    vy: float = 0.0


def simulate(terrain: Terrain, shooter: Worm, worms: list[Worm], angle: float,
             power: float, gravity: float, wind_ax: float, path: list | None = None,
             start: tuple[float, float] | None = None,
             initial_velocity: tuple[float, float] | None = None,
             frame_states: list | None = None) -> Impact | None:
    """Simulate the main projectile through the ported AVM2 nextState loop.

    GenericPhysicModel.nextState owns stepping, collision check order,
    object checks every 4th substep and forces AFTER movement. AIR
    hitTestPoint, object cache, explosion listeners and buff/event queues
    are still provided by reconstructed Python models, not a full
    original-game clone. An exact physics claim is NOT warranted.
    """
    from avm2_generic_motion import MotionBody, MotionHooks, next_state
    from avm2_ammo_motion import AmmoUnitTracker
    from physics_engine_core import source_set_speed_vector

    px, py = start if start is not None else (shooter.x, shooter.y)
    if initial_velocity is not None:
        dx, dy = initial_velocity
    else:
        dx, dy = source_set_speed_vector(angle, power)

    body = MotionBody(px=px, py=py, dx=dx, dy=dy,
                      forces=[(wind_ax, gravity)])
    if path is not None:
        path.append([body.x, body.y])
    if not terrain.covered(body.x, body.y):
        return None

    # The original AmmoPhysicModel initializes ignoredUnits once,
    # discards entries after leaving their rectangles and preselects
    # potential unit hits from the swept velocity bounding box.
    ammo = AmmoUnitTracker()

    class _ProjectileStop(Exception):
        def __init__(self, impact: Impact | None):
            self.impact = impact

    def bounds(state: MotionBody) -> None:
        if (state.y > terrain.height or state.y < -1.2 * terrain.height
                or state.x < -terrain.width or state.x > 2 * terrain.width
                or not terrain.covered(state.x, state.y)):
            raise _ProjectileStop(None)

    tick = 0

    def ground(state: MotionBody, old_x: int, old_y: int) -> bool:
        if terrain.solid(state.x, state.y):
            if path is not None:
                path.append([state.x, state.y])
            if frame_states is not None:
                frame_states.append({
                    "tick": tick, "x": state.x, "y": state.y,
                    "vx": state.dx, "vy": state.dy,
                    "phase": "terrain_collision"})
            # GroundBreaker's collision listener explodes synchronously
            # at its current position, before the grenade model can
            # restore its previous pixel.
            raise _ProjectileStop(Impact(
                state.x, state.y, None, state.dx, state.dy))
        return False

    def objects(state: MotionBody):
        return ammo.get_hits(state.x, state.y)

    def collide(state: MotionBody, other: Worm | None, old_x: int,
                old_y: int, stop_object: bool) -> None:
        if other is None:
            return
        if path is not None:
            path.append([state.x, state.y])
        if frame_states is not None:
            frame_states.append({
                "tick": tick, "x": state.x, "y": state.y,
                "vx": state.dx, "vy": state.dy,
                "phase": "worm_collision", "victim": other.id})
        raise _ProjectileStop(Impact(
            state.x, state.y, other.id, state.dx, state.dy))

    hooks = MotionHooks(check_bounds=bounds, hit_ground=ground,
                        get_hit_objects=objects, process_collision=collide)
    for tick in range(MAX_TICKS):
        ammo.prepare(body.x, body.y, body.dx, body.dy, worms)
        if frame_states is not None:
            frame_states.append({
                "tick": tick, "x": body.x, "y": body.y,
                "vx": body.dx, "vy": body.dy, "phase": "pre_move"})
        try:
            next_state(body, hooks, epsilon=EPSILON)
        except _ProjectileStop as stop:
            return stop.impact
        if path is not None and path[-1] != [body.x, body.y]:
            path.append([body.x, body.y])
    return None


def aim_candidates(current: float, direction: int, step: float) -> list[float]:
    # setAngle snaps *relative to the existing angle*. Left-facing angles live
    # in [pi/2, 3*pi/2], not the right-facing [-pi/2, pi/2] interval.
    lower = -math.pi / 2 if direction == 1 else math.pi / 2
    upper = math.pi / 2 if direction == 1 else 3 * math.pi / 2
    first = math.ceil((lower - current - EPSILON) / step)
    last = math.floor((upper - current + EPSILON) / step)
    return [current + n * step for n in range(first, last + 1)]


def expected_damage(impact: Impact, worm: Worm, damage=50.0, radius=90.0) -> float:
    if impact.victim == worm.id:
        return min(damage, worm.hp)
    # getDamagePowerOnObject retains the center inside +/- UNIT_HALF_HEIGHT;
    # only explosions outside that band use the nearest vertical body edge.
    edge_y = worm.y
    if impact.y > worm.y + 18:
        edge_y += 18
    elif impact.y < worm.y - 18:
        edge_y -= 18
    distance_sq = int(abs(impact.x - worm.x)) ** 2 + int(abs(impact.y - edge_y)) ** 2
    return min(worm.hp, damage * max(0.0, 1.0 - distance_sq / (radius * radius)))


def compute_aim(snapshot: dict) -> float | None:
    if snapshot["version"] != 1 or snapshot["weapon"] != "GroundBreaker":
        raise ValueError("unsupported snapshot version or weapon")
    terrain = Terrain.from_snapshot(snapshot["terrain"])
    if not isinstance(snapshot["worms"], list) or not 1 <= len(snapshot["worms"]) <= 256:
        raise ValueError("invalid worm list")
    worms = [Worm.from_snapshot(w, terrain) for w in snapshot["worms"]]
    if len({w.id for w in worms}) != len(worms):
        raise ValueError("duplicate worm id")
    shooter = Worm.from_snapshot(snapshot["shooter"], terrain)
    if not any(w == shooter for w in worms) or shooter.enemy:
        raise ValueError("shooter must be a friendly member of worms")
    direction = integer(snapshot["direction"], "direction", -1, 1)
    if direction == 0:
        raise ValueError("direction must be -1 or 1")
    current = number(snapshot["current_angle"], "current_angle", -math.pi / 2, 3 * math.pi / 2)
    step = number(snapshot["angle_step"], "angle_step", math.pi / 180, math.pi / 4)
    local_angle = current if direction == 1 else math.pi - current
    if abs(local_angle) > math.pi / 2 + EPSILON:
        raise ValueError("current angle does not match facing direction")
    power = number(snapshot["power"], "power", 15, 45)
    charge = integer(snapshot["charge"], "charge", 0, 20)
    if charge != 20 or power != 45:
        raise ValueError("v3 aims at full charge/power only")
    damage = number(snapshot["damage"], "damage", 0, 1e6)
    radius = number(snapshot["damage_radius"], "damage_radius", EPSILON, 10000)
    number(snapshot["explosion_radius"], "explosion_radius", 0, 10000)
    gravity = number(snapshot["gravity"], "gravity", EPSILON, 10)
    wind = integer(snapshot["wind_power"], "wind_power", -100000, 100000)
    wind_ax = number(snapshot["wind_ax"], "wind_ax", -100, 100)
    if abs(wind_ax - wind / 1000) > EPSILON:
        raise ValueError("wind fields disagree")
    # Source snapshot must describe stationary worms; do not predict moving bodies.
    for worm in snapshot["worms"]:
        if abs(number(worm["speed_x"], "speed_x", -1000, 1000)) > EPSILON or abs(number(worm["speed_y"], "speed_y", -1000, 1000)) > EPSILON:
            return None
    if not any(w.enemy and w.hp > 0 for w in worms):
        return None
    best_angle = None
    best_rank = None
    for angle in aim_candidates(current, direction, step):
        impact = simulate(terrain, shooter, worms, angle, power, gravity, wind_ax)
        if impact is None:
            continue
        enemy_damage = sum(expected_damage(impact, w, damage, radius) for w in worms if w.enemy)
        friendly_damage = sum(expected_damage(impact, w, damage, radius) for w in worms if not w.enemy)
        net = enemy_damage - friendly_damage
        if enemy_damage <= EPSILON or net <= EPSILON:
            continue
        # Best estimated immediate damage, then fewest taps, then lower angle.
        rank = (net, -abs(angle - current), -angle)
        if best_rank is None or rank > best_rank:
            best_rank, best_angle = rank, angle
    return best_angle


def recv_exact(sock: socket.socket, size: int, *, allow_eof: bool = False) -> bytes | None:
    chunks = bytearray()
    while len(chunks) < size:
        chunk = sock.recv(size - len(chunks))
        if not chunk:
            if allow_eof and not chunks:
                return None
            raise EOFError("truncated frame")
        chunks.extend(chunk)
    return bytes(chunks)


class BridgeHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(30)
        LOG.info("client connected")
        try:
            while True:
                header = recv_exact(self.request, 4, allow_eof=True)
                if header is None:
                    return
                size, = struct.unpack(">I", header)
                if not 1 <= size <= MAX_FRAME:
                    raise ValueError("request length exceeds limit")
                frame = recv_exact(self.request, size)
                snapshot = json.loads(frame)
                # Background fixed-map synchronization uses its own read-only
                # TCP session. It does not fire, aim, or advance game RNG.
                if isinstance(snapshot, dict) and snapshot.get("type") == "map_v1":
                    # The AIR client retains this connection for the entire
                    # match. A default 30s idle timeout would silently throw
                    # away the map cache between slow player turns.
                    self.request.settimeout(120)
                    try:
                        reply_obj = self.server.map_library.handle(snapshot)
                    except (ValueError, KeyError, TypeError) as map_error:
                        LOG.warning("map sync rejected: %s", map_error)
                        reply_obj = {"status": "error", "message": str(map_error)}
                    reply = json.dumps(reply_obj, separators=(",", ":")).encode()
                    self.request.sendall(struct.pack(">I", len(reply)) + reply)
                    continue
                if (isinstance(snapshot, dict) and snapshot.get("type") == "shot_trace"):
                    # Diagnostic-only telemetry from an observed live shot.
                    # It never affects physics, a saved snapshot or the
                    # game's current RNG state.
                    if snapshot.get("version") != 2:
                        raise ValueError("unsupported shot trace protocol")
                    samples = snapshot.get("samples")
                    if not isinstance(samples, list) or len(samples) > 540:
                        raise ValueError("shot trace samples must be a list <= 540")
                    for sample in samples:
                        if not isinstance(sample, dict) or not isinstance(
                                sample.get("elapsed_ms"), (int, float)):
                            raise ValueError("invalid trace frame")
                    if getattr(self.server, "snapshot_dir", None) is not None:
                        filename = self.server.snapshot_dir / (
                            f"shot-trace-{time.time_ns()}.json")
                        with filename.open("xb") as saved:
                            saved.write(frame)
                        LOG.info("saved post-shot trace %s with %d frames: %s",
                                 snapshot.get("snapshot_id", "?"),
                                 len(samples), filename)
                    else:
                        LOG.info("post-shot trace %s with %d frames (use "
                                 "--dump-snapshots to save it)",
                                 snapshot.get("snapshot_id", "?"), len(samples))
                    result = {"version": 2, "id": snapshot.get("snapshot_id"),
                              "status": "trace_saved"}
                    if snapshot.get("weapon") == "Mortar":
                        # The HUD needs actual vs predicted damage even when
                        # bridge.py runs WITHOUT --dump-snapshots. The SWF
                        # transmits before-shot units and the final observed
                        # frame in every trace. This read-only HP comparison
                        # needs no source RGB tiles or full physics oracle.
                        from mortar_oracle import observed_damage_from_trace
                        result["weapon"] = "Mortar"
                        result.update(observed_damage_from_trace(snapshot))
                    if getattr(self.server, "snapshot_dir", None) is not None:
                        # Compare against the actual matching shot snapshot
                        # automatically, but never let an incomplete trace
                        # become an engine-verified prediction.
                        try:
                            from physics_oracle import _find_snapshot, compare
                            source = _find_snapshot(
                                self.server.snapshot_dir,
                                snapshot.get("snapshot_id"),
                                snapshot.get("rng_at_snapshot"))
                            original = json.loads(source.read_text(encoding="utf-8"))
                            original_for_compare = original
                            if snapshot.get("weapon") == "Mortar":
                                # PR18 Siege captures Scene.hitTestPoint
                                # occupancy, NOT auxiliary RGB diagnostics.
                                # Apply the exact same adapter as the
                                # pre-shot analyzer; keep raw original
                                # snapshot and shot trace files unchanged.
                                from weapon_analysis import siege_pr18_occupancy_snapshot
                                original_for_compare = siege_pr18_occupancy_snapshot(
                                    original)
                            comparison = compare(original_for_compare, snapshot)
                            output = self.server.snapshot_dir / (
                                f"physics-diff-{time.time_ns()}.json")
                            output.write_text(json.dumps(
                                comparison, indent=2, allow_nan=False),
                                encoding="utf-8")
                            result["physics_diff_saved"] = str(output)
                            result["physics_verified"] = False
                            result["prediction_contradicted"] = comparison[
                                "prediction_contradicted"]
                            result["main_flight_status"] = comparison[
                                "subsystems"]["main_flight"]["status"]
                            result["weapon"] = snapshot.get("weapon")
                            if snapshot.get("weapon") == "Mortar":
                                result["observed_target_hp_loss"] = comparison.get(
                                    "observed_target_hp_loss")
                                result["predicted_expected_damage"] = comparison.get(
                                    "predicted_expected_damage")
                                result["predicted_snapshot_seed_damage"] = comparison.get(
                                    "predicted_snapshot_seed_damage")
                                result["damage_outside_modeled_range"] = comparison.get(
                                    "damage_outside_modeled_range")
                                actual = result["observed_target_hp_loss"]
                                seed = result["predicted_snapshot_seed_damage"]
                                mean = result["predicted_expected_damage"]
                                result["damage_delta_from_snapshot_seed"] = (
                                    round(actual - seed, 4)
                                    if actual is not None and seed is not None else None)
                                result["damage_delta_from_mean"] = (
                                    round(actual - mean, 4)
                                    if actual is not None and mean is not None else None)
                                # These are *snapshot-time* RNG predictions, not
                                # an assertion that the seed persisted until fire.
                                LOG.info("Mortar game-vs-model: actual target HP loss=%s, "
                                         "captured snapshot-seed=%s, scenario mean=%s, "
                                         "outside modeled range=%s",
                                         result["observed_target_hp_loss"],
                                         result["predicted_snapshot_seed_damage"],
                                         result["predicted_expected_damage"],
                                         result["damage_outside_modeled_range"])
                                # Optional INDEPENDENT source-conditioned replay
                                # with all worm, main/shard and terrain-hit
                                # ledgers. Do not let a replay error prevent
                                # the raw original AIR trace/diff from saving.
                                try:
                                    from siege_live_diff import replay as replay_siege
                                    detailed = replay_siege(original_for_compare, snapshot)
                                    ledger_path = self.server.snapshot_dir / (
                                        f"siege-ledger-{time.time_ns()}.json")
                                    ledger_path.write_text(json.dumps(
                                        detailed, indent=2, allow_nan=False),
                                        encoding="utf-8")
                                    result["siege_replay_saved"] = str(ledger_path)
                                    discrepancies = [
                                        row for row in detailed.get(
                                            "all_unit_differences", [])
                                        if row.get("status") == "compared" and (
                                            row.get("hp_delta_model_minus_game")
                                            or row.get("x_delta_model_minus_game")
                                            or row.get("y_delta_model_minus_game"))]
                                    LOG.info(
                                        "Mortar exact-seed replay: file=%s; "
                                        "real target HP loss=%s; modeled=%s; "
                                        "different units=%s; first crater mismatch=%s",
                                        ledger_path, detailed.get("actual_loss"),
                                        (detailed.get("model") or {}).get("hp_loss"),
                                        len(discrepancies),
                                        next((i for i, row in enumerate(
                                            detailed.get("ordered_ground_damage_pairs", []))
                                              if not row.get("match")), None))
                                except (OSError, ValueError, TypeError, KeyError,
                                        ImportError) as ledger_error:
                                    LOG.warning(
                                        "Mortar detailed replay unavailable: %s",
                                        ledger_error)
                            LOG.info("game-vs-solver physics diff: %s; "
                                     "contradiction=%s",
                                     output, result["prediction_contradicted"])
                        except (OSError, ValueError, TypeError, KeyError,
                                ImportError) as error:
                            LOG.warning("Physics oracle unavailable for trace %s: %s",
                                        snapshot.get("snapshot_id"), error)
                    reply = json.dumps(result, separators=(",", ":")).encode("utf-8")
                    self.request.sendall(struct.pack(">I", len(reply)) + reply)
                    continue
                # Preserve a reproducible expanded snapshot on disk for the
                # shot oracle, even when the wire payload was a tiny map ref.
                saved_frame = frame
                # A cached reference MUST match the bridge's exact active
                # battle revision. Never substitute an old base map after a
                # missed crater or a bridge restart.
                if (isinstance(snapshot, dict) and isinstance(snapshot.get("terrain"), dict)
                        and snapshot["terrain"].get("encoding") == "map-library-ref-v1"):
                    try:
                        snapshot = self.server.map_library.expand(snapshot)
                        saved_frame = json.dumps(snapshot, separators=(",", ":")).encode("utf-8")
                    except (ValueError, KeyError, TypeError) as map_error:
                        reply_obj = {"version": 2, "id": snapshot.get("id"),
                                     "status": "incomplete",
                                     "message": "Cached map not synchronized: " + str(map_error)}
                        reply = json.dumps(reply_obj, separators=(",", ":")).encode()
                        self.request.sendall(struct.pack(">I", len(reply)) + reply)
                        LOG.warning("aim rejected due to terrain revision: %s", map_error)
                        continue
                if getattr(self.server, "snapshot_dir", None) is not None:
                    filename = self.server.snapshot_dir / f"snapshot-{time.time_ns()}.json"
                    with filename.open("xb") as saved:
                        saved.write(saved_frame)
                    LOG.info("saved snapshot %s (%d wire bytes, %d stored): %s",
                             snapshot.get("id", "?"), size, len(saved_frame), filename)
                if getattr(self.server, "print_snapshots", False):
                    print("===== BEGIN WORMIX SNAPSHOT =====", flush=True)
                    print(saved_frame.decode("utf-8"), flush=True)
                    print("===== END WORMIX SNAPSHOT =====", flush=True)
                if isinstance(snapshot, dict) and snapshot.get("version") == 2:
                    from weapon_analysis import analyze_weapon
                    result = analyze_weapon(snapshot)
                else:
                    result = compute_aim(snapshot)
                reply = json.dumps(result, allow_nan=False, separators=(",", ":")).encode("utf-8")
                self.request.sendall(struct.pack(">I", len(reply)) + reply)
                LOG.info("snapshot %s: %s", snapshot.get("id", "?"), result.get("status") if isinstance(result, dict) else result)
                if isinstance(result, dict) and result.get("status") == "incomplete":
                    LOG.warning("snapshot %s incomplete: %s",
                                snapshot.get("id", "?"),
                                result.get("message", "unspecified cause"))
                    capture = snapshot.get("mortar_upgrade")
                    if isinstance(capture, dict):
                        LOG.warning("Mortar capture: valid=%s geometry=%s secondary=%s "
                                    "source=%s error=%s",
                                    capture.get("valid"),
                                    capture.get("barrel_geometry_valid"),
                                    capture.get("shard_params_valid"),
                                    capture.get("secondary_source"),
                                    capture.get("secondary_error"))
        except (OSError, EOFError, ValueError, KeyError, TypeError, OverflowError, zlib.error, binascii.Error) as error:
            LOG.info("client disconnected: %s", error)


class BridgeServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=51337)
    parser.add_argument("--map-library", default="maps",
                        help="persist original fixed maps for reuse across battles")
    parser.add_argument("--dump-snapshots", nargs="?", const="snapshots",
                        metavar="DIRECTORY", help="save each incoming snapshot to JSON")
    parser.add_argument("--print-snapshots", action="store_true",
                        help="print complete snapshot JSON to terminal")
    parser.add_argument("--workers", type=int,
                        default=min(16, max(1, (os.cpu_count() or 2) - 2)),
                        help="parallel CPU processes for aim-angle and shard batches "
                             "(1..16; default: CPU count minus two, up to 16)")
    parser.add_argument("--shard-samples", type=int, default=48,
                        help="random shard outcomes per impact, no early stopping (default: 48)")
    parser.add_argument("--max-shard-impacts", type=int, default=0,
                        help="limit shard impact candidates; 0 searches all (default: 0)")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be 1..65535")
    if not 1 <= args.workers <= 16:
        parser.error("workers must be 1..16")
    if not 1 <= args.shard_samples <= 1024:
        parser.error("shard-samples must be 1..1024")
    if args.max_shard_impacts < 0:
        parser.error("max-shard-impacts must be zero (all) or positive")
    os.environ["WORMIX_WORKERS"] = str(args.workers)
    # The full Siege Destroyer and deterministic GroundBreaker scorers read
    # this separate variable. --workers MUST be authoritative; otherwise a
    # stale WORMIX_DETERMINISTIC_WORKERS=4 from an old workaround silently
    # defeats "bridge.py --workers 12" on the user's M2 Pro.
    os.environ["WORMIX_DETERMINISTIC_WORKERS"] = str(args.workers)
    os.environ["WORMIX_SHARD_SAMPLES"] = str(args.shard_samples)
    os.environ["WORMIX_SHARD_IMPACTS"] = str(args.max_shard_impacts)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    # Import the kit at startup so a stale checkout cannot silently fall
    # back to the old reconstructed worm_collide search. No extra flag is
    # needed: analyze_weapon -> drown_solver -> shards.run_sample always
    # creates these UnitModel instances for GroundBreaker candidates.
    from unit_physics import source_text as _worm_kit_source_text
    from groundbreaker_unit_adapter import attach_source_units as _attach_source_units
    if not _worm_kit_source_text() or not callable(_attach_source_units):
        raise RuntimeError("GroundBreaker worm-physics kit unavailable")
    LOG.info("GroundBreaker worm engine: uploaded source-ported UnitModel "
             "(automatic for bridge search; raster/shards still unverified)")
    from siege_raster_backend import load_stencils
    if os.environ.get("WORMIX_SIEGE_RASTER", "fitted") != "legacy":
        stamps = load_stencils(os.environ.get("WORMIX_RASTER_CALIBRATION"))
        LOG.info("Siege terrain raster: %s stencil (%d radii); "
                 "missing prior-turn ARGB alpha remains unverified",
                 stamps.origin, len(stamps.stencils))
    else:
        LOG.info("Siege terrain raster: legacy analytical circle (A/B only)")
    snapshot_dir = Path(args.dump_snapshots).resolve() if args.dump_snapshots else None
    if snapshot_dir is not None:
        snapshot_dir.mkdir(parents=True, exist_ok=True)
    from map_library import MapLibrary
    map_library = MapLibrary(args.map_library)
    LOG.info("Fixed terrain library: %s (full base once per new map; "
             "battle patches are versioned)", map_library.directory)
    with BridgeServer(("127.0.0.1", args.port), BridgeHandler) as server:
        server.map_library = map_library
        server.snapshot_dir = snapshot_dir
        server.print_snapshots = args.print_snapshots
        if snapshot_dir is not None:
            LOG.info("snapshot capture enabled: %s", snapshot_dir)
        LOG.info("angle-batch worker processes=%s (configured --workers=%d); "
                 "shard samples/impact=%d, candidate limit=%s",
                 os.environ.get("WORMIX_DETERMINISTIC_WORKERS"), args.workers,
                 args.shard_samples, args.max_shard_impacts or "ALL")
        LOG.info("listening on 127.0.0.1:%d; use adb reverse tcp:%d tcp:%d", args.port, args.port, args.port)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
