"""Plot builder: what is drawn, without Qt (stored as JSON, easy to test).

A :class:`PlotSpec` holds the kind of plot, axes, texts and one :class:`CurveRow` per
measurement. :func:`build_curves` turns it into curves with a legend text and the values
that can be read from them.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from frsuite.analysis.freqscan_dt import EMPTY_LIMIT_DBM
from frsuite.apps.analyze.compute import QUANTITIES, AnalysisParams, column_name, evaluate
from frsuite.apps.analyze.series import parse_sweeps, varied
from frsuite.io import MeasurementFile

__all__ = ["DRAW", "KINDS", "Curve", "CurveRow", "PlotSpec", "build_curves", "default_labels"]

FloatArray = npt.NDArray[np.float64]

KINDS = {
    "spectra": "Spectra",
    "pd": "Photodiode (CH3)",
    "driver": "Driver (CH2)",
    "values": "Values over a parameter",
}
DRAW = {"each": "each sweep", "mean": "mean", "max": "maximum"}


@dataclass
class CurveRow:
    """One measurement in the plot."""

    file: str
    """Path of the measurement."""
    sweeps: str = "all"
    draw: str = "each"
    legend: str = ""
    """Own legend text; empty = name of the measurement and the varied value."""
    color: str = ""
    show: bool = True


@dataclass
class PlotSpec:
    """Everything the plot builder needs to draw the same plot again."""

    kind: str = "spectra"
    x_key: str = "voltage"
    y_key: str = "peak_dbm"
    title: str = ""
    x_label: str = ""
    y_label: str = ""
    x_from: float | None = None
    x_to: float | None = None
    y_from: float | None = None
    y_to: float | None = None
    y_scale: str = "db"
    """Spectra: ``db`` (dBm) or ``linear`` (nW)."""
    normalize: bool = False
    offset: float = 0.0
    """Shift from curve to curve on the y axis."""
    legend: str = "top right"
    grid: bool = True
    lines: bool = True
    markers: bool = True
    rows: list[CurveRow] = field(default_factory=list)

    def save(self, path: Path) -> None:
        """Store as JSON."""
        path.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> PlotSpec:
        """Read a stored plot; unknown keys are ignored.

        Raises:
            ValueError: If the file is no stored plot.
        """
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
            raise ValueError("this file is no stored plot")
        names = {f.name for f in fields(cls)} - {"rows"}
        out = cls(**{k: v for k, v in data.items() if k in names})
        if out.kind not in KINDS or out.x_key not in QUANTITIES or out.y_key not in QUANTITIES:
            raise ValueError("unknown kind of plot or value")
        row_names = {f.name for f in fields(CurveRow)}
        for r in data["rows"]:
            if isinstance(r, dict) and "file" in r:
                out.rows.append(CurveRow(**{k: v for k, v in r.items() if k in row_names}))
        return out


@dataclass
class Curve:
    """One curve of the plot."""

    x: FloatArray
    y: FloatArray
    name: str
    row: int
    """Index of the :class:`CurveRow`."""
    part: float = 0.0
    """Position inside the row (0 first … 1 last sweep), for the shade."""
    alone: bool = True
    """False if the row has several curves."""
    values: dict[str, Any] = field(default_factory=dict)


def default_labels(spec: PlotSpec) -> tuple[str, str]:
    """Axis labels used if none are typed in."""
    if spec.kind == "values":
        return column_name(QUANTITIES[spec.x_key]), column_name(QUANTITIES[spec.y_key])
    if spec.kind == "spectra":
        if spec.normalize:
            y = "Level relative to the maximum [dB]" if spec.y_scale == "db" else "Relative power"
        else:
            y = "Level [dBm]" if spec.y_scale == "db" else "Power [nW]"
        return "Wavelength [nm]", y
    name = "Photodiode" if spec.kind == "pd" else "Driver"
    return "Time [ns]", f"{name} (relative)" if spec.normalize else f"{name} [V]"


def _trace(mf: MeasurementFile, i: int, kind: str) -> tuple[FloatArray, FloatArray] | None:
    """Raw curve of a sweep: λ [nm] and nW, or t [ns] and V."""
    if kind == "spectra":
        sp = mf.sweep_spectrum(i)
        if sp is None:
            return None
        with np.errstate(invalid="ignore"):
            ok = np.isfinite(sp[:, 0]) & np.isfinite(sp[:, 1]) & (sp[:, 1] > EMPTY_LIMIT_DBM)
        return np.asarray(sp[ok, 0]), np.asarray(10 ** (sp[ok, 1] / 10) * 1e6)
    sc = mf.sweep_scope(i)
    col = 3 if kind == "pd" else 2
    if sc is None or sc.shape[1] <= col:
        return None
    ok = np.isfinite(sc[:, 0]) & np.isfinite(sc[:, col])
    return (np.asarray(sc[ok, 0] * 1e9), np.asarray(sc[ok, col])) if ok.any() else None


def _combine(
    traces: Sequence[tuple[FloatArray, FloatArray]], how: str
) -> tuple[FloatArray, FloatArray]:
    x = traces[0][0]
    ys = np.stack(
        [
            y if a.shape == x.shape and np.allclose(a, x) else np.interp(x, a, y, np.nan, np.nan)
            for a, y in traces
        ]
    )
    some = np.isfinite(ys).any(axis=0)
    part = ys[:, some]
    return x[some], np.asarray(
        np.nanmax(part, axis=0) if how == "max" else np.nanmean(part, axis=0)
    )


def _width(x: FloatArray, y: FloatArray, k: int) -> float | None:
    """Full width at half maximum around point ``k`` (linear interpolation; ``None``: open)."""
    half = y[k] / 2
    edges = []
    for step in (-1, 1):
        i = k
        while 0 <= i + step < y.size and y[i + step] > half:
            i += step
        j = i + step
        if not 0 <= j < y.size:
            return None
        edges.append(x[i] + (y[i] - half) / (y[i] - y[j]) * (x[j] - x[i]))
    return float(abs(edges[1] - edges[0]))


def _read(spec: PlotSpec, x: FloatArray, y: FloatArray) -> dict[str, Any]:
    """Maximum (and width) of a curve inside the chosen x range."""
    lo = -math.inf if spec.x_from is None else spec.x_from
    hi = math.inf if spec.x_to is None else spec.x_to
    m = np.isfinite(x) & np.isfinite(y) & (x >= min(lo, hi)) & (x <= max(lo, hi))
    if not m.any():
        return {}
    xs, ys = x[m], y[m]
    k = int(np.argmax(ys))
    if spec.kind == "spectra":
        w = _width(xs, ys, k)
        return {
            "maximum at [nm]": float(xs[k]),
            "level [dBm]": float(10 * np.log10(ys[k] * 1e-6)) if ys[k] > 0 else None,
            "width at −3 dB [pm]": None if w is None else w * 1e3,
        }
    if spec.kind == "values":
        return {
            f"maximum at {column_name(QUANTITIES[spec.x_key])}": float(xs[k]),
            f"maximum {column_name(QUANTITIES[spec.y_key])}": float(ys[k]),
            "minimum": float(np.min(ys)),
            "points": int(ys.size),
        }
    w = _width(xs, ys - float(np.median(ys)), k)
    return {
        "maximum at [ns]": float(xs[k]),
        "maximum [V]": float(ys[k]),
        "width at half height [ns]": w,
    }


def _scaled(spec: PlotSpec, y: FloatArray, number: int) -> FloatArray:
    out = np.asarray(y, dtype=float)
    top = float(np.nanmax(out)) if np.isfinite(out).any() else 1.0
    if spec.kind == "spectra" and spec.y_scale == "db":
        with np.errstate(divide="ignore", invalid="ignore"):
            out = 10 * np.log10(out if spec.normalize else out * 1e-6)
        if spec.normalize and top > 0:
            out = out - 10 * math.log10(top)
    elif spec.normalize and top != 0:
        out = out / top
    return np.asarray(out + spec.offset * number, dtype=float)


def build_curves(
    spec: PlotSpec,
    find: Callable[[str], MeasurementFile | None],
    params: AnalysisParams,
) -> tuple[list[Curve], list[str]]:
    """Curves of a plot and messages about rows that cannot be drawn.

    Args:
        spec: The plot.
        find: Path of a measurement -> opened file (``None`` if it is not open).
        params: Analysis parameters for *Values over a parameter*.
    """
    out: list[Curve] = []
    problems: list[str] = []
    for r, row in enumerate(spec.rows):
        if not row.show:
            continue
        mf = find(row.file)
        if mf is None:
            problems.append(f"{Path(row.file).stem}: not opened")
            continue
        try:
            sweeps = parse_sweeps(row.sweeps, mf.n_sweeps)
        except ValueError as exc:
            problems.append(f"{mf.name}: {exc}")
            continue
        name = row.legend.strip() or mf.name
        if spec.kind == "values":
            evs = [evaluate(mf, i, params) for i in sweeps]
            qx, qy = QUANTITIES[spec.x_key], QUANTITIES[spec.y_key]
            x = np.array([_num(qx.get(e)) for e in evs])
            y = np.array([_num(qy.get(e)) for e in evs])
            m = np.isfinite(x) & np.isfinite(y)
            if not m.any():
                problems.append(f"{mf.name}: no values for {qx.label} / {qy.label}")
                continue
            order = np.argsort(x[m], kind="stable")
            c = Curve(x[m][order], y[m][order], name, r)
            c.values = _read(spec, c.x, c.y)
            c.y = _scaled(spec, c.y, len(out))
            out.append(c)
            continue
        traces = [(i, t) for i in sweeps if (t := _trace(mf, i, spec.kind)) is not None]
        traces = [(i, t) for i, t in traces if t[0].size > 1]
        if not traces:
            problems.append(f"{mf.name}: no {KINDS[spec.kind]} in this measurement")
            continue
        if row.draw in ("mean", "max") and len(traces) > 1:
            both = _combine([t for _i, t in traces], row.draw)
            label = name if row.legend.strip() else f"{name}, {DRAW[row.draw]}"
            parts = [(label, both)]
        elif len(traces) == 1 and row.legend.strip():
            parts = [(name, traces[0][1])]
        else:
            v = varied(mf)[0]
            parts = [(f"{name}, {v.text(i)}" if mf.n_sweeps > 1 else name, t) for i, t in traces]
        for k, (label, (x, y)) in enumerate(parts):
            c = Curve(x, y, label, r, k / max(1, len(parts) - 1), len(parts) == 1)
            c.values = _read(spec, x, y)
            c.y = _scaled(spec, y, len(out))
            out.append(c)
    _differences(out)
    return out, problems


def _differences(curves: Sequence[Curve]) -> None:
    """Add the difference of the maximum position and height to the first curve."""
    if len(curves) < 2 or not curves[0].values:
        return
    first = curves[0].values
    keys = [k for k in first if k.startswith(("maximum", "level"))]
    for c in curves:
        for k in keys:
            a, b = c.values.get(k), first.get(k)
            if a is None or b is None:
                continue
            if k == "maximum at [nm]":
                c.values["Δλ to the first [pm]"] = (a - b) * 1e3
            else:
                c.values[f"Δ {k}".replace("[dBm]", "[dB]")] = a - b


def _num(v: float | None) -> float:
    return float("nan") if v is None else float(v)
