"""Spectral evaluation: ASE baseline, line width at any level, RBW handling and optical powers.

Pipeline of :func:`analyze_spectrum` (all steps recorded in the processing log):

1. **Valid points**: points at the OSA detection limit are ignored (see :mod:`.peak`).
2. **Peak**: :func:`frsuite.analysis.peak.find_peak` with the selected method.
3. **Baseline** B(λ) (ASE): polynomial (order 0-2) fitted to the points outside an exclusion
   zone around the raw maximum. ``edges`` uses everything outside the zone up to the span
   edges, ``local`` only a fit zone next to the peak, ``none`` sets B = 0. The exclusion zone
   is ``k_exclude × fwhm_estimate`` (as before), a fixed half width in nm, or an explicit
   wavelength range (drawn with the mouse). B is clipped at 0.
4. **Line width** at a level f of the baseline-free peak height (default 50 % = FWHM):
   either from the data points (linear interpolation of the crossings, as before) or from a
   Gaussian / Lorentzian / sech² fit (:mod:`.lineshape`).
5. **RBW**: the OSA trace is the spectrum convolved with the resolution filter. The measured
   width is therefore an upper bound. Optional Gaussian deconvolution
   w_true ≈ √(w² − RBW²); ``resolution_limited`` if w_true < RBW (or w ≤ RBW).
6. **Powers**: each OSA point holds the power inside one RBW. If RBW > point spacing Δλ the same
   power is counted several times; the sum is corrected by Δλ / RBW (oversampling correction,
   applied if RBW > ``oversampling_threshold`` × Δλ, default 1.0). Δλ is the mean distance of the
   points of the trace, or span / (points − 1) with a given number of sampling points.

   * P_total = Σ P_i · Δλ/RBW
   * P_line  = Σ max(P_i − B_i, 0) · Δλ/RBW            (line power without ASE)
   * P_window = same sum, only for λ inside the width window [λ_L, λ_R]  (old "P_FWHM")
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import numpy.typing as npt

from frsuite.analysis.lineshape import SHAPES, fit_shape, level_fraction
from frsuite.analysis.peak import DEFAULT_DETECTION_LIMIT_DBM, PeakResult, find_peak, valid_mask
from frsuite.analysis.protocol import ProcessingLog

__all__ = [
    "BaselineSettings",
    "SpectrumResult",
    "SpectrumSettings",
    "analyze_spectrum",
    "fit_baseline",
    "oversampling_factor",
    "width_from_data",
]

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]


@dataclass
class BaselineSettings:
    """How the ASE baseline is determined (defaults = previous viewer).

    Attributes:
        mode: ``"edges"``, ``"local"`` or ``"none"``.
        order: Polynomial order 0-2.
        fwhm_estimate_nm: Estimated line width used to scale the zones.
        k_exclude: Exclusion half width = k_exclude × fwhm_estimate (if no other zone given).
        exclude_halfwidth_nm: Fixed exclusion half width in nm (overrides k_exclude).
        exclude_range_nm: Explicit exclusion range (λ_min, λ_max), e.g. drawn with the mouse
            (overrides both).
        k_fit: Fit zone half width = k_fit × fwhm_estimate (``local`` only).
        fit_halfwidth_nm: Fixed fit zone half width in nm (overrides k_fit).
    """

    mode: Literal["edges", "local", "none"] = "edges"
    order: int = 1
    fwhm_estimate_nm: float = 0.1
    k_exclude: float = 3.0
    exclude_halfwidth_nm: float | None = None
    exclude_range_nm: tuple[float, float] | None = None
    k_fit: float = 10.0
    fit_halfwidth_nm: float | None = None


@dataclass
class SpectrumSettings:
    """All parameters of the spectral evaluation (shown in the GUI, stored with exports)."""

    detection_limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM
    peak_method: str = "gaussian"
    baseline: BaselineSettings = field(default_factory=BaselineSettings)
    width_level: str | float = "fwhm"
    width_method: Literal["data", "gaussian", "lorentzian", "sech2"] = "data"
    deconvolve_rbw: bool = False
    apply_oversampling: bool = True
    oversampling_threshold: float = 1.0
    sampling_points: int | None = None
    """OSA sampling points for Δλ (``None`` = points of the trace)."""


@dataclass
class SpectrumResult:
    """Result of :func:`analyze_spectrum`. Powers in mW, wavelengths in nm."""

    peak: PeakResult
    baseline_mw: FloatArray
    baseline_fit_mask: BoolArray
    level_fraction: float
    width_nm: float | None
    width_left_nm: float | None
    width_right_nm: float | None
    width_level_mw: float | None
    width_deconvolved_nm: float | None
    resolution_limited: bool | None
    step_nm: float
    rbw_nm: float | None
    oversampling_factor: float
    p_total_mw: float
    p_line_mw: float
    p_window_mw: float | None
    ase_at_peak_mw: float
    log: ProcessingLog
    errors: list[str] = field(default_factory=list)


def oversampling_factor(
    step_nm: float, rbw_nm: float | None, threshold: float = 1.0
) -> tuple[float, str | None]:
    """Δλ / RBW if RBW > threshold × Δλ, else 1. Returns (factor, warning or None)."""
    if rbw_nm is None or not np.isfinite(rbw_nm) or rbw_nm <= 0:
        return 1.0, "RBW unknown: powers are not corrected for oversampling"
    if rbw_nm > threshold * step_nm:
        return step_nm / rbw_nm, None
    return 1.0, None


def _zone(s: BaselineSettings, x_peak: float) -> tuple[float, float]:
    if s.exclude_range_nm is not None:
        lo, hi = sorted(s.exclude_range_nm)
        return lo, hi
    half = (
        s.exclude_halfwidth_nm
        if s.exclude_halfwidth_nm is not None
        else s.k_exclude * s.fwhm_estimate_nm
    )
    return x_peak - half, x_peak + half


def fit_baseline(
    x: FloatArray,
    y_mw: FloatArray,
    x_peak: float,
    settings: BaselineSettings,
    valid: BoolArray | None = None,
) -> tuple[FloatArray, BoolArray]:
    """Fit the ASE baseline. Returns (B in mW clipped at 0, mask of the points used).

    Raises:
        ValueError: If too few points are outside the exclusion zone.
    """
    if settings.mode == "none":
        return np.zeros_like(y_mw), np.zeros_like(y_mw, dtype=bool)
    if not 0 <= settings.order <= 2:
        raise ValueError("baseline order must be 0, 1 or 2")
    ok = np.isfinite(y_mw) if valid is None else valid & np.isfinite(y_mw)
    ex_lo, ex_hi = _zone(settings, x_peak)
    mask = ok & ((x < ex_lo) | (x > ex_hi))
    if settings.mode == "local":
        half = (
            settings.fit_halfwidth_nm
            if settings.fit_halfwidth_nm is not None
            else settings.k_fit * settings.fwhm_estimate_nm
        )
        lo, hi = min(x_peak - half, ex_lo), max(x_peak + half, ex_hi)
        mask &= (x >= lo) & (x <= hi)
    if mask.sum() < settings.order + 2:
        raise ValueError(f"too few points for the baseline ({int(mask.sum())})")
    coef = np.polyfit(x[mask], y_mw[mask], settings.order)
    return np.clip(np.polyval(coef, x), 0.0, None), mask


def width_from_data(x: FloatArray, y: FloatArray, i_peak: int, level: float) -> tuple[float, float]:
    """Crossings of ``level`` left and right of ``i_peak`` with linear interpolation.

    Raises:
        ValueError: If a crossing is not found within the data.
    """
    s = y - level
    left = np.where((s[:i_peak] < 0) & (s[1 : i_peak + 1] >= 0))[0]
    right = np.where((s[i_peak:-1] >= 0) & (s[i_peak + 1 :] < 0))[0]
    if len(left) == 0 or len(right) == 0:
        raise ValueError("level crossing on the left or right not found")
    il, ir = int(left[-1]), int(right[0] + i_peak)

    def interp(i: int) -> float:
        x1, x2, y1, y2 = x[i], x[i + 1], y[i], y[i + 1]
        return float(0.5 * (x1 + x2) if y2 == y1 else x1 + (level - y1) * (x2 - x1) / (y2 - y1))

    return interp(il), interp(ir)


def analyze_spectrum(
    wl_nm: npt.ArrayLike,
    power_dbm: npt.ArrayLike,
    rbw_nm: float | None = None,
    settings: SpectrumSettings | None = None,
) -> SpectrumResult:
    """Evaluate one spectrum (see module docstring for every step).

    Args:
        wl_nm: Wavelength axis [nm].
        power_dbm: Power [dBm] (linear power is computed from it).
        rbw_nm: OSA resolution bandwidth from the metadata (``None`` = unknown).
        settings: Evaluation parameters (defaults reproduce the previous viewer).

    Returns:
        The result. Partial failures (baseline, width) are listed in ``errors``; the
        peak and total power are always computed.

    Raises:
        ValueError: If no point is above the detection limit.
    """
    st = settings or SpectrumSettings()
    x = np.asarray(wl_nm, dtype=float)
    p = np.asarray(power_dbm, dtype=float)
    y = 10.0 ** (p / 10.0)
    valid = valid_mask(p, st.detection_limit_dbm)
    y_valid = np.where(valid, y, 0.0)
    peak = find_peak(x, p, st.peak_method, st.detection_limit_dbm)
    i_pk = peak.index
    x_pk = float(x[i_pk])
    step = float(np.mean(np.abs(np.diff(x)))) if x.size > 1 else float("nan")
    if st.sampling_points is not None and st.sampling_points > 1:
        step = float(np.ptp(x)) / (st.sampling_points - 1)
    frac = level_fraction(st.width_level)
    errors: list[str] = []

    log = ProcessingLog(
        "spectrum evaluation",
        "P_total = Σ P_i·Δλ/RBW;  P_line = Σ max(P_i − B_i, 0)·Δλ/RBW;  width at f·max(P − B)",
        {
            "detection_limit_dBm": st.detection_limit_dbm,
            "peak_method": st.peak_method,
            "baseline_mode": st.baseline.mode,
            "baseline_order": st.baseline.order,
            "fwhm_estimate_nm": st.baseline.fwhm_estimate_nm,
            "k_exclude": st.baseline.k_exclude,
            "exclude_halfwidth_nm": st.baseline.exclude_halfwidth_nm,
            "exclude_range_nm": st.baseline.exclude_range_nm,
            "k_fit": st.baseline.k_fit,
            "width_level": st.width_level,
            "width_method": st.width_method,
            "deconvolve_rbw": st.deconvolve_rbw,
            "apply_oversampling": st.apply_oversampling,
            "oversampling_threshold": st.oversampling_threshold,
            "rbw_nm": rbw_nm,
            "sampling_points": st.sampling_points,
        },
    )
    log.warnings.extend(peak.log.warnings)
    if st.sampling_points is not None and st.sampling_points != x.size:
        log.warn(
            f"Δλ from {st.sampling_points} points set by hand, but the trace has {x.size} points"
        )

    # Baseline
    try:
        base, fit_mask = fit_baseline(x, y, x_pk, st.baseline, valid)
    except ValueError as exc:
        errors.append(f"baseline: {exc}")
        base, fit_mask = np.zeros_like(y), np.zeros_like(y, dtype=bool)
    y_pk = np.clip(y_valid - base, 0.0, None)
    log.step("baseline points used", int(fit_mask.sum()))
    log.step("ASE at peak", float(base[i_pk]), "mW")

    # Width
    width = x_l = x_r = level_mw = None
    height = float(y_pk[i_pk])
    if height > 0:
        level_mw = frac * height
        try:
            if st.width_method == "data":
                x_l, x_r = width_from_data(x, y_pk, i_pk, level_mw)
                width = x_r - x_l
            elif st.width_method in SHAPES:
                fit = fit_shape(x, y_pk, st.width_method)
                width = fit.width(frac)
                x_l, x_r = fit.x0 - width / 2, fit.x0 + width / 2
                log.step(f"{st.width_method} fit scale", fit.scale, "nm")
            else:
                raise ValueError(f"unknown width method '{st.width_method}'")
        except ValueError as exc:
            errors.append(f"width: {exc}")
            width = x_l = x_r = None
    else:
        errors.append("width: no peak above the baseline")
    if width is not None:
        log.step(f"width at {frac:.3g} of peak", width * 1e3, "pm")

    # RBW
    deconv = None
    limited = None
    if width is not None and rbw_nm:
        deconv = float(np.sqrt(width**2 - rbw_nm**2)) if width > rbw_nm else None
        limited = deconv is None or deconv < rbw_nm
        if st.deconvolve_rbw:
            log.step(
                "width after Gaussian RBW deconvolution √(w² − RBW²)",
                None if deconv is None else deconv * 1e3,
                "pm",
            )
        if limited:
            log.warn(
                "width limited by the OSA resolution (true width < RBW); value is an upper bound"
            )
    fac = 1.0
    if st.apply_oversampling:
        fac, warn = oversampling_factor(step, rbw_nm, st.oversampling_threshold)
        if warn:
            log.warn(warn)
    elif rbw_nm and rbw_nm > st.oversampling_threshold * step:
        log.warn("RBW > point spacing and oversampling correction off: powers are too high")
    log.step("point spacing Δλ", step * 1e3, "pm")
    log.step("oversampling factor Δλ/RBW", fac)

    p_total = float(np.sum(y_valid)) * fac
    p_line = float(np.sum(y_pk)) * fac
    p_window = None
    if x_l is not None and x_r is not None:
        win = (x >= x_l) & (x <= x_r)
        p_window = float(np.sum(y_pk[win])) * fac
    log.step("P_total", p_total, "mW")
    log.step("P_line (without ASE)", p_line, "mW")
    log.warnings.extend(errors)

    return SpectrumResult(
        peak=peak,
        baseline_mw=base,
        baseline_fit_mask=fit_mask,
        level_fraction=frac,
        width_nm=width,
        width_left_nm=x_l,
        width_right_nm=x_r,
        width_level_mw=level_mw,
        width_deconvolved_nm=deconv if st.deconvolve_rbw else None,
        resolution_limited=limited,
        step_nm=step,
        rbw_nm=rbw_nm,
        oversampling_factor=fac,
        p_total_mw=p_total,
        p_line_mw=p_line,
        p_window_mw=p_window,
        ase_at_peak_mw=float(base[i_pk]),
        log=log,
        errors=errors,
    )
