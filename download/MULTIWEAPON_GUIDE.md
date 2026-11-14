# Wormix Aim menu (Fugas / Siege Destroyer / Hellmelon)

## What this branch changes

The on-screen "Drown shot" button becomes **Aim menu**. Tap it during a
stable local turn with a supported weapon selected. Choose a live enemy from
the menu by their **health points**. The menu also prints their **ID** because
enemies can have equal HP. You never need to choose the weapon in the menu:
`FugasAimMod` reads the equipped ActionScript class.

The client captures a 420-game-pixel **circular** terrain region around the
chosen target, sends the selected `target_id`, equipment, aiming angle,
wind, damage parameters, and the exact supported launch profiles over the
existing TCP bridge. A trajectory leaving the captured region is not a
verified hit or drowning outcome. If the shooter/mortar barrel is outside
the region, the analyzer reports unsupported rather than guessing.

### Equipment modes

| Weapon in game | Class in SWF | Analysis | Launch power |
| --- | --- | --- | --- |
| Fugas | `GroundBreaker` | Enemy drowning from main blast or 10 random shards; ally-safety checks | 15 (one tap), 45 (full charge) |
| Siege Destroyer / Mortar | `Mortar` (upgrade adds `cleverShards`) | Maximize modeled **main-missile** damage to selected enemy at exact barrel-origin positions; explicitly state unreachable/unsupported | 30 fixed |
| Hellmelon | `WatermelonBomb` with `FoulWatermelon` ammo | Model 0.7 bounce, two contact explosion, main crater and worm fall | 5 (one tap only) |

**Important:** Mortar's additional missiles and upgraded clever shards are
not included in its hit optimization. Hellmelon's six secondary pieces,
their additional craters, and poison effects are **not included** in the
drowning search. Both are significant physics omissions. A `none` result
for Hellmelon means only that no *main-explosion-only* drowning was found,
not that the real game has no fragment-assisted shot. The answer explicitly
states this limitation. Armor, dodge, buffs, rolling and unstick self-carve
are also not simulated. Game behavior on Android remains unverified.

### Compatible Python files

Use **all four matching scripts from this feature branch**, not older v5
files mixed with new ones:

- `scripts/bridge.py`
- `scripts/drown_solver.py`
- `scripts/shards.py`
- `scripts/weapon_analysis.py` (new; required)

Run:

```sh
python3 bridge.py --dump-snapshots
# In another Terminal:
adb reverse tcp:51337 tcp:51337
```

The bridge supports older v2 GroundBreaker snapshots that contain just
`charge=20,power=45`. New weapon modes need the updated SWF. A missing
`weapon_analysis.py` will cause an exception on every incoming v2 request.

### Installing the updated Android client

**Updating Python alone does not add the menu.** The checked-in prebuilt
`download/v5/wormix-mobile-patched-cws.swf` may still be an older binary.
The ActionScript sources `mod/v5/FugasAimMod.as` and
`mod/v5/FugasDiagnostics.as` must be recompiled, assembled into the game
SWF, and repacked into the APK.

GitHub Actions workflow `.github/workflows/multiweapon.yml` runs the Python
tests and attempts a full SWF rebuild against the pinned toolchain. After
a **successful** build, download its `multiweapon-swf` artifact. Use the
`wormix-mobile-patched-cws.swf` from that artifact in the existing APK
repacking workflow; keep the previously patched `libCore.so`. For a manual
build, follow `download/v5/TOOLCHAIN.md` and `scripts/build_v5.py`.
Check the workflow and SHA before treating any artifact as ready. No signed
APK is produced by this branch.

### Validation

```sh
python3 -m unittest discover -s tests -v
```

Static client tests are **not** a substitute for the Flex/RABCDAsm build or
on-device testing. All existing replay and safety limitations remain.
