# Calculations

Every calculation with formula, assumptions and tests. Results were compared with the previous
programs (single sweep, parameter scan, frequency scan). **Change** marks
differences to the previous programs with their impact.

Line width, P_FWHM, P_total, P_total−ASE (edges and local baseline), scope pulse FWHM and the
frequency-scan length map (f_GF, L, Δt, L_DS) are identical to the previous viewer.

## 1. Detection limit and noise floor — `analysis.peak`

- Points at or below the lowest OSA value (MS9740A: −120 dBm) are excluded from noise floor,
  fits, baseline and centroid.
- Noise floor = median of the valid points in mW; SNR = P_peak[dBm] − 10·log10(floor[mW]).
- **Change:** the previous viewer used all points. In wide scans most points can be at
  −120 dBm, so floor = −120 dBm and the SNR was far too high. Lasing classification and
  crosstalk upper bounds change accordingly. Narrow spectra are not affected.

## 2. Peak wavelength — `analysis.peak`

| Method | Formula |
|---|---|
| raw | λ[argmax P]; resolution = point spacing |
| gaussian | ln(P − floor) = a + b·x + c·x² over the contiguous points above 50 % of (P − floor), weights P − floor (Caruana & Guo); x0 = −b/(2c), σ = √(−1/(2c)), FWHM = 2.3548·σ; 1σ uncertainty from the covariance |
| lorentzian | least squares P − floor = A / (1 + ((λ − λ0)/γ)²) over points above 10 %; FWHM = 2γ |
| centroid | λ_c = Σ λ_i (P_i − floor) / Σ (P_i − floor), contiguous points above 50 % |

If a method fails, the raw maximum is reported with a warning. Uncertainties are statistical
only (without the absolute OSA wavelength accuracy).

## 3. Line shapes and widths — `analysis.lineshape`

Width at a fraction f of the peak height: Gaussian 2σ√(2 ln(1/f)), Lorentzian 2γ√(1/f − 1),
sech² 2T·arccosh(1/√f). Levels: FWHM/50 %, −3 dB (= 50.1 %), −10 dB, 1/e², any % or dB.

## 4. Spectrum evaluation — `analysis.spectrum`

1. **Baseline** (ASE): polynomial of order 0–2 fitted to the valid points outside an exclusion
   zone; ``edges`` (up to the span edges) or ``local`` (fit zone next to the peak) or ``none``;
   zone = k_exclude·fwhm_estimate (default 3 × 0.1 nm), fixed half width, or explicit range;
   clipped at 0.
2. **Line width** at level f of max(P − B) from the data (linear interpolation of the crossings)
   or from a Gaussian/Lorentzian/sech² fit.
3. **RBW**: measured width is an upper bound; Gaussian deconvolution w_true ≈ √(w² − RBW²);
   ``resolution_limited`` if w_true < RBW.
4. **Oversampling**: factor Δλ/RBW if RBW > threshold·Δλ (threshold default 1.0; **Change:**
   the old FWHM tool used 1.1 and assumed RBW = 0.03 nm when it was missing; now a warning).
   P_total = Σ P_i·f, P_line = Σ max(P_i − B_i, 0)·f, P_window = P_line inside [λ_L, λ_R]
   (Gaussian: P_window ≈ 76 % of P_line). RBW and the number of points can be typed in instead
   of read from the file; then Δλ = span / (points − 1).
5. **Live "total power" of the measurement program** (AIO Control): it summed the points without
   Δλ/RBW → too high by RBW/Δλ. Only shown, never saved.

## 5. Pulses, energy, peak power — `analysis.pulse`

- Pulse FWHM: half level = low + (max − low)/2, low = minimum (default, as before) or baseline
  (median outside the pulse; option).
- τ_eff = ∫max(v − baseline, 0) dt / (max − baseline) — "measured pulse shape".
- Delay electrical → optical: difference of the 50 % rising edges (only meaningful if both
  channels come from the same acquisition).
- E = P_avg / f_rep; P_peak = E / (k·τ), k = 1 (rect), 1.0645 (Gaussian), 1.1346 (sech²), or
  P_peak = E / τ_eff. Works with both P_window and P_line, and with manually entered P_avg/τ.
- Current = U / R (optional, R default 22 Ω, voltage drop at the load not subtracted).
  The old correction factor is never used.

## 6. Resonator — `analysis.resonator`

L = c₀ / (k·n_g·f₀), k = 2 linear, 1 ring / single pass; n_g default 1.468.
Δt = D·(k·L_ref)·(λ − λ_ref), ToF_DS = 1/f₀ − Δt, L_DS = c₀·ToF_DS/(k·n_g); λ_ref = wavelength
at which n_g is valid (default 1550 nm). Harmonics: allowed n closest to f/f₀,ref (log distance),
tolerance 3 % (from fiber length) or 0.2 % (from a reference frequency).
**Change:** the measurement program used n_g = 1.462 (lengths about 0.4 % longer).

## 7. Frequency scan — `analysis.freqscan`

Peak per sweep, sorted by frequency; f_GF = f/n; length map as in §6; gratings: strongest point
within ±Δλ/2 of each nominal wavelength. **Change:** points are assigned to gratings with the
same ±Δλ/2 (the old viewer coloured/assigned with ±Δλ). Crosstalk XT = P_h − P_g in the resonant
sweep of g, upper bound if P_h < floor + 3 dB (floor without detection-limit points).

### FreqScan — `analysis.freqscan_dt`

Grating band G: argmax of the level in G ± 0.6 nm per sweep (≥ 3 points; points ≤ −110 dBm are
empty). ref_G = 20th percentile of the band peak over the valid sweeps; lasing if
P ≥ ref_G + 10 dB. f_ref = frequency of the strongest lasing sweep of the reference band;
N = round(f_ref / b), b = c₀ / (k·n_g·L) from the fiber length, or the typed-in base frequency
with the smaller |f_ref/b − N|;
f0 = f_ref / N; Δt = (f − f_ref) / (f_ref · f0); ΔL = Δt · c₀ / (2 · 1.468). Photodiode: mean
per 1-ns bin; window from 100 ns before to 150 ns after the region where the median pulse is
above 10 % of its amplitude; colour scale 0.5th percentile … maximum (spectra: 5th percentile …
maximum). Lasing windows: lasing sweeps of one band sorted by Δt relative to the band's own
strongest sweep, gaps ≤ max(3 steps, 1.5 ns) bridged, windows of one sweep dropped.

**Centre wavelength (CWL)** of a lasing band: outermost points of the band with P ≥ P_max / 10^0.3
(−3 dB, in mW); each edge linearly interpolated to the next point outside; CWL = (λ_left + λ_right) / 2.
**Steps**: |difference| between sweeps that are neighbours on the frequency axis and both lase, compared
with max(RBW, point spacing).

### Parameter scans, single spectra and plots — `apps.analyze.series`, `apps.analyze.plot_spec`

- Varied setting: every setting with at least two different values. Generator frequencies whose
  largest value is ≥ 1.5 times the smallest are drawn over log₂ f.
- A sweep has a line if P_max ≥ median(P) + 10 dB.
- Bands: peaks of the max-hold spectrum ≥ 10 dB above its median, at least twice the half width
  (0.6 nm) apart. The peaks per band are measured points. Sweeps with different spans are
  interpolated on one axis only to find the bands and to draw the heatmap.
- Change per doubling: slope of the straight line through P_max [dBm] over log₂ f, only sweeps with
  a line.
- Plot builder: mean of spectra in mW. Width of a spectrum between the linear crossings at half the
  maximum power (−3 dB, no baseline subtracted, includes the OSA resolution); of a scope trace at
  half the height above its median. Both inside the chosen x range; differences refer to the first
  curve.
- Scan values: strongest sweep of every band; L = c₀ / (k·n_g·f0). Gratings of two measurements are
  the same if their bands are less than 0.6 nm apart.

## 8. Classification, multi-peak, series — `analysis.classify`, `analysis.series`

- Lasing: ``no_peak`` (SNR < 6 dB or width < RBW/2), ``ase`` (width > 0.5 nm), ``unclear`` (no
  fit), else ``lasing``.
- Multi-peak finder: local maxima above a level, minimum distance in nm, optional prominence.
- Multi-frequency hop: sweeps assigned to the nearest plan frequency (relative tolerance 1e-6);
  without frequency by their position in the sequence. **Change:** replaces "odd = A, even = B".
- Trend fits: linear with threshold x_th = −b/a and σ by error propagation; through the origin;
  power law in log-log; R².

## 9. FBG finder — `analysis.fbg_finder`

1. Floor = running median (3 nm) of the points above the detection limit; if most points of the
   window are at the detection limit, the median of all valid points of the sweep.
2. Lines: local maxima of h = P − floor (dips: floor − P) with h ≥ h_min (default 10 dB),
   prominence ≥ h_min/2, at least the *separation* (default 0.5 nm) apart, at least 3
   neighbouring points above h/2, FWHM between RBW/2 and the maximum width (default 2 nm).
3. Wavelength with the selected peak method (§2) within ± 1.5 widths; width = FWHM of the linear
   |P − floor| (includes the OSA resolution).
4. Every sweep is searched on its own; a line closer than the separation to the last wavelength
   of a known grating belongs to it, so slow drifts are followed.
5. Position (frequency scans): f_res = power-weighted centre of the neighbouring sweeps within
   3 dB of the maximum; L = c₀ / (k·n_g·f_res/n), dispersion-corrected as in §6; ΔL = L − min(L);
   ± = half the width of that window as a length (at least one frequency step) plus the effect of
   1 ps/(nm·km) uncertainty of D over the wavelength distance to the nearest grating (0.04 m for
   10 km and 20 nm). Two gratings closer together than their combined range are marked as not
   resolved. Not included: gain competition (gratings that lase in turn cut each other's window
   and shift f_res) and temperature drift of the fiber during the scan. Assumes that the gratings are mirrors of the
   resonator and resonant at the same harmonic n. A window at the edge of the scan is marked.

## 10. Temperature and strain — `analysis.sensing`

Not shown in the program at the moment (decision E17).

λ − λ₀ = K₁·x + K₂·x², x = value − value₀; solved for x with the root next to the straight line,
x = 2Δλ / (K₁ + √(K₁² + 4K₂Δλ)). Typical values without calibration: K₁ = 6.67·10⁻⁶/°C · λ₀
(10.3 pm/°C at 1550 nm) and 0.78·10⁻⁶/µε · λ₀ (1.21 pm/µε), Kersey et al., J. Lightwave Technol.
15 (1997) 1442; real gratings differ by several percent. Calibration fit: least squares over the
known values, 1σ of K₁ from the covariance, residual as RMS. One grating cannot separate
temperature and strain: 1 °C looks like about 8.6 µε.

## Tests

`tests/test_peak.py`, `tests/test_spectrum.py`, `tests/test_evaluations.py`: synthetic Gaussian,
Lorentzian and sech² lines with known centre and width, flat spectra with known power, Gaussian
pulses with known FWHM and τ_eff, known resonator lengths, dispersion delays, harmonics,
threshold fits and hop sequences.
