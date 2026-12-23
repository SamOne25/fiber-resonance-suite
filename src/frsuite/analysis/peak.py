"""Peak wavelength of a spectrum: raw maximum, Gaussian fit, centroid.

Detection limit
    The OSA returns a fixed lowest value when the signal is below its range (MS9740A:
    -120 dBm). Such points carry no information. :func:`valid_mask` excludes them from the
    noise floor, the fits and the centroid (decision E10). In the frequency scan files of
    March 2026, 88 % of all points are at this limit.

Noise floor
    Median of the *valid* points in linear power (mW). Using all points including the
    detection limit (as the old viewer did) puts the floor at -120 dBm and overestimates the
    signal-to-noise ratio.

Methods:
    ``raw``       index of the largest valid point; resolution = point spacing.
    ``gaussian``  parabola fitted to ln(P - floor) over the contiguous points above half of
                  the peak height, weighted with (P - floor) (Caruana & Guo); the vertex is the
                  Gaussian centre. Unchanged from the old viewer apart from the floor.
    ``lorentzian`` least-squares Lorentzian fit to (P - floor) around the peak (points above
                  10 % of the height); centre and 1σ uncertainty from the covariance.
    ``centroid``  power-weighted mean wavelength of the contiguous points above a level
                  (default 50 %) after subtracting the floor.

If the selected method fails (too few points, no peak above the floor), the result falls back
to the raw maximum and says so (``fallback=True`` and a warning in the log).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from frsuite.analysis.lineshape import fit_shape
from frsuite.analysis.protocol import ProcessingLog

__all__ = [
    "DEFAULT_DETECTION_LIMIT_DBM",
    "PeakResult",
    "find_peak",
    "noise_floor_mw",
    "peak_centroid",
    "peak_gaussian",
    "peak_lorentzian",
    "peak_raw",
    "valid_mask",
]

ArrayLike = npt.ArrayLike
FloatArray = npt.NDArray[np.float64]

DEFAULT_DETECTION_LIMIT_DBM = -120.0
"""Lowest value of the Anritsu MS9740A (confirmed); overridden by the device profile later."""

FWHM_PER_SIGMA = 2.0 * np.sqrt(2.0 * np.log(2.0))  # 2.3548...
MIN_FIT_POINTS = 5


@dataclass
class PeakResult:
    """Peak of one spectrum.

    Attributes:
        wavelength_nm: Peak wavelength (from the method used, or raw maximum on fallback).
        power_dbm: Level at the raw maximum.
        method: Method actually used (``raw``, ``gaussian``, ``centroid``).
        index: Index of the raw maximum.
        uncertainty_nm: Statistical 1σ uncertainty of the wavelength (Gaussian fit only).
            Does not include the absolute wavelength accuracy of the OSA.
        fwhm_nm: Width of the fitted Gaussian (Gaussian fit only; limited by the OSA
            resolution, see ``docs/calculations.md``).
        floor_mw: Noise floor used.
        snr_db: Raw maximum above the floor in dB.
        n_points: Points used by the method.
        fallback: True if the selected method failed and the raw maximum is reported.
        log: How the result was calculated.
    """

    wavelength_nm: float
    power_dbm: float
    method: str
    index: int
    uncertainty_nm: float | None = None
    fwhm_nm: float | None = None
    floor_mw: float | None = None
    snr_db: float | None = None
    n_points: int = 1
    fallback: bool = False
    log: ProcessingLog = field(default_factory=lambda: ProcessingLog("raw maximum"))


def valid_mask(
    power_dbm: ArrayLike, limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM
) -> npt.NDArray[np.bool_]:
    """True for finite points above the detection limit (``None`` = no limit)."""
    p = np.asarray(power_dbm, dtype=float)
    ok: npt.NDArray[np.bool_] = np.isfinite(p)
    if limit_dbm is not None:
        ok &= p > limit_dbm + 1e-9
    return ok


def noise_floor_mw(power_mw: ArrayLike, mask: npt.NDArray[np.bool_] | None = None) -> float:
    """Noise floor = median of the valid points in mW (``nan`` if there are none)."""
    y = np.asarray(power_mw, dtype=float)
    if mask is not None:
        y = y[mask]
    y = y[np.isfinite(y)]
    return float(np.median(y)) if y.size else float("nan")


def _prepare(
    wl_nm: ArrayLike, power_dbm: ArrayLike, limit_dbm: float | None
) -> tuple[FloatArray, FloatArray, FloatArray, npt.NDArray[np.bool_]]:
    x = np.asarray(wl_nm, dtype=float)
    p = np.asarray(power_dbm, dtype=float)
    if x.shape != p.shape or x.ndim != 1:
        raise ValueError("Wavelength and power must be 1-D arrays of equal length.")
    return x, p, 10.0 ** (p / 10.0), valid_mask(p, limit_dbm)


def peak_raw(
    wl_nm: ArrayLike, power_dbm: ArrayLike, limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM
) -> PeakResult:
    """Largest valid point.

    Raises:
        ValueError: If no point is above the detection limit.
    """
    x, p, mw, ok = _prepare(wl_nm, power_dbm, limit_dbm)
    if not ok.any():
        raise ValueError("No point above the detection limit.")
    i = int(np.argmax(np.where(ok, p, -np.inf)))
    floor = noise_floor_mw(mw, ok)
    snr = float(p[i] - 10.0 * np.log10(floor)) if floor > 0 else None
    log = ProcessingLog("raw maximum", "λ_peak = λ[argmax P]", {"detection_limit_dBm": limit_dbm})
    step = float(np.mean(np.abs(np.diff(x)))) if x.size > 1 else float("nan")
    log.step("point spacing", step * 1e3, "pm")
    log.step("valid points", int(ok.sum()))
    log.step("noise floor (median of valid points)", floor, "mW")
    return PeakResult(float(x[i]), float(p[i]), "raw", i, floor_mw=floor, snr_db=snr, log=log)


def _contiguous_above(y: FloatArray, i: int, level: float) -> tuple[int, int]:
    lo = i
    while lo > 0 and y[lo - 1] > level:
        lo -= 1
    hi = i
    while hi < y.size - 1 and y[hi + 1] > level:
        hi += 1
    return lo, hi


def peak_gaussian(
    wl_nm: ArrayLike, power_dbm: ArrayLike, limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM
) -> PeakResult:
    """Gaussian fit of the peak wavelength (log-parabola, Caruana & Guo).

    ln(P - floor) is a parabola a + b·x + c·x² for a Gaussian peak; centre x0 = -b / (2c),
    σ = sqrt(-1 / (2c)), FWHM = 2·sqrt(2 ln 2)·σ. Weights (P - floor) account for the
    variance of ln P ∝ 1/P². Uncertainty of x0 by error propagation from the fit covariance.

    Raises:
        ValueError: If the fit is not possible; the message says why.
    """
    raw = peak_raw(wl_nm, power_dbm, limit_dbm)
    x, _, mw, ok = _prepare(wl_nm, power_dbm, limit_dbm)
    floor = raw.floor_mw if raw.floor_mw is not None else float("nan")
    yc = np.where(ok, mw - floor, 0.0)
    i = raw.index
    if not yc[i] > 0:
        raise ValueError("no peak above the noise floor")
    lo, hi = _contiguous_above(yc, i, 0.5 * yc[i])
    if hi - lo + 1 < 3:  # take the neighbours to get at least 3 points
        lo, hi = max(i - 1, 0), min(i + 1, x.size - 1)
    sel = np.arange(lo, hi + 1)
    sel = sel[(yc[sel] > 0) & ok[sel]]
    n = int(sel.size)
    if n < 3:
        raise ValueError(f"only {n} points in the peak (point spacing too large)")
    xs = x[sel] - x[i]
    ly = np.log(yc[sel])
    w = yc[sel]
    if n >= 4:
        coef, cov = np.polyfit(xs, ly, 2, w=w, cov=True)
    else:
        coef, cov = np.polyfit(xs, ly, 2, w=w), None
    c, b, _ = (float(v) for v in coef)
    if not c < 0:
        raise ValueError("fit is not Gaussian (no downward curvature)")
    x0 = -b / (2.0 * c)
    if abs(x0) > max(abs(xs[0]), abs(xs[-1])):
        raise ValueError("fitted centre lies outside the peak")
    sigma = float(np.sqrt(-1.0 / (2.0 * c)))
    err = None
    if cov is not None:
        jac = np.array([b / (2.0 * c**2), -1.0 / (2.0 * c), 0.0])
        err = float(np.sqrt(max(float(jac @ cov @ jac), 0.0)))
    log = ProcessingLog(
        "gaussian fit (log-parabola, Caruana & Guo)",
        "ln(P − floor) = a + b·x + c·x²;  x0 = −b/(2c);  σ = √(−1/(2c));  FWHM = 2√(2 ln2)·σ",
        {
            "detection_limit_dBm": limit_dbm,
            "points": "contiguous above 50 % of (P − floor)",
            "weights": "P − floor",
        },
    )
    log.steps.extend(raw.log.steps)
    log.step("points in fit", n)
    log.step("shift from raw maximum", x0 * 1e3, "pm")
    log.step("σ", sigma * 1e3, "pm")
    if err is not None:
        log.step("1σ uncertainty of centre", err * 1e3, "pm")
    else:
        log.warn("uncertainty not available (fewer than 4 points)")
    if n < MIN_FIT_POINTS:
        log.warn(f"only {n} points above half maximum; use a smaller span or more points")
    log.warn("uncertainty is statistical only; absolute OSA wavelength accuracy not included")
    return PeakResult(
        float(x[i] + x0),
        raw.power_dbm,
        "gaussian",
        i,
        err,
        FWHM_PER_SIGMA * sigma,
        floor,
        raw.snr_db,
        n,
        False,
        log,
    )


def peak_centroid(
    wl_nm: ArrayLike,
    power_dbm: ArrayLike,
    limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM,
    level: float = 0.5,
) -> PeakResult:
    """Power-weighted centroid: λ_c = Σ λ_i (P_i − floor) / Σ (P_i − floor).

    Uses the contiguous points around the raw maximum where (P − floor) exceeds
    ``level`` × its maximum.

    Raises:
        ValueError: If there is no peak above the floor or ``level`` is not in (0, 1).
    """
    if not 0.0 < level < 1.0:
        raise ValueError("level must be between 0 and 1")
    raw = peak_raw(wl_nm, power_dbm, limit_dbm)
    x, _, mw, ok = _prepare(wl_nm, power_dbm, limit_dbm)
    floor = raw.floor_mw if raw.floor_mw is not None else float("nan")
    yc = np.where(ok, mw - floor, 0.0)
    i = raw.index
    if not yc[i] > 0:
        raise ValueError("no peak above the noise floor")
    lo, hi = _contiguous_above(yc, i, level * yc[i])
    sel = np.arange(lo, hi + 1)
    wts = yc[sel]
    xc = float(np.sum(x[sel] * wts) / np.sum(wts))
    log = ProcessingLog(
        "centroid",
        "λ_c = Σ λ_i (P_i − floor) / Σ (P_i − floor)",
        {"detection_limit_dBm": limit_dbm, "level": level},
    )
    log.steps.extend(raw.log.steps)
    log.step("points used", int(sel.size))
    if sel.size < 3:
        log.warn("fewer than 3 points; centroid ≈ raw maximum")
    return PeakResult(
        xc, raw.power_dbm, "centroid", i, None, None, floor, raw.snr_db, int(sel.size), False, log
    )


def peak_lorentzian(
    wl_nm: ArrayLike, power_dbm: ArrayLike, limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM
) -> PeakResult:
    """Lorentzian fit: P − floor = A / (1 + ((λ − λ0)/γ)²); FWHM = 2γ.

    Raises:
        ValueError: If the fit is not possible.
    """
    raw = peak_raw(wl_nm, power_dbm, limit_dbm)
    x, _, mw, ok = _prepare(wl_nm, power_dbm, limit_dbm)
    floor = raw.floor_mw if raw.floor_mw is not None else float("nan")
    yc = np.where(ok, mw - floor, 0.0)
    fit = fit_shape(x, yc, "lorentzian")
    if abs(fit.x0 - x[raw.index]) > 0.5 * fit.width() + 2 * float(np.mean(np.abs(np.diff(x)))):
        raise ValueError("fitted centre lies outside the peak")
    log = ProcessingLog(
        "lorentzian fit (least squares)",
        "P − floor = A / (1 + ((λ − λ0)/γ)²);  FWHM = 2γ",
        {"detection_limit_dBm": limit_dbm, "points": "contiguous above 10 % of (P − floor)"},
    )
    log.steps.extend(raw.log.steps)
    log.step("points in fit", fit.n_points)
    if fit.x0_err is not None:
        log.step("1σ uncertainty of centre", fit.x0_err * 1e3, "pm")
    log.warn("uncertainty is statistical only; absolute OSA wavelength accuracy not included")
    return PeakResult(
        fit.x0,
        raw.power_dbm,
        "lorentzian",
        raw.index,
        fit.x0_err,
        fit.width(),
        floor,
        raw.snr_db,
        fit.n_points,
        False,
        log,
    )


def find_peak(
    wl_nm: ArrayLike,
    power_dbm: ArrayLike,
    method: str = "gaussian",
    limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM,
) -> PeakResult:
    """Peak with the selected method; falls back to the raw maximum if the method fails.

    Args:
        wl_nm: Wavelength axis [nm].
        power_dbm: Power [dBm].
        method: ``"gaussian"``, ``"lorentzian"``, ``"centroid"`` or ``"raw"``.
        limit_dbm: Detection limit of the OSA (``None`` = no limit).

    Raises:
        ValueError: For an unknown method or if no point is above the detection limit.
    """
    funcs = {
        "gaussian": peak_gaussian,
        "lorentzian": peak_lorentzian,
        "centroid": peak_centroid,
        "raw": peak_raw,
    }
    if method not in funcs:
        raise ValueError(f"Unknown peak method '{method}'.")
    try:
        return funcs[method](wl_nm, power_dbm, limit_dbm)
    except ValueError as exc:
        if method == "raw":
            raise
        result = peak_raw(wl_nm, power_dbm, limit_dbm)
        result.fallback = True
        result.log.warn(f"{method} not possible ({exc}); raw maximum used instead")
        return result
