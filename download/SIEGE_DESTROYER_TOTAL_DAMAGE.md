# Siege Destroyer — static ID 304 configuration and deterministic HP scoring

## Exact weapon parameters recovered from the original game

These constants are extracted from the user's original
`scripts(3).zip` (original AIR ActionScript pcode). Unlike the former
runtime reflection approach, they do not depend on the protected
`Weapon.paramSetEx` trait or on resolving the item registry in the SWF.

| Field | Value | Original source |
|---|---:|---|
| Weapon variant | 304 (`MORTAR_UPG_1`) | `config/weapon/Weapons.pcode` |
| Main ammo damage | **45** | `config/craft/weapon/WeaponUpgradeConfig.pcode`, ID 304, `params.damage` |
| Main ammo damage radius | **80** | `config/weapon/WeaponsConfig.pcode`, ID 9 `MORTAR`, `params.damageRadius` |
| Main ammo explosion radius | **50** | Same base record, `params.explosionRadius` |
| Shard damage | **25** | Same base record, `secondaryParams.damage` |
| Shard damage radius | **40** | Same base record, `secondaryParams.damageRadius` |
| Shard explosion radius | **20** | Same base record, `secondaryParams.explosionRadius` |
| Clever shards | **true** | Upgrade record ID 304, `property.cleverShards` |
| Additional main missiles | **0** | Base record ID 9, `property.additionalMissile`; ID 304 does not override |
| Initial projectile power | **30** | `Mortar.pcode` and `Weapon.MAX_POWER` |
| Shards per main impact | **5** | `MortarMissile.pcode` |
| Clever shard initial power | **15** | `MortarMissile.pcode` |
| Clever shard angular interval | ±π/48 (plus original RNG's +1 span quirk) | `MortarMissile.pcode` |

The distinction between *Mortar upgrade ID 304* and *Mortar Double Shot
ID 306* matters: ID 306 overrides `additionalMissile` to **1**,
but **Siege Destroyer (ID 304) does not**. The previous general-purpose
optimizer accepted an unverified number of additional missiles. The
source-correct Siege Destroyer now uses **one main shell plus five clever
shards**, not two shells or an arbitrary number of extra shots.

Inheritance is directly observable in
`ru/pragmatix/wormix/model/items/§_-V1l§.pcode`: its
`initFromConfig` updates each provided `params` or
`secondaryParams` field in an existing ammo parameter set. Upgrade
ID 304 changes main damage, visual clip, and clever shards, but leaves
the base damage radii, secondary parameters, and extra-missile count.

## Runtime data still required

Some state is genuinely dynamic, so the SWF must still capture:

- Exact currently equipped variant: `mortar_variant="siege_destroyer"`,
  or (for previous SWFs) `weapon_display="Siege Destroyer"`.
  It is detected through the previously working `cleverShards` property.
- Exact game-provided `getBarrelPoint(angle)` coordinates for legal aim
  taps. These depend on the shooter's position, facing direction,
  and weapon animation and cannot be safely hardcoded.
- Worm positions, HP, level/attack/armor and other live damage inputs;
  terrain, gravity, legal aiming angles, and RNG seed/counter.
- Existing SWF primary ammo `damage`, `damage_radius` and
  `explosion_radius` fields are used only as compatibility/sanity checks:
  if they disagree with static ID 304 values, scoring stops rather than
  silently treating another weapon variant as Siege Destroyer.

The obsolete `describeMortarUpgrade` function and all protected
secondary ammo / registry lookups have been removed from the SWF. The
new Python will also work with the prior #164 SWF for this fix because
that build already sends `weapon_display="Siege Destroyer"`. Its
failed `mortar_upgrade` object is **ignored**, not used.

## Computing maximum total HP loss

The source-based `scripts/siege_destroyer.py` models the one main
missile and five clever shards per impact and reuses existing
`GameRNG`, `MotionBody`, `AmmoUnitTracker`, `World`,
`explode()`, `step_worm()`, and `adjust_physical_damage()`.
It searches all legal aiming angles with a repeatable fixed set of
eight RNG starts and chooses the highest modeled mean target HP loss.

This makes the *Python calculation repeatable* for the same snapshot,
but does not establish an exact mathematical expectation over all
possible RNG states or 100% identical results in the live game.
Event ordering, terrain rasterization, object-cache ordering,
shot-time RNG and worm roll/unstick interactions remain potential
sources of divergence. They are **not** filled in with invented values.
The response therefore retains `physics_verified=false` and
`fire_time_rng_verified=false` until validated with real shot traces.

## Updating

At minimum, replace `scripts/siege_destroyer.py` and
`scripts/weapon_analysis.py` in your running Mac bridge. These two
files bypass the old protected `paramSetEx` capture for ID 304.
Updating `scripts/bridge.py` also enables detailed error messages.
The newly compiled SWF is cleaner, but **not required to eliminate
the old secondary ammo lookup error**.

If the model says `incomplete` after this update, check the bridge's
specific error message. Possible causes include a different equipped
Mortar variant, primary ammo mismatch, missing battle stats,
uncaptured terrain or physics replay limitations; do not invent
secondary values to make them disappear.
