"""Parameter scans and single spectra: what was varied and the strongest line per sweep.

No Qt in here. Used by the view *ParamScan*, the plot builder and the
table *Scan values*.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from frsuite.analysis.freqscan_dt import EMPTY_LIMIT_DBM, detect_bands
from frsuite.apps.analyze.compute import setting, sweep_frequency_hz
from frsuite.core.model import MeasurementMode
from frsuite.io import MeasurementFile

__all__ = [
    "LINE_DB",
    "SCAN_TYPES",
    "BandPeaks",
    "LineOverview",
    "Varied",
    "band_peaks",
    "common_grid",
    "is_frequency_scan",
    "is_parameter_scan",
    "is_single",
    "line_overview",
    "parse_sweeps",
    "scan_type",
    "summary",
    "varied",
]

FloatArray = npt.NDArray[np.float64]

LINE_DB = 10.0
"""A sweep has a line if its highest point is this far above the median of the spectrum."""

_KNOWN: dict[str, tuple[str, str]] = {
    "manual.supply_voltage": ("Supply voltage", "V"),
    "generator.pulse_width": ("Pulse width", "ns"),
    "generator.frequency": ("Generator frequency", "Hz"),
    "osa.resolution": ("OSA resolution", "nm"),
    "osa.center": ("OSA centre wavelength", "nm"),
    "osa.span": ("OSA span", "nm"),
}
_IGNORED_GROUPS = ("timing", "scope", "setup")


SCAN_TYPES = {
    "threshold": "Threshold measurement",
    "pulse": "Pulse length comparison",
    "harmonic": "Harmonics",
    "rbw": "OSA resolution",
    "other": "Other setting",
}
"""Kinds of parameter scans; the view shows the suitable plots first."""


@dataclass
class Varied:
    """A setting that changes between the sweeps of a measurement.

    Attributes:
        name: ``"group.key"``; empty if nothing was varied (then ``values`` = sweep number).
        label: Readable name.
        unit: Unit of the values.
        values: One value per sweep (NaN if unknown).
    """

    name: str
    label: str
    unit: str
    values: FloatArray

    @property
    def axis(self) -> str:
        """Axis label."""
        return f"{self.label} [{self.unit}]" if self.unit else self.label

    @property
    def octaves(self) -> bool:
        """True for frequencies that are multiples of each other (drawn per doubling)."""
        v = self.values[np.isfinite(self.values)]
        if self.name != "generator.frequency" or v.size < 2:
            return False
        return bool(v.max() >= 1.5 * v.min() > 0)

    @property
    def kind(self) -> str:
        """Group in the overview map."""
        if not self.name:
            return "Repeated sweeps"
        return "Harmonic (generator frequency)" if self.octaves else self.label

    def positions(self) -> FloatArray:
        """Positions on the plot axis: the values, or log2 for :attr:`octaves`."""
        return np.asarray(np.log2(self.values) if self.octaves else self.values, dtype=float)

    def text(self, i: int) -> str:
        """Value of one sweep with its unit, e.g. ``"12.5 V"``."""
        if not self.name:
            return f"sweep {i + 1}"
        v = self.values[i]
        return f"{v:.7g} {self.unit}".strip() if math.isfinite(v) else "–"


def _values(mf: MeasurementFile, name: str) -> tuple[FloatArray, str]:
    group, _, key = name.partition(".")
    unit: str | None = _KNOWN[name][1] if name in _KNOWN else None
    if unit is None:
        for rec in mf.meta.sweeps:
            q = rec.get(group, key)
            if q is not None and q.unit:
                unit = q.unit
                break
    out = np.full(mf.n_sweeps, np.nan)
    for i in range(mf.n_sweeps):
        v = setting(mf, i, group, key, unit)
        if isinstance(v, int | float) and not isinstance(v, bool):
            out[i] = float(v)
    return out, unit or ""


def varied(mf: MeasurementFile) -> list[Varied]:
    """Settings that change between the sweeps, the most important one first.

    The columns of the scan table come first, then supply voltage, pulse width, frequency
    and the other instrument settings. Without any the sweep number is returned.
    """
    plan = mf.meta.plan or {}
    planned = [str(c) for c in (plan.get("columns") or plan.get("varied_parameters") or [])]
    found = {
        f"{group}.{key}"
        for rec in mf.meta.sweeps
        for group, keys in rec.settings.items()
        if group not in _IGNORED_GROUPS
        for key in keys
    }
    # legacy files list everything that differs, so the known settings go first
    names = [n for n in _KNOWN if n in planned]
    names += [n for n in planned if n not in names and n.split(".")[0] not in _IGNORED_GROUPS]
    names += [n for n in _KNOWN if n in found and n not in names]
    names += sorted(found - set(names))
    out = []
    for name in names:
        values, unit = _values(mf, name)
        ok = values[np.isfinite(values)]
        if ok.size and np.ptp(ok) > 1e-9 * max(1e-12, float(np.abs(ok).max())):
            label = _KNOWN[name][0] if name in _KNOWN else name.split(".")[1].replace("_", " ")
            out.append(Varied(name, label[:1].upper() + label[1:], unit, values))
    return out or [Varied("", "Sweep number", "", np.arange(1.0, mf.n_sweeps + 1))]


def scan_type(params: Sequence[Varied]) -> str:
    """Kind of a parameter scan (key of :data:`SCAN_TYPES`) from its first varied setting."""
    v = params[0]
    if v.octaves:
        return "harmonic"
    return {
        "manual.supply_voltage": "threshold",
        "generator.pulse_width": "pulse",
        "osa.resolution": "rbw",
    }.get(v.name, "other")


# --------------------------------------------------------------------------- kinds of files
def is_parameter_scan(mf: MeasurementFile) -> bool:
    """True for parameter scans (and other files whose settings change between sweeps)."""
    if mf.meta.mode is MeasurementMode.PARAMETER_SCAN:
        return True
    if mf.meta.mode in (MeasurementMode.FREQUENCY_SCAN, MeasurementMode.MULTI_FREQUENCY_HOP):
        return False
    return mf.n_sweeps > 1 and bool(varied(mf)[0].name)


def is_frequency_scan(mf: MeasurementFile) -> bool:
    """True for frequency scans and other files with several generator frequencies."""
    if mf.meta.mode is MeasurementMode.FREQUENCY_SCAN:
        return True
    if mf.meta.mode is MeasurementMode.PARAMETER_SCAN:
        return False
    return len({sweep_frequency_hz(mf, i) for i in range(min(mf.n_sweeps, 50))} - {None}) > 1


def is_single(mf: MeasurementFile) -> bool:
    """True for single sweeps, repeated sweeps and live spectra."""
    if mf.meta.mode in (
        MeasurementMode.FREQUENCY_SCAN,
        MeasurementMode.PARAMETER_SCAN,
        MeasurementMode.MULTI_FREQUENCY_HOP,
    ):
        return False
    return not is_parameter_scan(mf)


# --------------------------------------------------------------------------- lines
@dataclass
class LineOverview:
    """Highest point of every sweep.

    Attributes:
        level_dbm: Highest level.
        nm: Its wavelength.
        above_db: Level above the median of the spectrum.
    """

    level_dbm: FloatArray
    nm: FloatArray
    above_db: FloatArray

    @property
    def line(self) -> npt.NDArray[np.bool_]:
        """Sweeps with a line (:data:`LINE_DB` above the background)."""
        with np.errstate(invalid="ignore"):
            return np.asarray(self.above_db >= LINE_DB)


def _finite(sp: FloatArray) -> tuple[FloatArray, FloatArray]:
    x, y = np.asarray(sp[:, 0], dtype=float), np.asarray(sp[:, 1], dtype=float)
    with np.errstate(invalid="ignore"):
        ok = np.isfinite(x) & np.isfinite(y) & (y > EMPTY_LIMIT_DBM)
    return x[ok], y[ok]


def line_overview(mf: MeasurementFile) -> LineOverview:
    """Highest point and height above the background of every sweep."""
    n = mf.n_sweeps
    out = LineOverview(*(np.full(n, np.nan) for _ in range(3)))
    for i in range(n):
        sp = mf.sweep_spectrum(i)
        if sp is None:
            continue
        x, y = _finite(sp)
        if y.size == 0:
            continue
        k = int(np.argmax(y))
        out.level_dbm[i], out.nm[i] = y[k], x[k]
        out.above_db[i] = y[k] - float(np.median(y))
    return out


def common_grid(mf: MeasurementFile, max_points: int = 20001) -> tuple[FloatArray, FloatArray]:
    """All spectra on one wavelength axis: ``(λ, level[sweeps, λ])``.

    Sweeps with the same axis are used as they are; others are interpolated (NaN outside).
    """
    sweeps = [mf.sweep_spectrum(i) for i in range(mf.n_sweeps)]
    axes = [s[:, 0] for s in sweeps if s is not None and s.shape[0] > 1]
    if not axes:
        return np.zeros(0), np.zeros((mf.n_sweeps, 0))
    first = axes[0]
    same = all(a.shape == first.shape and np.allclose(a, first, atol=1e-6) for a in axes)
    if same and np.isfinite(first).all():
        lam = np.asarray(first, dtype=float)
    else:
        lo = min(float(np.nanmin(a)) for a in axes)
        hi = max(float(np.nanmax(a)) for a in axes)
        step = min(float(np.nanmedian(np.abs(np.diff(a)))) for a in axes)
        lam = np.linspace(lo, hi, int(min(max_points, max(2, round((hi - lo) / step) + 1))))
        same = False
    z = np.full((len(sweeps), lam.size), np.nan)
    for i, s in enumerate(sweeps):
        if s is None or s.shape[0] < 2:
            continue
        if same:
            y = np.asarray(s[:, 1], dtype=float)
            with np.errstate(invalid="ignore"):
                z[i] = np.where(y > EMPTY_LIMIT_DBM, y, np.nan)
        else:
            x, y = _finite(s)
            if x.size > 1:
                order = np.argsort(x)
                z[i] = np.interp(lam, x[order], y[order], left=np.nan, right=np.nan)
    return lam, z


@dataclass
class BandPeaks:
    """Strongest point of one grating band in every sweep."""

    nominal_nm: float
    nm: FloatArray
    dbm: FloatArray
    line: npt.NDArray[np.bool_] = field(default_factory=lambda: np.zeros(0, dtype=bool))

    @property
    def strongest(self) -> int | None:
        """Sweep with the highest level."""
        return int(np.nanargmax(self.dbm)) if np.isfinite(self.dbm).any() else None


def band_peaks(
    mf: MeasurementFile, lam: FloatArray, z: FloatArray, half_nm: float
) -> list[BandPeaks]:
    """Wavelength and level of the peak in every band (bands found automatically).

    ``lam`` and ``z`` come from :func:`common_grid` and are only used to find the bands; the
    peaks are read from the measured points.
    """
    if lam.size < 3:
        return []
    valid = np.asarray(np.isfinite(z).any(axis=1))
    spectra = np.stack([np.broadcast_to(lam, z.shape), z], axis=2)
    nominal = detect_bands(spectra, valid, half_nm)
    out = [
        BandPeaks(
            c,
            np.full(mf.n_sweeps, np.nan),
            np.full(mf.n_sweeps, np.nan),
            np.zeros(mf.n_sweeps, dtype=bool),
        )
        for c in nominal
    ]
    for i in range(mf.n_sweeps):
        sp = mf.sweep_spectrum(i)
        if sp is None:
            continue
        x, y = _finite(sp)
        if y.size == 0:
            continue
        floor = float(np.median(y))
        for b in out:
            m = np.flatnonzero(np.abs(x - b.nominal_nm) <= half_nm)
            if m.size == 0:
                continue
            k = int(m[np.argmax(y[m])])
            b.nm[i], b.dbm[i], b.line[i] = x[k], y[k], bool(y[k] - floor >= LINE_DB)
    return out


def summary(v: Varied, lines: LineOverview) -> str:
    """One sentence about a parameter scan (first value with a line, change per doubling)."""
    on = lines.line & np.isfinite(v.values)
    if not on.any():
        return f"no line ≥ {LINE_DB:g} dB above the background"
    if not v.name:
        n = int(on.sum())
        return f"line ≥ {LINE_DB:g} dB above the background in {n} of {on.size} sweep(s)"
    k = int(np.flatnonzero(on)[np.argmin(v.values[on])])
    best = int(np.nanargmax(np.where(np.isfinite(v.values), lines.level_dbm, np.nan)))
    parts = [
        f"line ≥ {LINE_DB:g} dB above the background from {v.text(k)}",
        f"highest level {lines.level_dbm[best]:.2f} dBm at {v.text(best)}",
    ]
    ok = on & np.isfinite(lines.level_dbm)
    if v.octaves and ok.sum() > 1:
        slope = float(np.polyfit(np.log2(v.values[ok]), lines.level_dbm[ok], 1)[0])
        parts.append(f"{slope:+.1f} dB per doubling of the frequency")
    return "; ".join(parts)


def parse_sweeps(text: str, n: int) -> list[int]:
    """Zero-based sweeps from ``"2-5, 8"`` (numbers start at 1; empty or ``all`` = all).

    Raises:
        ValueError: If the text cannot be read or names no existing sweep.
    """
    t = text.strip().lower()
    if t in ("", "all"):
        return list(range(n))
    out: list[int] = []
    for part in t.replace(";", ",").split(","):
        p = part.strip().replace("–", "-")
        if not p:
            continue
        a, sep, b = p.partition("-")
        try:
            lo, hi = int(a), int(b) if sep else int(a)
        except ValueError as exc:
            raise ValueError(f"sweeps '{text}': use e.g. 2-5, 8 or all") from exc
        out += [i - 1 for i in range(min(lo, hi), max(lo, hi) + 1) if 1 <= i <= n]
    if not out:
        raise ValueError(f"sweeps '{text}': the measurement has the sweeps 1 to {n}")
    return list(dict.fromkeys(out))


def nearest(values: Sequence[float] | FloatArray, value: float) -> int | None:
    """Index of the finite value nearest to ``value``."""
    v = np.abs(np.asarray(values, dtype=float) - value)
    return int(np.nanargmin(v)) if np.isfinite(v).any() else None
