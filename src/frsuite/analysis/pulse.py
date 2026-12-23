"""Temporal pulses (oscilloscope), pulse energy and peak power.

Scope pulse (:func:`analyze_pulse`)
    * Baseline (noise floor of the photodiode): median of the samples outside
      [t_L − m·w, t_R + m·w] (m = ``margin_factor``, w = FWHM), as in the old FWHM tool.
    * Half level = low + 0.5 · (max − low), with ``low`` = minimum of the trace (default,
      identical to the previous viewer) or the baseline (``low="baseline"``, less sensitive to
      single negative noise samples; changes the FWHM by about 1 % in the example data).
    * FWHM from the half-level crossings around the maximum (linear interpolation).
    * Effective duration τ_eff = ∫ max(v − baseline, 0) dt / (v_max − baseline), integrated over
      [t_L − m_i·w, t_R + m_i·w] (m_i = ``integrate_factor``). τ_eff is the duration of a
      rectangle with the same height and area: P_peak = E / τ_eff without assuming a shape.
    * Rising-edge time t_50 (half-level crossing on the left): used for the delay between the
      electrical and the optical pulse.

Energy and peak power
    E = P_avg / f_rep (all average power assumed to be in the pulses).
    P_peak = E / (k · τ_FWHM) with k = 1 (rectangle), √(π / (4 ln 2)) = 1.0645 (Gaussian),
    2 / (2 arccosh √2) = 1.1346 (sech²), or P_peak = E / τ_eff (measured shape).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from frsuite.analysis.protocol import ProcessingLog

__all__ = [
    "PULSE_LOW_LEVELS",
    "SHAPE_FACTORS",
    "PulseResult",
    "analyze_pulse",
    "current_from_voltage",
    "peak_power_w",
    "pulse_delay_s",
    "pulse_energy_j",
]

FloatArray = npt.NDArray[np.float64]

SHAPE_FACTORS: dict[str, float] = {
    "rect": 1.0,
    "gaussian": math.sqrt(math.pi / (4.0 * math.log(2.0))),
    "sech2": 1.0 / math.acosh(math.sqrt(2.0)),
}
"""k = (∫p dt / p_max) / τ_FWHM for each pulse shape."""


@dataclass
class PulseResult:
    """Result of :func:`analyze_pulse` (times in s, voltages in V)."""

    fwhm_s: float
    t_left_s: float
    t_right_s: float
    half_level_v: float
    baseline_v: float
    max_v: float
    min_v: float
    tau_eff_s: float
    t_rise50_s: float
    log: ProcessingLog


def _crossings(t: FloatArray, v: FloatArray, i_peak: int, level: float) -> tuple[float, float]:
    s = v - level
    left = np.where((s[:i_peak] < 0) & (s[1 : i_peak + 1] >= 0))[0]
    right = np.where((s[i_peak:-1] >= 0) & (s[i_peak + 1 :] < 0))[0]
    if len(left) == 0 or len(right) == 0:
        raise ValueError("half-level crossing on the left or right not found")
    il, ir = int(left[-1]), int(right[0] + i_peak)

    def interp(i: int) -> float:
        t1, t2, v1, v2 = t[i], t[i + 1], v[i], v[i + 1]
        return float(0.5 * (t1 + t2) if v2 == v1 else t1 + (level - v1) * (t2 - t1) / (v2 - v1))

    return interp(il), interp(ir)


#: Reference ("low") level of the pulse FWHM, selectable by the user (decision E12).
PULSE_LOW_LEVELS = ("min", "baseline")


def analyze_pulse(
    t_s: npt.ArrayLike,
    v: npt.ArrayLike,
    *,
    low: str = "min",
    margin_factor: float = 0.5,
    integrate_factor: float = 1.0,
) -> PulseResult:
    """Width, baseline, effective duration and edge time of the largest pulse in a trace.

    Raises:
        ValueError: For a constant trace or if the pulse is not completely inside the trace.
    """
    if low not in PULSE_LOW_LEVELS:
        raise ValueError(f"low must be one of {PULSE_LOW_LEVELS}, not {low!r}")
    t = np.asarray(t_s, dtype=float)
    y = np.asarray(v, dtype=float)
    ok = np.isfinite(t) & np.isfinite(y)
    t, y = t[ok], y[ok]
    if t.size < 3:
        raise ValueError("trace is empty")
    order = np.argsort(t)
    t, y = t[order], y[order]
    vmin, vmax = float(np.min(y)), float(np.max(y))
    if not vmax > vmin:
        raise ValueError("constant signal")
    i_pk = int(np.argmax(y))
    # First pass with the minimum as low level to locate the pulse, then refine.
    t_l, t_r = _crossings(t, y, i_pk, 0.5 * (vmin + vmax))
    w = t_r - t_l
    outside = (t < t_l - margin_factor * w) | (t > t_r + margin_factor * w)
    baseline = float(np.median(y[outside])) if outside.any() else vmin
    low_v = baseline if low == "baseline" else vmin
    half = low_v + 0.5 * (vmax - low_v)
    t_l, t_r = _crossings(t, y, i_pk, half)
    w = t_r - t_l
    win = (t >= t_l - integrate_factor * w) & (t <= t_r + integrate_factor * w)
    area = float(np.trapezoid(np.clip(y[win] - baseline, 0, None), t[win]))
    tau_eff = area / (vmax - baseline) if vmax > baseline else float("nan")
    log = ProcessingLog(
        "pulse analysis (scope)",
        "half = low + (max − low)/2;  τ_eff = ∫max(v − baseline, 0) dt / (max − baseline)",
        {"low": low, "margin_factor": margin_factor, "integrate_factor": integrate_factor},
    )
    log.step("baseline (median outside the pulse)", baseline, "V")
    log.step("FWHM", w * 1e9, "ns")
    log.step("τ_eff", tau_eff * 1e9, "ns")
    dt = float(np.median(np.diff(t)))
    if w < 5 * dt:
        log.warn(f"pulse spans fewer than 5 samples (sample interval {dt * 1e9:.3g} ns)")
    log.warn("scope time axis of legacy files starts at 0; trigger offset unknown")
    return PulseResult(w, t_l, t_r, half, baseline, vmax, vmin, tau_eff, t_l, log)


def pulse_delay_s(electrical: PulseResult, optical: PulseResult) -> float:
    """Delay of the optical pulse after the electrical pulse (rising edges at 50 %).

    Only meaningful if both channels come from the same acquisition (not guaranteed for
    legacy files, see decision C5).
    """
    return optical.t_rise50_s - electrical.t_rise50_s


def pulse_energy_j(p_avg_mw: float, f_rep_hz: float) -> float:
    """E = P_avg / f_rep (P in mW, result in J).

    Raises:
        ValueError: If the repetition rate is not positive.
    """
    if not f_rep_hz > 0:
        raise ValueError("repetition rate must be positive")
    return p_avg_mw * 1e-3 / f_rep_hz


def peak_power_w(energy_j: float, tau_s: float, shape: str = "rect") -> float:
    """P_peak = E / (k · τ) for a pulse shape, or E / τ_eff for ``shape="measured"``.

    Args:
        energy_j: Pulse energy [J].
        tau_s: Pulse FWHM [s], or τ_eff for ``"measured"``.
        shape: ``rect``, ``gaussian``, ``sech2`` or ``measured``.

    Raises:
        ValueError: For an unknown shape or a non-positive duration.
    """
    if not tau_s > 0:
        raise ValueError("pulse duration must be positive")
    if shape == "measured":
        return energy_j / tau_s
    if shape not in SHAPE_FACTORS:
        raise ValueError(f"Unknown pulse shape '{shape}'.")
    return energy_j / (SHAPE_FACTORS[shape] * tau_s)


def current_from_voltage(v: npt.ArrayLike, resistor_ohm: float = 22.0) -> FloatArray:
    """I = U / R in A (optional display, decision E9).

    The voltage drop across the load in series is *not* subtracted, so the value is an
    upper bound if the probe is not directly across the resistor.
    """
    current: FloatArray = np.asarray(v, dtype=float) / resistor_ohm
    return current
