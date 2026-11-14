"""Source-derived GroundBreaker physical-damage calculation.

§_-Z1C§.adjustDamage: first §_-i1G§ (level/attack), then
§_-Gv§ (armor diminishing returns), after percentage penetration.
The blast's physics impulse uses ADJUSTED EVENT POWER; HP deduction is
Math.ceil(power) in AttributeHitPoint.onDamaged. Legacy snapshots omit
stats and are explicitly marked as non-verified raw-damage fallbacks.
"""
from __future__ import annotations
import math
from dataclasses import dataclass

@dataclass(frozen=True)
class DamageResult:
    raw: float
    power: float
    hp_loss: int
    stats_verified: bool
    limitations: tuple[str, ...] = ()
    effective_armor: int | None = None

def _int_stat(data: dict, key: str, lo: int, hi: int) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise ValueError("invalid damage stat: " + key)
    return value

def damage_stats(data: dict | None) -> dict | None:
    if not isinstance(data, dict) or data.get("valid") is not True:
        return None
    _int_stat(data, "level", 1, 100000)
    _int_stat(data, "max_level", 1, 100000)
    _int_stat(data, "attack", -1000000, 1000000)
    _int_stat(data, "armor", -1000000, 1000000)
    _int_stat(data, "penetration_percent", -1000000, 100)
    return data

def attack_multiplier(level: int, attack: int, max_level: int) -> float:
    """§_-i1G§, AVM2 Math.round(100000*coefficient)/100000."""
    lvl = min(level, max_level)
    if lvl <= 0:
        raise ValueError("invalid effective level")
    limited = min(3 * lvl, attack)
    overflow = max(0, attack - limited)
    coefficient = 0.036 - 0.012 * math.log(0.13 * lvl)
    coefficient = math.floor(coefficient * 100000 + 0.5) / 100000
    return 1 + limited * coefficient + overflow * 0.01

def effective_armor(armor: int, penetration_percent: int) -> int:
    """adjustDamage converts armor to int after percentage penetration."""
    if armor > 0 and penetration_percent > 0:
        return int(max(0, armor - min(100, penetration_percent) * armor / 100))
    return armor

def armor_multiplier(armor: int) -> float:
    """§_-Gv§: protection asymptotically approaches 0.05/0.067."""
    return 1 - 0.05 * armor / (1 + 0.067 * abs(armor))

def adjust_physical_damage(raw: float, attacker: dict | None,
                           defender: dict | None) -> DamageResult:
    if not math.isfinite(raw) or raw < 0:
        raise ValueError("invalid physical damage")
    a, d = damage_stats(attacker), damage_stats(defender)
    if a is None or d is None:
        missing = []
        if a is None:
            missing.append("attacker_stats_missing")
        if d is None:
            missing.append("defender_stats_missing")
        return DamageResult(raw, raw, math.ceil(raw), False, tuple(missing))
    power = raw
    limitations = []
    if a.get("offensive_buff_active"):
        if a.get("offensive_buff_mode") == "percentage":
            power += power * float(a.get("offensive_buff_value", 0)) / 100
        else:
            limitations.append("offensive_buff_unhandled")
    elif a.get("offensive_buff_capture_valid") is not True:
        limitations.append("offensive_buff_unknown")
    power *= attack_multiplier(a["level"], a["attack"], a["max_level"])
    armor = effective_armor(d["armor"], a["penetration_percent"])
    power *= armor_multiplier(armor)
    hp_power = power
    if d.get("hp_dodge_mode") is True:
        factor = d.get("hp_dodge_multiplier")
        if factor is None:
            limitations.append("hp_dodge_multiplier_unknown")
        else:
            # AttributeHitPoint.onDamaged changes HP loss; keep the impulse
            # based on the pre-dodge event power.
            hp_power = power * float(factor)
    else:
        hp_power = power
        if d.get("hp_dodge_capture_valid") is not True:
            limitations.append("hp_dodge_unknown")
    if d.get("physical_block_buff_active") is True:
        limitations.append("physical_block_hp_override_unknown")
    elif d.get("physical_block_capture_valid") is not True:
        limitations.append("physical_block_unknown")
    hp_loss = math.ceil(hp_power)
    return DamageResult(raw, power, hp_loss, not limitations,
                        tuple(limitations), armor)
