# Temperature / strain (switched off)

The view is not shown at the moment. Code, tests and stored calibrations (`calibrations.json` in the
configuration folder) are kept. To bring it back:

1. `SHOW_SENSORS = True` in `src/frsuite/apps/analyze/sensor.py` (view and reports).
2. Move the texts below back into `docs/user_guide.md` and `docs/plots.md`, and add the row
   *Calibration* to the table *Where something is fitted*.
3. Add `"Temperature / strain": ("user_guide.md", "Temperature / strain", "Analysing")` to
   `CONTEXT_HELP` in `apps/suite/main_window.py`.
4. Adapt the list of views in `tests/test_analysis.py`.

## Text for the user guide

### Temperature / strain

Follows every grating over the selected sweeps and converts its peak shift into temperature or
strain. Without a calibration the typical sensitivity of silica fiber is used and the value is the
change since the first selected sweep.

- **Calibration** table: quantity, sensitivity K₁ (and K₂ for a parabola), reference wavelength
  λ₀ and the value there. Empty λ₀ = first selected sweep. Double-click to change a value.
- **Calibrate from known values …**: select the sweeps of a calibration run, type the known
  temperature or strain of each sweep (or paste a column) and save the fit.
- Calibrations are stored and used again for gratings within 2 nm, also in the reports.
- One grating cannot tell temperature and strain apart: the other one must stay constant.

## Text for the explained plots

| Calibration | *Temperature / strain* with known values | straight line or parabola, least squares |

### Temperature / strain

Every grating is followed over the selected sweeps (fitted peak wavelength). Shift = λ − λ₀, in most
cases against the first sweep. The value solves λ − λ₀ = K₁·x + K₂·x². Without a calibration K₁ is the
typical value of silica fiber (about 10.3 pm/°C or 1.2 pm/µε at 1550 nm), so only the change is shown, and
it can be wrong by several percent.

*Calibrate from known values* fits a straight line or parabola to the wavelengths over the known values;
it gives K₁ with its error and the mean deviation (RMS). One grating cannot tell temperature from strain.
