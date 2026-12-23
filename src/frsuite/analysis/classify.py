"""Lasing classification of a spectrum and multi-peak finder.

Lasing classification (thresholds adjustable; defaults from the previous viewer, checked on
measurements of Nov 2025 and Mar 2026: lasing lines 7-17 dB above the floor, ASE humps with
Gaussian widths of 0.56-48 nm, laser lines 40-85 pm):

=============== ==========================================================================
``lasing``      narrow line clearly above the noise floor
``no_peak``     SNR below ``snr_min_db`` (default 6 dB), or the line is narrower than half the
                OSA resolution (a single noise spike)
``ase``         fitted width larger than ``ase_min_nm`` (default 0.5 nm): broad amplifier
                spectrum, no laser line
``unclear``     above the floor, but no fit possible, so the line shape cannot be checked
=============== ==========================================================================

The SNR comes from :mod:`.peak`, i.e. without points at the OSA detection limit.

Multi-peak finder: local maxima of the dBm trace (``scipy.signal.find_peaks``) above a
minimum level, with a minimum distance (in nm) and an optional minimum prominence (dB).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from scipy.signal import find_peaks

from frsuite.analysis.peak import DEFAULT_DETECTION_LIMIT_DBM, PeakResult

__all__ = ["LasingResult", "LasingThresholds", "classify_lasing", "find_all_peaks"]


@dataclass
class LasingThresholds:
    """Thresholds of the lasing classification."""

    snr_min_db: float = 6.0
    ase_min_nm: float = 0.5


@dataclass
class LasingResult:
    """Classification of one spectrum."""

    status: str
    ok: bool
    reason: str
    snr_db: float | None


def classify_lasing(
    peak: PeakResult, rbw_nm: float | None = None, thresholds: LasingThresholds | None = None
) -> LasingResult:
    """Classify a spectrum from its peak result (see module docstring)."""
    th = thresholds or LasingThresholds()
    snr = peak.snr_db
    if snr is None or not snr >= th.snr_min_db:
        snr_txt = "unknown" if snr is None else f"{snr:.1f} dB"
        return LasingResult(
            "no_peak", False, f"only {snr_txt} above the floor (< {th.snr_min_db:g} dB)", snr
        )
    width = None if peak.fallback else peak.fwhm_nm
    if width is not None and width > th.ase_min_nm:
        return LasingResult(
            "ase",
            False,
            f"width {width:.2f} nm > {th.ase_min_nm:g} nm: broad ASE, no laser line",
            snr,
        )
    if width is not None and rbw_nm and width < 0.5 * rbw_nm:
        return LasingResult(
            "no_peak",
            False,
            f"width {width * 1e3:.1f} pm < half the OSA resolution: noise spike",
            snr,
        )
    if width is None:
        return LasingResult(
            "unclear",
            False,
            f"{snr:.1f} dB above the floor, but no fit: line shape not checked",
            snr,
        )
    return LasingResult("lasing", True, "", snr)


def find_all_peaks(
    wl_nm: npt.ArrayLike,
    power_dbm: npt.ArrayLike,
    min_level_dbm: float = -70.0,
    min_distance_nm: float = 0.0,
    min_prominence_db: float | None = None,
    detection_limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM,
) -> list[tuple[float, float]]:
    """All local maxima as (wavelength nm, level dBm), sorted by wavelength."""
    x = np.asarray(wl_nm, dtype=float)
    p = np.asarray(power_dbm, dtype=float).copy()
    if detection_limit_dbm is not None:
        p[p <= detection_limit_dbm + 1e-9] = detection_limit_dbm
    p[~np.isfinite(p)] = -np.inf if detection_limit_dbm is None else detection_limit_dbm
    step = float(np.mean(np.abs(np.diff(x)))) if x.size > 1 else 1.0
    distance = max(1, round(min_distance_nm / step)) if min_distance_nm > 0 else None
    idx, _ = find_peaks(p, height=min_level_dbm, distance=distance, prominence=min_prominence_db)
    return [(float(x[i]), float(p[i])) for i in idx]
