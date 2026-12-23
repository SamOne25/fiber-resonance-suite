"""All calculations of Fiber Resonance Suite, usable as a plain Python library without a GUI.

Every function takes explicit parameters; results that need explanation carry a processing
log (method, formula, parameters, intermediate values, warnings). Formulas, assumptions and
changes against the previous programs are documented in ``docs/calculations.md``.

Modules:

* :mod:`.protocol`  - processing log
* :mod:`.peak`      - detection limit, noise floor, peak (raw, Gaussian, Lorentzian, centroid)
* :mod:`.lineshape` - Gaussian/Lorentzian/sech² shapes, widths at any level, shape fits
* :mod:`.spectrum`  - ASE baseline, line width, RBW handling, optical powers
* :mod:`.pulse`     - scope pulse (FWHM, baseline, τ_eff, delay), energy, peak power
* :mod:`.resonator` - frequency ↔ length, resonator types, harmonics, dispersion
* :mod:`.freqscan`  - frequency scan: peak scan, gratings, length map, heatmap, crosstalk
* :mod:`.classify`  - lasing classification, multi-peak finder
* :mod:`.series`    - multi-frequency hop grouping, trend and threshold fits
* :mod:`.fbg_finder` - gratings in one or many spectra: wavelength, level, width, position
* :mod:`.sensing`   - peak shift to temperature or strain, calibration fit
"""
