# Design decisions

This document records every design decision so later work can build on it. New decisions are
appended; changed decisions keep their number and note the change.

Status: ✅ decided · 🟡 proposed · ❓ open

## A. Fundamentals

| No. | Topic | Decision | Status |
|---|---|---|---|
| A1 | Name | **Fiber Resonance Suite**; repository `fiber-resonance-suite`, Python package and command `frsuite` (changed 23.12.2026, previously FBG Suite / `fbgsuite`; files, profiles and settings of the old name are still read). | ✅ |
| A2 | License | **PolyForm Noncommercial 1.0.0** (changed 13.12.2026, previously MIT): free use, changes and sharing for non-commercial purposes (private, research, teaching, non-profit); commercial use and resale are not permitted. Not an OSI open-source licence. Dependencies (PySide6 LGPL, NumPy/SciPy BSD) are compatible. | ✅ |
| A3 | File format | Stay with **NumPy `.npz` + `.json`** (no HDF5). Additions: versioned, typed metadata, crash-safe journal during a measurement (see D). | ✅ |
| A4 | GUI framework | **PySide6** (LGPL) for the GUI, **pyqtgraph** for live and interactive plots, **Matplotlib** for publication-ready export figures. | ✅ |
| A5 | Python / platforms | Python ≥ 3.11. Primary platform Windows; Linux and macOS should work without extra effort. CI tests Windows and Linux. | ✅ |
| A6 | Language | English for code, comments, GUI and documentation. German GUI translation optional later. | ✅ |
| A7 | Profile and settings format | Device profiles in **YAML**, validated against a versioned **JSON schema**. Program settings in **JSON**. | ✅ |
| A8 | Example data | No real measurements in the repository. Examples are generated synthetically by the simulator. | ✅ |
| A9 | Legacy viewers | Not included as reference. Their calculations match the previous `fbg_viewer`; missing convenience features are ported (see H). | ✅ |

## B. Settings and user interface

| No. | Topic | Decision | Status |
|---|---|---|---|
| B1 | Two settings levels | **Settings** (frequently used) and **Advanced settings** (rarely changed: instrument timing, transfer format, instrument units, tolerances, saving mode, log rotation), with "reset to defaults". | ✅ |
| B2 | "Don't show again" | Every informational dialog has a "Don't show again" checkbox and the hint "Can be re-enabled under Settings → Hints". A settings page lists all disabled hints. Safety prompts (e.g. closing during a measurement) cannot be disabled. | ✅ |
| B3 | Unit hint at start-up | At start-up a hint asks the user to check in which units the instruments expect and return values, with a button to the instrument settings and "Don't show again". | ✅ |
| B4 | Units per instrument | Instrument settings show the unit each instrument action expects and returns (editable). Internally everything is SI. Proposed: a "Check units" button that sets a value, reads it back and warns if the order of magnitude does not match. | ✅ (check button 🟡) |
| B5 | Transfer format | Selectable in advanced instrument settings where the profile offers alternatives (e.g. oscilloscope ASCII / signed / unsigned binary, 1 or 2 bytes, byte order). Default: the format that works today. | ✅ |
| B6 | Display vs. command | GUI text and instrument command are separate. Example: GUI shows "1 kHz", the OSA receives "1KHZ" (upper case required). Mapping lives in the profile. | ✅ |
| B7 | Delays | Per instrument in advanced settings: delay between commands, delay before read-back, settling time after a frequency change (default **0.2 s**). Overridable per profile action. All delays are stored in the metadata. | ✅ |
| B8 | Detachable panels | Every panel and tab can be undocked into its own window and docked back; layouts are saved, named layouts available. | ✅ |
| B9 | Performance mode | Reduces GUI load only (plot refresh rate, decimation, live analysis overlays, antialiasing). Measuring and saving are unchanged. | ✅ |
| B10 | Crash-safe saving | Separate setting "Crash-safe saving and resume", **on by default** (cost per sweep is negligible: ~25 kB spectrum, up to ~225 kB with scope). Can be disabled with a warning. | ✅ |
| B11 | Failed SCPI command | During a measurement: the measurement is **paused** and a dialog shows instrument, command and error with *Retry*, *Skip and continue*, *Test in SCPI console* (prefilled, measurement stays paused) and *Abort and save*. Option "don't ask again for this measurement". Outside measurements: notification bar with "Test in console". | ✅ |
| B12 | SCPI console | Choose instrument, send/query, see answer and errors, history, insert commands from the profile, read the error queue if the profile defines it. | ✅ |
| B13 | Excel export | Checkbox "Include metadata" (separate sheet) plus a sheet with the analysis parameters used. CSV stays available. | ✅ |
| B14 | Two CSV exports (requested 13.12.2026) | **Export raw data**: the measured curves of the selected sweeps (spectrum λ/dBm/mW, scope time/CH1–CH4), one block of columns per sweep, lossless numbers; metadata above the data, in a separate `…_metadata.csv` or none; scope traces in `…_scope.csv`. **Export results**: calculated values per sweep with the analysis parameters above the table. Default format for German Excel: **semicolon, decimal comma**, UTF-8 with BOM; decimal point selectable. Implemented in `io.export_csv`; also added to the old `fbg_viewer` ("Rohdaten CSV …" next to "Ergebnisse CSV …"). | ✅ |
| B15 | GUI shell (stage 5) | Main window with notification bar and tabs (Measurement, Analysis as placeholders for stages 6/7); dock panels Data, Instruments, SCPI console, Profile editor, Log; settings declared once in `core.settings` (two levels, JSON in the user config folder, `FRSUITE_CONFIG_DIR` overrides); hints through `gui_common.hints`; instrument connection and console commands in worker threads. | ✅ |
| B16 | Measurement GUI (stage 6, 14.12.2026) | Measurement tab = control bar (mode, start/pause/stop, progress, remaining time, demo banner) + live spectrum + key figure tiles. Side panels as docks: *Measurement settings* (frequency control + OSA/generator fields from the profile + manual setup values), *Measurement modes* (frequency scan, parameter scan, frequency hop), *Scope*. Instrument fields: **empty = keep** (nothing sent), like the parameter scan; values are range-checked against the profile; pulse width shown in ns. Settings are locked during a measurement; only the frequency may change in live mode (sent before the next sweep). Inputs are kept in `measure.json`. Shortcuts F5/F6/F7. | ✅ |
| B17 | Favourite frequencies (14.12.2026) | Name, frequency and optional keyboard shortcut; stored in `favorites.json` (config folder); offered in the frequency control, the frequency scan (start/stop) and the hop (A–F). Choosing one sends it to the generator. | ✅ |
| B18 | Live evaluation (14.12.2026) | Every sweep is evaluated with the analysis library (`analyze_spectrum`, default parameters, detection limit from the settings): peak, FWHM, ASE baseline drawn in the plot, tiles with trends. Total power always with Δλ/RBW (fix of F1). Setting "Live evaluation" (on by default); performance mode computes only the raw peak and total power and decimates the curves. | ✅ |
| B19 | Instrument commands from the GUI (14.12.2026) | Commands started by the GUI outside measurements (frequency, read/apply settings, scope snapshot, SCPI console) run one after another (`run_async(serial=True)`), never in parallel to each other. A measurement starts only after they finished. | ✅ |
| B20 | Analysis GUI (stage 7, 14.12.2026) | Analysis tab with six views: **View** (spectra of the selected sweeps in dBm or linear, peak marks, scope traces by channel role with optional current U/R, peak table, ◀ ▶ / PgUp PgDn through the sweeps), **Peak / line width** (one sweep in detail: baseline, baseline points, exclusion zone, width at the level, peak; results of all selected sweeps; "How was this calculated" = processing log), **Frequency scan** (peak scan over f_GF = f/n with automatic or manual harmonic, length map raw or dispersion-corrected, heatmap, gratings from nominal wavelengths and window, crosstalk table; click pins spectra, Ctrl+click sets L_ref, Shift+click hides a grating), **Trend / threshold** (any value over any value, second Y axis, one curve per file, fits: line with threshold ± error, through origin, power law, in an x range), **Hop / A-B comparison** (grouping by frequency or by position with swap, skip rounds, slider/◀ ▶/play, value per group over the rounds, settings that differ between the groups), **Compare files** (mean / first / every selected sweep per file, normalised and aligned, side-by-side table of results, setup and settings with "only differences"). Selection and opened files come from the *Data* panel (shared, E6); new panels *File browser* (measurement folder tree with preview from the metadata) and *Analysis parameters* (everything of E1-E12 plus lasing thresholds and harmonics, stored in `analysis.json`). Only the visible view is recalculated; results are cached per parameter set. Tables copy with Ctrl+C (full precision). | ✅ |
| B21 | Results export with parameters (14.12.2026) | *Export results* writes the table of the visible view as CSV (semicolon, decimal comma by default) or Excel (sheets Results, Parameters, optional Metadata); the analysis parameters, the view's own parameters (e.g. harmonic, gratings, fit results) and the files are always included (E11). Optional metadata of the sweeps (CSV: `…_metadata.csv`). Both CSV exports of the Data panel (B14: raw data, results) stay as they are and are also on the analysis toolbar. *Export figure* redraws the plots of the visible view with Matplotlib as PNG (300 dpi), PDF and/or SVG with a chosen width (A4). | ✅ |
| B22 | Tooltips in two levels (stage 8, 14.12.2026) | **Short tooltip** (one line, always) and **extended tooltip** (what the program does: commands sent to which instrument and in which order, formula, assumptions, limits). Extended tooltips are **on by default**, switchable under *Settings → Help* and *Help → Extended tooltips*; holding **Shift** shows the extended text once when they are off. All texts in one registry `gui_common/tooltip_texts.py` (≈ 180 entries, no Qt, ready for a later translation); widgets get them with `set_tip(widget, key)`, form labels with `label_tips`. An application event filter picks the level when the tooltip appears (no refresh needed). Profile-driven instrument fields add the profile's description, range, set command and read-back action at run time; the range is also shown in the empty field. A tooltip text the program sets later (e.g. why a control is disabled) is shown unchanged. A test fails if a key used in the code is missing or a text is empty. | ✅ |
| B23 | Help panel and guides (stage 8, 14.12.2026) | Dock panel *Help* shows the Markdown files of `docs/` (user guide, calculations, file format, metadata schema, device profiles, developer guide, architecture, decisions) - one source for GitHub and the program; the wheel includes them as `frsuite/docs`. Table of contents from the headings, search over all sections (every word must occur), links between documents open in the panel. **F1** = help for the visible tab or analysis view (`CONTEXT_HELP` in the main window, checked by a test). Help menu: help for this view, user guide, calculations, device profiles, developer guide, extended tooltips. New documents `docs/user_guide.md` and `docs/developer_guide.md`. | ✅ |
| B24 | Beta status and error reports (21.12.2026) | Functions tested only with simulated instruments carry a BETA badge (`core.project.BETA_FEATURES`; remove the entry after the test in the lab). Hint at the start; *Help → Report a problem* opens a prefilled GitHub issue; nothing is sent automatically. The address is defined once in `core.project`. | ✅ |

## C. Measurement

| No. | Topic | Decision | Status |
|---|---|---|---|
| C1 | Live mode coupling | Removed. Frequency scan and multi-frequency hop do not require live mode. | ✅ |
| C2 | Settling time | 0.2 s after a frequency change by default, configurable (B7). | ✅ |
| C3 | Parameter scan table | Empty cell for an **instrument parameter** = keep the value of the row above (no command sent). **Manual parameters** (power supply voltage): a value in the cell → prompt "Please set to X"; an empty cell → prompt "Has the voltage changed?" with *Yes* (enter the new value, which is stored) or *Keep previous*. Additional columns: OSA points, smoothing, **delay per row**, **note per row**. Not included: Vpp, offset, reference level. The column list stays extensible (all profile actions). | ✅ |
| C4 | Multi-frequency hop (formerly "TimeScan") | Up to **6 frequencies** (from favourites or typed in); the **sequence is a freely editable list** in which each frequency may appear any number of times (e.g. A → B → A → C). Repetitions or endless, delay between rounds, optional prompt after each round, live comparison of the latest spectra and live wavelength trend per frequency. Legacy "TimeScan" files are read as a 2-frequency hop. The analysis tab "A/B comparison" becomes "Hop comparison" with 2–6 groups assigned by frequency. | ✅ |
| C5 | Oscilloscope | **Read only**: time base, scales, trigger level and trigger offset are read and stored, never set. Optional advanced setting (off by default): "read all channels from the same acquisition" (pauses and restarts the acquisition, changes nothing else). **Revised 21.12.2026:** the scope can be controlled in the *Instrument control* panel (C11), but a measurement still only reads it; the panel is locked while one runs. | ✅ |
| C6 | Further instruments | Remote power supply, power meter, temperature sensor: not now; the instrument layer stays open for new roles. | ✅ |
| C7 | Generator after abort | Option "switch generator output off after abort/error", off by default. | ✅ |
| C8 | Scope channel roles | Each channel has a free name and a **role** (electrical pulse, optical pulse, trigger, other, unused). Calculations select signals by role, never by fixed channel number. Legacy files default to CH2 = electrical, CH3 = optical (changeable). | ✅ |
| C9 | Manual pulse data | Without a scope signal (or as override), optical pulse FWHM and pulse shape can be entered manually at measurement time and in the analysis; such values are always marked "manual". | ✅ |
| C10 | Hop letters and scope snapshot (14.12.2026) | Hop: frequencies are ticked from A downwards without gaps, so the letters in the GUI, the sequence and the file (`hop A` …) always agree. Scope snapshot: saved as a normal measurement with mode `scope_snapshot` (scope only, no spectrum); the old `data` key type is not written any more. | ✅ |
| C11 | Instrument control (21.12.2026) | One panel for OSA, oscilloscope and function generator outside measurements. Only changed fields are sent, each one on its own and with read-back; commands without read-back are checked with `*ESR?`. Tab of its own, not part of the measurement settings, so that a measurement never depends on it. | ✅ beta |
| C12 | Adaptive frequency scan (21.12.2026) | Coarse pass, then a fine pass in the windows at least 6 dB (adjustable) above the 25 % quantile of the peak levels. One file of mode `frequency_scan`, so every evaluation works unchanged. | ✅ beta |
| C13 | Sequences (21.12.2026) | Editable list of measurements, waiting times and settings with rounds; one normal file per measurement. Unattended: retry twice, skip, end after 5 failed steps or 2 failed measurements in a row; a failed settings block always ends the sequence. | ✅ beta |
| C14 | FBG search (23.12.2026) | Extension of C12: 1 to 6 fine passes, optionally with a pulse that gets shorter from pass to pass (geometric steps). Range = one round-trip frequency f₀, coarse step ≤ τ·f·f₀. Ends early when a shorter pulse no longer lases. One file; the note of every sweep names pass and pulse. | ✅ beta |
| C15 | RBW and points in the live view (23.12.2026) | *Auto* (read from the instrument) or *Manual*, each for itself, like in the analysis (E5). Display only; the file keeps the values read. | ✅ |
| C16 | Generator limits (23.12.2026) | Optional, empty by default. Frequency, duty cycle and mean current are hard limits, checked in `Instrument.run` for every action; the peak current is only computed and warned about. A limit that cannot be checked refuses the command. Raw console commands are sent unchecked, then read back with a warning: they cannot be interpreted reliably for any instrument. | ✅ |
| C17 | Burst mode (23.12.2026) | Optional settings of the generator, sent like all others. Limits are calculated without the pauses. Never tested on an instrument: marked SUPER BETA. | ✅ super beta |
| C18 | New instrument with an AI (23.12.2026) | The program writes the request and checks the answer; it has no connection to an AI. The answer is data only: no YAML tags or aliases, restricted placeholders, all commands shown. The test reads and re-sends present values after a confirmation and never switches the output. | ✅ beta |
| C19 | Other instruments (23.12.2026) | Instruments the program was not used with are marked BETA with a request for feedback. The list in `docs/instruments.md` is a research result, not a list of supported instruments. | ✅ |

## D. Saving and file format

| No. | Topic | Decision | Status |
|---|---|---|---|
| D1 | File format v2 | `.npz` with `spectra`, `scope` (optional), `metadata` (JSON text) + `.json` sidecar. Metadata follow a versioned schema (`schema_version: 2`) with typed values, units and status per value, one structure for measurement and sweeps. All important missing information is added (OSA smoothing, generator Vpp/offset, scope time base/scales/trigger offset, `*IDN?`, profile, channel roles, delays, start/end per sweep, status, software version, measurement plan). Field list defined in stage 1 in `docs/metadata_schema.md`. **No `peaks` array any more** (duplicate information; raw peak per sweep is in the sweep results; legacy files with `peaks` stay readable). | ✅ |
| D2 | Journal | During a measurement a folder `<name>.partial/` holds one `.npz` + `.json` per sweep and an event file; merged atomically into the final file at the end. | ✅ |
| D3 | Abort / error / crash | Abort: ask whether to save → `status: aborted` with reason, time, number of sweeps. Error: saved automatically with `status: failed`. Crash: recovery offered at next start, resume from the next open step. | ✅ |
| D4 | Legacy files | All previous formats stay readable (npz v1, `.npy` of the first version, JSON fallback); "TimeScan" is recognised as a mode name. | ✅ |
| D5 | Location and names | Freely selectable base folder; structure `<base>/YYYYMMDD/<mode>/NNNN_<mode>_HHMMSS`; files are never overwritten; demo files prefixed `DEMO_`. | ✅ |
| D7 | Robust reading of old files (13.12.2026) | Older layouts are read instead of rejected: single sweep without sweep axis, spectra with only λ and dBm (mW computed), scope with fewer channels (NaN), `scope=None`, sweeps of different length (object arrays, read with a restricted unpickler that accepts only arrays and plain values, padded with NaN), unnamed arrays (`data` from scope snapshots, `arr_0`), metadata stored as a pickled dict, settings stored once at the top for all sweeps, missing frequency taken from the `peaks` array (marked `derived`). A damaged file gives a clear message. Every adaptation is listed in the load notes. | ✅ |
| D6 | Notes | Optional note dialog before saving (can be disabled), free fields/tags, editable later without touching the measured data (`annotations`). Implemented in stage 6: the engine asks `interaction.edit_notes` before the final file is written (journal header updated too); dialog with notes, keywords and "Don't ask before saving" (setting *Ask for a note before saving*). **Editing later (stage 7):** *Notes …* in the analysis edits the note, keywords, a note per sweep and dated comments; they are stored in `<name>.notes.json` next to the measurement (`io.notes`), works for every format including old files, the measurement file is never rewritten. `open_measurement` applies the notes file automatically (load note "Notes edited later"); the original note stays in the measurement file. | ✅ |

## E. Analysis

| No. | Topic | Decision | Status |
|---|---|---|---|
| E1 | Line width methods | Level 50 % (= −3 dB), −10 dB, 1/e², or custom (% or dB); from data points (linear interpolation) or from a fit (Gaussian, Lorentzian, sech²); the method is always reported. | ✅ |
| E2 | Baseline and exclusion zone | None, edges, local; polynomial order 0–2. Exclusion zone around the peak as multiple of the estimated width, as fixed width in nm, or drawn with the mouse; fit zone likewise; both shown in the plot. Stage 7: "Draw exclusion zone" in *Peak / line width* shows a movable zone; "Use this exclusion zone" applies it to all sweeps, "Clear" in the parameters returns to automatic. | ✅ |
| E3 | Pulse shape for peak power | Rectangle, Gaussian, sech², plus **measured pulse shape** (effective duration τ_eff = ∫P(t)dt / P_max from the optical scope signal). | ✅ (measured shape 🟡) |
| E4 | P_FWHM vs. line power | Both offered: power inside the FWHM window and total line power minus ASE baseline; energy and peak power for both, clearly named. | ✅ |
| E5 | Transparent RBW correction | Point spacing, RBW, factor Δλ/RBW, formula and whether applied are always shown; warning if RBW > spacing and correction is off or RBW is missing; uniform configurable threshold; optional RBW deconvolution or "resolution-limited" flag for line widths. | ✅ |
| E6 | Loading data | Each analysis tab has its own load button and accepts drag & drop; loaded files are shared by all tabs. | ✅ |
| E7 | Resonator type | Linear (round trip), ring, single pass: L = c₀ / (k · n_g · f), k = 2 (linear) or 1 (ring, single pass); applies to dispersion correction and length mapping. | ✅ |
| E8 | n_g reference wavelength | n_g configurable (default 1.468); separate field "reference wavelength for n_g" (default 1550 nm) for dispersion correction, independent of the OSA centre wavelength. | ✅ |
| E9 | Pulse current | No hard-coded circuit model. Voltage-to-current conversion via a configurable resistor (default 22 Ω) as optional display with a note that the voltage drop across the load is not subtracted. No calibration table. The legacy factor is never used. | ✅ |
| E10 | OSA lower limit | −120 dBm is the lower limit of the MS9740A (confirmed). Values at the limit are flagged "below detection limit" and excluded from baseline, SNR and fits. The limit is defined in the device profile and can be overridden in the analysis. | ✅ |
| E12 | Pulse FWHM reference level | **Selectable by the user:** half level between maximum and **minimum** of the trace (default, identical to the previous viewer) or between maximum and **baseline** (median outside the pulse, less sensitive to noise and undershoot). The choice is part of the analysis settings, shown with the result and stored in the processing log. | ✅ |
| E11 | Processing log | Every result has a "how was this calculated" record (method, parameters, intermediate values), included in exports. **Stage 8:** button *How was this calculated? …* in the analysis tool bar (and menu): first the calculation of the visible view (method, formula and parameters of the view, e.g. fits, length mapping, grouping), then for a chosen sweep every step from the spectrum to the peak power (peak, baseline/width/power, lasing classification, pulses, current, harmonic and length, energy and peak power with the source of τ) with method, formula, parameters, intermediate values, warnings and a link to the chapter of `calculations.md`; *Copy as text*. Built by `apps/analyze/explain.py` (no Qt); the tab in *Peak / line width* uses the same explanation. | ✅ |
| E13 | Analysis by kind of measurement (26.12.2026) | Tabs **FreqScan**, **ParamScan** with the single spectra (tiles, for looking and comparing, no ratings), **Compare** (plot builder, scan values, trend, files) and **Tools** (single evaluations). The former views *Frequency scan* and *FreqScan view* are one view. The tiles of a parameter scan follow from the setting that varies in the file, not from the mode. The **plot builder** stores settings, never data. | ✅ |
| E14 | Panels per tab (26.12.2026) | Every main tab has its own set of panels (`tab_panels.json`), so nothing takes space where it is not needed. Connecting and operating the instruments is one window opened by a button, no tab (revises C11). | ✅ |
| E15 | Explanation of every plot (26.12.2026) | `docs/plots.md` has one section per plot: content, calculation or fit, limits. The "?" of a plot opens it in the help panel; *How was this calculated?* links the plots of the view. A test checks that every plot has a section and every section a plot. | ✅ |
| E16 | Fewer plots at once, sweeps to compare (26.12.2026) | *FreqScan* and *ParamScan* show four plots, the rest are tabs behind them. Strongest peak and peak level lie above each other with aligned axes. Play bar in both views. New view *Compare sweeps* (list with ticks), filled by right click in the *Data* panel or on a plot. Markers of the setup are off until ticked. | ✅ |
| E17 | Temperature / strain switched off (26.12.2026) | The view and its page in the reports are not shown for now (`SHOW_SENSORS` in `apps.analyze.sensor`). Code, tests and stored calibrations stay; `docs/parked/temperature_strain.md` says how to bring it back. | ✅ |
| E18 | Analysis stored beside the measurement (26.12.2026) | Marked ranges (good, ghost peak, anomaly, other) and, on request, the settings of the *FreqScan* view lie in `<name>.analysis.json`; the measurement file is never changed. Saved settings are only used for that measurement, saved analysis parameters are never applied without being asked. An unreadable file is not overwritten. Options stand above the plot they concern. One spectrum heatmap for time offset and fiber length. Markers can be set with the middle mouse button and can depend on each other. | ✅ |
| E19 | Kind of a parameter scan (26.12.2026) | The kind (threshold, pulse length, harmonics, OSA resolution, other) follows from the first varied setting. No question when a file is opened: a message names the result, the user can change it above the overview, and only a changed kind is stored. The kind only chooses tiles and options, never values. The automatic threshold is shown as a proposal with movable limits. | ✅ |
| E20 | Mark area, tiles as windows, crosstalk off (26.12.2026) | Ranges and markers are set in one tile, *Mark area*, whose background repeats another plot; the other plots only show them, so nothing is marked by accident. Tiles have a frame and a coloured title with a button for an own window; the same title brings the tile back to its stack, also after a restart. Own windows open when their view is shown first. The crosstalk table is not shown for now (`SHOW_CROSSTALK`, `docs/parked/crosstalk.md`): its numbers need a better explanation. | ✅ |
| E21 | Own categories and distances in the mark area (26.12.2026) | Categories of ranges (name, colour, order) belong to the program (`range_kinds.json` in the configuration folder), not to a measurement. Each range also stores the name of its category, so that it stays readable elsewhere. Distances are measured between two free lines or two marked ranges and are not stored. | ✅ |
| E22 | Tiles in four fixed places (26.12.2026) | *FreqScan* and *ParamScan* no longer use nested Qt docks: they can be dropped nearly everywhere, cannot move one tab of a stack and behave differently per platform. Own widget `gui_common/tile_area.py`: four places, title = all tabs, tab = one tile, drop areas only while dragging, elsewhere an own window. Nothing changes its parent before the mouse button is released. The panels of the main window stay docks. | ✅ |

## F. Demo mode

| No. | Decision | Status |
|---|---|---|
| F1 | The old debug mode is removed; demo mode and the error log replace it. | ✅ |
| F2 | Demo mode level 1 in stage 3 (simulation on SCPI level), clearly marked; demo files flagged. Level 2 (several gratings, lasing threshold, fault injection) optional. | ✅ |

## G. Known defects of the previous programs

All defects found in the review of `AIO_Control_Clean` and `fbg_viewer` (calculation errors, data
loss on stop/error, GUI threading, parameter scan, metadata) are fixed in the new implementation.
Calculation defects that may have affected earlier results are documented with their impact in
`docs/calculations.md` before they are fixed. Most important:

- The live "total power" summed all points without the factor Δλ/RBW (too high by RBW/Δλ).
- Group index 1.462 (measurement program) vs. 1.468 (viewer): lengths differ by about 0.4 %.
- Stopping a frequency or parameter scan discarded all data.
- Frequency lists built by adding floats (e.g. `4000.990000000031`).

## H. Features ported from the legacy viewers

| From | Feature |
|---|---|
| FWHM_standalone | Peak power and energy from total power including ASE; dBm columns; hypothetical calculation from a manually entered average power; photodiode noise floor; threshold line in driver plot; scope time window; copy table rows/columns to clipboard; any column vs. any column plot with scale factor and adjusted unit, custom axis labels |
| FS_viewer | Top axis in the spectrum labelled with grating wavelengths and "CWL"; crosshair in the length map |
| plot_viewer | Free plotting of any data column; style per curve; title, labels and font sizes; multi-peak finder in a spectrum; animation over all sweeps of a file (GIF/MP4) |

## I. Open points

| No. | Question | Status |
|---|---|---|
| I1 | GitHub account/organisation for the repository (needed in stage 9). | ❓ |

### Backlog (noted, not yet scheduled)

| No. | Feature | Status |
|---|---|---|
| L2 | Ported features still missing after stage 7 (see H): animation over all sweeps / rounds as GIF/MP4, free plotting with style per curve and font sizes, any-column plot with scale factor, multi-peak finder view, top axis with grating names in the spectrum, hypothetical calculation from a manually entered average power, photodiode noise floor. | 📝 later |
| L1 | **Distance readout in the plots** (requested 07.12.2026, approved 14.12.2026, built 14.12.2026): `apps/analyze/length_cursor.py` (`LengthCursor`). In the frequency scan (peak scan over f_GF, length map, heatmap) and in Trend / threshold when X is f0 or the fiber length: a dashed line follows the mouse and shows f and L = c₀/(k·n_g·f_GF) with n_g and resonator type from the analysis parameters. Checkbox *Markers A/B (ΔL)* shows two movable markers with L_A, L_B, ΔL = L_B − L_A and the distance of each marker to every detected grating (uses the dispersion-corrected length L_DS in the length map and heatmap when that option is on). Marker values and ΔL go into the results export as parameters. No crosshair code from the old viewers was reused: pyqtgraph InfiniteLine is enough. | ✅ |

## J. Roadmap

| Stage | Content |
|---|---|
| 0 | Repository skeleton, tooling, CI, design documents ✅ |
| 1 | `core` + `io`: units, metadata schema v2, file format v2, journal, legacy readers ✅ |
| 2a-1 | processing log, detection limit, peak (raw, Gaussian, centroid) ✅ |
| 2a-2 ✅ | line width (levels, baseline, exclusion zone, RBW handling), power and pulse energy, peak power with pulse shapes, scope pulse width; known-result tests; `docs/calculations.md` part 1 |
| 2b ✅ | `analysis` part 2 (evaluations): resonator (harmonics, f ↔ L, resonator type, dispersion), frequency scan (grating detection, length map, heatmap data, crosstalk), multi-frequency hop grouping, trend fits, lasing classification, multi-peak finder; tests; `docs/calculations.md` part 2 |
| 3 ✅ | `instruments`: profile schema and validation, VISA and simulated transports, shipped profiles, demo mode level 1, SCPI console (CLI), `docs/device_profiles.md` |
| 4 ✅ | `acquisition`: engine, measurement plans, journal saving, recovery, resume, safety features |
| 5 ✅ | GUI shell: theme, docking, settings, hints, notifications, logs, instrument manager, profile editor, SCPI console; data panel with raw data and results CSV export |
| 6 ✅ | Measurement GUI: control bar, live spectrum with evaluation overlays, tiles, frequency control with favourites, frequency scan / parameter scan / hop areas, scope view with snapshot, dialogs (manual values, B11 error dialog, notes), resume of interrupted measurements |
| 7 ✅ | Analysis GUI: views View, Peak / line width, Frequency scan, Trend / threshold, Hop / A-B comparison, Compare files; file browser; analysis parameters panel; results export (CSV/Excel) with parameters, raw data export, figure export (PNG/PDF/SVG); notes editable afterwards (`.notes.json`) |
| 8 ✅ | Tooltips (two levels, B22), help panel with search and F1 (B23), "How was this calculated?" (E11), user and developer guides |
| 9 | Release: README with screenshots, synthetic examples, Windows build, first release |
