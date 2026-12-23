"""Evaluation of opened sweeps for the analysis GUI (no Qt in here, so it is easy to test).

* :class:`AnalysisParams` - every parameter of the analysis in one place; converted to the
  settings objects of :mod:`frsuite.analysis` and written above every results export
  (decisions B13, E11).
* :func:`evaluate` - spectrum evaluation, lasing classification, scope pulses, harmonic and
  length of one sweep; results are cached per parameter set.
* :data:`QUANTITIES` - every value that can be shown in tables, plotted in the trend tab or
  exported, with label and unit.
* :func:`hop_groups` - assignment of sweeps to the frequencies of a hop (or alternating A/B).
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

import numpy as np

from frsuite.analysis.classify import LasingResult, LasingThresholds, classify_lasing
from frsuite.analysis.fbg_finder import (
    FinderSettings,
    Grating,
    find_gratings,
    locate_gratings,
)
from frsuite.analysis.pulse import (
    PulseResult,
    analyze_pulse,
    current_from_voltage,
    peak_power_w,
    pulse_energy_j,
)
from frsuite.analysis.resonator import (
    ALLOWED_HARMONICS,
    TOL_FROM_LENGTH,
    TOL_FROM_REFERENCE,
    HarmonicEstimate,
    ResonatorSettings,
    estimate_harmonic,
    frequency_from_length,
    length_from_frequency,
)
from frsuite.analysis.series import HopGrouping, group_hop_sweeps
from frsuite.analysis.spectrum import (
    BaselineSettings,
    SpectrumResult,
    SpectrumSettings,
    analyze_spectrum,
)
from frsuite.core.model import ChannelRole, MeasurementMode
from frsuite.io import MeasurementFile

__all__ = [
    "QUANTITIES",
    "AnalysisParams",
    "Quantity",
    "SweepEval",
    "SweepRef",
    "clear_cache",
    "effective_rbw",
    "evaluate",
    "evaluate_uncached",
    "find_fbgs",
    "grating_rows",
    "hop_groups",
    "osa_values",
    "result_row",
    "result_rows",
    "setting",
    "sweep_frequency_hz",
    "sweep_label",
]

SweepRef = tuple[MeasurementFile, int]

WIDTH_LEVELS = ("fwhm", "10db", "1/e2")
"""Named line width levels (decision E1); a number in % or dB is also accepted."""


@dataclass
class AnalysisParams:
    """All analysis parameters (defaults reproduce the previous viewer)."""

    # peak and detection limit
    peak_method: str = "gaussian"
    detection_limit_dbm: float = -120.0
    # line width (E1)
    width_level: str = "fwhm"
    width_method: str = "data"
    # baseline and exclusion zone (E2)
    baseline_mode: str = "edges"
    baseline_order: int = 1
    fwhm_estimate_nm: float = 0.1
    k_exclude: float = 3.0
    exclude_halfwidth_nm: float | None = None
    exclude_range_nm: tuple[float, float] | None = None
    k_fit: float = 10.0
    # RBW (E5)
    deconvolve_rbw: bool = False
    apply_oversampling: bool = True
    oversampling_threshold: float = 1.0
    rbw_manual_nm: float | None = None
    """RBW typed in; ``None`` = automatic (stored with the sweep)."""
    points_manual: int | None = None
    """OSA sampling points typed in; ``None`` = automatic (points of the trace)."""
    # lasing classification
    snr_min_db: float = 6.0
    ase_min_nm: float = 0.5
    # resonator (E7, E8)
    group_index: float = 1.468
    resonator_type: str = "linear"
    reference_wavelength_nm: float = 1550.0
    dispersion_ps_nm_km: float = 17.0
    allowed_harmonics: tuple[int, ...] = ALLOWED_HARMONICS
    f0_mode: str = "length"
    """How the harmonic is found: ``length`` (fiber length in the metadata), ``reference``
    (f₀ entered below) or ``none`` (generator frequency = fundamental)."""
    f0_reference_hz: float | None = None
    # pulse (E3, E9, E12)
    pulse_low: str = "min"
    pulse_shape: str = "rect"
    resistor_ohm: float = 22.0
    # FBG finder
    fbg_kind: str = "peaks"
    fbg_min_height_db: float = 10.0
    fbg_separation_nm: float = 0.5
    fbg_max_width_nm: float = 2.0

    def spectrum_settings(self) -> SpectrumSettings:
        """Settings for :func:`frsuite.analysis.spectrum.analyze_spectrum`."""
        level: str | float = self.width_level
        return SpectrumSettings(
            detection_limit_dbm=self.detection_limit_dbm,
            peak_method=self.peak_method,
            baseline=BaselineSettings(
                mode=self.baseline_mode,  # type: ignore[arg-type]
                order=self.baseline_order,
                fwhm_estimate_nm=self.fwhm_estimate_nm,
                k_exclude=self.k_exclude,
                exclude_halfwidth_nm=self.exclude_halfwidth_nm,
                exclude_range_nm=self.exclude_range_nm,
                k_fit=self.k_fit,
            ),
            width_level=level,
            width_method=self.width_method,  # type: ignore[arg-type]
            deconvolve_rbw=self.deconvolve_rbw,
            apply_oversampling=self.apply_oversampling,
            oversampling_threshold=self.oversampling_threshold,
            sampling_points=self.points_manual,
        )

    def finder_settings(self) -> FinderSettings:
        """Settings of the FBG finder."""
        return FinderSettings(
            kind=self.fbg_kind,
            min_height_db=self.fbg_min_height_db,
            min_separation_nm=self.fbg_separation_nm,
            max_width_nm=self.fbg_max_width_nm,
            peak_method=self.peak_method,
            detection_limit_dbm=self.detection_limit_dbm,
        )

    def resonator_settings(self) -> ResonatorSettings:
        """Resonator parameters."""
        return ResonatorSettings(
            group_index=self.group_index,
            resonator_type=self.resonator_type,
            reference_wavelength_nm=self.reference_wavelength_nm,
            dispersion_ps_nm_km=self.dispersion_ps_nm_km,
            allowed_harmonics=tuple(self.allowed_harmonics),
        )

    def key(self) -> str:
        """Hashable identity of the parameter set (for the result cache)."""
        return json.dumps(self.to_dict(), sort_keys=True)

    def to_dict(self) -> dict[str, Any]:
        """JSON-compatible dictionary (stored in ``analysis.json``)."""
        d = asdict(self)
        d["allowed_harmonics"] = list(self.allowed_harmonics)
        d["exclude_range_nm"] = (
            None if self.exclude_range_nm is None else list(self.exclude_range_nm)
        )
        return d

    @classmethod
    def from_dict(cls, data: Any) -> AnalysisParams:
        """Create from :meth:`to_dict`; unknown keys and wrong types are ignored."""
        out = cls()
        if not isinstance(data, dict):
            return out
        for f in fields(cls):
            if f.name not in data:
                continue
            v = data[f.name]
            default = getattr(out, f.name)
            try:
                if f.name == "allowed_harmonics":
                    v = tuple(int(x) for x in v)
                elif f.name == "exclude_range_nm":
                    v = None if v is None else (float(v[0]), float(v[1]))
                elif f.name in ("exclude_halfwidth_nm", "f0_reference_hz"):
                    v = None if v is None else float(v)
                elif f.name == "rbw_manual_nm":
                    v = float(v) if v is not None and float(v) > 0 else None
                elif f.name == "points_manual":
                    v = int(v) if v is not None and int(v) > 1 else None
                elif isinstance(default, bool):
                    v = bool(v)
                elif isinstance(default, int):
                    v = int(v)
                elif isinstance(default, float):
                    v = float(v)
                else:
                    v = str(v)
            except (TypeError, ValueError, IndexError):
                continue
            setattr(out, f.name, v)
        return out

    def save(self, path: Path) -> None:
        """Store the parameters as JSON."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> AnalysisParams:
        """Read stored parameters (defaults if the file is missing or damaged)."""
        try:
            return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return cls()

    def as_parameters(self) -> dict[str, Any]:
        """Parameters written above a results export (readable names with units)."""
        width_level = {"fwhm": "50 % (FWHM, -3 dB)", "10db": "-10 dB", "1/e2": "1/e²"}.get(
            self.width_level, self.width_level
        )
        if self.exclude_range_nm is not None:
            excl = f"{self.exclude_range_nm[0]:.4f} … {self.exclude_range_nm[1]:.4f} nm (drawn)"
        elif self.exclude_halfwidth_nm is not None:
            excl = f"± {self.exclude_halfwidth_nm:g} nm around the peak"
        else:
            excl = f"± {self.k_exclude:g} × {self.fwhm_estimate_nm:g} nm around the peak"
        return {
            "peak method": self.peak_method + " (raw maximum as fallback)",
            "detection limit [dBm]": self.detection_limit_dbm,
            "line width level": width_level,
            "line width from": "data points (linear interpolation)"
            if self.width_method == "data"
            else f"{self.width_method} fit",
            "baseline (ASE)": self.baseline_mode
            + ("" if self.baseline_mode == "none" else f", polynomial order {self.baseline_order}"),
            "exclusion zone": excl,
            "fit zone (local baseline)": f"± {self.k_fit:g} × {self.fwhm_estimate_nm:g} nm",
            "RBW deconvolution": self.deconvolve_rbw,
            "oversampling correction Δλ/RBW": self.apply_oversampling,
            "RBW": "automatic (from the file)"
            if self.rbw_manual_nm is None
            else f"{self.rbw_manual_nm:g} nm (manual)",
            "sampling points for Δλ": "automatic (from the trace)"
            if self.points_manual is None
            else f"{self.points_manual} (manual)",
            "lasing: SNR min [dB]": self.snr_min_db,
            "lasing: ASE above width [nm]": self.ase_min_nm,
            "group index n_g": self.group_index,
            "resonator type": self.resonator_type,
            "n_g reference wavelength [nm]": self.reference_wavelength_nm,
            "dispersion D [ps/(nm km)]": self.dispersion_ps_nm_km,
            "allowed harmonics": ", ".join(str(h) for h in self.allowed_harmonics),
            "harmonic from": {
                "length": "fiber length in the metadata",
                "reference": f"reference f0 = {self.f0_reference_hz} Hz",
                "none": "none (generator frequency = fundamental)",
            }.get(self.f0_mode, self.f0_mode),
            "pulse FWHM low level": self.pulse_low,
            "pulse shape for peak power": self.pulse_shape,
            "current resistor [Ohm]": self.resistor_ohm,
            "FBG finder: gratings are": self.fbg_kind,
            "FBG finder: minimum height [dB]": self.fbg_min_height_db,
            "FBG finder: separation [nm]": self.fbg_separation_nm,
            "FBG finder: maximum width [nm]": self.fbg_max_width_nm,
        }


# --------------------------------------------------------------------------- sweep values
def setting(mf: MeasurementFile, i: int, group: str, key: str, unit: str | None = None) -> Any:
    """A sweep setting (converted to ``unit``), the measurement setup value, or ``None``."""
    q = mf.meta.sweeps[i].get(group, key) if i < len(mf.meta.sweeps) else None
    if q is None and group == "setup":
        q = mf.meta.setup.get(key)
    if q is None or not q.ok:
        return None
    if unit is None or isinstance(q.value, str):
        return q.value
    try:
        return q.to(unit)
    except (ValueError, TypeError):
        return None


def sweep_frequency_hz(mf: MeasurementFile, i: int) -> float | None:
    """Generator frequency of a sweep."""
    v = setting(mf, i, "generator", "frequency", "Hz")
    return float(v) if isinstance(v, int | float) and math.isfinite(v) and v > 0 else None


def sweep_label(mf: MeasurementFile, i: int, with_file: bool = True) -> str:
    """``"0002_FreqScan_120000 #3 (f = 2000 Hz)"``."""
    rec = mf.meta.sweeps[i] if i < len(mf.meta.sweeps) else None
    text = f"#{i + 1}" + (f" ({rec.label})" if rec is not None and rec.label else "")
    return f"{mf.name} {text}" if with_file else text


def _channel(mf: MeasurementFile, role: ChannelRole, fallback: int) -> int | None:
    """Scope column of the channel with a role (legacy default if no role is stored)."""
    ch = mf.meta.channel_for_role(role)
    if ch is not None:
        try:
            return int(ch.channel.upper().removeprefix("CH"))
        except ValueError:
            return None
    if any(c.role == role for c in mf.meta.channels):
        return None  # channel with this role exists but was not recorded
    return fallback if mf.format != "v2" else None


# --------------------------------------------------------------------------- evaluation
@dataclass
class SweepEval:
    """Everything calculated for one sweep."""

    mf: MeasurementFile
    index: int
    spectrum: SpectrumResult | None = None
    error: str | None = None
    lasing: LasingResult | None = None
    electrical: PulseResult | None = None
    optical: PulseResult | None = None
    i_max_a: float | None = None
    harmonic: HarmonicEstimate | None = None
    f0_hz: float | None = None
    length_m: float | None = None
    energy_j: float | None = None
    peak_power_w: float | None = None
    energy_line_j: float | None = None
    peak_power_line_w: float | None = None
    frequency_hz: float | None = None
    tau_s: float | None = None
    tau_source: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        """Label of the sweep."""
        return sweep_label(self.mf, self.index)


_cache: dict[tuple[int, int, str], SweepEval] = {}


def clear_cache(mf: MeasurementFile | None = None) -> None:
    """Forget cached results (of one file or all)."""
    if mf is None:
        _cache.clear()
        return
    for k in [k for k in _cache if k[0] == id(mf)]:
        del _cache[k]


def evaluate(mf: MeasurementFile, i: int, params: AnalysisParams) -> SweepEval:
    """Evaluate one sweep with the given parameters (cached)."""
    key = (id(mf), i, params.key())
    hit = _cache.get(key)
    if hit is not None and hit.mf is mf:
        return hit
    ev = evaluate_uncached(mf, i, params)
    if len(_cache) > 20000:
        _cache.clear()
    _cache[key] = ev
    return ev


def osa_values(mf: MeasurementFile, i: int) -> tuple[float | None, int | None]:
    """RBW [nm] stored with a sweep and the number of points of its trace (*Auto* values)."""
    rbw = setting(mf, i, "osa", "resolution", "nm")
    sp = mf.sweep_spectrum(i)
    return (
        float(rbw) if isinstance(rbw, int | float) and rbw > 0 else None,
        None if sp is None else int(np.isfinite(sp[:, 0]).sum()),
    )


def effective_rbw(mf: MeasurementFile, i: int, p: AnalysisParams) -> float | None:
    """RBW used for a sweep: the manual value, else the stored one."""
    return p.rbw_manual_nm if p.rbw_manual_nm is not None else osa_values(mf, i)[0]


def evaluate_uncached(mf: MeasurementFile, i: int, p: AnalysisParams) -> SweepEval:
    """Like :func:`evaluate`, without the shared cache (safe in a worker thread)."""
    ev = SweepEval(mf, i)
    rbw = effective_rbw(mf, i, p)
    sp = mf.sweep_spectrum(i)
    if sp is not None and sp.shape[0] > 2:
        ok = np.isfinite(sp[:, 0]) & np.isfinite(sp[:, 1])
        try:
            ev.spectrum = analyze_spectrum(sp[ok, 0], sp[ok, 1], rbw, p.spectrum_settings())
        except ValueError as exc:
            ev.error = str(exc)
        if ev.spectrum is not None:
            ev.lasing = classify_lasing(
                ev.spectrum.peak, rbw, LasingThresholds(p.snr_min_db, p.ase_min_nm)
            )
    else:
        ev.error = "no spectrum"

    # scope pulses (channels chosen by role, decision C8)
    sc = mf.sweep_scope(i)
    if sc is not None and sc.shape[0] > 3:
        for role, fallback, attr in (
            (ChannelRole.ELECTRICAL_PULSE, 2, "electrical"),
            (ChannelRole.OPTICAL_PULSE, 3, "optical"),
        ):
            col = _channel(mf, role, fallback)
            if col is None or col >= sc.shape[1] or not np.isfinite(sc[:, col]).any():
                continue
            try:
                setattr(ev, attr, analyze_pulse(sc[:, 0], sc[:, col], low=p.pulse_low))
            except ValueError as exc:
                ev.warnings.append(f"{attr} pulse: {exc}")
            if attr == "electrical":
                ev.i_max_a = float(np.nanmax(current_from_voltage(sc[:, col], p.resistor_ohm)))

    # harmonic, fundamental frequency and length
    f = sweep_frequency_hz(mf, i)
    ev.frequency_hz = f
    if f is not None:
        if p.f0_mode == "none":
            ev.f0_hz = f
        else:
            ref = None
            tol = TOL_FROM_LENGTH
            if p.f0_mode == "reference" and p.f0_reference_hz:
                ref, tol = p.f0_reference_hz, TOL_FROM_REFERENCE
            elif p.f0_mode == "length":
                length = setting(mf, i, "setup", "fiber_length", "m")
                if isinstance(length, int | float) and length > 0:
                    ref = float(frequency_from_length(length, p.group_index, p.resonator_type))
            if ref is not None:
                try:
                    ev.harmonic = estimate_harmonic(f, ref, p.allowed_harmonics, tol)
                    ev.f0_hz = f / ev.harmonic.n
                    if not ev.harmonic.ok:
                        ev.warnings.append(
                            f"harmonic unclear: f/f0,ref = {ev.harmonic.n_continuous:.3f}"
                        )
                except ValueError as exc:
                    ev.warnings.append(f"harmonic: {exc}")
            else:
                ev.f0_hz = f
        if ev.f0_hz:
            ev.length_m = float(length_from_frequency(ev.f0_hz, p.group_index, p.resonator_type))

    # pulse energy and peak power (E3, E4): pulse repetition = generator frequency
    if ev.spectrum is not None and f is not None:
        tau = None
        if p.pulse_shape == "measured":
            tau = ev.optical.tau_eff_s if ev.optical is not None else None
            ev.tau_source = "τ_eff of the optical scope trace"
        else:
            tau = ev.optical.fwhm_s if ev.optical is not None else None
            ev.tau_source = "FWHM of the optical scope trace"
            if tau is None:
                pw = setting(mf, i, "generator", "pulse_width", "s")
                tau = float(pw) if isinstance(pw, int | float) and pw > 0 else None
                ev.tau_source = "generator pulse width (no optical scope trace)"
        ev.tau_s = tau
        for p_mw, e_attr, pk_attr in (
            (ev.spectrum.p_window_mw, "energy_j", "peak_power_w"),
            (ev.spectrum.p_line_mw, "energy_line_j", "peak_power_line_w"),
        ):
            if p_mw is None:
                continue
            e = pulse_energy_j(p_mw, f)
            setattr(ev, e_attr, e)
            if tau:
                try:
                    setattr(ev, pk_attr, peak_power_w(e, tau, p.pulse_shape))
                except ValueError as exc:
                    ev.warnings.append(f"peak power: {exc}")
    return ev


# --------------------------------------------------------------------------- quantities
@dataclass(frozen=True)
class Quantity:
    """A value of a sweep for tables, trend plots and exports."""

    key: str
    label: str
    unit: str
    get: Callable[[SweepEval], float | None]
    x_only: bool = False


def _sp(attr: str, scale: float = 1.0) -> Callable[[SweepEval], float | None]:
    def f(ev: SweepEval) -> float | None:
        if ev.spectrum is None:
            return None
        v = getattr(ev.spectrum, attr)
        return None if v is None else float(v) * scale

    return f


def _pk(attr: str) -> Callable[[SweepEval], float | None]:
    def f(ev: SweepEval) -> float | None:
        if ev.spectrum is None:
            return None
        v = getattr(ev.spectrum.peak, attr)
        return None if v is None else float(v)

    return f


def _set(group: str, key: str, unit: str) -> Callable[[SweepEval], float | None]:
    def f(ev: SweepEval) -> float | None:
        v = setting(ev.mf, ev.index, group, key, unit)
        return float(v) if isinstance(v, int | float) else None

    return f


def _elapsed(ev: SweepEval) -> float | None:
    rec = ev.mf.meta.sweeps[ev.index] if ev.index < len(ev.mf.meta.sweeps) else None
    t0 = ev.mf.meta.started
    if rec is None or rec.started is None or t0 is None:
        return None
    return (rec.started - t0).total_seconds()


def _attr(name: str, scale: float = 1.0) -> Callable[[SweepEval], float | None]:
    def f(ev: SweepEval) -> float | None:
        v = getattr(ev, name)
        return None if v is None else float(v) * scale

    return f


def _pulse(which: str, attr: str, scale: float) -> Callable[[SweepEval], float | None]:
    def f(ev: SweepEval) -> float | None:
        r = getattr(ev, which)
        return None if r is None else float(getattr(r, attr)) * scale

    return f


def _mw_dbm(attr: str) -> Callable[[SweepEval], float | None]:
    def f(ev: SweepEval) -> float | None:
        v = None if ev.spectrum is None else getattr(ev.spectrum, attr)
        return 10 * math.log10(v) if v is not None and v > 0 else None

    return f


_Q = [
    Quantity("sweep", "Sweep number", "", lambda ev: float(ev.index + 1), x_only=True),
    Quantity("elapsed", "Time since start", "s", _elapsed, x_only=True),
    Quantity("frequency", "Generator frequency", "Hz", _set("generator", "frequency", "Hz")),
    Quantity("f0", "Fundamental frequency f0", "Hz", _attr("f0_hz")),
    Quantity("length", "Fiber length from f0", "m", _attr("length_m")),
    Quantity("voltage", "Supply voltage", "V", _set("manual", "supply_voltage", "V")),
    Quantity(
        "pulse_width", "Pulse width (generator)", "ns", _set("generator", "pulse_width", "ns")
    ),
    Quantity("i_max", "Pulse current I_max = U/R", "mA", _attr("i_max_a", 1e3)),
    Quantity("peak_nm", "Peak wavelength", "nm", _pk("wavelength_nm")),
    Quantity(
        "peak_err_pm",
        "Peak uncertainty",
        "pm",
        lambda ev: (
            None
            if ev.spectrum is None or ev.spectrum.peak.uncertainty_nm is None
            else ev.spectrum.peak.uncertainty_nm * 1e3
        ),
    ),
    Quantity("peak_dbm", "Peak level", "dBm", _pk("power_dbm")),
    Quantity("snr_db", "SNR", "dB", _pk("snr_db")),
    Quantity("width_pm", "Line width", "pm", _sp("width_nm", 1e3)),
    Quantity(
        "width_deconv_pm",
        "Line width after RBW deconvolution",
        "pm",
        _sp("width_deconvolved_nm", 1e3),
    ),
    Quantity("p_total_mw", "Total power P_total", "mW", _sp("p_total_mw")),
    Quantity("p_total_dbm", "Total power P_total", "dBm", _mw_dbm("p_total_mw")),
    Quantity("p_line_mw", "Line power without ASE P_line", "mW", _sp("p_line_mw")),
    Quantity("p_line_dbm", "Line power without ASE P_line", "dBm", _mw_dbm("p_line_mw")),
    Quantity("p_window_mw", "Power in the width window P_FWHM", "mW", _sp("p_window_mw")),
    Quantity("ase_mw", "ASE at the peak", "mW", _sp("ase_at_peak_mw")),
    Quantity("energy_nj", "Pulse energy from P_FWHM", "nJ", _attr("energy_j", 1e9)),
    Quantity("peak_power_w", "Peak power from P_FWHM", "W", _attr("peak_power_w")),
    Quantity("energy_line_nj", "Pulse energy from P_line", "nJ", _attr("energy_line_j", 1e9)),
    Quantity("peak_power_line_w", "Peak power from P_line", "W", _attr("peak_power_line_w")),
    Quantity("opt_fwhm_ns", "Optical pulse FWHM (scope)", "ns", _pulse("optical", "fwhm_s", 1e9)),
    Quantity(
        "opt_tau_ns", "Optical pulse τ_eff (scope)", "ns", _pulse("optical", "tau_eff_s", 1e9)
    ),
    Quantity(
        "el_fwhm_ns", "Electrical pulse FWHM (scope)", "ns", _pulse("electrical", "fwhm_s", 1e9)
    ),
]
QUANTITIES: dict[str, Quantity] = {q.key: q for q in _Q}
"""All values, keyed by :attr:`Quantity.key`, in display order."""


def column_name(q: Quantity) -> str:
    """``"Peak wavelength [nm]"``."""
    return f"{q.label} [{q.unit}]" if q.unit else q.label


def result_row(ev: SweepEval) -> dict[str, Any]:
    """One row of the results table (all quantities, status and notes)."""
    rec = ev.mf.meta.sweeps[ev.index] if ev.index < len(ev.mf.meta.sweeps) else None
    row: dict[str, Any] = {
        "file": ev.mf.name,
        "sweep": ev.index + 1,
        "label": (rec.label if rec is not None else None) or "",
    }
    for q in _Q[1:]:
        row[column_name(q)] = q.get(ev)
    if ev.spectrum is not None:
        pk = ev.spectrum.peak
        row["peak method used"] = pk.method + (" (fallback)" if pk.fallback else "")
        row["RBW [nm]"] = ev.spectrum.rbw_nm
        row["point spacing [pm]"] = ev.spectrum.step_nm * 1e3
        row["oversampling factor Δλ/RBW"] = ev.spectrum.oversampling_factor
        row["resolution limited"] = ev.spectrum.resolution_limited
    if ev.harmonic is not None:
        row["harmonic n"] = ev.harmonic.n
        row["harmonic plausible"] = ev.harmonic.ok
    row["lasing"] = ev.lasing.status if ev.lasing is not None else None
    row["sweep note"] = (rec.note if rec is not None else None) or ""
    problems = ([ev.error] if ev.error else []) + ev.warnings
    if ev.spectrum is not None:
        problems += ev.spectrum.log.warnings
    if ev.lasing is not None and not ev.lasing.ok:
        problems.append(ev.lasing.reason)
    row["warnings"] = " | ".join(dict.fromkeys(problems))
    return row


def result_rows(sel: Iterable[SweepRef], params: AnalysisParams) -> list[dict[str, Any]]:
    """Results table of a selection."""
    return [result_row(evaluate(mf, i, params)) for mf, i in sel]


# --------------------------------------------------------------------------- gratings
def find_fbgs(
    sel: Sequence[SweepRef], params: AnalysisParams, locate: bool = True
) -> list[Grating]:
    """Gratings of the selected sweeps; positions if they are one frequency scan.

    The position needs a scanned generator frequency and a known harmonic. It is only
    calculated for frequency scan files, because in a hop or a parameter scan different
    frequencies do not map the line.
    """
    spectra: list[tuple[Any, Any] | None] = []
    for mf, i in sel:
        sp = mf.sweep_spectrum(i)
        spectra.append(None if sp is None else (sp[:, 0], sp[:, 1]))
    rbw = [effective_rbw(mf, i, params) for mf, i in sel]
    found = find_gratings(spectra, params.finder_settings(), rbw)
    one_scan = bool(sel) and all(mf is sel[0][0] for mf, _ in sel)
    if not (locate and found and one_scan):
        return found
    mf = sel[0][0]
    if mf.meta.mode is not MeasurementMode.FREQUENCY_SCAN:
        return found
    ev = evaluate_uncached(mf, sel[found[0].best.sweep][1], params)
    if ev.f0_hz is None or ev.frequency_hz is None:
        return found
    freqs = [sweep_frequency_hz(m, i) for m, i in sel]
    if locate_gratings(found, freqs, params.resonator_settings(), ev.frequency_hz / ev.f0_hz) and (
        ev.harmonic is None or not ev.harmonic.ok
    ):
        for g in found:
            if g.length_m is not None and params.f0_mode != "none":
                g.note = "; ".join(filter(None, (g.note, "harmonic unclear: length uncertain")))
    return found


def _rounded(v: float | None, decimals: int, scale: float = 1.0) -> float | None:
    return None if v is None else round(v * scale, decimals)


def grating_rows(sel: Sequence[SweepRef], gratings: Sequence[Grating]) -> list[dict[str, Any]]:
    """Table of the FBG finder (one row per grating)."""
    rows: list[dict[str, Any]] = []
    located = any(g.length_m is not None for g in gratings)
    for k, g in enumerate(gratings, 1):
        b = g.best
        mf, i = sel[b.sweep]
        lo, hi = g.span_nm
        row: dict[str, Any] = {
            "FBG": k,
            "wavelength [nm]": round(b.wavelength_nm, 4),
            "uncertainty [pm]": _rounded(b.uncertainty_nm, 2, 1e3),
            "level [dBm]": round(b.level_dbm, 2),
            "height [dB]": round(b.height_db, 1),
            "width FWHM [pm]": _rounded(b.width_nm, 1, 1e3),
            "found in sweeps": len(g.lines),
            "moves by [pm]": round((hi - lo) * 1e3, 1),
            "strongest sweep": sweep_label(mf, i),
        }
        if located:
            row |= {
                "f at resonance [Hz]": _rounded(g.f_res_hz, 4),
                "L [m]": _rounded(g.length_m, 3),
                "ΔL to the nearest [m]": _rounded(g.offset_m, 3),
                "± [m]": _rounded(g.length_range_m, 3),
                "note": g.note,
            }
        rows.append(row)
    return rows


# --------------------------------------------------------------------------- hop / A-B
def hop_groups(
    mf: MeasurementFile, by: str = "frequency", n_groups: int = 2, swap: bool = False
) -> tuple[list[str], HopGrouping]:
    """Group the sweeps of a file for the hop comparison.

    Args:
        mf: The measurement.
        by: ``"frequency"`` (plan frequencies, or the distinct generator frequencies) or
            ``"position"`` (alternating A, B, … like the old A/B comparison).
        n_groups: Number of groups for ``"position"``.
        swap: Exchange A and B (only for ``"position"`` with two groups).

    Returns:
        Group names and the grouping.

    Raises:
        ValueError: If the sweeps cannot be grouped.
    """
    n = mf.n_sweeps
    if by == "position":
        k = max(1, min(int(n_groups), 6))
        group = [(i + (1 if swap and k == 2 else 0)) % k for i in range(n)]
        g = HopGrouping(group, [i // k for i in range(n)], [True] * n)
        return [chr(65 + j) for j in range(k)], g
    freqs = [sweep_frequency_hz(mf, i) for i in range(n)]
    plan_f: Sequence[float] = [float(f) for f in mf.meta.plan.get("frequencies_hz") or []]
    seq = mf.meta.plan.get("sequence") or None
    if not plan_f:
        plan_f = list(dict.fromkeys(f for f in freqs if f is not None))
        seq = None
    if not plan_f:
        raise ValueError("no generator frequencies stored; group by position instead")
    g = group_hop_sweeps(freqs, plan_f, seq)
    names = [f"{chr(65 + j)} ({_fmt_hz(f)})" for j, f in enumerate(plan_f)]
    return names, g


def _fmt_hz(f: float) -> str:
    if f >= 1e6:
        return f"{f / 1e6:.6g} MHz"
    if f >= 1e3:
        return f"{f / 1e3:.6g} kHz"
    return f"{f:.6g} Hz"


def is_hop(mf: MeasurementFile) -> bool:
    """True for multi-frequency hops (and legacy TimeScan files)."""
    return mf.meta.mode is MeasurementMode.MULTI_FREQUENCY_HOP
