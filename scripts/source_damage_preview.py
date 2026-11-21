"""Conservative counterfactual full-hit damage and Alchemist's Flask variants.

This predicts no collision, activation, projectile traversal, or turn ordering.
Each damage event passes separately through AVM2's attack/armor or elemental
rules and HP rounding. Only explicitly supported upgraded loadouts are accepted.

Source links: game AVM2 classes Shotgun, Kalash, ElectroGun, LaserGun,
SniperRifle, HomingBazooka, MineWeapon, ClusterGrenade, FreezingBazooka,
BunkerBuster, weapons.damage._-Z1C, ammo.AlchemistFlask, debuff._-l8.
"""
from __future__ import annotations
import math
from game_damage import adjust_physical_damage, damage_stats

WEAPONS = frozenset(("Shotgun", "Kalash", "ElectroGun", "LaserGun",
                     "SniperRifle", "HomingBazooka", "MineWeapon",
                     "ClusterGrenade", "FreezingBazooka", "BunkerBuster",
                     "SuperBunkerBuster", "DrillGun", "Drill", "Auger"))
KAMIKAZE_RAW_DAMAGE = 70.0


def _bad(snapshot, reason):
    return {"version": 2, "id": snapshot.get("id"), "status": "unsupported",
            "message": str(reason), "simulation_mode": "full_hit_damage_preview"}


def _physical_hit(raw, attacker, defender, bullet_armor_reduction_pc=0):
    if not isinstance(bullet_armor_reduction_pc, int) or not 0 <= bullet_armor_reduction_pc <= 100:
        raise ValueError("invalid bullet armor penetration")
    if bullet_armor_reduction_pc:
        # Source Bullet.getReducedVictimArmor -> uint(Math.round(0.01 * pc * armor)).
        original = defender["armor"]
        removed = math.floor(original * bullet_armor_reduction_pc / 100 + 0.5)
        defender = {**defender, "armor": original - removed}
    result = adjust_physical_damage(raw, attacker, defender)
    if not result.stats_verified:
        raise ValueError("uncaptured physical modifier: " + ", ".join(result.limitations))
    return max(0, result.hp_loss)


def _elemental_hit(raw, attacker, defender, element):
    if element not in ("FIRE", "SHOCK", "FROST"):
        raise ValueError("unknown damage type")
    prefix = element.lower()
    attack_key, resist_key = prefix + "_bonus", prefix + "_resistance"
    for who, data, key in (("attacker", attacker, attack_key),
                           ("defender", defender, resist_key)):
        val = data.get(key)
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            raise ValueError(who + " " + key + " not captured")
    val = float(raw)
    if attacker.get("offensive_buff_active"):
        if attacker.get("offensive_buff_mode") != "percentage":
            raise ValueError("unhandled offensive buff")
        val += val * float(attacker.get("offensive_buff_value", 0)) / 100
    elif attacker.get("offensive_buff_capture_valid") is not True:
        raise ValueError("offensive buff status unknown")
    val += val * attacker[attack_key] / 100
    val -= val * defender[resist_key] / 100
    if defender.get("hp_dodge_mode") is True:
        factor = defender.get("hp_dodge_multiplier")
        if factor is None or not math.isfinite(float(factor)):
            raise ValueError("HP dodge multiplier unknown")
        val *= factor
    elif defender.get("hp_dodge_capture_valid") is not True:
        raise ValueError("HP dodge status unknown")
    if defender.get("physical_block_buff_active") or defender.get("physical_block_capture_valid") is not True:
        raise ValueError("HP-damage override buff unknown")
    return max(0, math.ceil(val))


def _swap_base_stats(stats):
    """AVM2 debuff._-l8._-G1R swaps attribute.getBase() only, not bonuses.

    Keep the delta between currently effective attribute.value and getBase().
    Only correct for additive bonuses; non-additive dynamic effects are not
    re-evaluated and are explicitly a conditional scenario limitation.
    """
    base_atk, base_arm = stats.get("attack_base"), stats.get("armor_base")
    if (not isinstance(base_atk, int) or isinstance(base_atk, bool) or
        not isinstance(base_arm, int) or isinstance(base_arm, bool)):
        raise ValueError("Flask needs both captured BASE attack/armor stats")
    return {**stats,
            "attack": stats["attack"] + base_arm - base_atk,
            "armor": stats["armor"] + base_atk - base_arm}


def _damage_events(weapon, snap, raw, count, attacker, defender):
    """Returns (weapon label, [per-event components], metadata)."""
    def phys(label, hits, per_hit, reduction=0):
        damage = _physical_hit(per_hit, attacker, defender, reduction)
        return {"label": label, "hits": hits, "raw_each": per_hit,
                "hp_each": damage, "total": hits * damage,
                "armor_reduction_percent": reduction}
    def elem(label, hits, per_hit, etype):
        damage = _elemental_hit(per_hit, attacker, defender, etype)
        return {"label": label, "hits": hits, "raw_each": per_hit,
                "hp_each": damage, "total": hits * damage, "damage_type": etype}
    if weapon == "Shotgun":
        if count != 6 or raw != 14:
            raise ValueError("Jackhammer requires two shots of 6 pellets × 14 HP")
        return "Jackhammer", [phys("2 shots / pellets", 12, raw)], {}
    if weapon == "Kalash":
        if count != 3 or raw != 18 or snap.get("weapon_armor_reduction") != 30:
            raise ValueError("Assault Rifle requires 3 bursts of 3 bullets × 18 HP, 30% armor ignored")
        return "Assault Rifle", [phys("3 bursts / bullets", 9, raw, 30)], {"armor_ignored_percent": 30}
    if weapon == "ElectroGun":
        if count != 1 or raw != 45:
            raise ValueError("Energy Rifle requires first hit 45 plus three 30 HP SHOCK strikes")
        return "Energy Rifle", [elem("initial hit", 1, raw, "SHOCK"),
                                elem("electric follow-ups", 3, 30.0, "SHOCK")], {}
    if weapon == "LaserGun":
        if snap.get("laser_burning") is not True:
            raise ValueError("Incinerator upgrade burning flag absent")
        return "Incinerator", [elem("beam contacts", count, raw, "FIRE")], {"excluded": "delayed burn DOT"}
    if weapon == "SniperRifle":
        if raw != 110 or snap.get("weapon_armor_reduction") != 40:
            raise ValueError("Anti-tank rifle 110-HP / 40% armor-ignoring profile not verified")
        return "Anti-tank rifle", [phys("first target", 1, raw, 40)], {"excluded": "later pierced targets"}
    if weapon == "MineWeapon":
        if raw != 50:
            raise ValueError("Destruction mine 50 HP upgrade not verified")
        return "Destruction mine", [phys("point-blank mine blast", 1, raw)], {"assumption": "mine triggers and victim is at explosion center"}
    if weapon == "ClusterGrenade":
        if snap.get("sensory_upgrade") is not True or raw != 45:
            raise ValueError("Sensory grenade 45+9×15 upgraded ammo not confirmed")
        return "Sensory grenade", [phys("main explosion", 1, 45.0),
                                   phys("all fragments", 9, 15.0)], {"assumption": "every fragment also hits"}
    if weapon == "FreezingBazooka":
        if raw != 80:
            raise ValueError("Ice spike 80 HP profile not verified")
        # Source FreezingBazooka.applyBonusOnDebuffs: +50% if the victim
        # already has slowed OR frozen debuff; never assume that state.
        frozen = snap.get("target_frozen")
        slowed = snap.get("target_slowed")
        if not isinstance(frozen, bool) or not isinstance(slowed, bool):
            raise ValueError("Capture current enemy frozen/slowed state")
        adjusted = raw * (1.5 if frozen or slowed else 1.0)
        return "Ice spike", [elem("frost direct hit", 1, adjusted, "FROST")], {
            "target_frozen": frozen, "target_slowed": slowed,
            "bonus_on_debuff_percent": 50 if frozen or slowed else 0,
            "excluded": "subsequent freeze-control effects"}
    if weapon in ("BunkerBuster", "SuperBunkerBuster"):
        if raw != 60 or snap.get("weapon_armor_reduction") != 50:
            raise ValueError("Concussive bunker crusher 60 HP/50% armor profile not verified")
        return "Concussive bunker crusher", [phys("direct blast", 1, raw, 50)], {
            "assumption": "missile descends onto target, no blast falloff"}
    if weapon == "HomingBazooka":
        # Source shot grows with in-air time. Without simulating flight time
        # a single exact HP loss is ungrounded; report endpoint range only.
        if raw < 0 or raw > 140:
            raise ValueError("invalid Infrared missile ammo damage")
        a, b = phys("short flight", 1, 60.0), phys("maximum flight", 1, 140.0)
        return "Infrared missile", [a], {"damage_range_physical": [a["total"], b["total"]],
                                          "excluded": "unknown actual flight time; not a precise forecast"}
    if weapon == "DrillGun":
        # Verified original DrillMissile.onCollide branches:
        # hitting a Unit (_-511) enters L65, calls inflictDamage with
        # drillParamSet.damage ONCE and disposes the missile. Digging into
        # ordinary ground instead enters L96 and makes 10-damage erosion
        # events; those do not apply to a direct enemy contact.
        return "Drill rocket", [phys("direct unit collision", 1, raw)], {
            "assumption": "DrillMissile directly collides with selected enemy"}
    if weapon in ("Drill", "Auger"):
        raise ValueError("Auger/Drill melee contact counts require original frame timing; not DrillGun")
    raise ValueError("Unsupported upgraded weapon")


def analyze_full_hit(snapshot: dict) -> dict:
    weapon = snapshot.get("weapon")
    if weapon not in WEAPONS:
        return _bad(snapshot, "unsupported full-hit weapon")
    worms = snapshot.get("worms")
    if not isinstance(worms, list):
        return _bad(snapshot, "missing observed unit list")
    target_id = str(snapshot.get("target_id"))
    try:
        matches = [w for w in worms if isinstance(w, dict) and
                   str(w.get("id")) == target_id and w.get("enemy") and
                   float(w.get("hp", 0)) > 0]
        if len(matches) != 1:
            raise ValueError("selected living opponent missing/ambiguous")
        defender_unit = matches[0]
        shooter = snapshot.get("shooter")
        atk = damage_stats(shooter.get("damage_stats") if isinstance(shooter, dict) else None)
        defense = damage_stats(defender_unit.get("damage_stats"))
        if atk is None or defense is None:
            raise ValueError("attacker/defender damage stats missing")
        raw = float(snapshot["damage"])
        if not math.isfinite(raw) or not 0 <= raw < 100000:
            raise ValueError("invalid equipped ammo damage")
        count = snapshot.get("weapon_hit_count")
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 120:
            raise ValueError("per-shot projectile/contact count unknown")
        label, events, meta = _damage_events(weapon, snapshot, raw, count, atk, defense)
        damage = sum(c["total"] for c in events)
        kamikaze = _physical_hit(KAMIKAZE_RAW_DAMAGE, atk, defense)
        # Flask swaps BASE attack and BASE armor in ONE affected unit. The
        # other unit is untouched, as are hats/artifacts and dynamic buffs.
        flask = {}
        for key, new_atk, new_def in (("opponent", atk, defense),
                                      ("you", atk, defense)):
            try:
                if key == "opponent":
                    new_def = _swap_base_stats(defense)
                else:
                    new_atk = _swap_base_stats(atk)
                _, modified_events, range_meta = _damage_events(
                    weapon, snapshot, raw, count, new_atk, new_def)
                modified_damage = sum(c["total"] for c in modified_events)
                modified_belt = _physical_hit(KAMIKAZE_RAW_DAMAGE, new_atk, new_def)
                flask[key] = {"weapon_damage": modified_damage,
                              "kamikaze_damage": modified_belt,
                              "combined_damage": modified_damage + modified_belt,
                              "damage_components": modified_events,
                              **range_meta}
            except (ValueError, KeyError, TypeError, OverflowError) as exc:
                flask[key] = {"unsupported": str(exc)}
        base_range = meta.get("damage_range_physical")
        if base_range is not None:
            # One exact number would lie: rocket damage depends on flight time.
            raw_display = "%s–%s" % tuple(base_range)
        else:
            raw_display = str(damage)
        # Infrared missile changes damage with flight time. Its field,
        # Flask and belt variants must all show the complete interval;
        # never give an exact-looking lower-bound number for a range.
        if base_range is not None:
            primary_combo = "%s–%s" % (base_range[0]+kamikaze,
                                         base_range[1]+kamikaze)
        else:
            primary_combo = str(damage+kamikaze)
        def ranged_weapon_value(variant):
            if variant.get("unsupported"):
                return "?"
            r = variant.get("damage_range_physical")
            return "%s–%s" % tuple(r) if r is not None else str(variant["weapon_damage"])
        def ranged_combined_value(variant):
            if variant.get("unsupported"):
                return "?"
            r = variant.get("damage_range_physical")
            if r is None:
                return str(variant["combined_damage"])
            return "%s–%s" % (r[0]+variant["kamikaze_damage"],
                                 r[1]+variant["kamikaze_damage"])
        fopp, fyou = flask["opponent"], flask["you"]
        opp = ranged_weapon_value(fopp)
        you = ranged_weapon_value(fyou)
        ob, yb = ranged_combined_value(fopp), ranged_combined_value(fyou)
        ok = str(fopp["kamikaze_damage"]) if not fopp.get("unsupported") else "?"
        yk = str(fyou["kamikaze_damage"]) if not fyou.get("unsupported") else "?"
        message = (f"{label}: {raw_display} | flask on opp. d.: {opp} "
                   f"| flask on you d.: {you}\n"
                   f"weapon+kamikaze: {primary_combo} |         kamikaze damage:{kamikaze} "
                   f"| flask on opp. w+k: {ob}, k:{ok} "
                   f"| flask on you w+k: {yb}, k:{yk}")
        return {"version": 2, "id": snapshot.get("id"),
                "status": "damage_prediction", "target": target_id,
                "weapon": weapon, "weapon_name": label,
                "weapon_hit_count": sum(c["hits"] for c in events),
                "damage_components": events, "weapon_damage": damage,
                "damage_type": ("FIRE" if weapon == "LaserGun" else
                                "SHOCK" if weapon == "ElectroGun" else
                                "FROST" if weapon == "FreezingBazooka" else "PHYSICAL"),
                "damage_range": base_range, "kamikaze_damage": kamikaze,
                "weapon_plus_kamikaze_damage": damage + kamikaze,
                "flask_variants": flask, "preview_metadata": meta,
                "simulation_mode": "full_hit_damage_preview",
                "damage_assumption": ("All direct hits/contacts including shards assumed; "
                                      "kamikaze centered on selected enemy after attacks. "
                                      "Flask changes only BASE stats; delayed effects, "
                                      "terrain, HP cap, turn ordering excluded."),
                "message": message}
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        return _bad(snapshot, str(exc))