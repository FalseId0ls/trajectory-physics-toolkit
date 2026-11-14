# GroundBreaker source damage / remaining parity boundaries

## Source-level implementation

- `§_-Z1C§.adjustDamage` uses the *attacker's* `record.getLevel()`
  and `attributes.attack.value`, and the target's
  `attributes.armor.value`.
- The attacker's `bonuses.getStatValue(§_-ot§.PENETRATION,100)`
  scales effective armor. `MathUtil.§_-H3§(pct, armor)` means
  `pct * armor / 100`; effective armor is converted to an int.
- Attacker scaling `§_-i1G§`: level is capped at `§_-AO.getMaxLevel()`.
  Its level-dependent coefficient uses log and 5-decimal AVM2 rounding.
- Armor scaling `§_-Gv§`:
  `damage * (1 - .05 * effective_armor / (1 + .067 * abs(effective_armor)))`.
- `AttributeHitPoint.onDamaged` ceils damage; physical knockback
  instead uses adjusted floating-point EVENT damage.
- Source `GameObject.canBeDamaged` defaults false and
  `BouncingShard` does not enable it, so shards are not automatically
  given another radial impulse by the initial explosion.
- A hypothetical damageable `BouncingShard` would divide impulse
  by its own `powerReduceFactor=4`, not the default 6.
- The physics comparison now deduplicates game states measured at
  ~60 Hz, avoiding false 30 Hz "first divergence" reports.

## Captured inputs

The new SWF reads every unit's level, max-level, attack, armor and
attacker penetration, plus optional offensive buff, HP dodge and
physical-block state. Capture errors are saved rather than replaced
with guessed zeroes. Shots record attempted per-hit game damage
events containing source class, owner, victim and event power.

The deterministic Python model uses these actual stats for the
main warhead and each of the ten secondary explosions. Its
`damage_stats_verified` flag is intentionally false if required
live inputs or buff capture is missing.

## Evidence from old paired recordings

| Snapshot | Actual fire power | Target actual HP | Stats in old snapshot |
| --- | ---: | --- | --- |
| 3 (second experiment) | 18 | 500 → 489 | No |
| 1 (exact one tap) | 16 | 540 → 531 | No |
| 8 (new SWF) | 16 | 500 → 452 | No |

The earlier snapshot 3 (first experiment) has a shot trace and physics
diff, but the matching initial snapshot was not provided. The game
recordings provide **observed outcomes** and firing conditions, not
the RPG inputs needed to verify newly implemented damage numerically.

## Still not proven identical to original AIR

- Exact scene ground drawDamage stencil and crater rasterization.
- Full UnitPhysicModel/AnimalPhysicModel/NotStuckingPhysicModel
  terrain collision, rolling, crawling and object-contact callbacks.
- Buff listeners modifying the damage event after capture, shield/dodge
  state changes between snapshot and individual explosions.
- Object cache insertion/removal ordering and full frame scheduler.
- Fire-time RNG or charge atomic capture, and complete dynamic object
  state outside the captured terrain ROI.

Do not interpret `model_deterministic=True` or a matching final HP
as complete AIR engine parity. Compare future shot-trace damage
events and source-captured stats directly for first divergence.
