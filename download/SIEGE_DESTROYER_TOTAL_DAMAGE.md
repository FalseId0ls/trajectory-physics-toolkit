# Siege Destroyer: source-verified static upgrades and 420px capture

The Wormix original game uses **the same cleverShards property for several Mortar upgrades**. The previous optimizer incorrectly assumed all clever-shard Mortars had configuration ID 304.

The original `scripts/config/weapon/WeaponsConfig.pcode` and `scripts/config/craft/weapon/WeaponUpgradeConfig.pcode` define:

| Property | Upgrade ID 304 (MortarUpg1) | Upgrade ID 305 (MortarRadius / AmMortarRadius) |
| --- | ---: | ---: |
| Main damage | 45 | **50** |
| Main damage radius | 80 | **90** |
| Main explosion radius | 50 | **65** |
| Secondary shard damage | 25 | **35** |
| Shard damage radius | 40 | **50** |
| Shard explosion radius | 20 | **30** |
| Additional missiles | 0 | **0** |
| Clever shards | true | **true** |

Base Mortar ID 9 provides secondary stats and additionalMissile=0. ID 304 overrides main damage and enables clever shards. ID 305 overrides the main and secondary damage/radii; it retains clever shards from ID 304. **The real snapshot `snapshot-1794731776765616000.json` reports main damage=50, damage_radius=90 and explosion_radius=65, matching ID 305 precisely.**

## What is static and what stays live

The Python solver chooses the configuration by comparing the *three public main-ammo values* already included in the snapshot. For an exact match to 304 or 305 it selects that upgrade's source-defined secondary damage/radii. The old `mortar_upgrade` object, including failed attempts to read the protected `paramSetEx` field, is ignored. An unrecognized main ammo triple fails closed rather than copying one upgrade's secondary values into another.

The SWF still captures the current weapon class, clever-shard variant marker, barrel origins for every legal angle, unit positions/stats, wind/gravity, RNG, and sampled terrain. None of those genuinely dynamic values is guessed or hardcoded.

## Targeted 420px terrain scan

Siege Destroyer now uses exactly the same target-centered, radius-420-pixel **circular** terrain capture as Ground Breaker (rather than scanning the whole battlefield). This reduces capture cost. A projectile that enters unscanned in-bounds terrain is **unknown**, not guaranteed to miss. The solver disqualifies such incomplete angle/scenario combinations rather than inventing terrain; the result flags partial angle coverage where applicable. A 420px radius cannot guarantee that an arbitrarily long high-arc shot or any of its five fragments remains inside the scanned terrain.

## Total modeled HP damage

`scripts/siege_destroyer.py` simulates the main shell and its five clever shards per impact; `game_rng`, `avm2_generic_motion`, `avm2_ammo_motion`, `shards.World`, `shards.explode` and `game_damage.adjust_physical_damage` are reused. Each legal angle is evaluated against eight *reproducible* seeded RNG starts to estimate total target HP loss (not just main impact damage). A deterministic scenario average is not an exact statistical expectation and not proof of 100% AIR-engine physics parity. Actual shard impacts, scene event ordering, buffs, target movement, and fire-time RNG should be validated with a recorded Siege Destroyer shot.

For this particular fix, install the updated SWF to use the **420px capture**. The Python profile fix alone accepts the current existing full-map snapshot because 50/90/65 now identifies upgrade ID 305 correctly.
