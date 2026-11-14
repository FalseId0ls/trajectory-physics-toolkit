# Target-centered 420-pixel scan and shard rejection diagnostics

The v5.2 Drown shot button scans 2,800 × 1,400 = 3,920,000 map pixels;
the original ActionScript queries both destructible and permanent terrain at
each pixel (~7.84 million collision calls), spread over frames. This scanning
runs in Adobe AIR **on the phone**, before Python receives the snapshot.
More threads on the Mac cannot speed it up.

## New client source (requires SWF/APK rebuild)

`mod/v5/FugasAimMod.as` selects the nearest living enemy to the shooter and
scans only a **circular** 420 px radius around that enemy. The x bounds of the surrounding rectangle are
rounded out to multiples of 8 for bitset compatibility.

For the user-reported map (2,800 × 1,400), shooter (1,502, 1,180), nearest
enemy (1,488, 1,180), the scan rectangle is:

- x = 1,064 … 1,911
- y = 760 … 1,399
- 542,720 inexpensive bounding-rectangle iterations, but only **452,648**
  costly game collision-test pixels inside the circle: **11.55%** of the
  original 3,920,000 (about **8.66× fewer hit-test calls**).

The output still uses the existing full-map MSB bitset format, so the
underlying JSON request/reply protocol and existing Python bridge framing
remain compatible. The client adds `terrain.roi={left,top,right,bottom}`.
Outside the circle (including its rectangular corners), zero bits are UNKNOWN, **not empty ground**.

## Solver behavior

- `bridge.Terrain` validates `terrain.roi` and rejects projectile paths that
  originate outside or leave the true circle. Legacy full-map snapshots still work.
- `drown_solver.Crater` will never certify that unknown terrain is clear, and
  modeled falls that leave the circular ROI are not reported as drownings.
- `shards.World` treats unscanned terrain as unknown; shards that leave the
  ROI disappear from consideration, and worms leaving it cannot count as
  drowned.
- Impacts up to 420 px from the target can now enter the shard tier (the
  previous heuristic used 250 px), evaluating up to 8 rather than 4 distinct
  impacts. These are bounded performance heuristics, not proven shard ranges.
- Instead of always returning `none`, the Python solver can reply with
  `status: "unsafe"` when an enemy might drown but an ally faces significant
  drowning risk, or `status: "low_confidence"` for shard probabilities below
  50%. The v5 client already displays the reply message for such statuses.

## Critical limitation

**Changing the ActionScript source file does NOT change an already installed
SWF.** The ROI performance gain requires recompiling and repacking the
modified SWF/APK with the toolchain in `download/v5/TOOLCHAIN.md`. Updating
the three Python scripts alone only enables the diagnostics and shard search
changes; old Android clients still send full-map snapshots.

The scanning rectangle deliberately omits distant terrain and long-range
shots. It may miss the flight corridor when the shooter stands farther than
420 px from the nearest enemy, or drownings whose trajectory crosses the
boundary. These yield no prediction rather than false certainty. It is a
requested, intentional limit—not a general-purpose physics accuracy
improvement.

## Investigating this particular false negative

The reported snapshot contains a friendly worm (ID 2) at (1502,1180) and an
enemy (ID 4) at (1488,1180), only 14 px apart. The conservative original
shard model rejected every result with >25% estimated ally drowning risk.
The new reply distinguishes this safety gate from "no possible drowning."
An observed shot that drowns both teams may still correctly be considered
unsafe by the aim assistant.

Run the Python tests after checkout:

```
python3 -m unittest discover -s tests -v
```

Rebuild the client from `mod/v5/FugasAimMod.as` following
`download/v5/TOOLCHAIN.md`; verify on-device before replacing your
working APK.

**Not yet dynamically verified on an Android device.**
