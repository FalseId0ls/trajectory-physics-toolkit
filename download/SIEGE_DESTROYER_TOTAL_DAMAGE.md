# Siege Destroyer: deterministic total-HP model

## Observed original AIR mechanics

Read from user-supplied \`scripts.zip\`, decompiled:
- \`ru/pragmatix/wormix/weapons/Mortar.pcode\`: power 30;
  \`shoot()\` spawns the first shell immediately. \`onFrame\` increments
  a protected secure counter and fires another shell when the counter
  exceeds 10, then resets to 0. Each extra uses the previous angle
  plus or minus \`5 * PI_ONE_180\` based on \`randomSeed.getBoolean()\`.
  \`additionalMissile\` is the number of EXTRA shots.
- \`Weapon.getBarrelPoint(angle)\`: trig transform of owner position,
  animated clip offset and barrel local X/Y, with facing direction.
  The SWF captures a verified 3-angle geometric reconstruction so the
  randomly rotated, off-tap-grid extra missiles have proper muzzles.
- \`MortarMissile\` collision callback (AVM2 anonymous method in the
  supplied original decompile): main damage occurs FIRST. Then FIVE
  \`Shard\` objects spawn, each exactly 10 pixels from the impact;
  \`getNumInRange\` draws each angle, using the game's \`hi-lo+1\` quirk.
  Both normal and clever variants spawn five shards.
- \`cleverShards=true\`: reference angle is directed toward
  \`Physics.getUnitsInCircle(...)[0]\` if present, otherwise
  \`PI + missile.angle\`. Clever angle interval ±PI/48
  (and the RNG span adds +1 radian), launch power 15.
  Normal spread ±PI/4, launch power 5.
- \`Shard.onCollision\`: explodes on the first collision, calling the
  source's **secondary** \`paramSetEx\` damage, damage radius and crater.
  There is NO BouncingShard-style timer for these fragments.

## What changed

- Updated SWF snapshots send \`mortar_upgrade\`: the real
  \`additionalMissile\` and \`cleverShards\` settings, actual secondary
  ammo damage parameters and precise off-grid barrel geometry. If the
  protected \`paramSetEx\` cannot be read, the full optimizer does NOT
  silently reuse primary ammo damage.
- \`scripts/siege_destroyer.py\` replays main and supplementary missiles,
  five Shards per impact, shared destructible terrain, unit collisions
  and physics impulses. It uses \`game_rng.GameRNG\`,
  \`avm2_generic_motion\`, \`avm2_ammo_motion\`, \`shards.World\` and
  \`shards.explode\` (which calls \`game_damage.adjust_physical_damage\`).
- The aim selector evaluates every 2.5° legal aim angle and a fixed set
  of eight reproducible LCG initial states. It ranks the mean actual
  modeled target HP loss, with tie-breaking on worst-case modeled
  damage and fewest taps. It returns ONE angle.
- The menu displays TOTAL MODELED average HP loss and range, rather
  than only the main-shell damage.

## Important boundaries

A deterministic numerical sample mean is **not** an exact mathematical
expectation over all 233,280 possible RNG states, and neither is a
guarantee about the live game's future shot. The snapshot RNG state is
observed at capture time, not atomically at fire. Scene timing,
\`getUnitsInCircle\` ordering, terrain rasterization, UnitPhysicModel
rolling/unsticking and event callbacks are still imperfectly modeled.
\`physics_verified=false\` and \`fire_time_rng_verified=false\` are intentional.

The original SWF only captures a 420px circular ROI around the target.
A model path leaving that area is flagged as UNKNOWN, not counted as
a reliable zero-damage outcome. Consequently an angle search can
have incomplete coverage; its best-known angle is NOT proven globally
optimal. The SWF message makes incomplete coverage visible.

Legacy Mortar snapshots (without \`mortar_upgrade\`) retain the
explicitly labeled **main-shell-only** fallback. For total attack
optimization, install the updated SWF and matching Python scripts.
