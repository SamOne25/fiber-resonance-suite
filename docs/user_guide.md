# User guide

This guide explains how to measure and analyse with Fiber Resonance Suite. It is also shown inside the
program: **Help → User guide**, or **F1** for the part that belongs to the visible tab or view.
Every plot is explained in [Plots explained](plots.md), every formula in
[Calculations](calculations.md).

## Getting started

### Installing

Fiber Resonance Suite needs Python 3.11 or newer. In a terminal:

```
python -m pip install "fiber-resonance-suite[all]"
```

For a development copy see the [developer guide](developer_guide.md). Real instruments also
need a VISA library (NI-VISA or Keysight VISA); without one, choose *pyvisa-py* under
*Settings → Advanced settings → Instruments*.

### Starting

| Command | Opens |
|---|---|
| `frsuite` | the start dialog (measure, analyse or both) |
| `frsuite suite` | measurement and analysis in one window |
| `frsuite measure` | only the measurement (overview and measurement tabs) |
| `frsuite analyze file1.npz file2.npz` | only the analysis, with the files opened |
| `frsuite --demo` | all instruments simulated (demo mode), no hardware needed |
| `frsuite --legacy` | old measurement files (AIO Control `.npz`/`.npy`) can be opened, with all corrections for their known defects |

In **demo mode** the instruments are simulated on the SCPI level: everything works as with the
real instruments, the window title and a yellow banner say *demo mode*, and saved files get
the prefix `DEMO_`. It is the safest way to try the program.

`frsuite` without an application shows a **start dialog**: *Measure* (overview and measurement
tabs only), *Analyse* (analysis tab only) or *Both*, with the box *Demo mode*. The legacy mode
is only available on the command line. The dialog shows the matching command line. *Don't ask again* saves the choice; change it
under *Settings → At start*. `frsuite measure` / `frsuite analyze` start directly without the
dialog and also show only their part.

There are three ways to start, and `--demo` and `--legacy` can be combined:

- **Normal** (`frsuite`): only files of the current format (written by Fiber Resonance Suite) are opened;
  an old file gives the message *old file format; start Fiber Resonance Suite with --legacy*.
- **Demo** (`frsuite --demo`): simulated instruments, see above.
- **Legacy** (`frsuite --legacy`): old files from AIO Control are read as well and their known
  defects corrected (missing metadata or scope channels, −120-dBm placeholders, sweeps of
  different length ...); the window title says *legacy mode*. The view *FreqScan* then also
  offers *Frequency table ...* for old scans without a frequency per sweep.

### Beta status and reporting problems

Fiber Resonance Suite is still in development and may contain errors. Functions marked **BETA** have only been
tested with simulated instruments: *Instruments → Operate* with the oscilloscope settings, the
*adaptive* frequency scan and *Sequences*. Please check important values on the instrument.

If something does not work, please report it: *Help → Report a problem* shows a text with the
program version and the instrument models (no folders, addresses or data). Fill in what
happened and press *Open on GitHub*: the browser opens a new issue with this text, which you
submit there (needs a GitHub account). *Copy text* is for any other way. After an unexpected
error the error window offers the same report. The log (*Tools → Log*, *Save as ...*) helps to
find the cause; check it for folder names and addresses before you attach it.

### The first start

A first hint explains the beta status (see above).

A hint asks you to check the **units** of your instruments (e.g. whether the generator expects
the pulse width in s or ns). The units of every instrument action are listed under
*Tools → Instruments*. Like every hint, it has *Don't show again*; hidden hints can be shown
again under *Settings → Hints*.

Then a short **tour** frames the parts of the window one after the other: instruments, settings,
measuring and analysis. *Next* and *Back* (or the arrow keys) turn the pages, *Skip* or Esc ends
it. It sends nothing to an instrument, and afterwards the tabs and panels are as before. With
*Do not show again at the start* it stays closed at the next start. The button *Tour* at the
right of the tabs or *Help → Guided tour* opens it at any time, except during a measurement.

If the program finds an **interrupted measurement** (power failure, crash) in the measurement
folder, the notification bar offers to resume it or to save it as it is (see
[Interrupted measurements](#interrupted-measurements)).

## The window

- **Tabs** in the middle: *Overview*, *Measurement* and *Analysis*.
- **Panels** around them: Measurement settings, Measurement modes, Data, File browser, Analysis
  parameters, Scope, SCPI console, Profile editor, Log and Help. **Every tab has its own set**:
  *Measurement* starts with settings and modes, *Analysis* with Data and File browser, *Overview*
  with nothing around it. What you open, close or move belongs to the visible tab and is kept
  for the next start. *View → Panels* shows hidden panels.
- Every panel can be moved by its title, undocked into its own window (double-click the title)
  and docked back.
- **Instruments**: the button in the upper right corner shows how many instruments are connected
  (e.g. *2/3*). It opens a window to connect and to operate them; click again to close it.
- **Layouts**: *View → Layouts* saves the arrangement under a name; *Reset layout* returns to the
  default of all tabs.
- **Notification bar** above the tabs: warnings and errors that do not need an immediate
  answer, often with a button (e.g. *Test in console*). Close a message with ×.
- **Performance mode** (*View*): fewer plot updates, decimated curves, no live evaluation
  overlays, no antialiasing. Measuring and saving are not affected.

### Help and tooltips

- **Short tooltips**: rest the mouse on a control to see in one line what it does.
- **Extended tooltips** (on by default): below the short text the tooltip explains in detail
  what the program does: which commands go to which instrument, in which order, the formula
  used, assumptions and limits. Switch them off under *Help → Extended tooltips* or
  *Settings → Help*. With extended tooltips off, hold **Shift** while the tooltip appears to see
  the extended text once.
- **F1** opens this guide at the part for the visible tab or analysis view. The help panel has
  a search field: every section that contains all words is listed.
- **How was this calculated?** (analysis tab) shows for every result the method, the formula,
  the parameters, the intermediate values and the warnings, with a link to the matching chapter
  of the calculation reference.

## Instruments

Press *Instruments* in the upper right corner (or *Tools → Instruments*) and choose *Connect*.
Each **role** (OSA, generator, scope, manual devices) has:

- a **profile** - a YAML file that describes the instrument's commands, units, ranges and
  read-backs. Shipped profiles: Anritsu MS9740A (OSA), Keysight 33500B (generator), Tektronix
  DPO7354 (scope) and a manual power supply. For another instrument see
  [Device profiles](device_profiles.md): the guide contains a prompt to let an AI write the
  profile from the programming manual;
- an **address** (IP address or VISA resource, e.g. `TCPIP0::192.168.0.10::INSTR`);
- **Demo** - use the simulated instrument instead;
- **Connect** - opens the connection, sends the init commands of the profile and reads `*IDN?`.
  A warning appears if the answer does not match the profile.

The table below lists the **units** each action expects and returns, with the command. Inside
the program everything is in SI units; conversion happens at the instrument.

**SCPI console** (*Tools*): choose an instrument, type a command (`*IDN?`, `CNT 1550`) or insert
an action of the profile, read the error queue. A command ending in `?` is a query.

**Profile editor** (*Tools*): open a shipped profile as template, edit it, *Check* it against
the schema and save it as your own profile.

### Generator limits

*Settings → Generator limits*, or *Limits ...* in the instrument control. All fields are empty at
first, and an empty field means no limit.

| Field | Effect |
|---|---|
| Maximum frequency | A higher frequency is not sent. |
| Maximum duty cycle | D = f · τ (frequency times pulse width); a command that would exceed it is not sent. |
| Maximum mean current | I · D with the computed peak current I; not sent either. Needs supply voltage and series resistance. |
| Warn above peak current | I = (U − voltage drop) / R. **Only a warning**: the generator does not set the peak current. |

The generator only switches the current. How high it is follows from the supply voltage and the
resistance, so check the peak current with these values and lower the supply voltage if needed. A
supply voltage entered under *Measurement settings* or confirmed in a parameter scan is used instead
of the one in the settings. The computed current is an estimate, not a measurement.

The limits hold for measurements, the FBG search, sequences, the instrument control and actions
(`!set_frequency`) in the SCPI console. A plan that would exceed a limit does not start. If a value
needed for a limit cannot be read, the command is refused. The values set before the program connected are
checked too: after connecting (warning) and before the first sweep.

**Not covered:** raw commands in the SCPI console are sent as they are; the console reads the values
back and warns. The program does not watch the front panel of the instrument. The limits do not
replace a current limit in the supply.

### New instrument with the help of an AI

*Tools → New instrument with AI ...* (beta) adds an instrument the program does not know:

1. Choose the type, enter the model and copy the **request**. Paste it into an AI assistant and
   attach the programming manual. The program itself has no connection to an AI.
2. Paste the **answer**. It is checked at once; *Copy problems for the AI* gives you the text for
   the correction.
3. Look at the **commands**. Those that reset, calibrate, delete or switch an output are marked.
4. **Test** with the instrument: the program asks, then reads all values, sends the present values
   again and measures once. It never switches the output of a generator. Failed actions can be
   copied for the AI.
5. **Use** it: the profile is saved in the `profiles` folder of the configuration.

The list of [common instruments](instruments.md) says what to expect. An instrument the program was
not used with so far is marked BETA. Please tell us whether it works (*Tell us if it works ...*), so
that it can be added to the list.

### When a command fails

- **During a measurement** the measurement **pauses** and a dialog shows instrument, command and
  error with *Retry*, *Skip and continue*, *Test in SCPI console* (the measurement stays paused)
  and *Abort and save*. *Don't ask again for this measurement* skips every further failing
  step; the value is stored as *not set* in the metadata.
- **Outside a measurement** the notification bar shows the error with *Test in console*, which
  opens the console with the command. This applies to the frequency control, *Apply now*, the
  scope view and the instrument control. If one of several fields is not accepted, the others are
  still sent. Failed connections and values that cannot be read are shown as well.

Many instruments simply ignore a command they do not accept. The program notices this in two ways:
settings are **read back** and compared, and the instrument is asked for its **error status**
(`*ESR?` and the error queue, if the profile defines them). What the instrument reports is part
of the message.

## Instrument control

*(beta)* *Instruments → Operate* sets the function generator, the OSA and the oscilloscope like
their front panels, outside measurements. The window can stay open beside any tab.

- **Read** shows the values in effect, **Send changes** sends only the fields you changed and reads
  them back. A field with a **red** frame was rejected. **Orange** means that the instrument uses
  another value, which the field then shows (e.g. a time base it rounds).
- **OSA**: *Single sweep* shows the spectrum below without saving it, *Repeat* and *Stop* control the
  sweep of the instrument.
- **Oscilloscope**: time base, trigger, acquisition mode, averages and per channel on/off, coupling,
  scale, offset and position. *Run*, *Stop*, *Single* and *Force trigger* act like the buttons
  of the instrument. The traces below are those of the *Scope* panel (channels marked *record*).
- **Function generator**: frequency, pulse width, amplitude, offset and output on/off.

While a measurement runs, it is locked. If the oscilloscope is stopped when a measurement
starts, a message warns that every sweep would store the same trace.

## Overview

The *Overview* tab (first tab of `frsuite`) shows all instruments at once as tiles. It only
shows data; evaluation is in the *Analysis* tab.

- **OSA - spectrum**: the latest spectrum with peak wavelength, level, FWHM and total power.
- **Oscilloscope**: the latest traces (recorded with every sweep, or *Scope live* outside a
  measurement).
- **Function generator**: frequency (large), pulse width, amplitude, offset and output as read
  back with every sweep. **−/+** step the frequency by the step size of the frequency control;
  **Read** asks the generator directly when no measurement runs.
- **Key figures**: peak wavelength and peak power with their trends, and the connection state
  of every instrument.
- **Live (all instruments)** starts the *Live* mode of the measurement tab: every sweep also
  reads the recorded scope channels and the generator, so all tiles update together.
  **Connect all** connects every instrument that is not connected yet. *Open* on a tile shows
  the full view (measurement tab, scope panel, measurement settings).

## Measuring

The *Measurement* tab shows the **control bar**, the **live spectrum** and the **tiles** with
the key figures of the latest sweep. The settings are in the panels *Measurement settings*,
*Measurement modes* and *Scope*.

### Control bar

Choose the **mode**, then **Start** (F5). **Pause** (F6) acts after the current sweep and
interrupts waiting times at once; **Stop** (F7) ends the measurement after the current sweep
and saves what was measured. The bar shows the state, the progress (sweep / planned sweeps),
the elapsed and the estimated remaining time and the current step.

What happens for every step of a measurement:

1. the instrument settings of the step are sent (empty fields are not sent; OSA sampling points
   before the span),
2. after a frequency change the program waits the settling time (default 0.2 s),
3. manual values are asked for if the step has them,
4. the delay of the row is waited (parameter scan),
5. the OSA makes a single sweep, the trace is read, the scope channels marked *record* are
   read,
6. the sweep is stored with all settings in effect (read back from the instruments) and its
   timing,
7. progress is reported; a hop may ask after each round whether to continue.

While a measurement runs, the settings are locked. Only in *Live* mode can the frequency be
changed; it is sent before the next sweep.

### Measurement settings

- **Frequency**: type a value in Hz (1 mHz resolution) and press *Set* or Enter,
  or use **±**, the mouse wheel or the arrow keys with the chosen step. The value read back from
  the generator is shown below.
- **Favourites**: *★ Save* stores the current frequency with a name and an optional keyboard
  shortcut. Choosing a favourite sends it. Favourites are also offered in the frequency scan and
  the hop.
- **OSA and generator fields** come from the profiles. An **empty field means "keep"**: nothing
  is sent and the instrument keeps its value. The range of the profile is shown in the empty
  field; values outside it are refused before the start. The pulse width is shown in ns.
  *Read from instruments* fills the fields with the current values, *Apply now* sends the
  filled fields, *Clear* empties them.
- **Setup (entered by hand)**: power supply voltage and fiber length. They are stored with
  every sweep; the fiber length is used by the analysis to find the harmonic.

### Burst mode

**SUPER BETA: never tested on a real generator; it may not work.** Off as long as the fields are
empty. The generator then sends groups of pulses instead of a continuous pulse train, and every
measurement mode runs with these bursts.

- *Pulses per burst* N, *Burst period* T (from burst to burst) and *Burst mode* on. Choose *off* to
  end it; *(keep)* sends nothing.
- N pulses must fit into the period (N / f + 1 µs ≤ T); this is checked before the start.
- The OSA averages over bursts and pauses, so levels are lower, by about N / (f · T). Do not compare
  them with levels of a continuous pulse train. A video bandwidth higher than 1 / T can show the
  pauses as gaps in the spectrum.
- The [generator limits](#generator-limits) are calculated without the pauses, so they also hold here.
- Watch the signal on an oscilloscope the first time.

### Live

Sweeps without end, nothing is saved. Use it to set up the experiment. The frequency can be
changed while it runs. *Minimum time between live sweeps* is in the settings.

### Single sweep

The chosen number of sweeps (× in the control bar) at the current settings, saved as one file.

### Frequency scan

*Measurement modes → Frequency scan*: start, stop and step frequency (or favourites) and the
number of sweeps per frequency. The preview shows the number of sweeps and the estimated
duration. While it runs, the peak wavelength or level is plotted over the frequency (or the
fiber length) and listed in a table. Live mode is not needed. A stopped or interrupted scan
keeps its sweeps and can be resumed.

**Adaptive** *(beta)* saves time when the laser lases only in narrow windows:

1. the whole range is scanned with *Step*,
2. the background is the 25 % quantile of all peak levels; every frequency at least the threshold
   (*above background*, default 6 dB) higher belongs to a window, which is widened by the
   *margin* (in coarse steps) on both sides,
3. the windows are scanned again with the *Fine step*. With more *Fine passes* the step gets
   smaller gradually, and every pass scans only the windows of the pass before.

**FBG search** (*Shorten the pulse*): every pass also uses a shorter pulse. The long pulse of the
coarse pass makes the windows wide, so that a coarse step finds every grating; the short pulses
then narrow each one down and separate neighbouring gratings. If nothing lases any more with a
shorter pulse, the pass before is the result.

1. Enter the fiber length under *Measurement settings*, and choose centre wavelength and span of the
   OSA so that **all gratings lie inside the span**: only what the OSA sees can be found.
2. Choose the first and the last pulse width. **Check first that driver and amplifier tolerate the
   long pulse** at your supply voltage.
3. *Whole period* sets *Stop* to Start + f₀ (f₀ = round-trip frequency from the fiber length). Every
   grating of the line resonates once in this range. The coarse step is set to half of the
   largest possible window ±τ·f·f₀ (τ = pulse width). How much of it lases depends on your gain, so
   use a smaller step if gratings are missed.
4. Start. The plot shows one curve per pulse width.

*Found* lists the peaks with wavelength, frequency and level, strongest first; *Go to* sets the
generator to this frequency. Peaks of one window that are more than 0.3 nm apart are listed
separately. The generator keeps the last pulse width. In the analysis select the sweeps of one
pass (their note says *pass 2, pulse 95 ns*), because levels of different pulse widths cannot be
compared.

Everything is saved in one file; the windows and peaks found are stored in the plan. Choose *Step* smaller
than the narrowest lasing window, otherwise the window is not seen. The threshold does not work if
the laser lases at more than about three quarters of the range.

### Parameter scan

A table in which **one row is one sweep** (or several, *Sweeps per row*). Columns are any
settable action of the profiles (`osa.resolution`, `generator.frequency`, …) or manual
parameters (`manual.supply_voltage`), plus *Delay [s]* and *Note*.

- An **empty instrument cell** keeps the value of the row above - nothing is sent.
- A **manual column** with a value asks *Please set to X*; an empty manual cell asks
  *Has it changed?* (*Yes* lets you type the new value, which is stored).
- *Fill …* generates a linear range or a list for a column, optionally for every existing row
  (all combinations). Rows can be duplicated, moved and deleted. The table can be saved and
  loaded. The **?** button explains the rules in the panel.

### Frequency hop

Up to 6 frequencies **A–F** (tick them from A downwards). The **sequence** of one round is a
free list such as `A B A C`; every frequency may appear any number of times. Choose the number
of rounds or *Endless*, a delay between rounds and whether to ask after every round. While it
runs, the latest spectrum of every frequency and the wavelength trend per frequency are shown.
Old "TimeScan" files are read as a 2-frequency hop.

### Sequence

*(beta)* Several measurements one after another, e.g. overnight. *Measurement modes → Sequence* is a
list of blocks that runs from top to bottom, for a number of **rounds**.

- **Measurement**: fill in the panel of a mode and the measurement settings as usual, choose the mode
  in the sequence panel and press *Add measurement*. The block keeps a copy of all inputs.
  *Edit* loads them back into the panels, *Replace* stores the changed inputs in the block. The
  column × repeats it; every repetition is a file of its own.
- **Wait**: a duration, or until a time of day (the next day if it is already over).
- **Settings**: sends the filled fields of the measurement settings; *Generator output* switches the
  output, e.g. off as the last block.

Then choose the mode *Sequence* in the control bar and press *Start*. *Pause* and *Stop* work as
usual. *Start at the selected block* continues a stopped sequence. The files get the keyword
*sequence* and the name of the sequence. *Save …* and *Load …* store the list as a file.

**Unattended** never asks: a failing step is retried twice and then skipped, five failing steps in a
row end the measurement (what was measured is saved) and two failed measurements in a row end the
sequence. If a settings block fails, the sequence always ends. Without this box a failing step
asks as usual and the sequence waits for the answer. Prevent the computer from going to sleep.

### Scope

*Measurement → Scope*: give each channel a name and a **role** (electrical pulse, optical
pulse, trigger, other, unused) and tick *record* for the channels to store with every sweep.
Calculations select signals by role, never by channel number. A measurement **only
reads** the scope: time base, scales, trigger level and offset are read and stored, never set (to
set them see [Instrument control](#instrument-control)). *Live* refreshes the
view while no measurement runs, *Snapshot* reads once, *Save snapshot* stores the traces as a
measurement of its own (mode *scope snapshot*).

### Live spectrum and tiles

Every sweep is evaluated with the same calculations as the analysis tab: peak, line width at
50 % and ASE baseline are drawn into the spectrum (*Live evaluation*). The tiles show peak
wavelength, peak level, line width, total power (with the Δλ/RBW correction), SNR and frequency
with a small trend; *Reset* clears the trends. *Set reference* keeps the current spectrum as a
dashed curve. *Hold Y range* stops the auto-scaling.

**RBW** and **Points** above the plot set the correction Δλ/RBW of the powers, each for itself:
*Auto* takes the RBW read from the OSA and the points of the trace, *Manual* takes the value you type.
The line behind shows the resulting Δλ and Δλ/RBW. This changes only the display, at any time and
also for the sweep already shown; the file always contains the values read from the instrument. For
the analysis see [RBW and points](#rbw-and-points).

### Saving and file names

Measurements are saved under the **base folder** (*Settings → General*) as
`<base>/YYYYMMDD/<mode>/NNNN_<mode>_HHMMSS.npz` plus a `.json` file with the metadata. Files are
never overwritten. Before saving, a short **note** dialog asks for a note and keywords (can be
switched off; notes can also be edited later in the analysis).

With **crash-safe saving** (on by default, advanced settings) every sweep is written to a
folder `<name>.partial/` before the next one starts; at the end the sweeps are merged into the
final file. A stopped measurement is saved with status *aborted*, a measurement ended by an
error with status *failed*.

### Interrupted measurements

After a crash or power failure the sweeps are safe in the `.partial` folder. At the next start
(or *Measurement → Interrupted measurements …*) you can **Resume** - done steps are skipped,
their settings are sent again before the next step - **Save as it is** (status *recovered*) or
decide **Later**.

## Analysing

Open measurements with *File → Open measurements …*, *Open …* in the analysis tab, by dropping
files or folders on the window, or from the **File browser** (a tree of the measurement folder
with a preview of the metadata). All formats are read: the current files, older AIO Control
files and the single spectra of the first version. What had to be adapted while reading an old file is
listed in the load notes of the *Data* panel.

The **?** in the corner of a plot explains it: what is drawn, how it is calculated or fitted and its
limits. All explanations are in [Plots explained](plots.md).

The analysis has four tabs:

| Tab | For |
|---|---|
| **FreqScan** | one frequency scan as tiles |
| **ParamScan** | one parameter scan as tiles; what they show follows from the scanned setting. Also for single and repeated sweeps |
| **Compare** | *Compare sweeps*, *Plot builder*, *Scan values*, *Trend / threshold*, *Compare files* |
| **Tools** | *View*, *Peak / line width*, *FBG finder*, *Hop / A-B comparison* |

The **Data** panel lists the opened files and their sweeps. The first two tabs show the
measurement selected there and offer all opened ones of their kind; most views under *Compare*
and *Tools* work on the **selected sweeps**. Only the visible view is recalculated; results are kept
per parameter set, so switching back is instant. The button *Data* hides the list, so that the plots get
the whole width.

**Right click**

- on sweeps or files in the *Data* panel: *Add to Compare*, export as CSV, close the file.
- on a plot of *FreqScan* or *ParamScan*: *Compare all sweeps* opens [Compare sweeps](#compare-sweeps) with
  this curve (spectrum, photodiode) of every sweep, *Add this sweep to Compare* adds the one shown.

**Play** below the tiles of *FreqScan* and *ParamScan* runs through the sweeps in the order of the x axis;
the slider goes to any of them. Choose the speed beside it, *Repeat* starts again at the end.

The **Analysis parameters** panel (button *Parameters ...*) holds everything that influences a result: peak method,
detection limit, line width level and method, baseline and exclusion zone, RBW handling, lasing
thresholds, group index, resonator type, dispersion, harmonics, pulse level and shape, current
resistor. Every change applies to all views at once and is stored. *Defaults* restores the
values of the previous viewer. Every parameter has an extended tooltip with its formula.

### FreqScan

One frequency scan of a pulsed FBG laser over the **time offset per round trip**
Δt = (f − f_ref) / (f_ref · f0) (positive = higher frequency = shorter round trip; *x axis*
can show the path length ΔL = Δt · c / (2 · 1.468), 1 ns ≈ 0.102 m, or the generator frequency f instead). Only for looking
at the data, nothing is rated. The header shows measurement, N, f0, number of sweeps, voltage,
pulse width, span, RBW, point spacing and the setup.

- **Grating bands** (found automatically or typed in; ± 0.6 nm, at least 3 points): peak per sweep at full OSA
  resolution. A sweep **lases** if its band peak is ≥ ref + 10 dB (ref = 20th percentile of the
  band peak = ASE reflection without lasing). Empty sweeps (≤ −110 dBm) are ignored.
- **f_ref** = frequency of the strongest lasing sweep of the *Reference band* (default: the
  strongest band). N = round(f_ref / b) with b from the fiber length or from your own base
  frequencies (the one with the smaller remainder); f0 = f_ref / N.
- **Arrangement**: four plots at a time, the others are tabs behind them. Left the strongest peak over
  frequency and exactly below it the peak level (same sweeps above each other), right the spectrum of the
  chosen sweep and the peak wavelength.
- **Tiles** (each switched on/off under *Tiles*): spectrum heatmap, peak wavelength per band
  (large points = lasing, size grows with the level above the threshold; *Δλ to strongest
  sweep* shows only lasing points relative to the band's strongest sweep), peak level per band
  with the dashed threshold, photodiode heatmap (CH3 on a 1-ns grid around the pulse; *Deviation
  from median pulse* in blue/white/red), spectrum and photodiode/driver of the chosen sweep
  (*Strongest sweep in grey* behind). A line at Δt = 0; the *markers* (see below) only if *Markers* is ticked. The driver
  (CH2, dashed) is drawn on the photodiode axis with **one fixed scale for all sweeps**, so its
  height only changes if the real driver pulse changes.
- **Does the peak wavelength really jump?** Above the tile *Peak wavelength*: choose **CWL** (centre of the
  line at −3 dB) instead of the highest point, one **Grating** to zoom in, and tick **RBW and points** to see the
  measured wavelengths, the RBW and how many jumps are within the resolution.
- **Mean of all sweeps** above the tile *Sweep photodiode* adds the average pulse to compare with.
- **Options** that concern one plot stand above that plot; above all tiles is only what concerns several.
- **Spectrum heatmap**: *x axis* above it switches between the axis of the other plots and the **fiber length**
  (also dispersion-corrected).
- The spectrum heatmap shows in every pixel the **highest level** of the points behind it, so
  narrow peaks stay visible in a small window (the noise looks a little brighter). Zoom in for
  single points.
- A **thin pale line** in the peak level plot bridges sweeps without a measured level in that band
  (all points at the empty value of the OSA, ≤ −110 dBm); only the strong line is measured.
- **Arrange**: the view has four places. Drag a **title** to move everything in that place with all its tabs,
  or a single **tab** to move only this tile. While you drag, every place shows a drop area: *Place here*
  (empty place) or *Add as tab*. Dropped anywhere else, it becomes an **own window**, also on a second screen;
  ⧉ and a double click do the same. Such a window can be dragged back onto a drop area, or press
  **Back to its place**. An empty place is not shown, its neighbour takes the room. The arrangement is kept
  for the next start; *Reset layout* restores the first one.
- **Colours** above each heatmap chooses its colour map (viridis, inferno, plasma, magma, cividis, turbo,
  grey, white-red, blue-white-red). The deviation view always uses blue/white/red.
- **Mouse**: moving over the scan plots chooses the nearest sweep (cursor in all plots,
  info line with f, Δt, peak and every band). A click keeps the sweep, a second click releases it.
- **All scans** (tab at the bottom right): one row per opened frequency scan; bars = lasing ranges of
  every grating relative to its own main window (gaps up to max(3 steps, 1.5 ns) bridged,
  single sweeps dropped), dark background = scanned range. Sort by date or pulse width. A click
  on a row opens that scan, a click on a bar also its strongest sweep in that range.
- **Mark area** (tab beside *Peak level*, or the button *Mark area*): the one place where ranges are marked and
  markers are set; the other plots only show them. **Background** chooses the plot behind the marks: peak level,
  peak wavelength, spectrum or photodiode heatmap, each with the options of its own tile. The left mouse button
  has four tools:
  - *Mark range*: choose a category (coloured buttons or the keys 1 to 9) and drag across the sweeps; the range ends
    at the outermost sweeps in it. Click a range to select it, then move its edges. *Categories ...* adds own
    categories with name and colour; they are kept in the program. Ranges of a removed category keep its name.
  - *Set marker*: a click puts the chosen marker there (the middle mouse button always does).
  - *Distance*: drag from line A to line B, or click twice; the lines can be moved. The list **Distance** shows the
    difference in Hz, in ns and in m, and what changes in the strongest peak between the nearest sweeps. *A* and *B*
    can also be put on two marked ranges: on the middle, the strongest sweep or the edges that face each other.
    With two or more ranges the tool starts with the last two. The distance is part of the results export.
  - *Choose sweep*: click and drag work like in the other plots.

  The list **Ranges** changes the kind, the limits and a note; *Remove* deletes the range. The list **Markers** shows
  name, Δt and ΔL; double-click to change them. The results export gets a column *marked*.
- **Saved with the measurement**: ranges are stored at once, *Save analysis* also stores the settings of this
  view (setup parameters, axis, options, analysis parameters). Both lie in `<name>.analysis.json` beside the
  measurement, whose file is never changed, and are used again when it is opened. Other measurements keep the
  general settings. The arrow beside the button removes the saved settings or takes over the saved analysis
  parameters, which are never changed by opening a file.
- **Length map**: every frequency as the fiber length that resonates there. The **harmonic n** comes from the
  analysis parameters (*auto*) or is typed in. *Dispersion-corrected length* shows L_DS instead of L.
- **Gratings** for the length map: the bands of this view, or under *Setup parameters* nominal wavelengths (e.g.
  `1545; 1550; 1555`) with a window; every grating gets the strongest point within ± window/2.
- In *Strongest peak over frequency* a **click** pins the spectrum of a point (click again to release),
  **Ctrl+click** sets the reference length L_ref, **Shift+click** hides a grating (*Show all*
  shows it again); all three also in the right-click menu. A dashed line shows f and L at the mouse; *Markers A/B (ΔL)* adds two movable
  markers with L_A, L_B, ΔL and the distance to every grating, also in the results export.
- **Setup parameters** (tick the box): preset *Generic* (gratings found automatically, harmonic
  from the fiber length of the measurement, no markers; default), *My setup* (your own values,
  stored with *Save as my setup* in the user configuration folder; default in legacy mode once
  stored) or *Custom*: bands, band width, lasing margin and percentile, harmonic from base
  frequencies / fiber length / manual N, n_g and **markers**.
- **Markers (points of interest)**: optional dashed lines with a name for features of your
  own setup (reflector, splice, second cavity ...): `name = value ns` (Δt) or `name = value m`
  (path length ΔL, Δt = k · ΔL · n_g / c), drawn if *Markers* above the tiles is ticked, separated by `;`, `±` for both sides. Example:
  `splice = 30 ns; reflector = ±3 m`. Empty = only the line at Δt = 0. A marker can depend on one before it:
  `half reflector = 1/2 * reflector`.
- **Set markers with the mouse** in the *Mark area* (without markers: a new one and one at half its distance).
  Dependent markers follow, also those whose name contains the name of the moved one (*half reflector* and
  *reflector*). The values stand in the setup parameters; keep them with
  *Save analysis* (this measurement) or *Save as my setup* (all).
- Legacy mode, files without a frequency per sweep: *Frequency table ...* reads one frequency per line in
  sweep order; without frequencies the x axis is the sweep number.
- Steps of the peak wavelength by one point spacing are at the resolution limit; two lines can
  only be separated about one RBW apart.

### ParamScan and single spectra

One measurement sweep by sweep, over the setting that was varied. The program finds this setting
in the file (frequency, pulse width, supply voltage, OSA resolution ...). If several settings change,
choose one under *x axis*; *Sweep number* always works. Generator frequencies that are multiples of
each other (2000, 4000, 8000 Hz ...) are drawn with the same distance per doubling.

- **Overview** (left): one row per measurement, one cell per sweep, coloured by the highest level.
  Parameter scans are grouped by the kind of scan; single spectra stand below, one row per day. A
  click opens the measurement and keeps the sweep.
- **Kind of scan**: detected from the setting that varies and shown above the overview; a message says what was
  found. Change it there or by right click on a row; the choice is stored in `<name>.analysis.json` beside the
  measurement. The kind brings the suitable tiles to the front and sets their options:
  - *Threshold measurement* (supply voltage): total power in nW with a proposal for the **threshold**; move the
    edges of the red area to choose other points.
  - *Pulse length comparison* (pulse width): photodiode pulses of all sweeps, level and line width.
  - *Harmonics* (frequencies that are multiples of each other): level per doubling and spectra.
  - *OSA resolution*: level and line width with the RBW as a dashed line.
  - *Other setting*: the tiles stay as they are.
- **Tiles**: highest level (or total power, dBm or nW), spectrum heatmap, peak wavelength and peak
  level per grating band, all spectra with the chosen one strong, photodiode and driver, photodiode
  heatmap, line width, values of every sweep. *Tiles* switches them on and off; they can be moved like in
  *FreqScan*.
- A sweep has a **line** if its highest point is at least 10 dB above the median of the
  spectrum: filled points. Without a line the points are open.
- The **header** names the first value with a line and the strongest sweep, for a harmonic series
  also the change of the level per doubling.
- **Mouse**: moving chooses the nearest sweep in all tiles, a click keeps it, a second click
  releases it.
- **Compare with** draws a second measurement in pink. For the chosen sweep the one with the nearest
  value of the same setting is used.
- *Δλ to strongest sweep* shows small shifts; the grey lines are ± one point spacing, the orange
  ones ± half the RBW. Smaller changes cannot be told from the resolution of the OSA.

### Compare sweeps

A list of sweeps from any opened measurements, drawn over each other or one after the other.

- **Add**: right click in the *Data* panel or on a plot (see above), or *Add selected sweeps*.
- **Tick** the sweeps to be drawn. *Ticked sweeps on top of each other* off = only the current one.
- The chosen line of the list is the **current sweep**, drawn on top. Step with the arrow keys, the slider
  or *Play*.
- *Remove* (or Del) takes the chosen lines out, *Clear* empties the list. The files stay as they are.
- *Show* switches between spectra, photodiode and driver for the same sweeps.
- *To the plot builder* takes the ticked sweeps over for a figure with your own labels and ranges.

### Plot builder

Puts sweeps of any measurements into one plot.

1. Choose what to show: spectra, photodiode, driver, or **values** (any result over any setting,
   one curve per measurement).
2. *Add measurement*, or select sweeps in the *Data* panel and press *Add selected sweeps*. Each row
   is one measurement. **Sweeps** takes numbers and ranges: `2-3`, `1, 4-6`, `all`. **Draw** shows
   each sweep, their mean (averaged in mW) or their maximum.
3. Title, axis names, **range** from / to, legend text per row (empty = name and varied value),
   place of the legend, colour (double-click), grid, lines and points.
4. To lay curves over each other use *Normalize to the maximum* and *Shift per curve* (every
   curve against the one before).

The table below reads every curve **inside the x range**: position and height of the maximum, width
at half height and the difference to the first curve. Set the range around one line to compare just
that line.

*Export figure ...* saves the plot as PNG, PDF or SVG with these labels. *Save plot ...* stores the
settings (not the data), *Open plot ...* brings them back; the measurements have to be opened.

### Scan values

One row per measurement and grating, to compare frequencies, wavelengths and levels between scans.

- **Frequency scans**: frequency of the strongest sweep, f0, fiber length, range of the lasing
  sweeps, wavelength and level.
- **Parameter scans** and **single spectra**: varied setting, value with the highest level, first
  value with a line, wavelength and level.
- **Differences to** a measurement adds Δf, Δf0, ΔL, Δλ and Δ level. Only the same grating is
  compared (bands less than 0.6 nm apart).
- **Draw** shows one column over the measurements. *Only selected measurements* limits the table to
  the selection in the *Data* panel. *Export results ...* saves the table.

### View

The spectra of the selected sweeps in dBm or linear, with the peak marked, and optionally the
scope traces by channel role (electrical pulse as current U/R if wanted). The table lists the
peak of every sweep. ◀ ▶ or Page Up / Page Down step through the sweeps of a file.

### Peak / line width

One sweep in detail: spectrum, ASE baseline with the points used for it, exclusion zone, the
width at the chosen level and the peak. Below: the results of all selected sweeps and the tab
*How was this calculated*. **Draw exclusion zone** shows a zone you can move and resize with
the mouse; it replaces the automatic zone for all sweeps (*Clear* in the parameters returns to
automatic).

### FBG finder

Finds the gratings in the selected sweeps and lists them with wavelength, level, height above the
floor, width and the number of sweeps in which they are visible. The plot shows the highest level
of all selected sweeps with the gratings numbered. Under *Analysis parameters → FBG finder* choose
**peaks** (reflection, lasing) or **dips** (transmission), the minimum height, the separation of
two gratings and the maximum width. If one grating appears twice, make the separation larger.

For a **frequency scan** the table also shows the **position**: the resonance frequency of every
grating, the length L and the distance ΔL to the nearest grating with its range. This needs the
fiber length (or another way to find the harmonic) and gratings that are the mirrors of the
resonator. The table marks gratings whose distance is smaller than the range: for a long fiber
the resonance window is often wider than the distance of neighbouring gratings, and the
dispersion parameter D in the analysis parameters matters. Then only trust the wavelengths.

### Trend / threshold

Any value over any value for all selected sweeps (e.g. P_line over the supply voltage), one
curve per file, optional second Y axis. **Fits** in an x range: straight line with threshold
x_th = −b/a and its error, line through the origin, power law. Slope, errors, threshold and R²
are shown and exported. When X is f0 or the fiber length, the distance readout and the markers
A/B are available here too.

### Hop / A-B comparison

Groups the sweeps of a hop (or an old A/B "TimeScan") **by frequency** or **by position**
(A, B, A, B …, with *Swap A ↔ B*). *Skip* ignores the first rounds. The slider, ◀ ▶ and *Play*
step through the rounds; the plot below shows a chosen value per group over the rounds. A table
lists the settings that differ between the groups.

### Compare files

Several files side by side: per file the **mean** of the selected sweeps (averaged in mW), the
first sweep or every sweep; optionally normalised (*Peak = 0 dB*) and aligned (*Peaks on top of
each other*). Tables compare results (mean and standard deviation), the setup and all settings;
*Only differences* hides equal rows.

### How was this calculated?

The button in the analysis tool bar (also *Analysis* menu) opens a window for the visible view:
first the calculation of the view itself (e.g. the fits, the length mapping), then, for a sweep
you choose, every step from the spectrum to the peak power - method, formula, parameters (grey),
intermediate values and warnings. *Copy as text* puts it on the clipboard; the links open the
matching chapter of [Calculations](calculations.md). The same record is written into every
results export.

### Notes after the measurement

*Notes …* edits the note, the keywords, a note per sweep and dated comments of a file. They are
stored in `<name>.notes.json` next to the measurement; the measurement file is never changed.
This works for old files too.

### RBW and points

Powers are corrected with Δλ/RBW. Under *Analysis parameters → Resolution (RBW) and lasing* the
**RBW** and the number of **points** (Δλ = span / (points − 1)) are each read from the file
(**Auto**) or typed in (**Manual**). The line below shows the values of the file and the resulting
Δλ and Δλ/RBW. Manual values apply to all sweeps and are named in every export and report.

### Reports for a folder

*Reports …* (analysis tool bar or *Analysis* menu) evaluates a whole folder or the opened files
with the current analysis parameters. The output folder (default `reports` next to the
measurements) gets one **PDF per measurement** (key figures, spectra, course over the scanned
quantity, gratings, scope traces, results of every sweep, parameters and warnings) and three
tables: `summary` (one row per measurement), `all_sweeps` and `gratings`. *Stop* ends after the
current sweep and still writes the tables of the finished files. A file that cannot be read is
marked in the list and does not stop the others. Reports with the same name are replaced; the
measurements are never changed.

## Exporting

- **Export raw data** (Data panel, analysis tool bar, *File* menu): the measured curves of the
  selected sweeps as CSV - wavelength, dBm, mW per sweep; scope traces in `…_scope.csv`;
  metadata above the data, in `…_metadata.csv` or none.
- **Export results** (analysis): the table of the visible view as **CSV** or **Excel**, always
  with the analysis parameters, the parameters of the view and the file names; optionally the
  metadata of the sweeps.
- **Export figure**: the plots of the visible view redrawn with Matplotlib as PNG (300 dpi),
  PDF and/or SVG in a chosen width.

CSV files use a **semicolon** as separator and, by default, a **decimal comma** (German Excel);
the decimal point can be chosen under *Settings → Export*. Copy table cells with **Ctrl+C**
(full precision).

## Settings

*Settings → Settings* holds what is changed often, *Advanced settings* what is changed rarely
(instrument timing, VISA backend, crash-safe saving, detection limit, log files). Each page has
*Reset to defaults*. *Settings → Hints* lists the hidden hints and shows them again.

**Pulse simulation**: a separate program (package `pulssim`) that is not part of this one. If you
have it, enter its folder and, if it has one, its own Python environment under *Settings → Pulse
simulation*. The button *Pulse simulation* then appears at the right of the tabs and in *Tools*. It
opens the simulation in its own window; without a folder there is no button.

The settings and your own files are in the **configuration folder**
(Windows: `%APPDATA%\Fiber Resonance Suite`, Linux: `~/.config/frsuite`, macOS:
`~/Library/Application Support/Fiber Resonance Suite`).
Settings of the former *FBG Suite* are copied from its folder at the first start.
The folder contains:

| File | Content |
|---|---|
| `settings.json` | settings and hidden hints |
| `instruments.json` | profile, address and demo flag per role |
| `favorites.json` | favourite frequencies |
| `measure.json` | inputs of the measurement panels |
| `analysis.json` | analysis parameters |
| `layouts.json` | panel layouts |
| `profiles/` | your own device profiles |
| `logs/frsuite.log` | log file (rotated) |
| `logs/pulse_simulation.log` | messages of the separate pulse simulation at its last start |

## Troubleshooting

| Problem | What to do |
|---|---|
| The instrument does not connect | Check the address in a VISA tool; try *pyvisa-py* as backend; look at the *Log* panel. |
| Values are off by 10⁹ or 10³ | The unit of an action does not match the instrument: check *Tools → Instruments*, units table. |
| A command fails during a measurement | *Test in SCPI console* from the pause dialog, correct the command in the profile, *Retry*. |
| The total power is far too high compared with old results | The old program summed the points without Δλ/RBW; see [Calculations](calculations.md). |
| An old file looks strange | Read the load notes in the *Data* panel: they list every adaptation. |
| The program crashed during a measurement | Restart it and choose *Resume* or *Save as it is*. |
| The window is slow during long measurements | Switch on *View → Performance mode*. |

## Glossary

| Term | Meaning |
|---|---|
| ASE | amplified spontaneous emission: the broad background under the laser line |
| RBW | resolution bandwidth of the OSA |
| Δλ | spacing of the OSA points |
| FWHM | full width at half maximum |
| f, f₀, f_GF | generator frequency, fundamental frequency, f_GF = f / n of the grating resonance |
| n | harmonic: the generator drives the resonator at n · f₀ |
| n_g | group index of the fiber |
| L, L_DS | fiber length from f₀, dispersion-corrected length |
| P_total, P_line, P_FWHM | total power, line power without ASE, power inside the width window |
| τ_eff | effective pulse duration ∫P dt / P_max from the optical scope trace |
| Sweep | one OSA spectrum (with the scope traces) and its settings |
