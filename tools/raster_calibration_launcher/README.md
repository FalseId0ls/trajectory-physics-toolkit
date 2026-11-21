# Launcher-ready Wormix raster calibration

This folder contains `RasterCalibration.as`, a standalone SWF adaptation
of the **user-uploaded** `wormix-raster-kit.zip` dated 2026-11-21.
The original kit's `air_calibration/RasterCalibration.as` uses AIR-only
`flash.filesystem.File` and attempts to save to the desktop. This
adaptation uses a user-clickable `FileReference.save` button instead,
so a SWF launcher can offer a normal file-save dialog.

## Two outputs

- **`wormix-mobile-patched-cws.swf`**: the actual Wormix game with
  experimental native GroundBreaker analysis. Its *private sandbox*
  crater erase now follows the original game's sequence:
  `Shape.graphics.beginFill(0); drawCircle(0,0,1); endFill()`,
  `scaleX=scaleY=radius`, set shape `x/y`, copy the shape transform
  matrix, subtract `xWithOffset/yWithOffset`, then
  `BitmapData.drawWithQuality(..., BlendMode.ERASE, ..., StageQuality.BEST)`.
  Terrain copies retain actual original ARGB, and collision checks
  `getPixel()!=0`. It does NOT mutate live game terrain or launch shots.
- **`wormix-raster-calibration.swf`**: standalone, not the game. Measure
  ERASE alpha masks at radii 1–200 and source alpha/destination RGB
  arithmetic on the launcher AIR runtime. It does not access game objects,
  files or network. When measurement finishes, click **Save calibration
  JSON**. The output name is
  `wormix-raster-calibration.json`.

This JSON uses the user's exact
`format: wormix-raster-calibration-v1` with `stencils`,
`erase_white_alpha`, `coverage_alpha`,
`erase_table.before_argb/after_argb/source_alpha/alpha_lut_after`,
position tests and overlapping-crater snapshots. Therefore it is
compatible with the uploaded Python
`flash_raster.Calibration.load()` and `validate_raster.py` analysis.
It deliberately skips the optional `readGraphicsData` path inventory,
which is not required by the Python loader.

## Test steps

1. Run **`wormix-raster-calibration.swf`** in the same AIR/Flash launcher
   used for Wormix. It uses Flash `drawWithQuality` at runtime, so a
   launcher without this API will show a clear error instead.
2. Let it measure all 200 radii, the ERASE table, and overlap checks.
3. Click **Save calibration JSON**. Keep the output on your computer.
4. Run `python3 -I validate_raster.py --calibration
   wormix-raster-calibration.json SNAPSHOT.json:TRACE.json`
   from the extracted `wormix-raster-kit.zip` folder together with the
   repo's recorded AIR shot fixture data; or upload the JSON here.
5. Install `wormix-mobile-patched-cws.swf` using your usual existing
   launcher method to test the actual mod.

**Accuracy caveats:** The uploader's fitted stencil is *not* yet
measured for every radius in the real AIR runtime. The native game
simulator still has unverified shard, Scene callback, unit roll/crawl,
fire-time RNG, and drowning parity. A compiled SWF does not prove
correct physical outcomes or runtime compatibility. Original Python
raster calculations are **not** embedded into the game SWF; native AIR
drawWithQuality is used directly for private copies.

## Build

The CI job `.github/workflows/multiweapon.yml` builds both artifacts
with the pinned Apache Flex / playerglobal toolchain. The `mxmlc`
frontend targets playerglobal 11.1 but calls newer `drawWithQuality`
through a dynamic property lookup. This enables compilation but
still requires that API to exist in the AIR runtime.
