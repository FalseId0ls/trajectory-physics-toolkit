#!/usr/bin/env python3
"""
Wormix FugasAimMod — Python physics bridge.

Listens on 127.0.0.1:51337. For each TCP connection, runs an inner loop:
  1. Read 4-byte big-endian length prefix.
  2. Read `length` bytes of JSON: {"ax":<x>,"ay":<y>,"wind":<w>,"angle":<a>}
  3. Compute the recommended aim angle (radians).
  4. Write 4-byte big-endian length + reply body (the angle as a string,
     parseable by AS3 parseFloat).

The SWF's FugasAimMod.onEnterFrame sends a snapshot every 120 frames (~2s)
and applies any pending reply via AngleCrosshair.setAngle(Number).

Run on the Mac (or any host with python3) and forward to the phone with:

    adb reverse tcp:51337 tcp:51337
    python3 bridge.py

or run on the phone itself via Termux + python.

The physics is documented in the project README. Constants used here:
    GRAVITY_AY = 1.0      px/frame^2   (Force.as:13)
    MAX_POWER  = 45       px/frame     (Bazooka.as:25)
    ANGLE_STEP = pi/72    rad           (AngleCrosshair.as:30, 2.5 deg per tap)
    ANGLE_RANGE = pi/2    rad           (AngleCrosshair.as:36, -90..+90 deg)

The `compute_aim()` function below is intentionally a placeholder.
Replace it with the real drown-analysis once you also capture the
target worm + terrain grid (Phase 3).
"""

from __future__ import annotations

import json
import math
import socket
import struct
import sys
import threading
import time
from typing import Optional, Tuple

# ----- Physics constants (provenance in README.md, section 7) -----
GRAVITY_AY: float = 1.0           # Force.as:13 (angle pi/2, module 1 -> ay=sin(pi/2)*1=1)
MAX_POWER:  float = 45.0          # Bazooka.as:25
ANGLE_STEP: float = math.pi / 72  # AngleCrosshair.as:30 (2.5 deg)
ANGLE_MIN:  float = -math.pi / 2  # AngleCrosshair.as:36,72
ANGLE_MAX:  float =  math.pi / 2

HOST = "127.0.0.1"
PORT = 51337

# ----- Wire protocol helpers -----

def _recv_exact(sock: socket.socket, n: int) -> Optional[bytes]:
    """Read exactly n bytes from sock. Returns None on EOF/error."""
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except (ConnectionError, OSError):
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def _read_message(sock: socket.socket) -> Optional[dict]:
    """Read one length-prefixed JSON message. Returns None on EOF."""
    hdr = _recv_exact(sock, 4)
    if hdr is None:
        return None
    (length,) = struct.unpack(">I", hdr)
    if length == 0 or length > 64 * 1024:
        sys.stderr.write(f"[bridge] bad message length {length}, dropping\n")
        return None
    body = _recv_exact(sock, length)
    if body is None:
        return None
    try:
        text = body.decode("utf-8", errors="replace")
        msg = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        sys.stderr.write(f"[bridge] bad JSON: {e!r} body={body!r}\n")
        return None
    return msg


def _write_message(sock: socket.socket, payload: str) -> None:
    body = payload.encode("utf-8")
    sock.sendall(struct.pack(">I", len(body)) + body)


# ----- Physics: trajectory simulation -----

def simulate_trajectory(
    shooter_x: float,
    shooter_y: float,
    angle: float,
    wind_power: int,
    power: float = MAX_POWER,
    max_steps: int = 600,
    scene_w: float = 2000.0,
    scene_h: float = 1000.0,
    water_y: Optional[float] = None,
) -> Optional[Tuple[float, float]]:
    """
    Euler-integrate the fugas missile trajectory.
    Returns the (x, y) of impact (terrain hit, scene exit, or water hit), or None if no impact within max_steps.

    Coordinate system (Flash/Starling): +x right, +y DOWN.
    Angle convention: positive = pointing down-right, negative = up-right.
    Wind: ax = windPower / 1000, ay = 0.
    Gravity: ay = +1.0 px/frame^2 (downward).
    """
    # Initial velocity
    vx = math.cos(angle) * power
    vy = math.sin(angle) * power
    wind_ax = wind_power / 1000.0

    x = float(shooter_x)
    y = float(shooter_y)

    for step in range(max_steps):
        # Per the README: forces are applied AFTER position update.
        # Sub-stepped 1-pixel movement along the longer axis is what the game does,
        # but for our analysis the coarse Euler step is good enough (we only need
        # the impact location to within a few pixels).
        x += vx
        y += vy
        vx += wind_ax
        vy += GRAVITY_AY

        # Exit conditions
        if x < 0 or x > scene_w:
            return (x, y)
        if y < 0:
            # off the top — keep going, gravity will bring it back down
            continue
        if y > scene_h:
            return (x, y)
        if water_y is not None and y > water_y:
            return (x, y)
        # In the real game, scene.hitTestPoint(x, y) is checked per sub-step.
        # Without the terrain grid we cannot do that here — return None to
        # signal "no terrain info".
    return (x, y)


# ----- Aim computation -----

def compute_aim(snapshot: dict) -> float:
    """
    Compute the recommended aim angle in radians.

    Phase 2 MVP: echo back the current angle plus a tiny delta to demonstrate
    the full pipeline (SWF -> socket -> Python -> socket -> SWF -> setAngle)
    is alive. The delta is one ANGLE_STEP (2.5 deg) upward — clearly visible
    on the in-game crosshair, easily attributable to the bridge, and easily
    reverted by the user.

    REPLACE THIS FUNCTION with the real drown-analysis once you also
    capture target worm position + terrain grid (Phase 3).
    """
    angle = float(snapshot.get("angle", 0.0))
    ax = float(snapshot.get("ax", 0.0))
    ay = float(snapshot.get("ay", 0.0))
    wind = int(snapshot.get("wind", 0))

    # Nudge one step upward (towards the sky, i.e. more negative).
    recommended = angle - ANGLE_STEP

    # Snap to the nearest ANGLE_STEP multiple (the game's setAngle snaps anyway,
    # but this keeps the value clean for debugging).
    recommended = round(recommended / ANGLE_STEP) * ANGLE_STEP

    # Clamp to the legal range.
    if recommended < ANGLE_MIN:
        recommended = ANGLE_MIN
    elif recommended > ANGLE_MAX:
        recommended = ANGLE_MAX

    # Defensive logging (visible on the Mac terminal where bridge.py runs).
    sys.stdout.write(
        f"[bridge] ax={ax:.1f} ay={ay:.1f} wind={wind} cur={angle:.4f} -> rec={recommended:.4f}\n"
    )
    sys.stdout.flush()
    return recommended


# ----- Per-connection handler -----

def handle_connection(conn: socket.socket, addr) -> None:
    sys.stdout.write(f"[bridge] connection from {addr}\n")
    sys.stdout.flush()
    conn.settimeout(60.0)
    try:
        while True:
            msg = _read_message(conn)
            if msg is None:
                break
            try:
                recommended = compute_aim(msg)
            except Exception as e:
                sys.stderr.write(f"[bridge] compute_aim failed: {e!r}\n")
                # Echo current angle on error so the crosshair doesn't get stuck.
                recommended = float(msg.get("angle", 0.0))
            # Reply is the angle as a decimal string. AS3 parseFloat handles
            # scientific notation, leading/trailing whitespace, etc.
            reply = repr(float(recommended))
            try:
                _write_message(conn, reply)
            except (ConnectionError, OSError) as e:
                sys.stderr.write(f"[bridge] send failed: {e!r}\n")
                break
    except socket.timeout:
        sys.stderr.write(f"[bridge] connection {addr} timed out\n")
    finally:
        try:
            conn.close()
        except OSError:
            pass
        sys.stdout.write(f"[bridge] connection {addr} closed\n")
        sys.stdout.flush()


# ----- Main -----

def main() -> int:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((HOST, PORT))
    srv.listen(8)
    sys.stdout.write(f"[bridge] listening on {HOST}:{PORT}\n")
    sys.stdout.write(
        "[bridge] if running on Mac, on the phone's localhost forward with:\n"
        f"[bridge]   adb reverse tcp:{PORT} tcp:{PORT}\n"
    )
    sys.stdout.flush()
    try:
        while True:
            conn, addr = srv.accept()
            t = threading.Thread(target=handle_connection, args=(conn, addr), daemon=True)
            t.start()
    except KeyboardInterrupt:
        sys.stdout.write("\n[bridge] shutting down\n")
        sys.stdout.flush()
    finally:
        srv.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
