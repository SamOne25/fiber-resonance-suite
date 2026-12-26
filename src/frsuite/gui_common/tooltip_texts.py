"""Texts of all tooltips: short (always shown) and extended (can be switched off).

Markup of the extended texts (see :func:`frsuite.gui_common.tooltips.markup_to_html`):
paragraphs separated by blank lines, ``- `` bullets, ```code``` and ``**bold**``.

Keys are ``<area>.<control>``. A test checks that every key used in the program exists here
and that every text is filled, so a new control cannot be added without its explanation.
This module has no Qt import so the texts can be checked and translated without a display.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["TIPS", "Tip"]


@dataclass(frozen=True)
class Tip:
    """Short and extended text of one tooltip."""

    short: str
    extended: str = ""


_KEEP = (
    "An **empty** field means *keep*: nothing is sent and the instrument keeps its value; the "
    "value in effect is read back and stored with every sweep."
)

TIPS: dict[str, Tip] = {
    # ================================================================== measurement: control bar
    "measure.mode": Tip(
        "Measurement mode; the settings of a mode are in its panel",
        """
- **Live**: sweeps without end, nothing is saved; the frequency can be changed while it runs.
- **Single sweep**: a number of sweeps at the current settings, saved as one file.
- **Frequency scan**: one or more sweeps per generator frequency from start to stop.
- **Parameter scan**: one row of the table = one sweep with its instrument settings.
- **Frequency hop**: up to 6 frequencies in a freely editable sequence, repeated in rounds.
- **Sequence** (beta): a list of measurements, waiting times and settings, e.g. overnight.

All modes except Live save every sweep at once in a journal folder (crash-safe saving), so a
stopped or interrupted measurement keeps its data and can be resumed.
""",
    ),
    "measure.repeats": Tip(
        "Number of sweeps (single sweep)",
        "Only used by *Single sweep*. Each sweep is an OSA sweep plus the scope channels "
        "marked *record*; all sweeps go into one file.",
    ),
    "measure.start": Tip(
        "Start the measurement (F5)",
        """
For every step of the measurement plan the program:

- sends the instrument settings of the step (empty fields are not sent; OSA sampling points
  before the span),
- waits the settling time after a frequency change (default 0.2 s, advanced settings),
- asks for manual values if the step has them,
- starts an OSA single sweep, waits until it is complete and reads the trace (`read_axis`,
  `read_trace` of the OSA profile),
- reads the scope channels marked *record* (only read, the scope is never set),
- stores the sweep with all settings in effect (read back) and its timing in the journal.

Before the start the plan is checked against the ranges of the device profiles.
""",
    ),
    "measure.pause": Tip(
        "Pause after the current sweep / resume (F6)",
        "Pause acts between two sweeps; waiting times are interrupted at once. Nothing is "
        "sent to the instruments while paused. Settings stay locked; resume continues with "
        "the next step.",
    ),
    "measure.stop": Tip(
        "Stop and save what was measured (F7)",
        "Stops after the current sweep. The sweeps measured so far are saved with status "
        "*aborted* (you are asked whether to keep them). The instruments go into the safe "
        "state of their profile; optionally the generator output is switched off (advanced "
        "settings).",
    ),
    "measure.remaining": Tip(
        "Elapsed / estimated remaining time",
        "The remaining time is estimated from the average duration of the sweeps measured so "
        "far plus the planned waiting times; it gets more accurate after a few sweeps.",
    ),
    # ================================================================== frequency control
    "freq.value": Tip(
        "Generator frequency; mouse wheel and arrow keys change it by the step size",
        "In Hz with 1 mHz resolution. The value is sent with *Set* or Enter, or at once with "
        "± and the mouse wheel. The frequency is set with the "
        "`set_frequency` action of the generator profile and read back; the read-back value "
        "is shown below and stored with every sweep.",
    ),
    "freq.step": Tip(
        "Step size of ±, mouse wheel and arrow keys",
        "For a fiber resonator the length changes by ΔL/L = −Δf/f: at 10 km and "
        "f = 200 kHz a step of 1 Hz moves the resonance by about 0.05 m.",
    ),
    "freq.minus": Tip("Decrease by the step size and send"),
    "freq.plus": Tip("Increase by the step size and send"),
    "freq.set": Tip(
        "Send the frequency to the generator (also with Enter)",
        "Outside a measurement the command runs in the background, one after another with "
        "other GUI commands. During Live mode the frequency is sent before the next sweep. "
        "During other measurements the frequency is locked.",
    ),
    "freq.favorites": Tip(
        "Favourite frequencies; choosing one sends it",
        "Favourites are stored in `favorites.json` in the configuration folder and are also "
        "offered in the frequency scan (start/stop) and the hop (A–F). A favourite with a "
        "keyboard shortcut can be sent with that key from anywhere in the window.",
    ),
    "freq.fav_save": Tip("Save the current frequency as favourite (with optional shortcut)"),
    "freq.fav_remove": Tip("Remove the selected favourite"),
    # ================================================================== measurement settings
    "settings.read": Tip(
        "Fill the fields with the values the instruments use now",
        "Sends the `get_…` query of every field (OSA and generator) and shows the answers in "
        "the display units. Nothing is changed on the instruments.",
    ),
    "settings.apply": Tip(
        "Send all filled fields to the instruments now",
        "Sends the `set_…` command of every filled field, then reads it back where the "
        "profile defines a read-back. Every field is sent on its own: if the instrument does "
        "not accept one, a message names it and the others are still sent. " + _KEEP,
    ),
    "settings.clear": Tip("Empty all fields (= keep the instrument values)", _KEEP),
    "settings.burst": Tip(
        "Send groups of pulses instead of a continuous pulse train (untested)",
        """
The generator sends *Pulses per burst* pulses at the set frequency, waits, and starts again after
the *Burst period* (internal trigger). All measurements then run as usual with these bursts.

- **(keep)** sends nothing. Choose **off** to end the burst mode.
- The pulses must fit into the burst period: N / f < period. This is checked before the start.
- The spectrum is averaged over bursts and pauses, so the levels get lower.
- The generator limits stay those of the pulse train without pauses.
""",
    ),
    "settings.supply": Tip(
        "Voltage of the manual power supply, stored with the measurement",
        "Entered by hand; it is not sent anywhere. It is stored in the metadata of every "
        "sweep (`manual.supply_voltage`) and can be plotted in *Trend / threshold*. In a "
        "parameter scan the manual column asks for it per row instead.",
    ),
    "settings.fiber": Tip(
        "Fiber length, stored with the measurement (e.g. ~10000)",
        "Entered by hand in m. The analysis uses it to find the harmonic n of the "
        "generator frequency (f₀,ref = c₀ / (k·n_g·L), tolerance 3 %), when *Harmonic from* "
        "is set to *Fiber length in the metadata*.",
    ),
    "settings.field": Tip(
        "Instrument setting; empty = keep the current value",
        "The value is converted from the display unit to the unit the instrument expects, "
        "checked against the range of the profile, and sent when the measurement starts or "
        "with *Apply now*. " + _KEEP,
    ),
    # ================================================================== frequency scan area
    "fscan.start": Tip(
        "First frequency of the scan",
        "The frequency list is built as start + i·step and rounded to 1 µHz, so there are no "
        "float errors such as 4000.990000000031.",
    ),
    "fscan.stop": Tip("Last frequency of the scan (included if it lies on the step grid)"),
    "fscan.step": Tip("Frequency step"),
    "fscan.repeats": Tip(
        "Sweeps per frequency",
        "After each frequency change the program waits the settling time, then measures "
        "this number of sweeps at that frequency.",
    ),
    "fscan.adaptive": Tip(
        "Scan coarsely first, then finely only where the laser lases (beta)",
        """
1. The whole range is scanned with *Step*.
2. Every group of neighbouring frequencies whose peak lies at least the *threshold* above the
   background (25 % quantile of all peaks) is a window.
3. Every window plus the margin is scanned again with the *fine step*.

Everything goes into one file, sorted by time. The coarse step must not be larger than the width
of a lasing window, otherwise the window is not seen. If nothing exceeds the threshold, there is
no fine pass and a message says so.
""",
    ),
    "fscan.fine_step": Tip("Frequency step of the last pass (smaller than the coarse step)"),
    "fscan.period": Tip(
        "Set Stop to one period after Start, so that no position is missed",
        "One period is the round-trip frequency f0 = c / (2 · n_g · L) from the fiber length under "
        "*Measurement settings*. Every grating of the line resonates once within it. With "
        "*Shorten the pulse* the coarse step is also set to half of the window the first pulse "
        "allows.",
    ),
    "fscan.passes": Tip(
        "Number of passes after the coarse one; the step gets smaller from pass to pass",
        "With more passes the windows are narrowed down gradually, which saves sweeps when the "
        "range is large.",
    ),
    "fscan.search": Tip(
        "FBG search: every pass uses a shorter pulse than the one before (beta)",
        """
A **long pulse** makes the lasing windows wide: a coarse step finds every grating. A **short pulse**
makes them narrow: the position gets more exact and neighbouring gratings separate.

The pulse width is sent at the start of every pass and overrides the field in the measurement
settings. The span of the OSA must cover all gratings you look for. If nothing lases any more with
a shorter pulse, the pass before is the result. The generator keeps the last pulse width afterwards.
""",
    ),
    "fscan.pulse_start": Tip(
        "Pulse width of the coarse pass",
        "Check first that driver and amplifier tolerate this pulse width at your supply voltage: "
        "a longer pulse also means a higher average current.",
    ),
    "fscan.pulse_end": Tip("Pulse width of the last pass"),
    "fscan.found": Tip("Peaks found by the adaptive scan, strongest first"),
    "fscan.goto": Tip("Set the generator to this frequency"),
    "fscan.threshold": Tip(
        "Height above the background from which a frequency counts as lasing",
        "The background is the 25 % quantile of all peaks of the coarse pass, so up to three "
        "quarters of the range may lase. Lower the threshold if weak windows are missed.",
    ),
    "fscan.margin": Tip("Coarse steps added on both sides of every window"),
    "fscan.favorite": Tip("Take a favourite frequency"),
    "fscan.x_axis": Tip(
        "Quantity on the horizontal axis",
        "Frequency or the fiber length L = c₀ / (k·n_g·f) with n_g and the resonator type "
        "from the settings (live view only; the analysis has the full length map).",
    ),
    "fscan.peaks_only": Tip("With several sweeps per frequency, show only the strongest"),
    "fscan.clear": Tip("Clear plot and table (saved data are not touched)"),
    # ================================================================== hop area
    "hop.use": Tip(
        "Use this frequency",
        "Frequencies are ticked from A downwards without gaps, so the letters in the GUI, the "
        "sequence and the file (`hop A` …) always agree.",
    ),
    "hop.frequency": Tip("Frequency of this letter"),
    "hop.favorite": Tip("Take a favourite frequency"),
    "hop.sequence": Tip(
        "Order of one round. Each frequency may appear any number of times.",
        "Letters separated by spaces, commas or arrows, e.g. `A B A C`. One round measures "
        "one sweep per entry; the generator is set before each entry and the settling time "
        "is waited.",
    ),
    "hop.rounds": Tip("Number of rounds"),
    "hop.endless": Tip("Repeat rounds until you press Stop"),
    "hop.delay": Tip("Waiting time between two rounds"),
    "hop.ask": Tip(
        "Ask after every round whether to continue",
        "The measurement pauses after each round and waits for your answer, e.g. to change "
        "something in the setup between the rounds.",
    ),
    # ================================================================== parameter scan
    "pscan.table": Tip(
        "Empty instrument cell = keep the value of the row above",
        """
- One row = one sweep (or *Sweeps per row*).
- An empty **instrument** cell keeps the value of the row above: nothing is sent.
- A **manual** column asks *Please set to X* when filled, or *Has it changed?* when empty.
- *Delay [s]* waits before the sweep of the row; *Note* is stored with the sweep.

The table is checked against the profile ranges before the start.
""",
    ),
    "pscan.add_col": Tip("Add a column (any settable action of the chosen profiles)"),
    "pscan.repeats": Tip("Sweeps per row"),
    "pscan.help": Tip("How the parameter scan works"),
    "pscan.add": Tip("Add the chosen column"),
    "pscan.remove_col": Tip("Remove the selected column"),
    "pscan.fill": Tip(
        "Generate values for a column",
        "Linear range (start, stop, step) or a list of values. *For every existing row* "
        "repeats all rows for each new value (all combinations).",
    ),
    "pscan.add_row": Tip("Add an empty row"),
    "pscan.duplicate": Tip("Duplicate the selected row"),
    "pscan.up": Tip("Move the selected row up"),
    "pscan.down": Tip("Move the selected row down"),
    "pscan.delete": Tip("Delete the selected rows"),
    "pscan.load": Tip("Load a saved table"),
    "pscan.save": Tip("Save the table (JSON)"),
    # ================================================================== scope
    "scope.name": Tip("Free name of the channel (stored with the measurement)"),
    "scope.role": Tip(
        "Calculations select signals by role, never by channel number",
        "The *electrical pulse* gives the pulse current (U/R) and the electrical FWHM; the "
        "*optical pulse* gives the optical FWHM and τ_eff for the peak power. Old files "
        "without roles use CH2 = electrical and CH3 = optical.",
    ),
    "scope.record": Tip(
        "Read this channel with every sweep",
        "A measurement only reads the scope and never sets it: time base, scales, trigger "
        "level and offset are read and stored with the traces. To set the scope between "
        "measurements use *Instruments → Operate*.",
    ),
    "scope.live": Tip("Read the scope periodically while no measurement runs"),
    "scope.snapshot": Tip("Read the recorded channels once"),
    "scope.save": Tip("Save the shown traces as a measurement (mode: scope snapshot)"),
    # ================================================================== live spectrum
    "spectrum.rbw": Tip(
        "RBW for the correction Δλ/RBW: read from the OSA (Auto) or typed in (Manual)",
        "Only used for the display (total power, line power, overlays) and changed at any time, "
        "also while measuring. The saved file always contains the value read from the OSA. For the "
        "analysis choose it under *Analysis parameters*.",
    ),
    "spectrum.points": Tip(
        "Points for Δλ = span / (points - 1): of the trace (Auto) or typed in (Manual)",
        "Only used for the display; the measured spectrum is not changed.",
    ),
    "spectrum.unit": Tip(
        "Power axis: logarithmic (dBm) or linear (unit chosen automatically)",
        "P[mW] = 10^(P[dBm]/10). Points at the OSA detection limit (−120 dBm on the MS9740A) "
        "are drawn but excluded from all calculations.",
    ),
    "spectrum.hold_y": Tip("Keep the current Y range instead of auto-scaling"),
    "spectrum.overlays": Tip(
        "Draw peak, line width and ASE baseline of the latest sweep",
        "Every sweep is evaluated with the same library as the analysis tab (default "
        "parameters, detection limit from the settings). Off in performance mode: then only "
        "the raw maximum and the total power are computed.",
    ),
    "spectrum.set_ref": Tip("Keep the current spectrum as dashed reference curve"),
    "spectrum.clear_ref": Tip("Remove the reference curve"),
    # ================================================================== tiles
    "tiles.reset": Tip("Clear the trends and the maximum peak power"),
    "tiles.peak_nm": Tip(
        "Peak wavelength of the latest sweep",
        "Gaussian fit of ln(P − floor) over the points above 50 % (Caruana & Guo); falls "
        "back to the raw maximum with a warning.",
    ),
    "tiles.peak_dbm": Tip("Level of the highest point of the latest sweep"),
    "tiles.width_nm": Tip(
        "Line width at 50 % of the peak above the ASE baseline",
        "From the data points (linear interpolation of the crossings). The measured width is "
        "an upper bound: it cannot be smaller than the OSA resolution (RBW).",
    ),
    "tiles.total_mw": Tip(
        "Total power of the spectrum",
        "P_total = Σ P_i · Δλ/RBW: the OSA measures every point with the resolution "
        "bandwidth RBW, so with a point spacing Δλ smaller than RBW each photon is counted "
        "RBW/Δλ times. The old measurement program omitted this factor "
        "(result too high by RBW/Δλ).",
    ),
    "tiles.snr_db": Tip(
        "Signal-to-noise ratio",
        "SNR = P_peak[dBm] − 10·log10(floor[mW]); floor = median of the valid points "
        "(without points at the detection limit).",
    ),
    "tiles.frequency_hz": Tip("Generator frequency of the latest sweep (read back)"),
    # ================================================================== dialogs
    "notes.dont_ask": Tip("Can be re-enabled under Settings → General."),
    "error.skip_all": Tip(
        "Skip every failing step of this measurement without asking",
        "The failed value is stored as *not set* in the metadata of the sweep instead of a "
        "wrong value.",
    ),
    # ================================================================== analysis tab
    "analysis.data": Tip(
        "Show or hide the list of files on the left",
        "Without it the plots get the whole width; FreqScan and ParamScan choose the "
        "measurement at the top.",
    ),
    "analysis.open": Tip("Open measurement files (or drop files and folders here)"),
    "analysis.notes": Tip(
        "Edit notes, keywords, sweep notes and comments of the file",
        "Stored in `<name>.notes.json` next to the measurement; the measurement file itself "
        "is never rewritten.",
    ),
    "analysis.export_results": Tip(
        "Table of the visible view with all analysis parameters",
        "CSV (semicolon, decimal comma by default) or Excel. The analysis parameters, the "
        "parameters of the view (harmonic, gratings, fit results, markers) and the file "
        "names are always included, so every number can be reproduced.",
    ),
    "analysis.export_raw": Tip("The measured curves of the selected sweeps"),
    "analysis.export_figure": Tip(
        "The plots of the visible view as PNG / PDF / SVG",
        "The plots are redrawn with Matplotlib (PNG with 300 dpi, PDF and SVG as vector "
        "graphics) in the chosen width.",
    ),
    "analysis.explain": Tip(
        "How was this calculated? Method, formula, parameters and intermediate values",
        "Shows the processing log of the selected sweeps: for every result the method, the "
        "formula, the parameters used, the intermediate values and the warnings. The same "
        "record goes into the exports.",
    ),
    "analysis.export_metadata": Tip("CSV: separate file ..._metadata.csv; Excel: own sheet"),
    # ================================================================== analysis parameters
    "params.peak_method": Tip(
        "How the peak wavelength is determined",
        """
- **Gaussian fit**: ln(P − floor) = a + b·x + c·x² over the points above 50 %, weighted;
  λ₀ = −b/(2c). Uncertainty from the covariance.
- **Lorentzian fit**: least squares over the points above 10 %.
- **Centroid**: Σ λ·(P − floor) / Σ (P − floor) over the points above 50 %.
- **Raw maximum**: the highest point (resolution = point spacing).

If a fit fails, the raw maximum is used with a warning.
""",
    ),
    "params.limit": Tip(
        "Points at or below this level are ignored",
        "The lowest value of the OSA (MS9740A: −120 dBm) means *below detection limit*. Such "
        "points are excluded from the noise floor, the baseline, the SNR and all fits.",
    ),
    "params.width_level": Tip(
        "fwhm = 50 % (-3 dB), 10db = -10 dB, 1/e2; or your own level such as 20% or 6dB",
        "The width is measured at this fraction of the peak height above the ASE baseline. "
        "For fits: Gaussian 2σ√(2 ln(1/f)), Lorentzian 2γ√(1/f − 1), "
        "sech² 2T·arccosh(1/√f).",
    ),
    "params.width_method": Tip(
        "Width from the data points or from a fitted line shape",
        "**Data points**: the two crossings of the level are found by linear interpolation "
        "between neighbouring points. **Fit**: a Gaussian, Lorentzian or sech² is fitted "
        "and its width at the level is calculated analytically.",
    ),
    "params.base_mode": Tip(
        "ASE baseline under the line",
        "A polynomial is fitted to the valid points outside the exclusion zone: **Edges** up "
        "to the edges of the span, **Local** only in the fit zone next to the peak, **None** "
        "= no baseline. The baseline is subtracted for the width and P_line, and clipped at 0.",
    ),
    "params.base_order": Tip("Order of the baseline polynomial (0 = constant)"),
    "params.fwhm_est": Tip(
        "Estimated line width; the exclusion and fit zones scale with it",
        "Exclusion zone = peak ± k_exclude · estimated width.",
    ),
    "params.k_excl": Tip(
        "Half width of the exclusion zone in units of the estimated width",
        "Points inside the zone belong to the line and are not used for the baseline.",
    ),
    "params.excl_fixed": Tip("Use a fixed half width in nm instead of the factor"),
    "params.excl_hw": Tip("Fixed half width of the exclusion zone"),
    "params.excl_drawn": Tip(
        "Exclusion zone drawn with the mouse in 'Peak / line width'",
        "A drawn zone replaces the automatic one for all sweeps.",
    ),
    "params.excl_clear": Tip("Forget the drawn zone and go back to the automatic zone"),
    "params.k_fit": Tip(
        "Half width of the local fit zone in units of the estimated width",
        "Only used by the *Local* baseline: the baseline is fitted between the exclusion zone "
        "and this distance from the peak.",
    ),
    "params.deconv": Tip(
        "Correct the measured width for the OSA resolution",
        "Gaussian deconvolution w_true ≈ √(w² − RBW²). If w_true < RBW the result is marked "
        "*limited by the resolution*.",
    ),
    "params.oversampling": Tip(
        "Correct powers by Δλ/RBW",
        "Each OSA point contains the power within the resolution bandwidth RBW. With a point "
        "spacing Δλ < RBW the sum over the points counts every photon RBW/Δλ times, so "
        "P = Σ P_i · Δλ/RBW. Without RBW in the metadata a warning is shown.",
    ),
    "params.rbw_mode": Tip(
        "OSA resolution (RBW): read from the file or typed in",
        "**Auto** uses the RBW stored with every sweep. **Manual** uses your value for all sweeps, "
        "e.g. if the file has no RBW or the OSA was set differently. The RBW is used for Δλ/RBW, "
        "the deconvolution of the line width, the lasing classification and the FBG finder.",
    ),
    "params.rbw": Tip("RBW in nm (only with 'Manual')"),
    "params.points_mode": Tip(
        "Sampling points for Δλ: counted in the file or typed in",
        "Δλ = span / (points − 1). **Auto** counts the points of the trace. **Manual** uses your "
        "number for all sweeps; if it differs from the points in the file, a warning is shown "
        "with the results, because the sum of the powers still runs over the points of the file.",
    ),
    "params.points": Tip("Number of sampling points (only with 'Manual')"),
    "params.fbg_kind": Tip(
        "How gratings look in the spectra",
        "**Peaks** in reflection and for lasing lines, **dips** in transmission.",
    ),
    "params.fbg_height": Tip(
        "Smallest height above (dips: depth below) the floor",
        "The floor is a running median of the spectrum (3 nm wide). Lower it for weak gratings; "
        "too low a value also finds noise.",
    ),
    "params.fbg_sep": Tip(
        "Smallest distance between two gratings",
        "Also the largest step of one grating from sweep to sweep: make it larger if one grating "
        "appears twice, smaller for closely spaced gratings.",
    ),
    "params.fbg_width": Tip("Wider lines (FWHM) are taken as ASE, not as a grating"),
    "fbg.names": Tip("Write number and wavelength next to every grating"),
    "sensor.view": Tip(
        "What is plotted",
        "Temperature and strain show the gratings calibrated for this quantity; peak shift and "
        "wavelength show all of them.",
    ),
    "sensor.x": Tip("X axis: order of the selected sweeps or any value of the sweeps"),
    "sensor.calibrate": Tip(
        "Fit the sensitivity from sweeps with known temperature or strain",
        "Select the sweeps of a calibration run (also from several files), then type the known "
        "value of each sweep.",
    ),
    "sensor.typical": Tip("Forget the calibration and use the typical value of silica fiber"),
    "sensor.cal_edit": Tip(
        "Calibration of every grating; double-click a value to change it",
        """
- **K₁**: sensitivity in pm per °C or µε (typical 10.3 pm/°C, 1.21 pm/µε at 1550 nm).
- **K₂**: quadratic term, 0 for a straight line.
- **λ₀**: wavelength at the reference value; empty = first selected sweep.
- **Value at λ₀**: temperature or strain at λ₀.

Changes are stored and used again for gratings within 2 nm, also in the reports.
""",
    ),
    "sensor.cal_grating": Tip("Grating to calibrate"),
    "sensor.cal_quantity": Tip("Quantity you know for these sweeps"),
    "sensor.cal_order": Tip(
        "Straight line (2 or more values) or parabola (3 or more)",
        "The parabola helps over wide temperature ranges, e.g. more than 100 °C.",
    ),
    "sensor.cal_table": Tip("Known value per sweep; empty rows are not used"),
    "analysis.batch": Tip(
        "Evaluate a whole folder: PDF report per measurement and tables",
        "Uses the current analysis parameters for every file. The measurements are only read, "
        "never changed.",
    ),
    "batch.source": Tip("Evaluate a folder or the files opened in the Data panel"),
    "batch.folder": Tip("Folder with the measurements"),
    "batch.recursive": Tip("Also search the folders below"),
    "batch.files": Tip("Files to evaluate; untick those you do not need"),
    "batch.out": Tip(
        "Folder for the reports and tables",
        "Existing reports and tables with the same name are replaced.",
    ),
    "batch.pdf": Tip("One PDF per measurement with plots, key figures, gratings and parameters"),
    "batch.tables": Tip(
        "Tables for all files together",
        "`summary` (one row per measurement), `all_sweeps` (one per sweep) and `gratings`, with "
        "the analysis parameters above the table or in their own sheet.",
    ),
    "params.snr_min": Tip(
        "Below this SNR a sweep is classified as 'no peak'",
        "Lasing classification: *no peak* (SNR below this or width < RBW/2), *ase* (width "
        "above the ASE width), *unclear* (no fit), else *lasing*.",
    ),
    "params.ase_min": Tip("Lines wider than this are classified as ASE"),
    "params.n_g": Tip(
        "Group index of the fiber",
        "Used for L = c₀ / (k·n_g·f₀). Default 1.468 (as the previous viewer; the old "
        "measurement program used 1.462, which gives about 0.4 % more).",
    ),
    "params.res_type": Tip(
        "Resonator type: factor k in L = c₀ / (k·n_g·f₀)",
        "Linear resonator: light travels the fiber twice per round trip, k = 2. Ring and "
        "single pass: k = 1.",
    ),
    "params.ref_wl": Tip(
        "Wavelength at which n_g is valid (dispersion correction)",
        "Δt = D·(k·L)·(λ − λ_ref); the corrected length L_DS = c₀·(1/f₀ − Δt)/(k·n_g).",
    ),
    "params.disp": Tip(
        "Chromatic dispersion D of the fiber (standard SMF ≈ 17 ps/(nm·km) at 1550 nm)",
        "Gratings at other wavelengths than λ_ref travel with a different group delay; the "
        "dispersion-corrected length takes this into account.",
    ),
    "params.harmonics": Tip(
        "Allowed harmonics n (f = n · f0), separated by commas",
        "The generator may drive the resonator at a multiple n of the fundamental frequency "
        "f₀. The allowed n closest to f/f₀,ref (logarithmic distance) is chosen.",
    ),
    "params.f0_mode": Tip(
        "Where the expected fundamental frequency f₀,ref comes from",
        "**Fiber length**: f₀,ref = c₀ / (k·n_g·L) from the length in the metadata, "
        "tolerance 3 %. **Reference f0**: the value below, tolerance 0.2 %. **None**: the "
        "generator frequency is the fundamental (n = 1).",
    ),
    "params.f0_ref": Tip("Expected fundamental frequency f₀,ref"),
    "params.pulse_low": Tip(
        "Reference level of the pulse FWHM",
        "Half level = low + (max − low)/2 with low = **minimum** of the trace (as the "
        "previous viewer) or the **baseline** = median outside the pulse (less sensitive to "
        "noise and undershoot).",
    ),
    "params.pulse_shape": Tip(
        "Pulse shape for the peak power",
        "E = P_avg / f_rep (all average power in the pulses). P_peak = E / (k·τ_FWHM) with "
        "k = 1 (rectangle), 1.0645 (Gaussian), 1.1346 (sech²), or P_peak = E / τ_eff with "
        "τ_eff = ∫P dt / P_max from the optical scope trace (measured).",
    ),
    "params.resistor": Tip(
        "Resistor for the current display I = U/R",
        "Only a display: the voltage drop across the load is not subtracted. The old "
        "correction factor is never used.",
    ),
    "params.defaults": Tip("Values of the previous viewer"),
    # ================================================================== view page
    "view.unit": Tip("Power axis: dBm or linear"),
    "view.peaks": Tip("Mark the peak of every sweep (method from the analysis parameters)"),
    "view.scope": Tip("Show the scope traces of the selected sweeps by channel role"),
    "view.current": Tip(
        "Show the electrical pulse as current U/R",
        "R from the analysis parameters (default 22 Ω); the voltage drop at the load is not "
        "subtracted.",
    ),
    "view.prev": Tip("Previous sweep of the same file (also Page Up)"),
    "view.next": Tip("Next sweep of the same file (also Page Down)"),
    # ================================================================== peak page
    "peak.sweep": Tip("Sweep shown in detail"),
    "peak.db": Tip("Show the detail plot in dBm instead of linear"),
    "peak.zoom": Tip("Zoom to the line and its exclusion zone"),
    "peak.draw": Tip(
        "Shows a zone you can move and resize with the mouse",
        "The drawn zone replaces the automatic exclusion zone for all sweeps. 'Clear' in the "
        "analysis parameters goes back to automatic.",
    ),
    # ================================================================== frequency scan page
    # ================================================================== start dialog
    "start.measure": Tip(
        "Only the measurement: overview and measurement tabs (same as 'frsuite measure')"
    ),
    "start.analyze": Tip("Only the analysis tab (same as 'frsuite analyze')"),
    "start.suite": Tip("Measurement and analysis in one window (same as 'frsuite suite')"),
    "start.demo": Tip(
        "Simulated instruments, no hardware needed (same as '--demo')",
        "Saved files get the prefix DEMO_ and the window title says demo mode.",
    ),
    "start.remember": Tip(
        "Start like this every time without the dialog (change it under Settings → At start)"
    ),
    # ================================================================== overview tab
    "overview.live": Tip(
        "Start the live mode with all connected instruments; all tiles update together",
        "Same as mode **Live** in the measurement tab: sweeps without end, nothing is saved. "
        "Every sweep also reads the recorded scope channels and the generator settings.",
    ),
    "overview.stop": Tip("Stop the running measurement after the current sweep"),
    "overview.connect": Tip("Connect every instrument that is not connected yet"),
    "overview.open": Tip("Open the full view of this instrument"),
    "overview.scope_live": Tip(
        "Read the scope periodically when no measurement runs (same as 'Live' in the scope view)"
    ),
    "overview.minus": Tip("Generator frequency one step down (step size of the frequency control)"),
    "overview.plus": Tip("Generator frequency one step up (step size of the frequency control)"),
    "overview.read": Tip(
        "Read the generator settings directly (only when no measurement runs)",
        "During a measurement the values come from the readback stored with every sweep.",
    ),
    "fsdt.setup": Tip("Show the setup parameters (bands, lasing threshold, harmonic, markers)"),
    "fsdt.preset": Tip(
        "Preset of the setup parameters; changing a field switches to Custom",
        "- **Generic**: gratings found automatically, harmonic from the fiber length of the "
        "measurement, no markers (default).\n"
        "- **My setup**: your own values, stored with *Save as my setup* (default in legacy "
        "mode once stored).",
    ),
    "fsdt.save_own": Tip(
        "Store the current values as the preset 'My setup'",
        "Saved as `freqscan_setup.json` in the user configuration folder of this computer.",
    ),
    "fsdt.bands": Tip(
        "Nominal grating wavelengths [nm]; empty = find the gratings automatically",
        "Automatic: peaks of the max-hold spectrum at least 10 dB above its median, at least "
        "two band widths apart, at most 8.",
    ),
    "fsdt.half": Tip("Half width of a grating band window (peak search in G ± this value)"),
    "fsdt.margin": Tip("A sweep lases if its band peak is this much above the reference"),
    "fsdt.percentile": Tip(
        "Reference = this percentile of the band peak over all sweeps (ASE without lasing)"
    ),
    "fsdt.harm_from": Tip(
        "How the harmonic N and the fundamental f0 are found",
        "- **Base frequencies**: N = round(f_ref/b) for every base b; the one with the smaller "
        "remainder wins.\n"
        "- **Fiber length**: b = c/(k·n_g·L) with L from the field or the measurement.\n"
        "- **Manual N**: f0 = f_ref / N.",
    ),
    "fsdt.bases": Tip("Base frequencies of the fiber lines [Hz], separated by ';'"),
    "fsdt.n": Tip("Harmonic N for 'Manual N'"),
    "fsdt.length": Tip("Fiber length for 'Fiber length'; 'from file' uses the measurement's"),
    "fsdt.markers": Tip(
        "Points of interest as dashed lines: 'name = value ns' or '... m', separated by ';'",
        "Optional, for any feature of your own setup (reflector, splice, second cavity ...).\n"
        "- **ns**: time offset Δt directly.\n"
        "- **m**: path length ΔL, converted with Δt = k·ΔL·n_g/c.\n"
        "- **±** draws the line on both sides; the name is shown at the line.\n"
        "Example: `splice = 30 ns; reflector = ±3 m`. Empty = only Δt = 0.",
    ),
    "fsdt.show_markers": Tip(
        "Draw the markers in all scan plots; they are set in the tile Mark area"
    ),
    "fsdt.n_g": Tip("Group index for ΔL, the markers and the fiber-length harmonic"),
    "fsdt.heat_x": Tip("Over Δt / ΔL / f like the other plots, or over the fiber length"),
    "fsdt.mark": Tip("Open the tile in which ranges are marked and markers are set"),
    "fsdt.save": Tip(
        "Store the settings of this view beside the measurement; used when it is opened"
    ),
    "fsdt.saved": Tip("Settings stored beside the measurement (<name>.analysis.json)"),
    "marks.table": Tip("Marked ranges: select one to move its edges, double-click to edit"),
    "marks.background": Tip(
        "Plot behind the marks",
        "It repeats the plot of the view with its options (grating, CWL, colours ...).",
    ),
    "marks.tool_range": Tip("Drag across the sweeps to mark them; click a range to select it"),
    "marks.tool_marker": Tip("Click to set the chosen marker (always: middle mouse button)"),
    "marks.tool_sweep": Tip("Click to keep a sweep, drag to move the plot like in the other tiles"),
    "marks.tool_distance": Tip("Two lines with their distance in Hz, ns and m"),
    "marks.kind": Tip("Category of the next range (keys 1 to 9 in this tile)"),
    "marks.configure": Tip("Own categories with name and colour; they are kept in the program"),
    "distance.pick": Tip("Put this line on a marked range, or move it freely in the plot"),
    "distance.point": Tip("Point of a range at which its line stands"),
    "kinds.list": Tip("Categories in the order of their buttons; double-click to rename"),
    "kinds.new": Tip("Add a category"),
    "kinds.color": Tip("Colour of the selected category"),
    "kinds.up": Tip("Move the selected category to the front"),
    "kinds.down": Tip("Move the selected category to the back"),
    "kinds.remove": Tip("Remove the selected category; its ranges keep the name"),
    "kinds.default": Tip("The four categories of the first start"),
    "marks.entry": Tip("Marker that is set by a click"),
    "marks.markers": Tip("Markers of the setup parameters; double-click to rename or move one"),
    "marks.remove_marker": Tip("Delete the selected marker; dependent ones keep their position"),
    "marks.remove": Tip("Delete the selected range (Del)"),
    "fsdt.file": Tip("Frequency scan shown in the tiles"),
    "fsdt.ref_band": Tip(
        "Grating band that defines the reference frequency f_ref (Δt = 0)",
        "f_ref is the frequency of the strongest lasing sweep of this band. **strongest** uses "
        "the band with the highest lasing peak.",
    ),
    "fsdt.axis": Tip(
        "x axis: time offset per round trip Δt or path length ΔL",
        "Δt = (f − f_ref)/(f_ref·f0); ΔL = Δt·c/(2·1.468), so 1 ns ≈ 0.102 m. Without a "
        "frequency per sweep the sweep number is used.",
    ),
    "fsdt.table": Tip(
        "Frequencies in sweep order from a text or CSV file (for files without them)",
        "The first number of every line is used; header lines are skipped. Only used if the "
        "file itself has no frequency per sweep.",
    ),
    "fsdt.map_sort": Tip("Order of the rows in the lasing window map"),
    "fsdt.delta": Tip(
        "Peak wavelength as Δλ to the strongest sweep of the band (lasing points only)",
        "Shows whether a side window lies on the same grating wavelength or on another grating "
        "in the same band.",
    ),
    "fsdt.deviation": Tip("Photodiode heatmap as deviation from the median pulse (blue/white/red)"),
    "fsdt.wl_value": Tip(
        "Highest measured point, or centre wavelength (CWL) of the line",
        "The highest point can only lie on a measured wavelength and jumps between neighbouring "
        "points of about the same level. **CWL** is the middle between the two outer edges of the "
        "line 3 dB below its maximum, found between the points; only for lasing sweeps.",
    ),
    "fsdt.wl_band": Tip("Show all gratings, or zoom to one"),
    "fsdt.wl_limits": Tip(
        "Show the measured wavelengths and the RBW, to judge jumps of the wavelength",
        "Blue lines: wavelengths the OSA measured. Orange: RBW around the strongest sweep. "
        "Both are only visible with a single grating, so the reference band is chosen if *all* "
        "is set.",
    ),
    "fsdt.wl_steps": Tip(
        "Changes between neighbouring lasing sweeps that are within the resolution",
        "The limit is the larger one of point spacing and RBW. Changes within it cannot be told "
        "from the resolution of the OSA; larger ones have another reason, or the line is broad "
        "or has several maxima.",
    ),
    "fsdt.pulse_mean": Tip("Mean photodiode pulse of all sweeps, to compare with the chosen one"),
    "fsdt.grey": Tip("Draw the strongest sweep of the scan in grey behind the chosen sweep"),
    "fsdt.heat_cmap": Tip("Colour map of the spectrum heatmap"),
    "fsdt.pd_cmap": Tip(
        "Colour map of the photodiode heatmap (deviation view stays blue/white/red)"
    ),
    # ================================================================== tiles, ParamScan
    "panels.menu": Tip(
        "Switch the tiles of this view on and off",
        "Drag a title to move all tiles with their tabs, or a tab to move only this one. Drop it "
        "on one of the four drop areas to put it there; anywhere else it becomes an own window. "
        "The arrangement is kept for the next start.",
    ),
    "panels.title": Tip("Drag to move all tabs together; double-click: own window or back"),
    "panels.window": Tip("Open these tabs as an own window, e.g. on a second screen"),
    "panels.back": Tip("Bring the tiles back to their places in the view"),
    "panels.maximise": Tip("Fill the screen with this window, or back to its size"),
    "panels.close": Tip("Switch the tile in front off; the menu Tiles shows it again"),
    "panels.reset": Tip("Put all tiles of this view back to their first place"),
    "series.file": Tip("Measurement shown in the tiles"),
    "series.previous": Tip("Previous measurement of this kind"),
    "series.next": Tip("Next measurement of this kind"),
    "series.other": Tip(
        "Draw a second measurement (pink) in the tiles",
        "Highest level, spectrum and photodiode. For the chosen sweep the sweep with the "
        "nearest value of the same parameter is taken, else the same sweep number.",
    ),
    "series.axis": Tip(
        "x axis: the setting that was varied, or the sweep number",
        "Every setting that changes between the sweeps is offered. Frequencies that are "
        "multiples of each other are drawn with the same distance per doubling.",
    ),
    "series.type": Tip(
        "Kind of this parameter scan, detected from the varied setting; can be changed",
        "It decides which tiles come to the front and which options are set: threshold (power in "
        "nW with a fit), pulse length (all pulses, line width), harmonics, OSA resolution. A "
        "changed kind is stored beside the measurement. Also by right click in the overview.",
    ),
    "series.fit": Tip(
        "Threshold: straight line through the points above it (proposal)",
        "The points are chosen automatically; move the edges of the red area to choose others. "
        "The threshold is where the line meets the background (light below the threshold).",
    ),
    "series.fit_auto": Tip("Choose the points of the threshold fit automatically again"),
    "series.all_pulses": Tip("Photodiode pulses of all sweeps, dark to light over the setting"),
    "series.linear": Tip("Highest level in nW instead of dBm"),
    "series.total": Tip("Total power in the measured span instead of the highest level"),
    "series.delta": Tip(
        "Peak wavelength as Δλ to the strongest sweep of the band",
        "Grey lines: ± one point spacing; orange lines: ± half the resolution bandwidth. "
        "Smaller changes cannot be told from the resolution of the OSA.",
    ),
    "player.play": Tip("Run through the sweeps one after the other; again: pause"),
    "player.slider": Tip("Sweep shown, in the order of the x axis (arrow keys: one step)"),
    "player.speed": Tip("Sweeps per second while playing"),
    "player.loop": Tip("Start again after the last sweep"),
    # ================================================================== compare sweeps
    "sweeps.kind": Tip("Curve of every sweep: spectrum, photodiode or driver pulse"),
    "sweeps.overlay": Tip(
        "Draw all ticked sweeps; off: only the current one",
        "The current sweep (line chosen in the list, slider or play button) is always drawn on "
        "top, also if it is not ticked.",
    ),
    "sweeps.linear": Tip("Spectra in nW instead of dBm"),
    "sweeps.add": Tip(
        "Add the sweeps selected in the Data panel",
        "Also with a right click: on sweeps in the *Data* panel or in a tile of *FreqScan* and "
        "*ParamScan*.",
    ),
    "sweeps.all": Tip("Tick every sweep of the list"),
    "sweeps.none": Tip("Untick every sweep; the list stays"),
    "sweeps.remove": Tip("Take the chosen lines from the list (Del key); no file is changed"),
    "sweeps.clear": Tip("Empty the list; no file is changed"),
    "sweeps.builder": Tip(
        "Draw the ticked sweeps in the plot builder (own axis names, range and legend)",
        "The rows that are in the plot builder now are replaced.",
    ),
    "sweeps.list": Tip("Ticked sweeps are drawn; the chosen line is the current sweep"),
    # ================================================================== plot builder
    "plot.help": Tip("Explain this plot: what is drawn, how it is calculated or fitted"),
    "plot.kind": Tip("What the curves show"),
    "plot.x": Tip("Value on the x axis"),
    "plot.y": Tip("Value on the y axis"),
    "plot.add": Tip("Add the sweeps selected in the Data panel, one row per measurement"),
    "plot.add_file": Tip("Add an opened measurement with all its sweeps"),
    "plot.up": Tip("Move the row up (the first curve is the reference for the differences)"),
    "plot.down": Tip("Move the row down"),
    "plot.remove": Tip("Remove the selected rows"),
    "plot.clear": Tip("Remove all rows"),
    "plot.list": Tip(
        "Measurements in the plot; untick one to hide it",
        "- **Sweeps**: `all`, or numbers and ranges such as `2-5, 8`.\n"
        "- **Draw**: each sweep, the mean (in mW) or the maximum of all sweeps.\n"
        "- **Legend text**: empty = name of the measurement and the varied value.\n"
        "- **Colour**: double-click to choose; cancel = automatic.",
    ),
    "plot.draw": Tip("Draw each sweep, their mean or their maximum"),
    "plot.title": Tip("Title above the plot (empty: none)"),
    "plot.x_label": Tip("Name of the x axis (empty: automatic)"),
    "plot.y_label": Tip("Name of the y axis (empty: automatic)"),
    "plot.x_range": Tip(
        "Range of the x axis; the values below the plot are read inside it",
        "Empty = everything. The maximum and the width in the table use only this range, so "
        "one line of several can be compared.",
    ),
    "plot.y_range": Tip("Range of the y axis (empty: automatic)"),
    "plot.y_scale": Tip("Spectra in dBm or in nW"),
    "plot.normalize": Tip("Every curve relative to its own maximum"),
    "plot.offset": Tip("Shift every curve by this much against the one before (y axis)"),
    "plot.legend": Tip("Place of the legend, or off"),
    "plot.markers": Tip("Draw the measured points"),
    "plot.save": Tip("Store the settings of this plot (not the data) in a file"),
    "plot.load": Tip(
        "Open a stored plot",
        "The measurements are looked up among the opened files, first by path, then by name.",
    ),
    # ================================================================== scan values
    "values.kind": Tip("Kind of measurements in the table"),
    "values.selected": Tip("Only the measurements selected in the Data panel, else all opened"),
    "values.reference": Tip(
        "The Δ columns are the differences to this measurement (same grating)",
        "Two gratings are the same if their bands are less than 0.6 nm apart.",
    ),
    "values.column": Tip("Value drawn over the measurements below the table"),
    # ================================================================== length tiles
    "fs.axis": Tip("x axis of the strongest peak: generator frequency or fundamental frequency"),
    "tools.instruments": Tip("Connect or operate the instruments; click again to close the panel"),
    "analysis.parameters": Tip("Peak, line width, baseline, resolution and fiber data"),
    "fs.n": Tip(
        "Harmonic n: f_GF = f / n",
        "The generator frequency f is divided by n to get the fundamental frequency of the "
        "grating resonance f_GF; the length follows from L = c₀ / (k·n_g·f_GF).",
    ),
    "fs.auto_n": Tip("Harmonic from the analysis parameters (fiber length or f0)"),
    "fs.corrected": Tip(
        "Use the dispersion-corrected length L_DS",
        "L_DS = c₀·(1/f_GF − Δt)/(k·n_g) with Δt = D·(k·L_ref)·(λ − λ_ref); D, λ_ref and n_g "
        "from the analysis parameters. Ctrl+click in the plot sets L_ref.",
    ),
    "fs.threshold": Tip(
        "Points below this level are not drawn in the length map and the heatmap",
        "Only the display; the calculation uses all valid points.",
    ),
    "fs.nominal": Tip(
        "Nominal grating wavelengths in nm, separated by ';' (empty = bands of this view)",
        "Each grating gets the strongest point within ± window/2 of its nominal wavelength.",
    ),
    "fs.window": Tip("Width of the wavelength window around each nominal wavelength"),
    "fs.detect": Tip("Detect the gratings from the nominal wavelengths and the window"),
    "fs.show_all": Tip("Show the gratings hidden with Shift+click again"),
    "fs.release": Tip("Release all spectra pinned by clicking a point"),
    "fs.markers": Tip(
        "Two movable markers with the fiber length and the distance ΔL",
        "The length under the mouse is always shown. The markers show L_A, L_B, ΔL = L_B − "
        "L_A and the distance of each marker to every detected grating. They go into the "
        "results export.",
    ),
    # ================================================================== trend page
    "trend.x": Tip("Quantity on the horizontal axis"),
    "trend.y": Tip("Quantity on the vertical axis"),
    "trend.y2": Tip("Optional second quantity on a right axis"),
    "trend.per_file": Tip("One curve (and fit) per file instead of one for all"),
    "trend.lines": Tip("Connect the points of a curve"),
    "trend.markers": Tip(
        "Two movable markers with the fiber length and the distance ΔL",
        "Only if X is the fundamental frequency f0 or the fiber length. The length under the "
        "mouse is always shown then; the marker values go into the results export.",
    ),
    "trend.fit": Tip(
        "Fit through the points in the x range",
        """
- **Line with threshold**: y = a·x + b, threshold x_th = −b/a with its error from error
  propagation of a and b.
- **Through the origin**: y = a·x.
- **Power law**: y = a·x^p, fitted as a line in log-log.

R² and the number of points are shown and exported.
""",
    ),
    "trend.x_lo": Tip("Lower end of the fit range (empty = all)"),
    "trend.x_hi": Tip("Upper end of the fit range (empty = all)"),
    # ================================================================== hop page
    "hopa.file": Tip("Hop or A-B file to evaluate"),
    "hopa.by": Tip(
        "How sweeps are assigned to the groups A, B, …",
        "**By frequency**: each sweep goes to the plan frequency nearest to its generator "
        "frequency (relative tolerance 10⁻⁶). **By position**: A, B, A, B … in the order of "
        "the sweeps (for old files without frequencies).",
    ),
    "hopa.n_groups": Tip("Number of groups when assigning by position"),
    "hopa.swap": Tip("Swap the groups A and B"),
    "hopa.skip": Tip("Ignore the first rounds (e.g. while the setup warms up)"),
    "hopa.value": Tip("Quantity compared between the groups over the rounds"),
    "hopa.linear": Tip("Show the spectra in linear power instead of dBm"),
    "hopa.slider": Tip("Round shown in the spectra"),
    "hopa.prev": Tip("Previous round"),
    "hopa.next": Tip("Next round"),
    "hopa.play": Tip("Step through the rounds automatically"),
    # ================================================================== compare page
    "cmp.mode": Tip(
        "Which curve represents a file",
        "The mean is taken in mW over the selected sweeps of a file and shown in dBm again.",
    ),
    "cmp.normalize": Tip("Shift every curve so that its peak is at 0 dB"),
    "cmp.align": Tip("Shift every curve in wavelength so that the peaks coincide"),
    "cmp.only_diff": Tip("Only show rows whose values differ between the files"),
    # ================================================================== file browser
    "browser.root": Tip("Folder shown in the browser"),
    "browser.choose": Tip("Choose another folder"),
    "browser.up": Tip("Go to the parent folder"),
    "browser.open": Tip("Open the selected files (a folder: every measurement below it)"),
    # ================================================================== data panel
    "data.open": Tip("Open measurement files (.npz, old .npy and .json files too)"),
    "data.folder": Tip("Open every measurement in a folder and its subfolders"),
    "data.remove": Tip("Close the selected files (nothing is deleted on disk)"),
    "rawdlg.decimal": Tip("Decimal separator; the field separator is always a semicolon"),
    "rawdlg.metadata": Tip("Where the metadata of the sweeps are written"),
    "rawdlg.scope": Tip("Write the scope traces into ..._scope.csv"),
    "rawdlg.empty": Tip("Also write channels that contain no data (only NaN)"),
    # ================================================================== instruments
    "inst.profile": Tip(
        "Device profile of this role",
        "The profile (YAML) defines every command, its unit, range and read-back. Own "
        "profiles are made in the profile editor (also with an AI from the programming "
        "manual, see the device profile guide).",
    ),
    "inst.address": Tip("VISA address, e.g. TCPIP0::192.168.0.10::INSTR or GPIB0::8::INSTR"),
    "inst.demo": Tip("Simulated instrument (demo mode, no hardware needed)"),
    "inst.connect": Tip(
        "Connect or disconnect this instrument",
        "Opens the VISA resource, sends the init commands of the profile and reads `*IDN?` "
        "(stored with every measurement; a warning appears if the answer does not match the "
        "profile).",
    ),
    "inst.new": Tip(
        "Add an instrument the program does not know yet, with the help of an AI",
        "The assistant writes a request with questions and a template. An AI fills it in from the "
        "programming manual; the answer is checked, shown command by command and tested.",
    ),
    "wizard.role": Tip("What the instrument is used for"),
    "wizard.name": Tip("Written into the request, so that the AI looks for the right manual"),
    "wizard.copy": Tip(
        "Copy the request to the clipboard",
        "Paste it into an AI assistant and attach the programming manual. The program has no "
        "connection to an AI and sends nothing itself.",
    ),
    "wizard.save_request": Tip("Save the request as a text file"),
    "wizard.paste": Tip("Insert the answer from the clipboard"),
    "wizard.open": Tip("Read the answer from a file (YAML or text)"),
    "wizard.copy_problems": Tip("Copy the problems as a new message for the AI"),
    "wizard.seen": Tip("Needed to go on: only you can compare the commands with the manual"),
    "wizard.writes": Tip(
        "Test the set commands with the values the instrument has now",
        "The present value is read, sent again and read back. The settings therefore stay the "
        "same, as long as the commands of the profile are right.",
    ),
    "wizard.start": Tip("Shows what will be sent and asks before the first command"),
    "wizard.stop": Tip("Stop after the command that is running"),
    "wizard.copy_result": Tip("Copy failed and working actions as a new message for the AI"),
    "wizard.use": Tip("Choose the profile and the address in the list of instruments"),
    "wizard.share": Tip(
        "Opens a prefilled feedback text; nothing is sent before you submit it on GitHub"
    ),
    "inst.connect_all": Tip("Connect all instruments"),
    "inst.disconnect_all": Tip("Disconnect all instruments"),
    "inst.unit_role": Tip("Instrument whose units are listed"),
    # ================================================================== console, profiles, log
    "console.target": Tip("Instrument the command is sent to"),
    "console.action": Tip("Insert an action of the profile"),
    "console.error": Tip("Read the error queue of the instrument (if the profile defines it)"),
    "console.input": Tip(
        "SCPI command; a command ending in '?' is a query and its answer is shown",
        "Commands run in the background one after another with the other commands started "
        "from the GUI (frequency, read/apply settings, scope snapshot).",
    ),
    "console.send": Tip("Send the command (also with Enter)"),
    "profiles.template": Tip("Start from a shipped profile or the empty template"),
    "profiles.open": Tip("Open a profile file (YAML)"),
    "profiles.check": Tip("Validate the profile against the JSON schema"),
    "profiles.save": Tip("Save the profile in the own-profiles folder"),
    "log.level": Tip("Lowest level shown"),
    "log.search": Tip("Show only lines containing this text"),
    "log.save": Tip("Save the shown log as text file"),
    "log.clear": Tip("Clear the view (the log files are kept)"),
    # ================================================================== instrument control
    "control.connect": Tip("Connect with the profile and address chosen under Instruments"),
    "control.read": Tip("Read all settings; nothing is changed on the instrument"),
    "control.send": Tip(
        "Send the changed fields and read them back",
        "Every field is sent on its own. If the instrument does not accept a value, the field is "
        "marked: **red** = rejected, **orange** = the instrument uses another value, which the "
        "field then shows. The other fields are still sent.",
    ),
    "control.osa_sweep": Tip(
        "One sweep with the current settings; the spectrum is shown here but not saved"
    ),
    "control.osa_repeat": Tip("Sweep continuously on the instrument"),
    "control.osa_stop": Tip("Stop the sweep of the instrument"),
    "control.scope_run": Tip(
        "Acquire continuously",
        "A measurement reads the traces the scope shows. If the scope is stopped, every sweep "
        "would store the same old trace; the program warns about that at the start.",
    ),
    "control.scope_stop": Tip("Stop the acquisition; the scope keeps the last trace"),
    "control.scope_single": Tip("Acquire once at the next trigger, then stop"),
    "control.scope_force": Tip("Acquire now without waiting for the trigger"),
    "control.limits": Tip(
        "Limits of the generator; change them in the settings (empty = no limit)",
        """
**Maximum frequency**, **duty cycle** (f · τ) and **mean current** are checked before every command:
in measurements, sequences, the search, this panel and console actions. A command above a limit is
not sent.

The **peak current** (U − U_drop) / R comes from the supply voltage, not from the generator. The
program only computes it and warns.

Raw commands in the SCPI console are sent as they are; the values are read back afterwards.
""",
    ),
    "control.feedback": Tip(
        "Report how the program works with this instrument",
        "Opens a prefilled text. With your feedback and the profile the instrument can be added to "
        "the list. Nothing is sent before you submit it on GitHub.",
    ),
    "control.gen_on": Tip("Switch the output of the function generator on"),
    "control.gen_off": Tip("Switch the output of the function generator off"),
    # ================================================================== sequence
    "seq.name": Tip("Name of the sequence; stored as keyword in every file"),
    "seq.rounds": Tip("How often the whole list is run"),
    "seq.unattended": Tip(
        "For runs without supervision, e.g. overnight",
        """
Nobody is asked anything:

- a failing step is retried twice, then skipped,
- five failing steps in a row end the measurement; what was measured is saved,
- two failed measurements in a row end the sequence.

A settings block that fails always ends the sequence, because everything after it would be
measured with wrong settings. When a sequence ends early, the generator output is treated like
after a single measurement.
""",
    ),
    "seq.source": Tip("Mode whose current inputs are added as a measurement"),
    "seq.add": Tip(
        "Add a measurement with the current inputs of this mode",
        "Fill in the panel of the mode and the measurement settings as usual first. The block "
        "keeps a copy, so later changes in the panels do not change it.",
    ),
    "seq.wait": Tip("Add a waiting time or wait until a time of day"),
    "seq.settings": Tip("Add a block that sends the filled fields of the measurement settings"),
    "seq.output": Tip("Add a block that switches the generator output, e.g. off at the end"),
    "seq.table": Tip(
        "Blocks from top to bottom; name and repetitions (×) can be edited here",
        "The name is stored as note of the measurement. Every repetition is saved as its own file.",
    ),
    "seq.up": Tip("Move the block up"),
    "seq.down": Tip("Move the block down"),
    "seq.edit": Tip("Load the inputs of this measurement into the panels"),
    "seq.replace": Tip("Replace this measurement by the current inputs of its mode"),
    "seq.duplicate": Tip("Copy the block"),
    "seq.delete": Tip("Remove the block"),
    "seq.from_selected": Tip(
        "Skip the blocks above the selected one in the first round",
        "To continue a sequence that was stopped.",
    ),
    "seq.load": Tip("Load a sequence from a file"),
    "seq.save": Tip("Save the sequence as a file (JSON)"),
    # ================================================================== beta, error report
    "beta.badge": Tip(
        "Not tested with real instruments yet",
        "If something does not work, please report it: *Help → Report a problem*.",
    ),
    "beta.report_text": Tip(
        "Text of the report; please fill in the questions",
        "Contains the program version, the system and the instrument models, but no folders, "
        "addresses or measurement data.",
    ),
    "beta.report_copy": Tip("Copy the text, e.g. to send it another way"),
    "beta.report_open": Tip("Open a new report with this text on GitHub; you submit it there"),
    # ================================================================== tools
    "tools.simulation": Tip(
        "Open the pulse simulation in its own window",
        "The simulation is a separate program that runs in its own process and Python environment. "
        "Its folder is set under *Settings → Pulse simulation*.",
    ),
    # ================================================================== help
    "help.tour": Tip(
        "Short tour through the window: what is where",
        "The tour opens by itself at the first start. It only shows the parts of the window: "
        "nothing is sent to an instrument, and afterwards the tabs and panels are as before.",
    ),
    "help.search": Tip("Search all help topics (every word must occur)"),
}
"""Tooltip key → texts."""
