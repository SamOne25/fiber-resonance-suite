"""Frequency scan evaluation: peak per sweep, gratings, length map, heatmap, crosstalk.

Input: the generator frequency of every sweep (from the sweep settings) and the spectra.

* **Peak scan**: peak of every sweep (method selectable, see :mod:`.peak`), sorted by
  frequency. Sweeps without a valid frequency are left out and counted.
* **Fundamental frequency**: f_GF = f / n (divider n = harmonic, manual or automatic).
* **Length map** for every point: ToF = 1 / f_GF, L = c₀·ToF / (k·n_g), dispersion-corrected
  ToF_DS = ToF − Δt(L_ref, λ_peak), L_DS, ΔL = L_DS − L_ref (see :mod:`.resonator`). L_ref is the
  length of the reference point (default: its own length).
* **Gratings**: for every nominal Bragg wavelength the strongest point with
  |λ_peak − λ_nom| ≤ Δλ/2 becomes the grating centre. Points are assigned to a grating with the
  *same* half window Δλ/2. **Change:** the previous viewer used ±Δλ/2 for detection but ±Δλ
  for colouring and table assignment (inconsistent).
* **Heatmap**: every spectrum row on the length axis (raw or dispersion-corrected per
  wavelength).
* **Crosstalk**: in the resonant sweep of grating g, the level at every other grating h
  (maximum within ±Δλ/2): XT = P_h − P_g [dB]. If P_h is less than ``floor_margin_db`` above the
  noise floor (valid points only), the value is only an upper bound.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from frsuite.analysis.peak import (
    DEFAULT_DETECTION_LIMIT_DBM,
    find_peak,
    noise_floor_mw,
    valid_mask,
)
from frsuite.analysis.resonator import C0, ResonatorSettings, dispersion_delay_s

__all__ = [
    "CrosstalkCell",
    "CrosstalkRow",
    "FreqScanData",
    "LengthMap",
    "assign_gratings",
    "crosstalk",
    "detect_gratings",
    "heatmap",
    "length_map",
    "prepare_frequency_scan",
]

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


@dataclass
class FreqScanData:
    """Peak of every sweep with a valid frequency, sorted by frequency.

    Attributes:
        sweep_index: Original sweep index of each point.
        f_hz: Generator frequency.
        peak_dbm: Level at the raw maximum.
        peak_nm: Peak wavelength (selected method, raw maximum on fallback).
        peak_raw_nm: Raw maximum wavelength.
        peak_err_nm: 1σ uncertainty (NaN if not available).
        snr_db: Raw maximum above the noise floor.
        fit_fwhm_nm: Width of the peak fit (NaN if not available).
        n_invalid: Sweeps left out (no frequency or no valid point).
        warnings: Messages about the data.
    """

    sweep_index: IntArray
    f_hz: FloatArray
    peak_dbm: FloatArray
    peak_nm: FloatArray
    peak_raw_nm: FloatArray
    peak_err_nm: FloatArray
    snr_db: FloatArray
    fit_fwhm_nm: FloatArray
    n_invalid: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def n(self) -> int:
        """Number of points."""
        return int(self.f_hz.size)

    def f_fundamental(self, divider: float) -> FloatArray:
        """f_GF = f / n."""
        return self.f_hz / float(divider)


def prepare_frequency_scan(
    frequencies_hz: Sequence[float | None],
    spectra: npt.ArrayLike,
    peak_method: str = "gaussian",
    detection_limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM,
) -> FreqScanData:
    """Determine the peak of every sweep and sort by frequency.

    Args:
        frequencies_hz: Frequency per sweep (``None``/NaN if missing).
        spectra: Array (sweeps, points, ≥2): wavelength [nm], power [dBm].
        peak_method: Method for the peak wavelength.
        detection_limit_dbm: OSA detection limit.
    """
    sp = np.asarray(spectra, dtype=float)
    rows: list[tuple[int, float, float, float, float, float, float, float]] = []
    n_invalid = n_fallback = 0
    for i, f in enumerate(frequencies_hz):
        if f is None or not np.isfinite(f) or f <= 0 or i >= sp.shape[0]:
            n_invalid += 1
            continue
        x, p = sp[i, :, 0], sp[i, :, 1]
        ok = np.isfinite(x)
        try:
            r = find_peak(x[ok], p[ok], peak_method, detection_limit_dbm)
        except ValueError:
            n_invalid += 1
            continue
        n_fallback += r.fallback
        raw_nm = float(x[ok][r.index])
        rows.append(
            (
                i,
                float(f),
                r.power_dbm,
                r.wavelength_nm,
                raw_nm,
                r.uncertainty_nm if r.uncertainty_nm is not None else np.nan,
                r.snr_db if r.snr_db is not None else np.nan,
                r.fwhm_nm if r.fwhm_nm is not None else np.nan,
            )
        )
    rows.sort(key=lambda t: t[1])
    table = np.asarray(rows, dtype=float).reshape(-1, 8)
    data = FreqScanData(
        sweep_index=table[:, 0].astype(np.int64),
        f_hz=table[:, 1],
        peak_dbm=table[:, 2],
        peak_nm=table[:, 3],
        peak_raw_nm=table[:, 4],
        peak_err_nm=table[:, 5],
        snr_db=table[:, 6],
        fit_fwhm_nm=table[:, 7],
        n_invalid=n_invalid,
    )
    if n_invalid:
        data.warnings.append(f"{n_invalid} sweeps without valid frequency or spectrum left out")
    if n_fallback:
        data.warnings.append(f"{peak_method} not possible in {n_fallback} sweeps; raw maximum used")
    if data.n < 2:
        data.warnings.append("a frequency scan needs at least two points")
    return data


@dataclass
class LengthMap:
    """Length map of all points (arrays in the order of :class:`FreqScanData`)."""

    f_fundamental_hz: FloatArray
    tof_s: FloatArray
    length_m: FloatArray
    length_ref_m: FloatArray
    dispersion_delay_s: FloatArray
    tof_corrected_s: FloatArray
    length_corrected_m: FloatArray

    @property
    def delta_length_m(self) -> FloatArray:
        """ΔL = L_DS − L_ref."""
        return self.length_corrected_m - self.length_ref_m


def length_map(
    data: FreqScanData,
    settings: ResonatorSettings,
    divider: float = 1.0,
    reference_index: int | None = None,
) -> LengthMap:
    """Length and dispersion-corrected length for every point (formulas in the module docstring).

    Args:
        data: Prepared scan.
        settings: Resonator parameters.
        divider: Harmonic n (f_GF = f / n).
        reference_index: Index (in ``data``) of the reference point; ``None`` uses each point's
            own length as L_ref.
    """
    f_gf = data.f_fundamental(divider)
    tof = 1.0 / f_gf
    denom = settings.k * settings.group_index
    length = C0 * tof / denom
    l_ref = (
        np.full_like(length, length[reference_index])
        if reference_index is not None
        else length.copy()
    )
    dt = dispersion_delay_s(l_ref, data.peak_nm, settings)
    tof_ds = tof - dt
    return LengthMap(f_gf, tof, length, l_ref, dt, tof_ds, C0 * tof_ds / denom)


def detect_gratings(
    peak_nm: FloatArray,
    peak_dbm: FloatArray,
    nominal_nm: Sequence[float],
    window_nm: float,
    hidden: Sequence[float] = (),
) -> list[tuple[float, int]]:
    """Centre of each grating: strongest point within ±window/2 of its nominal wavelength.

    Returns:
        Sorted list of (centre wavelength, point index); gratings without points or in
        ``hidden`` are skipped.
    """
    centres: list[tuple[float, int]] = []
    for nom in nominal_nm:
        if any(abs(nom - h) < 1e-9 for h in hidden):
            continue
        idx = np.where(np.abs(peak_nm - nom) <= window_nm / 2.0)[0]
        if idx.size:
            best = int(idx[np.argmax(peak_dbm[idx])])
            centres.append((float(peak_nm[best]), best))
    return sorted(centres)


def assign_gratings(
    peak_nm: FloatArray, centres: Sequence[tuple[float, int]], window_nm: float
) -> IntArray:
    """Grating number of every point (index into ``centres``), -1 if none within ±window/2."""
    out = np.full(peak_nm.shape, -1, dtype=np.int64)
    for g, (lam, _) in enumerate(centres):
        hit = (np.abs(peak_nm - lam) <= window_nm / 2.0) & (out < 0)
        out[hit] = g
    return out


def heatmap(
    spectra_sorted: npt.ArrayLike,
    lmap: LengthMap,
    settings: ResonatorSettings,
    corrected: bool = False,
) -> tuple[FloatArray, FloatArray]:
    """X (wavelength) and Y (length) matrices for a heatmap of all spectra.

    Args:
        spectra_sorted: Spectra in the order of the scan data (rows = points).
        lmap: Length map of the same points.
        settings: Resonator parameters.
        corrected: Dispersion-corrected length per wavelength instead of the raw length.
    """
    sp = np.asarray(spectra_sorted, dtype=float)
    x = sp[:, :, 0]
    tof = lmap.tof_s[:, None] * np.ones_like(x)
    denom = settings.k * settings.group_index
    if not corrected:
        return x, C0 * tof / denom
    dt = dispersion_delay_s(lmap.length_ref_m[:, None], x, settings)
    return x, C0 * (tof - dt) / denom


@dataclass
class CrosstalkCell:
    """Level of a neighbouring grating relative to the resonant one."""

    db: float
    percent: float
    upper_bound: bool
    level_dbm: float


@dataclass
class CrosstalkRow:
    """One resonant grating and the levels of all others in its sweep."""

    centre_nm: float
    point_index: int
    level_dbm: float
    floor_dbm: float
    cells: dict[float, CrosstalkCell]


def crosstalk(
    spectra_sorted: npt.ArrayLike,
    centres: Sequence[tuple[float, int]],
    window_nm: float,
    floor_margin_db: float = 3.0,
    detection_limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM,
) -> list[CrosstalkRow]:
    """Crosstalk matrix between the detected gratings (see module docstring).

    The noise floor is the median of the valid points (detection limit excluded). **Change:**
    the previous viewer used the median of all points, which in wide spans was the
    detection limit itself, so almost no value was marked as an upper bound.
    """
    sp = np.asarray(spectra_sorted, dtype=float)
    rows: list[CrosstalkRow] = []
    for lam_g, k_g in centres:
        x, y = sp[k_g, :, 0], sp[k_g, :, 1]
        ok = valid_mask(y, detection_limit_dbm)
        floor_mw = noise_floor_mw(10.0 ** (y / 10.0), ok)
        floor = 10.0 * np.log10(floor_mw) if floor_mw > 0 else float("nan")

        def level(lam: float, x: FloatArray = x, y: FloatArray = y) -> float:
            w = np.abs(x - lam) <= window_nm / 2.0
            return float(np.nanmax(y[w])) if w.any() else float("nan")

        p_g = level(lam_g)
        cells: dict[float, CrosstalkCell] = {}
        for lam_h, _ in centres:
            if lam_h == lam_g:
                continue
            p_h = level(lam_h)
            upper = bool(p_h - floor < floor_margin_db)
            if upper:  # empty points (detection limit) lie far below what can be measured
                p_h = max(p_h, floor)
            db = p_h - p_g
            cells[lam_h] = CrosstalkCell(db, 100.0 * 10.0 ** (db / 10.0), upper, p_h)
        rows.append(CrosstalkRow(lam_g, k_g, p_g, floor, cells))
    return rows
