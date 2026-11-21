# Wormix Python bridge — fixed-map edition (2026-11-21)

**This new architecture requires BOTH the fixed-map SWF and this Python bridge.**
An older Wormix SWF still runs with the same Python server but cannot cache
maps or send background crater updates.

## Start the engine

Extract the ZIP into a clean folder, open Terminal inside that folder, and run:

```sh
python3 scripts/bridge.py --dump-snapshots snapshots
```

For a Wormix Android launcher connected to your Mac by USB, open a second
Terminal and run:

```sh
adb reverse tcp:51337 tcp:51337
```

Load the paired `wormix-mobile-fixedmap-cws.swf` in your launcher. Open a
battle with the bridge running. The first map visit uploads the original full
map in the background; subsequent visits recognize its bitmap fingerprint and
reuse the immutable copy already stored in `maps/*.json.z`. The SWF sends
original post-explosion terrain rectangles as versioned patches. Aim menu
then sends the cache reference + current weapon, worm, wind, RNG and object
states. The Python engine expands the map reference before simulation. If
not synchronized, the old 420-pixel ROI snapshot still works.

**Use Aim menu, not Native preview.** All analysis runs through the Python
bridge. It does not alter player aim, charging, game RNG or firing. The
regular bridge protocol remains v2 and uses localhost port 51337. Keep
`maps/` if you want the speedup across battles. You may set a different map
folder with `--map-library`.

## Physics currently included

- GroundBreaker: source-ported `UnitModel` for worm motion and knockback,
  ten modeled shards, modeled crater terrain and event scheduling.
- Siege Destroyer: source-ported `UnitModel`, original source-derived Mortar
  main shell and five-shard logic, fitted raster stencils from the uploaded
  `wormix-raster-kit.zip`. Use the genuine AIR-measured calibration JSON via
  `WORMIX_RASTER_CALIBRATION` if you collected it.
- Original shot-trace observation, snapshot capture and post-shot physics
  differential analysis remain available under `snapshots/`.

**Physics fidelity is still experimental.** The bridge saves original game
ARGB tile bytes and exact Scene.hitTestPoint occupancy in its map library,
but the Python Siege raster model does not yet use every original pixel alpha
during candidate simulation. Dynamic crate/object positions are recorded,
not yet modeled as independent colliders. Unhooked scene changes, late
terrain edits, exact fire-time RNG and some shard/physics callbacks remain
unknown. Failed or out-of-sync map sessions use the safe legacy ROI fallback.

See [MAP_LIBRARY_README.md](MAP_LIBRARY_README.md) for protocol details,
verification commands, and device-validation limits.

---

# Wormix v34: corrected all-hit damage + point-blank Kamikaze Belt

The updated Python-bridge Aim menu supports four *damage-only* weapons as well as the previous GroundBreaker, Siege Destroyer and Hellmelon analyses. The game SWF merely reads the active weapon and both units' stats and sends them to the bridge over TCP 127.0.0.1:51337. The four damage-only weapons **do not upload terrain or calculate trajectories**.

### Install

Use the included game `wormix-v26-v34-fixed-damage.swf`, which was incrementally produced from the **user-provided v26 game**, preserving its previous O/P overlay patches. The new overlay does not install Engineer Rope or other v31 extras. Or regenerate it:

```sh
python3 wormix_patch_all_v34.py --upgrade-from-v26 wormix-mobile-v26.swf wormix-v34.swf
```

If using a separately supported clean-game baseline, `--with-ue-menu` applies the pre-existing v31 stages and the updated Aim HUD. For an existing fully v31-patched SWF use `--ue-menu-only`. **Do not use `--upgrade-from-v26` with an SWF already containing an older ü Aim overlay**; start from the original v26 source and keep it separate.

Run the paired Python bridge from the extracted package root:

```sh
python3 scripts/bridge.py --dump-snapshots snapshots
# Android USB, in a second terminal:
adb reverse tcp:51337 tcp:51337
```

The ü key hides/reveals the Aim overlay; 5 opens target selection, 6–9 select rows while the overlay is visible. Aim menu computes and displays the chosen enemy's damage under the *hypothetical assumption every bullet/beam contact frame hits*. It neither fires nor changes aim, and it does **not** draw a trajectory for these four weapons.

### Included formulas (verified from original AVM2 configuration)

- **Jackhammer**: TWO shotgun shots × SIX physical pellets × raw14 each = **12 distinct hits, 168 raw HP**. The equipped `quantityBullets` property is the per-shot pellet count (6), NOT total hits. Each pellet gets its own attack/armor and HP rounding. Unknown profiles are rejected.
- **Assault Rifle**: THREE bursts × THREE bullets × raw18 each = **9 distinct hits, 162 raw HP**. The game calls `Bullet.setArmorReductionPc(30)` for every bullet. Immediately before that bullet deals physical damage, it temporarily subtracts `Math.round(armor * 0.30)` from the defender's armor, then the ordinary attack, **additional attacker penetration**, and HP rounding apply. Armor is restored after the hit. An unverified/missing 30% upgrade is rejected.
- **Energy Rifle**: One **45-HP SHOCK initial projectile impact**, plus **three distinct 30-HP SHOCK electrical strikes** from original `_-S1A` constants (`_-fI=3`, `_-g1c=30`), **135 raw HP total across 4 hits**. All four are SHOCK, independent of physical attack and armor; live shock bonus/resistance, buffs and per-hit HP rounding still apply.
- **Incinerator**: burning `LaserGun` upgrade (source raw5), default 32 beam-contact frames unless its bullet count is overridden in the equipped weapon. FIRE likewise bypasses normal attack/armor but uses live elemental stats. **Subsequent burn-over-time effects are excluded.**
- **Kamikaze Belt**: `KamikazeDynamite` upgrade's raw70, radius70 physical blast, assumed centered exactly on the selected enemy **after the weapon volley**. Physical attack/armor/HP modifiers are applied. Total is uncapped theoretical damage; the target may already be dead, and the real self-detonation can have different geometry and event timing.

The display is:

```text
Jackhammer: 168 HP (all 12 hits assumed)
weapon+kamikaze: 238 |         kamikaze damage:70
```

This example assumes base attacker/defender stats with zero bonuses and armor. Actual game numbers depend on the captured stats. If damage modifiers are unknown, the bridge returns `unsupported` rather than fabricate exact damage.

### Siege Destroyer remains unchanged for aiming

Siege still displays **UP n / DOWN n**, **FROM SNAPSHOT UP/DOWN** if the live aim changed, and its fixed power30. Only one damage number is shown: **CAPTURED-SEED DAMAGE n HP**. Its previous 8-run mean and range remain in machine-readable JSON for diagnostics but are *hidden in the UI*. Captured-seed estimates are NOT guaranteed fire-time damage.

### Verification and limitations

The source-derived arithmetic and direct Python/TCP bridge response were tested locally, the modified ActionScript compiled in GitHub CI, and the incremental v26 SWF patcher passed structural preservation checks. Live AIR/Android execution and individual bullet/laser tick parity **are not yet verified**. Full-hit damage and perfectly point-blank Kamikaze Belt damage are explicitly hypothetical, not predictions that all hits will actually occur.


### v34 counting correction

The older v33 estimates undercounted Jackhammer, Assault Rifle, and Energy Rifle. v34 computes entire source-described attack sequences per selected enemy, assuming all contacts succeed. The Kamikaze Belt is still hypothetical point-blank physical damage applied after the sequence. Siege Destroyer UP/DOWN and captured-seed-only display are unchanged.

## v35 Alchemist’s Flask and PvP-water supplement

See [README.md](README.md) for the expanded damage-only weapon set, the
three default/opponent-Flask/self-Flask damage columns and matching Kamikaze
columns. The SWF captures *base* attack/armor separately from equipped
modifiers. Python never applies the Flask or fires weapons in the actual game.

For GroundBreaker the SWF also captures source `getSinkLevel` per unit,
underwater-breathing effects, and the active PvP rule for the NEXT turn.
The original PvP setting shifts map + units by 20px from turn 7 onward,
which is compared against the standing/demon scene-bottom threshold.
Result messages explicitly distinguish unshifted drowning from hypothetical
WATER-SHIFT-ONLY drowning and continue to mark unverified AIR events.
