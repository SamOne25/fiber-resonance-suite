# Plots explained

One section for every plot: what is drawn, how the values are calculated or fitted, and what to
watch out for. The **?** in the corner of a plot opens its section here. The formulas with all
details are in [Calculations](calculations.md); the numbers of one particular sweep are shown by
*How was this calculated?* in the analysis tab.

## Basics

### Where something is fitted

Most plots show measured points without any fit. Fits are used only here:

| Fit | Used for | Method |
|---|---|---|
| Peak | peak wavelength in the tables and in *Peak / line width*, *View*, *Trend*, *Strongest peak over frequency*, *FBG finder* | parabola through ln(P − background) of the points above half the height (= Gaussian line); Lorentzian, centre of gravity or highest point can be chosen |
| Baseline | light below the line (ASE) in *Peak / line width* and in the line power | polynomial through the points beside the line, straight line at first |
| Line width | only if a shape is chosen as *width method* | Gaussian, Lorentzian or sech², least squares, points above 10 % of the height; at first the width is read from the data without a fit |
| Trend | *Trend / threshold* | straight line, straight line through the origin or power law, least squares |
| dB per doubling | header of a harmonic series in *ParamScan* | straight line through the level over log₂ of the frequency |

If the peak fit is not possible (fewer than 3 points in the line, or the shape does not fit), the
highest point is used and a warning is shown.

### The Gaussian peak fit

1. Convert the level to power, P = 10^(level/10) in mW.
2. Background = median of all points above the detection limit of the OSA.
3. Take the points next to each other that are higher than half of (highest point − background).
4. Fit ln(P − background) = a + b·x + c·x², each point weighted with its height, so that noise at
   the foot of the line counts little.
5. Peak wavelength λ₀ = −b/(2c); width of the fitted line σ = √(−1/(2c)), FWHM = 2.355·σ.

The result can lie between two measured points. The ± value is the statistical error of the fit only;
the wavelength accuracy of the OSA is not included. See
[Peak wavelength](calculations.md#2-peak-wavelength).

### Levels, background and empty points

- **Level** [dBm] is the power within the resolution bandwidth (RBW) of the OSA, not the total power.
- **Total power** = sum of all points in mW · Δλ/RBW (Δλ = point spacing). Without this factor every
  photon would be counted several times.
- **Background** = median of the points of a spectrum.
- **Empty points**: the OSA writes its lowest value (e.g. −120 dBm) where it measures nothing. In
  FreqScan and in the heatmaps points at or below −110 dBm are left out.
- Averages of spectra are formed in mW, never in dB.

### Grating bands

A band is the range around one grating, at first ± 0.6 nm. The program takes the highest level of
all sweeps at every wavelength, looks for peaks at least 10 dB above the median of this curve and
keeps those at least 1.2 nm apart, the strongest first, at most eight. In *FreqScan* the bands can also
be typed in under *Setup parameters*. In every sweep the highest measured point inside the band is its
peak: this is **no fit**, so the wavelength moves in steps of the point spacing.

### Reading the heatmaps

- One column per sweep, coloured by the value. Unevenly spaced sweeps are placed at their true
  position; the space between two sweeps shows the nearest one, nothing is interpolated.
- Spectra: a pixel shows the **highest** level of the points behind it, so narrow lines stay visible.
  This makes the noise look a little brighter in a small window.
- Colour scale: from the 5th percentile (photodiode: 0.5th) to the maximum of the whole map. Colours
  of two different maps can therefore not be compared directly.

## Analysis: FreqScan

### Lasing windows of all scans

Tile *All scans*.

One row per opened frequency scan. Dark = range that was scanned. Coloured bars = ranges in which a
grating lases, on the axis Δt relative to the strongest sweep **of the same grating**, so all gratings
start at 0 and only the width and the side of the windows can be compared here, not the distance
between gratings.

A sweep lases if the peak of its band is at least 10 dB (*margin*) above the 20th percentile of all
peaks of this band. Neighbouring lasing sweeps form one bar; gaps up to 3 steps (at least 1.5 ns) are
bridged, single sweeps are dropped. White outline = the bar that contains Δt = 0.

### Spectrum heatmap (FreqScan)

All spectra side by side: wavelength upwards, time offset per round trip to the right, colour =
level. No fit. The axis is

Δt = (f − f_ref) / (f_ref · f0), with f0 = f_ref / N

- **f_ref** is the frequency of the strongest lasing sweep of the *Reference band*, so Δt = 0 lies there.
- **N** is the harmonic: the whole number nearest to f_ref / b, where b = c₀ / (2·n_g·L) follows from the
  fiber length, or from base frequencies typed in.
- As path length: ΔL = Δt · c₀ / (2·n_g), 1 ns ≈ 0.102 m.

Gratings further away in the fiber need a lower frequency, so they appear at another Δt. Without a
frequency in the file the axis is the sweep number. *x axis* above the plot changes to the fiber length, see
[Heatmap over the length](#heatmap-over-the-length). See also [Reading the heatmaps](#reading-the-heatmaps).

### Peak wavelength (FreqScan)

Highest measured point of every [grating band](#grating-bands) in every sweep. Large points = lasing,
their size grows with the level above the threshold; small pale points = not lasing, where the highest
point is often only noise.

**CWL (middle at −3 dB)** shows the centre wavelength of the line instead, for lasing sweeps: the two outer
places where the line falls 3 dB below its maximum, each found by a straight line (in mW) between two
measured points, and the middle between them. It can lie between the measured points. A line with
several maxima counts as one. No fit, no background subtracted. With a single *Grating* the small crosses are
the highest points for comparison.

**RBW and points** helps to judge jumps. Blue lines = wavelengths the OSA measured; the highest point can only
lie on them. Orange area = RBW, around the strongest sweep. The line above the plot counts the changes
between neighbouring lasing sweeps that are not larger than the resolution (the larger one of RBW and point
spacing):

- The highest point jumps from line to line, the CWL hardly moves: the top of the line is flat or uneven and
  another point wins every time. The jump comes from the measurement.
- The CWL jumps as well, by more than the RBW: the line itself has moved or changed its shape, or another
  line in the same band became stronger. Look at the *Sweep spectrum*.

*Δλ to strongest sweep* subtracts the wavelength of the strongest sweep of the band and shows only lasing
sweeps. Grey lines: ± one point spacing. Orange lines: ± half the RBW. A change inside these lines
cannot be told from the resolution of the OSA.

### Peak level (FreqScan)

Level of the highest point of every band. Dashed line = lasing threshold of the band: 20th percentile
of its peaks + 10 dB (both adjustable). The percentile stands for the reflected ASE without lasing, so
the threshold is only right if the grating does **not** lase in at least a fifth of the sweeps.

The plot lies below *Strongest peak over frequency* and has the same sweeps above each other: its axis is
the generator frequency there, converted to Δt.

A thin pale line only connects sweeps across a gap without a measured level; it is no measurement.

### Mark area

The plot chosen under *Background* once more, with the same values and options, and the marked ranges and markers
in front of it.

Range = all sweeps from its first to its last frequency. The list gives the number of sweeps, the highest level in the
range and its wavelength. Marker = time offset Δt against the reference sweep; as a length ΔL = Δt · c / (k · n_g),
with k and n_g of the setup parameters.

*Distance*: Δt = (f_B − f_A) / (f_ref · f0) and ΔL = Δt · c / (k · n_g), with f_ref and f0 of the scan. Without the
harmonic only the frequencies are compared. Level and wavelength belong to the strongest peak of the sweeps nearest to
A and B; the lines themselves may stand between two sweeps.

### Photodiode heatmap (FreqScan)

Photodiode voltage (CH3) of every sweep: time in the pulse upwards, Δt of the scan to the right. The
traces are averaged in steps of 1 ns. Time 0 is where the median pulse of all sweeps first exceeds 10 %
of its height; shown are 100 ns before to 150 ns after the pulse.

*Deviation from median pulse* subtracts the median of all sweeps at every time: red = more light than
usual, blue = less. The scale is symmetrical and ends at the 99.5th percentile. Voltages are not
converted into optical power.

### Sweep spectrum (FreqScan)

Measured spectrum of the sweep under the mouse, without smoothing. Grey = strongest sweep of the scan.
Faint dashed vertical lines = centres of the bands. Further colours = spectra pinned with a click in the tile
*Strongest peak over frequency*.

### Sweep photodiode (FreqScan)

Photodiode (CH3) of the chosen sweep in volts, averaged in steps of 1 ns. The driver pulse (CH2, dashed)
is only scaled to fit on this axis, with **one** factor for all sweeps: compare its height between
sweeps, but do not read it in volts. The delay between both traces contains the cables and is only
meaningful if both channels come from the same acquisition.

*Mean of all sweeps* adds the average photodiode pulse of the scan, taken at every time over all sweeps.

### Strongest peak over frequency

One point per sweep: level of the highest peak of the whole spectrum over the generator frequency f or
over f_GF = f / n. The colour names the grating it belongs to; grey = none. The label is the wavelength
of the strongest point of that grating. This wavelength comes from the
[Gaussian fit](#the-gaussian-peak-fit) (method in the analysis parameters), so it can differ by up to
about one point spacing from the tile *Peak wavelength*.

Only the strongest grating of a sweep is seen here. If two gratings lase at the same time, the tile
*Peak level* shows both.

### Length map

The same points over the fiber length that would resonate at this frequency:

L = c₀ / (k · n_g · f_GF), with k = 2 for a linear resonator, 1 for a ring

*Dispersion-corrected length* L_DS removes the different travel time of the wavelengths:
Δt = D · k·L_ref · (λ − λ_ref), subtracted from 1/f_GF. D, n_g and λ_ref are in the analysis
parameters; L_ref is the length of the point itself or of the one chosen with Ctrl+click.

Points under *Hide below* are hidden. The absolute length is only as good as n_g (0.1 % of n_g =
0.1 % of L) and the harmonic n. Differences between gratings are much more reliable, but the resonance
window has a width: see [FBG finder](#fbg-finder).

### Heatmap over the length

The spectrum heatmap over the fiber length L (or L_DS) instead of the time offset: length to the right,
wavelength upwards. A higher frequency means a shorter length, so left and right are swapped. The levels between two sweeps
are interpolated linearly onto 400 rows here; levels under *Hide below* are cut off. With
the dispersion correction every wavelength has its own length axis, so gratings at the same place stand
exactly above each other.

## Analysis: ParamScan

### Overview of all measurements

One row per measurement, one cell per sweep, ordered by the scanned value; the groups are named after
the kind of scan (*Kind* above the plot: detected from the scanned setting, can be changed). Single spectra stand below with one row per day. Colour = highest level of the
sweep, one scale for all rows. A white bar in the cell = the sweep has a line, which means its highest
point is at least 10 dB above the median of its spectrum. No fit.

The scanned setting is found by comparing the settings stored with the sweeps: everything that has at
least two different values was varied.

### Highest level (ParamScan)

Highest measured point of every sweep, over the varied setting. Filled = line at least 10 dB above the
background, open = no line. The points are connected, not fitted.

*Total power* shows the sum over the measured span instead (· Δλ/RBW), which also contains the ASE.
*Linear* converts dBm to nW.

*Threshold* (on for threshold measurements) is a **proposal**: a straight line through the points above the
threshold, fitted by least squares to the power in nW, also if dBm is shown. The threshold is where this line
meets the background (dashed), with the error of the fit. The points are chosen automatically: a constant background that
turns into a straight line is fitted to all sweeps, and the points above the kink are used. Without sweeps below the
threshold the background is zero. At least 4
different values are needed, 3 of them above the kink. Move the edges of the red area if the choice is wrong, for
example because the power saturates; *Automatic* goes back. The result depends on this choice, on whether highest
level or total power is used and on the supply voltage being a good measure of the current. More fits are in
[Trend / threshold](#trend--threshold).

For a harmonic series the header names the **dB per doubling**: slope of a straight line through the
levels of the sweeps with a line over log₂ f. −3 dB per doubling means half the level at twice the
frequency.

### Spectrum heatmap (ParamScan)

All spectra over the varied setting, colour = level, no fit. If the sweeps have different spans, they
are interpolated onto one common wavelength axis for this picture only; outside its own span a sweep
is empty. See [Reading the heatmaps](#reading-the-heatmaps).

### Peak wavelength per band (ParamScan)

Highest measured point inside every [grating band](#grating-bands), over the varied setting. No fit, so
the values move in steps of the point spacing; the table *Values* also contains the fitted peak
wavelength of the strongest line. Large points = line at least 10 dB above the background.

*Δλ to strongest sweep*: grey lines ± one point spacing, orange lines ± half the RBW. Smaller
changes mean nothing.

### Peak level per band (ParamScan)

Level of the same points, one curve per grating. Points are connected, not fitted.

### Line width (ParamScan)

Width of the strongest line of every sweep with a line, over the varied setting; reference level and method are those of
the analysis parameters, see [Peak / line width](#peak--line-width). Orange dashed = RBW of the OSA. A
width close to the RBW is mostly the OSA, not the light. In a scan of the OSA resolution the width follows the orange line
as long as the resolution limits it, and stays constant once the line itself is measured. Pink = second measurement.

### Spectra (ParamScan)

Measured spectra of all sweeps, dark to light in the order of the varied setting (at most about 60 are
drawn), without smoothing. Black (white in the dark theme) = chosen sweep, pink = the measurement under
*Compare with*: the sweep with the nearest value of the same setting, else with the same number. Faint
dashed lines = grating bands.

### Photodiode and driver (ParamScan)

Photodiode (CH3) in volts, averaged in steps of 1 ns. Time 0 = the median pulse of all sweeps of the
measurement exceeds 10 % of its height. The driver (CH2, dashed) is scaled with one factor for all
sweeps, so its height can be compared but not read in volts. Pink = second measurement.

*All sweeps* (on for pulse length comparisons) draws the photodiode pulses of all sweeps, dark to light in the order
of the varied setting; at most about 60.

### Photodiode heatmap (ParamScan)

The photodiode traces of all sweeps over the varied setting. *Deviation from median pulse* subtracts the
median of all sweeps at every time (red = more, blue = less light).

## Analysis: Compare

### Compare sweeps

Curves of the ticked sweeps as measured, without smoothing or fit; with many sweeps dark to light in list order.
Black (white in the dark theme) = current sweep. Points at the empty value of the OSA (≤ −110 dBm) are left
out. All driver and photodiode traces are drawn with their own time axis from the file, in volts, so a shift
between two measurements can also come from another trigger setting.

*Normalize to the maximum* divides every curve by its own maximum (spectra: 0 dB): only the shape can be
compared then. The table shows maximum, width and the difference to the first sweep of the list, read like in the
[Plot builder](#plot-builder).

### Plot builder

Curves as measured; the optional steps are done in this order: mean or maximum of the sweeps (in mW,
other wavelength axes are interpolated onto the first), normalising to the own maximum, conversion to dB,
shift per curve. The table below is read from the curve **before** normalising and shifting, and only
inside the x range:

- **maximum at / level**: highest point, no fit.
- **width at −3 dB**: distance of the two crossings at half the power, found by a straight line between
  neighbouring points. No background is subtracted, and the resolution of the OSA is included.
- **width at half height** (photodiode, driver): the same at half the height above the median.
- **Δ to the first**: difference to the first curve. Look at the point spacing before trusting it.

*Values over a parameter* uses the results of the analysis (with the peak fit) instead of the curves.

### Scan values

One value per measurement and grating, taken from the strongest sweep of the band: frequency of this
sweep, f0 = f / N, L = c₀ / (k·n_g·f0), wavelength and level of the highest point. No fit. Points of the
same colour belong to the same grating (less than 0.6 nm apart).

The frequency can only be as exact as the step of the scan. The lasing range (from, to) uses the same
threshold as [Peak level](#peak-level-freqscan) and shows how sharp the resonance is.

### Trend / threshold

Any result over any setting for the selected sweeps. Least squares over the points inside *in X from* … *to*,
all with the same weight:

- **Straight line**: y = a·x + b. **Threshold** x_th = −b/a, where the line meets zero (vertical dashed
  line). Its error follows from the errors of a and b and their correlation (at least 4 points).
- **Through the origin**: y = a·x.
- **Power law**: y = c·x^b, fitted as a straight line in log–log, so it needs positive values, and
  relative deviations count.
- **R²** = 1 means that the line explains everything; for the power law it refers to the logarithms.

For a laser threshold use a **linear** power (mW, not dBm) and choose the range so that it contains
only points above the threshold: points in the flat part pull the line down and shift x_th.

### Compare files

*Mean*: the selected sweeps of a file are averaged in mW on the wavelength axis of the first one and
converted back to dBm. *Peak = 0 dB* and *Peaks on top of each other* move the curves by the highest
measured point (no fit), so a remaining shift can be up to one point spacing. The table gives mean and
standard deviation of the results.

## Analysis: Tools

### Spectra (View)

Measured spectra without changes. The triangle marks the peak: its wavelength comes from the
[peak fit](#the-gaussian-peak-fit), its height is the highest measured point.

### Scope traces (View)

Measured traces in volts, one line style per channel, without averaging. *Current* divides the
electrical pulse by the resistor of the analysis parameters, I = U / R; the voltage drop of the laser is
not subtracted.

### Peak / line width

The complete evaluation of one sweep:

1. **Peak** (triangle): [Gaussian fit](#the-gaussian-peak-fit), unless another method is chosen.
2. **Exclusion zone** (shaded): ± 0.3 nm around the peak at first. These points are not used for the
   baseline.
3. **Baseline** (dashed): polynomial through the marked points in mW, straight line at first; *edges* uses
   everything outside the zone, *local* only the neighbourhood. It is never negative.
4. **Width** (horizontal line): at half of (peak − baseline), crossings found by a straight line between
   neighbouring points, or from a fitted shape. It contains the resolution of the OSA. For a Gaussian
   line w_true ≈ √(w² − RBW²); a line narrower than the RBW cannot be measured.
5. **P_line** = Σ (P − baseline) · Δλ/RBW. **P_FWHM** = the same inside the width (about 76 % of a
   Gaussian line).
6. **Pulse energy** E = P / f, **peak power** = E / (shape factor · pulse duration). This assumes that
   all light is in the pulses.

See [Spectrum evaluation](calculations.md#4-spectrum-evaluation) and
[Pulses](calculations.md#5-pulses-energy-peak-power).

### FBG finder

Curve = highest level of all selected sweeps at every wavelength (transmission: lowest). A grating is a
peak at least 10 dB above the running median (3 nm window) that has at least 3 points and is neither
wider than 2 nm nor narrower than half the RBW. Its wavelength is fitted with the peak method in the
strongest sweep.

For frequency scans the **position** is calculated: f_res = centre of the neighbouring sweeps within 3 dB of
the maximum, weighted with their power; L = c₀ / (k·n_g·f_res/n), corrected for dispersion. The **±** is half
the width of this window plus the effect of 1 ps/(nm·km) error of D. Two gratings closer than their ±
cannot be separated. See [FBG finder](calculations.md#9-fbg-finder).

### Spectra of one round (Hop)

Measured spectra of one round, one colour per frequency. The number in the legend is the fitted peak
wavelength. Sweeps are assigned to the nearest planned frequency, or by their order.

### Value over the rounds (Hop)

The chosen result of every group over the rounds. Points are connected, not fitted. A slow drift of both
groups points to temperature, a difference between the groups to the frequency.

## Measuring

### Live spectrum

The running sweep as measured. With *Live evaluation*: peak ([Gaussian fit](#the-gaussian-peak-fit)), ASE
baseline (straight line beside the peak) and width at half height, the same calculation as in
*Peak / line width* with its first settings. Total power = Σ P · Δλ/RBW. Dashed grey = reference.

### Scope panel

Measured voltages of the last reading, no averaging or evaluation in the program.

### Running frequency scan

Highest measured point of every sweep (no fit) over frequency, wavelength or length. Length:
L = c₀ / (k·n_g·f) with the frequency as set, without dividing by a harmonic. One curve per pulse width,
because levels of different pulses cannot be compared. *Strongest per frequency* keeps the strongest repetition of each
frequency.

### Running frequency hop

Left the last spectrum of every frequency, right the wavelength of its highest point over the time since
the first sweep. No fit, so the wavelength moves in steps of the point spacing.

### Instrument window and overview

Last spectrum and last scope traces as read from the instruments. Long spectra are thinned out for
drawing in a way that keeps every minimum and maximum. No fit; the figures beside the plots come from the
live evaluation, see [Live spectrum](#live-spectrum).
