"""Live evaluation of a measured sweep (no Qt; used by the spectrum view and the tiles).

The values come from the same analysis library as the analysis GUI (``analysis.spectrum``),
so live numbers and later analysis agree. The total power is always corrected with the factor
Δλ/RBW (the old live display summed all points without it, defect F1). RBW and points are read
from the instrument (stored with every sweep) or typed in.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from frsuite.analysis.peak import peak_raw, valid_mask
from frsuite.analysis.spectrum import (
    SpectrumResult,
    SpectrumSettings,
    analyze_spectrum,
    oversampling_factor,
)
from frsuite.core.model import FloatArray, Quantity, SweepRecord
from frsuite.core.units import UnitError

__all__ = ["LiveValues", "evaluate_sweep", "quantity_value"]


def quantity_value(record: SweepRecord | None, group: str, key: str, unit: str) -> float | None:
    """Numeric value of ``record.settings[group][key]`` in ``unit`` (``None`` if unknown)."""
    if record is None:
        return None
    q = record.settings.get(group, {}).get(key)
    if not isinstance(q, Quantity) or not q.ok:
        return None
    try:
        v = q.to(unit) if q.unit else q.value
    except (UnitError, TypeError, ValueError):
        return None
    return float(v) if isinstance(v, int | float) else None


@dataclass
class LiveValues:
    """Key figures of one sweep.

    Attributes:
        peak_nm: Peak wavelength (fit if the live evaluation is on, else raw maximum).
        peak_dbm: Level at the raw maximum.
        width_nm: Line width (FWHM from data), ``None`` without live evaluation.
        total_mw: Total power Σ P·Δλ/RBW.
        line_mw: Line power above the ASE baseline (live evaluation only).
        snr_db: Peak above the noise floor.
        frequency_hz: Generator frequency of the sweep.
        factor: Oversampling factor Δλ/RBW used for the powers.
        method: Peak method used.
        result: Full analysis result (overlays), ``None`` without live evaluation.
        rbw_nm: RBW used.
        step_nm: Δλ used.
        manual: RBW or points were typed in.
        errors: Problems of the evaluation (shown as tooltip).
    """

    peak_nm: float | None = None
    peak_dbm: float | None = None
    width_nm: float | None = None
    total_mw: float | None = None
    line_mw: float | None = None
    snr_db: float | None = None
    frequency_hz: float | None = None
    factor: float = 1.0
    rbw_nm: float | None = None
    step_nm: float | None = None
    manual: bool = False
    method: str = "raw"
    result: SpectrumResult | None = None
    errors: list[str] = field(default_factory=list)


def evaluate_sweep(
    spectrum: FloatArray | None,
    record: SweepRecord | None,
    *,
    detection_limit_dbm: float | None = -120.0,
    full: bool = True,
    rbw_nm: float | None = None,
    points: int | None = None,
) -> LiveValues:
    """Evaluate one sweep for the live display.

    Args:
        spectrum: ``(points, 3)`` array (λ nm, dBm, mW).
        record: Sweep record (RBW and frequency are taken from its settings).
        detection_limit_dbm: OSA lower limit.
        full: Run the full spectral evaluation (peak fit, width, baseline). ``False`` only
            computes the raw peak and the total power (performance mode).
        rbw_nm: RBW typed in (``None`` = read back from the instrument).
        points: Sampling points typed in, Δλ = span / (points - 1) (``None`` = of the trace).
    """
    out = LiveValues(frequency_hz=quantity_value(record, "generator", "frequency", "Hz"))
    if spectrum is None or spectrum.ndim != 2 or spectrum.shape[0] < 2:
        out.errors.append("no spectrum")
        return out
    wl = spectrum[:, 0]
    dbm = spectrum[:, 1]
    rbw = rbw_nm if rbw_nm is not None else quantity_value(record, "osa", "resolution", "nm")
    step = float(np.mean(np.abs(np.diff(wl))))
    if points is not None and points > 1:
        step = float(np.ptp(wl)) / (points - 1)
    out.rbw_nm, out.step_nm = rbw, step
    out.manual = rbw_nm is not None or points is not None
    factor, warning = oversampling_factor(step, rbw)
    out.factor = factor
    if warning:
        out.errors.append(warning)
    ok = valid_mask(dbm, detection_limit_dbm)
    mw = np.where(ok, 10.0 ** (dbm / 10.0), 0.0)
    out.total_mw = float(np.sum(mw) * factor)
    if not ok.any():
        out.errors.append("no point above the detection limit")
        return out
    if full:
        try:
            res = analyze_spectrum(
                wl,
                dbm,
                rbw,
                SpectrumSettings(detection_limit_dbm=detection_limit_dbm, sampling_points=points),
            )
        except ValueError as exc:
            out.errors.append(str(exc))
        else:
            out.result = res
            out.peak_nm = res.peak.wavelength_nm
            out.peak_dbm = res.peak.power_dbm
            out.width_nm = res.width_nm
            out.total_mw = res.p_total_mw
            out.line_mw = res.p_line_mw
            out.snr_db = res.peak.snr_db
            out.method = res.peak.method
            out.errors.extend(res.errors)
            return out
    pk = peak_raw(wl, dbm, detection_limit_dbm)
    out.peak_nm, out.peak_dbm, out.snr_db = pk.wavelength_nm, pk.power_dbm, pk.snr_db
    return out
