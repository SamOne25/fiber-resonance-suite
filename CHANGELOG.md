# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- The button *Data* looked pressed after the start although the panel had been closed; one click now opens
  the panel and the file browser again. Pressed buttons can be seen in the dark theme.
- *Frequency table ...* in *FreqScan* failed instead of asking for a file.
- A tiny frequency step froze the program while the number of sweeps was counted.
- An unknown unit of the fiber length made *Whole period* and the frequency scan fail.
- Tiles: rows of tabs of an earlier arrangement could stay over the plots after *Reset layout*.
- Dark theme: the plots kept the colours of the light theme.
- The figure export failed for plots with one fill colour per point.
- The line that shows the width in the live spectrum lay too low by the ASE baseline.
- The tile views were slow: every mouse move measured the info line anew and laid out the whole
  view again (*FreqScan* took about a second per move). Curves are now moved instead of rebuilt.
- Grating bands were not found in scans whose sweeps have different spans.
- Heat maps of the spectra (FreqScan view, Frequency scan) skipped wavelengths in a small window,
  so narrow peaks could disappear; every pixel now shows the highest level of its points.
- Frequency scan: the spectrum below the plots stayed empty until a point was clicked; it now
  shows the sweep nearest to the mouse, first the strongest one. The points are connected.
- FreqScan view: the peak level curves were torn apart where a band had no measured level; a thin
  pale line now bridges these sweeps.
- FreqScan view: the heat map changed while the mouse moved over the plots. The info line below
  changed its number of lines and resized the plots; its height is now constant.
- The wavelength axis was wrong for an OSA that answers in another unit than nm; the unit of the
  profile is now used.
- The window hardly reacted when sweeps arrived faster than they could be drawn.
- Removing files from the *Data* panel while they were selected failed with
  *IndexError: list index out of range*.
- FreqScan view: the driver pulse (CH2) was rescaled per sweep to the photodiode range and
  seemed to grow with the photodiode pulse; it now uses one fixed scale for all sweeps.
- Resuming a measurement whose settings contain a unit (e.g. pulse width in ns) failed.
- The program could hang if Python cleaned up a closed window in a measurement thread; this now
  happens only in the GUI thread.
- Outside measurements some failures were silent or only visible in a panel: failed
  connections, values that cannot be read and all but the first rejected field of *Apply now*
  are now reported in the notification bar, commands with the button *Test in console*.

- Crosstalk: an upper limit was up to 40 dB too low if the OSA returned no level there; it is now the
  measured background.

### Changed
- *FreqScan*: ranges and markers are set in the new tile **Mark area** (plot behind them can be chosen, lists of ranges
  and markers); the other plots only show them. The tile *Ranges* is part of it.
- Tiles have a frame and a coloured title and lie in four fixed places. Dragging the title moves everything
  in a place with its tabs, dragging a tab only this tile; drop areas appear while dragging, and anywhere
  else it becomes an own window. *Back to its place* puts it back.
- The crosstalk table is switched off for now.
- *FreqScan*: options stand above the plot they concern. *Length and crosstalk* is no longer a box to tick: length
  map and crosstalk are tabs with a short explanation. The two spectrum heatmaps are one with a choice of the x axis
  (time offset or fiber length); the generator frequency can be the x axis of all scan plots.
- The view *Temperature / strain* is switched off for now, also in the reports; stored calibrations are
  kept.
- *FreqScan* and *ParamScan* show four plots at once, the others are tabs behind them. *Peak level* lies
  exactly below *Strongest peak over frequency*, the overview of all measurements is smaller.
- The lines of the grating bands in the spectra are faint; the markers of the setup are only drawn if
  *Markers* is ticked.
- *Data* panel: only names and number of sweeps, export and close by right click; the button *Data*
  in the analysis hides it.
- **Analysis rearranged**: tabs *FreqScan*, *ParamScan*, *Compare* and *Tools*.
  *Frequency scan* and *FreqScan view* are one view now: *FreqScan*, with fiber length, gratings
  and crosstalk under *Length and crosstalk*.
- **Less around the tabs**: every tab has its own panels, so the measurement settings are only
  visible in *Measurement*. *Instrument control* is no longer a tab; the button *Instruments* in the
  corner opens one window to connect and operate them. The first start uses the new arrangement.
- New name **Fiber Resonance Suite** (previously FBG Suite), command and package `frsuite`.
  Measurement files, notes, sequences and device profiles of the old name are still read;
  its settings are copied at the first start.
- The start dialog no longer offers the legacy mode; `frsuite --legacy` still starts it.
- Licence changed from MIT to **PolyForm Noncommercial 1.0.0** (no commercial use or resale).
- Old files are read much more tolerantly (decision D7): 2-D and 2-column spectra, scope traces
  with fewer channels or saved as `None`, sweeps of different length, unnamed arrays (`data`,
  `arr_0`), pickled metadata (restricted unpickler, no code execution), settings stored once
  for all sweeps, frequency from the `peaks` array; damaged files give a clear message.

### Added
- *Mark area*: **own categories** with name and colour, chosen with buttons or the keys 1 to 9; **Distance** between two
  lines or two marked ranges in Hz, ns and m.
- *ParamScan*: the **kind of scan** (threshold, pulse length, harmonics, OSA resolution) is detected and shows the
  suitable plots first; it can be changed above the overview. Threshold measurements get a proposal for the
  threshold with movable limits. New: *Line width* with the RBW, photodiode pulses of all sweeps.
- *FreqScan*: **mark ranges** of a scan (good, ghost peak, anomaly, other) with a list and notes; *Save analysis* stores
  the settings of the view with the measurement (`<name>.analysis.json`, raw data untouched).
- *FreqScan*: markers can be set with the mouse and can depend on each other
  (`half reflector = 1/2 * reflector`).
- *FreqScan*: peak wavelength as **CWL** (middle of the line at −3 dB), zoom to one grating, measured
  wavelengths and RBW as an overlay with the number of jumps within the resolution; mean pulse
  of all sweeps in *Sweep photodiode*.
- **Compare sweeps**: a list of sweeps with ticks, drawn over each other or one after the other; filled
  with a right click on sweeps in the *Data* panel or on a plot (*Compare all sweeps*).
- **Play** runs through the sweeps of a frequency or parameter scan.
- **Plots explained**: the **?** in every plot opens its explanation (what is drawn, how it is
  calculated or fitted, limits), see `docs/plots.md`.
- **ParamScan** (analysis), also for single spectra: one measurement as tiles over the setting that was
  varied, with an overview of all opened measurements and a second one to compare.
- **Plot builder**: sweeps of any measurements in one plot with ranges, title, axis names, legend,
  offset and normalisation; reads position, height and width of the curves; plots can be stored.
- **Scan values**: frequencies, fiber lengths, wavelengths and levels of all scans in one table with
  the differences to a reference.
- FreqScan view: every plot is a panel that can be moved, stacked as a tab or undocked into its own
  window; the arrangement is kept.
- **Generator limits** (all optional, empty by default): maximum frequency, duty cycle and mean
  current are checked before every command; the peak current computed from supply voltage and
  resistance gives a warning.
- **New instrument (AI)** (beta): assistant that writes the request for an AI, checks the answer,
  shows every command, tests the profile with the instrument and adds it to the setup.
- Own device profiles can be chosen in the instrument list.
- **Burst mode** of the generator (super beta: never tested on an instrument), off by default.
- Instruments the program was not used with so far are marked BETA, with a prefilled feedback
  text; list of common instruments in `docs/instruments.md`.
- Profiles: `channel_format` for instruments with other channel names; placeholders in commands are
  checked.
- **Guided tour** through the window at the first start, with *Skip* and *Do not show again at the
  start*; the button *Tour* and *Help → Guided tour* open it again (`gui_common.tour`,
  `apps.suite.tour_pages`).
- Optional button that opens a separate pulse simulation in a process of its own
  (`gui_common.simulation_starter`); hidden unless its folder is set in the settings.
- **FBG search** in the adaptive scan (beta): several passes with a shorter pulse each, *Whole
  period* from the fiber length, check of the coarse step, list of the peaks found with *Go to*.
- Live spectrum: RBW and points for Δλ/RBW each *Auto* (read from the OSA) or *Manual*; the header
  of the FreqScan view uses the manual values of the analysis parameters too.
- **Instrument control** (tab, beta): OSA, oscilloscope and function generator in one panel; new
  scope actions for time base, trigger, acquisition and channels (profile version 1.1.0).
  Measurements still only read the scope (decision C5, revised).
- **Adaptive frequency scan** (beta): coarse pass over the range, fine pass only in the windows
  in which the laser lases (`acquisition.plan.AdaptiveScanPlan`).
- **Sequences** (beta): measurements, waiting times and settings as an editable list with rounds
  and an unattended mode (`acquisition.sequence`).
- Commands an instrument silently ignores are detected (`*ESR?`, optional profile action
  `read_event_status`), and the message contains what the instrument itself reports.
- BETA badges for functions not yet tested with real instruments, a hint at the start and
  *Help → Report a problem*, which opens a prefilled GitHub issue (`core.project`).
- **Reports for a folder** (*Analysis → Reports for a folder*): PDF report per measurement plus the
  tables `summary`, `all_sweeps` and `gratings` as CSV or Excel, for a folder or the opened files
  (`apps.analyze.batch`, `apps.analyze.report`).
- **FBG finder** (analysis view): finds all gratings in reflection or transmission with wavelength,
  level, width and, for frequency scans, their position (`analysis.fbg_finder`).
- RBW and sampling points for Δλ/RBW: each *Auto* (from the file) or *Manual*.
- FreqScan view: freely defined markers (points of interest, `name = ±value ns|m`) replace the
  fixed guide lines; empty by default.
- FreqScan view: selectable colour maps for the spectrum and photodiode heat maps.
- FreqScan view: setup parameters with preset *Generic* (gratings found automatically,
  harmonic from the fiber length), all editable and storable as *My setup*.
- Start dialog for `frsuite` without an application: measure, analyse or both, demo and
  legacy mode; *Don't ask again* stored as *Settings → At start*. `measure`/`analyze` from the
  command line now show only their part.
- Start modes: normal (`frsuite`, only files of the current format), `--demo` (simulated
  instruments) and `--legacy` (old AIO Control files with all corrections); can be combined.
- **Overview tab** (start tab of `frsuite`): tiles for OSA spectrum, oscilloscope, function
  generator (readback, ±, Read) and key figures with the connection state of all instruments;
  *Live (all instruments)* starts the live mode so all tiles update together.
- **FreqScan view** (analysis): one frequency scan over the time offset per round trip Δt
  (or ΔL) with grating bands, lasing threshold, reference band, harmonic N/f0,
  six switchable plots (spectrum heatmap, peak wavelength / Δλ, peak level with threshold,
  photodiode heatmap / deviation from the median pulse, sweep spectrum, sweep photodiode and
  driver), sweep selection with the mouse, lasing window map of all scans, frequency table for
  files without frequencies (`analysis.freqscan_dt`).
- Decision L1: fiber length cursor in the frequency scan and trend plots (L under the mouse),
  markers A/B with ΔL and the distance to each grating; marker values go into the results export.
- Stage 7: analysis GUI (Analysis tab; menu *Analysis*; `frsuite analyze` opens it first).
  - Views: View (spectra, peak marks, scope traces, peak table), Peak / line width (detail
    plot with baseline, exclusion zone drawn with the mouse, width, processing log; results of
    all selected sweeps), Frequency scan (peak scan, length map, heatmap, gratings, crosstalk,
    pinned spectra, reference point), Trend / threshold (any value over any value, threshold
    fit with error, second Y axis), Hop / A-B comparison (grouping by frequency or position,
    rounds with slider and play), Compare files (overlay and side-by-side table).
  - Panels *File browser* (measurement folder with preview) and *Analysis parameters* (stored
    in `analysis.json`).
  - Export results of the visible view as CSV or Excel with all analysis parameters; export
    figures as PNG/PDF/SVG (Matplotlib); raw data export as before; Ctrl+C copies tables.
  - Notes, keywords, sweep notes and comments editable afterwards; stored in
    `<name>.notes.json` next to the measurement (`frsuite.io.notes`), data untouched.
- Stage 6: measurement GUI (Measurement tab; menu *Measurement*, F5 start, F6 pause, F7 stop).
  - Control bar: mode, start/pause/stop, state, progress, elapsed/remaining time, demo banner.
  - Live spectrum (dBm or linear with automatic unit, hold Y range, reference curve) with live
    evaluation overlays (peak, line width, ASE baseline); total power corrected with Δλ/RBW.
  - Key figure tiles with trends: peak wavelength, peak power (with maximum), line width,
    total power, SNR, frequency.
  - Panel *Measurement settings*: generator frequency (step size, ±, mouse wheel, favourites
    with names and keyboard shortcuts, `favorites.json`), OSA and generator fields built from
    the profile (empty = keep, range check, pulse width in ns), manual setup values.
  - Panel *Measurement modes*: frequency scan (preview, live peak plot over frequency /
    wavelength / length, table), parameter scan editor (any profile action or manual column,
    fill ranges or lists, all combinations, move/duplicate rows, save/load table, range check,
    preview) and frequency hop (up to 6 frequencies, free sequence, endless, delay, ask after
    round, latest spectrum per frequency, wavelength trend per frequency).
  - Panel *Scope*: channel names, roles and recording, live view, snapshot saved as a normal
    measurement (mode scope snapshot).
  - Dialogs for manual parameters, failed commands (retry, skip, skip always, test in SCPI
    console, abort and save), continue after round, save after stop; note dialog before saving
    (can be disabled).
  - Interrupted measurements: resume or save as is (from the notification or the menu).
  - Live mode accepts frequency changes while running (`LivePlan.update`).
  - Inputs of the measurement panels are kept in `measure.json`.
- Stage 5: GUI shell (`frsuite` / `frsuite suite --demo` starts it).
  - Main window with notification bar, detachable panels (Data, Instruments, SCPI console,
    Profile editor, Log), saved and named layouts, light/dark theme, performance mode switch.
  - Settings in two levels built from one declaration (`core.settings`), hints page, reset to
    defaults, warning when crash-safe saving is switched off.
  - Hints with "Don't show again", start-up hint about instrument units, notification about
    interrupted measurements.
  - Instrument manager (profile, address, demo per role; connect in a worker thread; units of
    every profile action), SCPI console with history, profile actions and error queue,
    profile editor with validation and coverage report.
  - Rotating log file and live log panel with level filter.
- CSV export (`io.export_csv`, decision B14): raw data (curves, metadata above/separate/none,
  scope in its own file) and results; semicolon and decimal comma by default, lossless numbers.
- Stage 4: measurement engine (`frsuite.acquisition`).
  - Plans: live, single sweep, frequency scan (exact frequency grid, no rounding drift),
    parameter scan (empty instrument cell = keep, empty manual cell = "has it changed?",
    delay and note per row), multi-frequency hop (up to 6 frequencies, free sequence,
    rounds or endless, question after each round). Plans are stored in the metadata.
  - Engine in a worker thread: pause/resume/stop between sweeps, interruptible waiting
    times, settling time after frequency changes, read-back settings per sweep, raw peak per
    sweep, events for the GUI.
  - Error handling: retry, skip, skip always, or abort and save; unexpected errors are saved as
    `failed`; safe state and optional generator output off after an abort.
  - Crash-safe saving through the journal (or in memory when switched off), recovery of
    interrupted measurements and resuming them where they stopped.
  - Demo instruments set (`demo_instruments`) with manual supply voltage driving the simulation.
- Pulse FWHM reference level selectable ("min" default, "baseline"); decision E12.
- Stage 3: instrument layer.
  - Device profiles (YAML) with a versioned JSON schema (`frsuite.device-profile` v1),
    readable error messages, cross-checks and a role coverage report; roles osa, generator,
    scope, manual.
  - Shipped profiles: Anritsu MS9740A, Keysight 33500B (pulse width now in seconds),
    Tektronix DPO7354 (read only, transfer formats RP2/RI2/ASCII), manual power supply.
  - `Instrument`: unit conversion, display value → command mapping (e.g. 1 kHz → `1KHZ`),
    range checks, read-back verification with tolerance and a unit-factor hint, values as
    `Quantity` with status (`not_supported`, `read_failed`), event log callback.
  - Transports: VISA (PyVISA), simulated, none (manual instruments).
  - Demo mode level 1: simulated OSA, generator and scope sharing one physical model
    (gratings, resonance, lasing threshold, detection limit), fault injection for tests.
  - Procedures: OSA sweep, scope read-out with scaling and optional single acquisition,
    settings with "empty = keep previous value".
  - Command line: `frsuite profile list|check`, `frsuite console` (SCPI console).
  - `docs/device_profiles.md` with template and a prompt for generating profiles with an AI.
- Stage 2a part 2 and 2b: complete analysis library.
  - `analysis.lineshape` (Gaussian/Lorentzian/sech², widths at any level, shape fits),
    `analysis.spectrum` (ASE baseline with exclusion zones, line width, RBW handling,
    oversampling correction, powers), `analysis.pulse` (pulse FWHM, baseline, τ_eff, delay,
    energy, peak power incl. measured shape), Lorentzian peak method.
  - `analysis.resonator` (resonator types, n_g, harmonics, dispersion), `analysis.freqscan`
    (peak scan, gratings, length map, heatmap, crosstalk), `analysis.classify` (lasing,
    multi-peak finder), `analysis.series` (hop grouping, trend/threshold fits).
  - Verified against the previous viewer; `docs/calculations.md` complete.
- Stage 2a part 1: `frsuite.analysis.protocol` (processing log) and `frsuite.analysis.peak`
  (detection limit, noise floor from valid points, raw maximum, Gaussian fit, centroid, fallback);
  `docs/calculations.md` sections 1-2. **Change:** noise floor and SNR ignore points at the OSA
  detection limit.
- Stage 1: data model and file IO.
  - `frsuite.core.units`: unit conversion (incl. dBm ↔ mW) and parsing of numbers with units.
  - `frsuite.core.model`: typed metadata schema version 2 (values with unit, source and status;
    separate measurement and sweep records; instruments, scope channel roles, annotations).
  - `frsuite.io`: file format v2 (`.npz` + `.json`, atomic writing, never overwrites), lazy
    loading, crash-safe journal with recovery and resume, readers for legacy `.npz` (AIO Control)
    and `.npy` (first version) files.
  - Documentation: `docs/metadata_schema.md`, `docs/file_format.md`.
  - The `peaks` array is no longer written (duplicate information); the raw peak per sweep is
    stored in the sweep results. Legacy files with `peaks` remain readable.
- Stage 0: repository skeleton, package layout with enforced layers, command line entry point,
  tests, linting, type checking and GitHub Actions workflow.
- Design documents: `docs/decisions.md`, `docs/architecture.md`.
