"""Original-source damage-only previews (all projectiles assumed to hit).

Shotgun, Kalash, ElectroGun and Incinerator LaserGun from original AVM2;
KamikazeDynamite=70 physical damage, radius 70 at the selected enemy center.
FIRE/SHOCK bypass the PHYSICAL attack/armor branch of adjustDamage but
still use the source elemental bonus/resistance and per-hit HP rounding.
No terrain, aiming, burn DOT, or guaranteed hit validation.
"""
from __future__ import annotations

import math
from game_damage import adjust_physical_damage, damage_stats

WEAPONS = frozenset(("Shotgun", "Kalash", "ElectroGun", "LaserGun"))
KAMIKAZE_RAW_DAMAGE = 70.0


def _bad(snapshot, reason):
    return {"version": 2, "id": snapshot.get("id"),
            "status": "unsupported", "message": str(reason),
            "simulation_mode": "full_hit_damage_preview"}


def _physical_hit(raw, attacker, defender, bullet_armor_reduction_pc=0):
    if not isinstance(bullet_armor_reduction_pc, int) or not 0 <= bullet_armor_reduction_pc <= 100:
        raise ValueError("invalid bullet armor reduction")
    if bullet_armor_reduction_pc:
        # Source Bullet.getReducedVictimArmor = uint(Math.round(0.01 * pct
        # * victim.armor)). Bullet TEMPORARILY subtracts this number from
        # target armor during inflictDamage and restores armor immediately.
        # Standard attacker penetration is then applied independently.
        original_armor = defender["armor"]
        armor_removed = math.floor(original_armor * bullet_armor_reduction_pc / 100 + 0.5)
        defender = {**defender, "armor": original_armor - armor_removed}
    result = adjust_physical_damage(raw, attacker, defender)
    if not result.stats_verified:
        raise ValueError("uncaptured physical damage modifier: " +
                         ", ".join(result.limitations))
    return max(0, result.hp_loss)


def _elemental_hit(raw, attacker, defender, damage_type):
    """Source -Z1C: percentage bonus, then resistance, then HP dodge/ceil."""
    if damage_type not in ("FIRE", "SHOCK"):
        raise ValueError("unknown element")
    prefix = "fire" if damage_type == "FIRE" else "shock"
    attack_key, resist_key = prefix + "_bonus", prefix + "_resistance"
    for name, data, key in (("attacker", attacker, attack_key),
                            ("defender", defender, resist_key)):
        value = data.get(key)
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value) or not -10000 <= value <= 10000):
            raise ValueError(name + " " + key + " missing or invalid in AIR snapshot")
    val = raw
    if attacker.get("offensive_buff_active"):
        if attacker.get("offensive_buff_mode") != "percentage":
            raise ValueError("unmodeled offensive buff")
        val += val * float(attacker.get("offensive_buff_value", 0)) / 100
    elif attacker.get("offensive_buff_capture_valid") is not True:
        raise ValueError("attacker offensive buff state unknown")
    # FIRE/SHOCK do not enter attack_multiplier / armor_multiplier.
    val += val * attacker[attack_key] / 100
    val -= val * defender[resist_key] / 100
    if defender.get("hp_dodge_mode") is True:
        factor = defender.get("hp_dodge_multiplier")
        if not isinstance(factor, (int, float)) or not math.isfinite(factor):
            raise ValueError("unknown HP dodge multiplier")
        val *= factor
    elif defender.get("hp_dodge_capture_valid") is not True:
        raise ValueError("HP dodge state not captured")
    if defender.get("physical_block_buff_active") is True:
        raise ValueError("unknown HP damage-override buff")
    if defender.get("physical_block_capture_valid") is not True:
        raise ValueError("HP damage-override state not captured")
    return max(0, math.ceil(val))


def analyze_full_hit(snapshot: dict) -> dict:
    weapon = snapshot.get("weapon")
    if weapon not in WEAPONS:
        return _bad(snapshot, "Unsupported full-hit weapon")
    worms = snapshot.get("worms")
    if not isinstance(worms, list):
        return _bad(snapshot, "Missing observed unit list")
    target_id = str(snapshot.get("target_id"))
    try:
        matches = [w for w in worms if isinstance(w, dict)
                   and str(w.get("id")) == target_id and w.get("enemy")
                   and float(w.get("hp", 0)) > 0]
        if len(matches) != 1:
            raise ValueError("Selected living enemy missing/ambiguous")
        shooter = snapshot.get("shooter", {})
        if not isinstance(shooter, dict):
            raise ValueError("Missing shooter stats")
        atk = damage_stats(shooter.get("damage_stats"))
        defense = damage_stats(matches[0].get("damage_stats"))
        if atk is None or defense is None:
            raise ValueError("Capture both units' attack/armor and active buffs")
        raw = float(snapshot["damage"])
        if not math.isfinite(raw) or not 0 <= raw < 100000:
            raise ValueError("invalid equipped ammo damage")
        n = snapshot.get("weapon_hit_count")
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 64:
            raise ValueError("weapon projectile/frame count not captured")
        if weapon == "Shotgun":
            # The Jackhammer has TWO shots of SIX pellets each (per the
            # upgrade description). The captured quantityBullets is 6.
            if n != 6 or raw != 14:
                raise ValueError("Jackhammer requires 2 shots × 6 pellets × 14 HP")
            display = "Jackhammer"
            hit = _physical_hit(raw, atk, defense)
            components = [{"label": "pellets", "hits": 12,
                           "hp_each": hit, "raw_each": raw}]
        elif weapon == "Kalash":
            # Kalash sets Bullet.setArmorReductionPc(30) on EVERY bullet.
            # Source Bullet temporarily subtracts round(armor * .30)
            # before the normal attack/armor/penetration/HP pipeline.
            percent = snapshot.get("weapon_armor_reduction")
            if n != 3 or raw != 18 or percent != 30:
                raise ValueError("Assault Rifle requires 3 bursts × 3 bullets × 18 HP with 30% armor reduction")
            display = "Assault Rifle"
            hit = _physical_hit(raw, atk, defense, bullet_armor_reduction_pc=percent)
            components = [{"label": "bullets", "bursts": 3,
                           "bullets_per_burst": 3, "hits": 9,
                           "hp_each": hit, "raw_each": raw,
                           "armor_reduction_percent": percent}]
        elif weapon == "ElectroGun":
            # Source _-S1A is SHOCK type: its first collision deals 45,
            # then bounce dispatches 3 independent SHOCK customDamage
            # events of 30 (static fields _-fI=3, _-g1c=30).
            if n != 1 or raw != 45:
                raise ValueError("Energy Rifle requires 45 HP main hit + 3 × 30 HP SHOCK strikes")
            display = "Energy Rifle"
            hit = _elemental_hit(raw, atk, defense, "SHOCK")
            strike = _elemental_hit(30.0, atk, defense, "SHOCK")
            components = [{"label": "initial_shock", "hits": 1,
                           "hp_each": hit, "raw_each": raw},
                          {"label": "electric_strikes", "hits": 3,
                           "hp_each": strike, "raw_each": 30.0}]
        else:
            if snapshot.get("laser_burning") is not True:
                raise ValueError("Requires FIRE Incinerator laser upgrade")
            display = "Incinerator"
            hit = _elemental_hit(raw, atk, defense, "FIRE")
            components = [{"label": "beam_frames", "hits": n,
                           "hp_each": hit, "raw_each": raw}]
        kamikaze = _physical_hit(KAMIKAZE_RAW_DAMAGE, atk, defense)
        damage = sum(c["hits"] * c["hp_each"] for c in components)
        total_hits = sum(c["hits"] for c in components)
        combined = damage + kamikaze
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        return _bad(snapshot, str(exc))
    return {
        "version": 2, "id": snapshot.get("id"),
        "status": "damage_prediction", "target": target_id, "weapon": weapon,
        "weapon_name": display, "weapon_hit_count": total_hits,
        "per_hit_hp_damage": hit, "damage_components": components,
        "weapon_damage": damage,
        "kamikaze_damage": kamikaze,
        "weapon_plus_kamikaze_damage": combined,
        "damage_type": ("FIRE" if weapon == "LaserGun" else
                        "SHOCK" if weapon == "ElectroGun" else "PHYSICAL"),
        "simulation_mode": "full_hit_damage_preview",
        "damage_assumption": ("All bullets / beam contact frames hit; point-blank "
                              "belt after volley. Excludes delayed FIRE DOT, "
                              "falloff, HP cap, movement and misses."),
        "message": (f"{display}: {damage} HP (all {total_hits} hits assumed)\n"
                    f"weapon+kamikaze: {combined} |         kamikaze damage:{kamikaze}")
    }
