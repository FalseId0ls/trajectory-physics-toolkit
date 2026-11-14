"""Deterministic port of Wormix's actual seeded game RNG.

SOURCE (decompiled user-supplied game scripts.zip):
ru/pragmatix/flox/utils/§_-W1P§.pcode
  public var seed:Number;
  public var counter:int;
  getRandom: seed = (seed*9301+49297)%233280; return seed/233280
  getIntInRange/getNumInRange/getBoolean: increment counter once in the
  wrapper and once in getRandom. This double increment is intentional.

This reproduces the RNG output conditional on a correctly captured state.
It does NOT make projectile outcomes exact. The main weapon/secondary
projectile code may consume random values between the snapshot and launch;
nor does it reproduce the actual game physics or mutable world state.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


MODULUS = 233280.0
MULTIPLIER = 9301.0
INCREMENT = 49297.0


def _as_int32(x: int) -> int:
    return (int(x) + (1 << 31)) % (1 << 32) - (1 << 31)


@dataclass
class GameRNG:
    seed: float
    counter: int

    def __post_init__(self):
        if isinstance(self.seed, bool) or not isinstance(self.seed, (int, float)):
            raise ValueError("game RNG seed must be numeric")
        self.seed = float(self.seed)
        if not math.isfinite(self.seed):
            raise ValueError("game RNG seed must be finite")
        if isinstance(self.counter, bool) or not isinstance(self.counter, int):
            raise ValueError("game RNG counter must be an integer")
        self.counter = _as_int32(self.counter)

    @classmethod
    def from_snapshot(cls, snapshot: dict) -> "GameRNG":
        state = snapshot["rng_state"]
        if not isinstance(state, dict):
            raise ValueError("rng_state must be a JSON object")
        return cls(state["seed"], state["counter"])

    def state(self) -> dict:
        return {"seed": self.seed, "counter": self.counter}

    def copy(self) -> "GameRNG":
        return GameRNG(self.seed, self.counter)

    def _tick(self) -> None:
        self.counter = _as_int32(self.counter + 1)

    def get_random(self) -> float:
        self._tick()
        # ActionScript Number % is a floating remainder (not Python's
        # always-positive modulo for negative numbers).
        self.seed = math.fmod(self.seed * MULTIPLIER + INCREMENT, MODULUS)
        return self.seed / MODULUS

    def get_num_in_range(self, low: float, high: float) -> float:
        """Game's range helper uses (high - low + 1), even for floats."""
        self._tick()
        return float(low) + (float(high) - float(low) + 1.0) * self.get_random()

    def get_int_in_range(self, low: float, high: float) -> int:
        self._tick()
        return math.floor(float(low) + (float(high) - float(low) + 1.0) * self.get_random())

    def get_boolean(self) -> bool:
        self._tick()
        return self.get_random() < 0.5

    def peek(self, count: int) -> list[float]:
        """Read hypothetical future draws without changing captured state."""
        if not 0 <= count <= 10000:
            raise ValueError("count must be in 0..10000")
        clone = self.copy()
        return [clone.get_random() for _ in range(count)]
