# Crosstalk table (switched off)

The tile *Crosstalk* of *FreqScan* is not shown at the moment. Calculation (`crosstalk` in
`analysis/freqscan.py`) and tests are kept. To bring it back:

1. `SHOW_CROSSTALK = True` in `src/frsuite/apps/analyze/length_tiles.py`.
2. Move the texts below back into `docs/user_guide.md` (*FreqScan*) and `docs/plots.md`.
3. Add `extra_topics = ("Crosstalk table",)` to `DtScanPage` in `apps/analyze/dtscan_page.py`.
4. *Reset layout* puts the tile into its stack if an arrangement is already stored.

## Text for the user guide

- **Crosstalk**: how much of the other gratings is in the light when one grating is hit best, one row per grating.

## Text for the explained plots

### Crosstalk table

How much of the other gratings is in the light when one is hit best?

Row = sweep in which this grating is strongest. The other columns give the highest level at the other
gratings in the same sweep, relative to it: XT = P_other − P_grating in dB. A value with **<** is only an
upper limit: the level there is less than 3 dB above the background (median of the measured points), so
the background is given. No fit. Example: −20 dB = the other grating has 1 % of the power.
