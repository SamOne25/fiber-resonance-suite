"""PDF report of one measurement: plots, key figures, gratings and parameters (no Qt here).

Pages (A4): summary with the strongest spectrum · series over the scanned quantity and all
spectra (several sweeps) · gratings, with temperature or strain if calibrations are stored ·
scope traces · results of every sweep · analysis parameters, notes and warnings. The numbers
are the same as in the analysis views (:mod:`frsuite.apps.analyze.compute`).
"""

from __future__ import annotations

import textwrap
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from frsuite import __version__
from frsuite.analysis.fbg_finder import Grating
from frsuite.analysis.sensing import Calibration
from frsuite.apps.analyze.compute import (
    QUANTITIES,
    AnalysisParams,
    SweepEval,
    SweepRef,
    column_name,
    evaluate_uncached,
    find_fbgs,
    grating_rows,
)
from frsuite.apps.analyze.sensor import SensorSeries, sensor_series
from frsuite.core.model import MeasurementMode
from frsuite.io import MeasurementFile

__all__ = ["Cancelled", "MeasurementResult", "evaluate_file", "summary_row", "write_report"]

FloatArray = npt.NDArray[np.float64]

A4 = (8.27, 11.69)
BLUE, ORANGE, GREEN, GRAY = "#2f6fb3", "#d55e00", "#009e73", "#6b6b6b"
SERIES = (BLUE, ORANGE, GREEN, "#cc79a7", "#e69f00", "#56b4e9", "#7f7f7f")
MARKERS = ("o", "s", "v", "D", "P", "X", "^")
ROWS_PER_PAGE = 48


class Cancelled(Exception):  # noqa: N818 - not an error
    """The evaluation was stopped by the user."""


@dataclass
class MeasurementResult:
    """Everything calculated for one file."""

    mf: MeasurementFile
    params: AnalysisParams
    evals: list[SweepEval]
    gratings: list[Grating]
    sensors: list[SensorSeries] = field(default_factory=list)

    @property
    def sel(self) -> list[SweepRef]:
        """All sweeps of the file."""
        return [(self.mf, i) for i in range(self.mf.n_sweeps)]

    @property
    def strongest(self) -> SweepEval | None:
        """Sweep with the highest peak."""
        ok = [e for e in self.evals if e.spectrum is not None]
        return max(ok, key=_level, default=None)

    @property
    def warnings(self) -> list[str]:
        """Load notes and warnings of all sweeps, with the number of sweeps."""
        out = [t for lv, t in self.mf.notes if lv in ("warn", "error")]
        count: Counter[str] = Counter()
        for e in self.evals:
            texts = ([e.error] if e.error else []) + e.warnings
            if e.spectrum is not None:
                texts += e.spectrum.log.warnings
            count.update(set(texts))
        n = len(self.evals)
        out += [t if n == 1 else f"{t} ({k} of {n} sweeps)" for t, k in count.most_common()]
        return out


def _level(ev: SweepEval) -> float:
    return ev.spectrum.peak.power_dbm if ev.spectrum is not None else -np.inf


def evaluate_file(
    mf: MeasurementFile,
    params: AnalysisParams,
    calibrations: Sequence[Calibration] = (),
    cancelled: Callable[[], bool] = lambda: False,
) -> MeasurementResult:
    """Evaluate every sweep of a file and find its gratings.

    Raises:
        Cancelled: If ``cancelled()`` became true.
    """
    evals = []
    for i in range(mf.n_sweeps):
        if cancelled():
            raise Cancelled
        evals.append(evaluate_uncached(mf, i, params))
    res = MeasurementResult(mf, params, evals, [])
    res.gratings = find_fbgs(res.sel, params)
    if calibrations:
        # typical values are only a guess: the report shows gratings with a calibration
        series = sensor_series(res.gratings, mf.n_sweeps, calibrations)
        res.sensors = [s for s in series if s.stored]
    return res


# --------------------------------------------------------------------------- key figures
def _q(ev: SweepEval | None, key: str) -> float | None:
    return None if ev is None else QUANTITIES[key].get(ev)


def _num(v: Any, digits: int = 6) -> str:
    if v is None:
        return "–"
    if isinstance(v, bool | np.bool_):
        return "yes" if v else "no"
    if isinstance(v, float | np.floating):
        x = float(v)
        if not np.isfinite(x):
            return "–"
        if x != 0 and (abs(x) < 1e-3 or abs(x) >= 1e8):
            return f"{x:.3e}"
        return f"{x:.{digits}g}"
    return str(v)


def _with_unit(v: float | None, key: str, digits: int) -> str:
    unit = QUANTITIES[key].unit
    return "–" if v is None else f"{_num(v, digits)} {unit}".strip()


def _power_unit(max_mw: float) -> tuple[float, str]:
    """Factor from mW and unit so that the largest value is ≥ 1 (mW, µW, nW or pW)."""
    for factor, unit in ((1.0, "mW"), (1e3, "µW"), (1e6, "nW")):
        if max_mw * factor >= 1:
            return factor, unit
    return 1e9, "pW"


def _power_text(mw: float | None) -> str:
    if mw is None:
        return "–"
    factor, unit = _power_unit(mw)
    return f"{_num(mw * factor, 4)} {unit}"


def summary_row(res: MeasurementResult) -> dict[str, Any]:
    """One row of the summary table of a folder."""
    mf, best = res.mf, res.strongest
    m = mf.meta
    row: dict[str, Any] = {
        "file": mf.name,
        "mode": m.mode.label,
        "status": m.status.state.value,
        "started": f"{m.started:%Y-%m-%d %H:%M:%S}" if m.started is not None else None,
        "sweeps": mf.n_sweeps,
        "lasing sweeps": sum(1 for e in res.evals if e.lasing is not None and e.lasing.ok),
        "strongest sweep": None if best is None else best.index + 1,
    }
    for key in ("peak_nm", "peak_dbm", "snr_db", "width_pm", "p_line_mw", "frequency", "f0"):
        row[column_name(QUANTITIES[key])] = _q(best, key)
    row[column_name(QUANTITIES["length"])] = _q(best, "length")
    row["RBW [nm]"] = None if best is None or best.spectrum is None else best.spectrum.rbw_nm
    row["FBGs"] = len(res.gratings)
    row["FBG wavelengths [nm]"] = " / ".join(f"{g.best.wavelength_nm:.3f}" for g in res.gratings)
    row["notes"] = m.notes or ""
    row["warnings"] = " | ".join(res.warnings)
    return row


# --------------------------------------------------------------------------- drawing
def _text(ax: Any, x: float, y: float, text: str, **kw: Any) -> None:
    # notes and file names are free text: a "$" must not start a formula
    ax.text(x, y, text, parse_math=False, va="top", transform=ax.transAxes, **kw)


def _style(ax: Any, xlabel: str = "", ylabel: str = "", title: str = "") -> None:
    ax.grid(True, color="#e3e3e3", lw=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#9a9a9a")
    ax.tick_params(labelsize=7, colors="#333333")
    ax.set_xlabel(xlabel, fontsize=8)
    ax.set_ylabel(ylabel, fontsize=8)
    if title:
        ax.set_title(title, fontsize=9, loc="left", parse_math=False)


def _offset_free(ax: Any, axis: str = "both") -> None:
    ax.ticklabel_format(axis=axis, style="plain", useOffset=False)


def _key_values(ax: Any, title: str, rows: Sequence[tuple[str, str]], width: int = 34) -> None:
    ax.axis("off")
    _text(ax, 0, 1, title, fontsize=10, fontweight="bold")
    y = 0.90
    for name, value in rows:
        lines = textwrap.wrap(value, width) or ["–"]
        if len(lines) > 4:
            lines = [*lines[:3], lines[3][: width - 2] + " …"]
        _text(ax, 0, y, name, fontsize=8, color=GRAY)
        for ln in lines:
            _text(ax, 0.42, y, ln, fontsize=8)
            y -= 0.066


def _figure(res: MeasurementResult, title: str) -> Any:
    from matplotlib.figure import Figure

    fig = Figure(figsize=A4)
    fig.text(0.08, 0.965, res.mf.name, fontsize=13, fontweight="bold", va="top", parse_math=False)
    fig.text(0.08, 0.942, title, fontsize=9, color=GRAY, va="top")
    return fig


def _table(ax: Any, columns: Sequence[str], rows: Sequence[Sequence[str]], widths: Any) -> None:
    """Plain table: header, thin rules, numbers right-aligned; rows from the top."""
    ax.axis("off")
    total = float(sum(widths))
    right = np.cumsum(widths) / total
    height = 1.0 / (ROWS_PER_PAGE + 2)
    for c, name in enumerate(columns):
        _text(ax, right[c] - 0.006, 1, name, fontsize=6.5, ha="right", color=GRAY, linespacing=1.1)
    y0 = 1 - 1.9 * height
    ax.plot([0, 1], [y0, y0], color="#9a9a9a", lw=0.8, transform=ax.transAxes, clip_on=False)
    for r, row in enumerate(rows):
        y = y0 - (r + 0.2) * height
        for c, value in enumerate(row):
            _text(ax, right[c] - 0.006, y, value, fontsize=7, ha="right")


def _page_summary(res: MeasurementResult) -> Any:
    mf, m, best = res.mf, res.mf.meta, res.strongest
    fig = _figure(
        res, f"Fiber Resonance Suite {__version__} · report of {datetime.now():%Y-%m-%d %H:%M}"
    )
    grid = fig.add_gridspec(
        3, 2, left=0.1, right=0.94, top=0.905, bottom=0.06, height_ratios=(1.15, 1, 1), hspace=0.28
    )
    insts = ", ".join(
        dict.fromkeys(i.label or i.model or i.profile_id or "" for i in m.instruments if i.role)
    )
    dur = m.duration_s
    info = [
        ("Mode", m.mode.label + (" (demo)" if m.demo else "")),
        ("Status", m.status.state.value),
        ("Started", f"{m.started:%Y-%m-%d %H:%M:%S}" if m.started is not None else "–"),
        ("Duration", f"{dur:.0f} s" if dur is not None else "–"),
        ("Sweeps", str(mf.n_sweeps)),
        ("Instruments", insts or "–"),
    ]
    for key, q in m.setup.items():
        if q.ok:
            info.append((key.replace("_", " ").capitalize(), f"{_num(q.value)} {q.unit}".strip()))
    info += [("Keywords", ", ".join(m.tags) or "–"), ("Notes", m.notes or "–")]
    _key_values(fig.add_subplot(grid[0, 0]), "Measurement", info)

    lasing = sum(1 for e in res.evals if e.lasing is not None and e.lasing.ok)
    figures = [
        ("Lasing sweeps", f"{lasing} of {mf.n_sweeps}"),
        ("Gratings found", str(len(res.gratings))),
    ]
    if best is not None and best.spectrum is not None:
        sp = best.spectrum
        figures += [
            ("Strongest sweep", f"#{best.index + 1}"),
            ("Peak wavelength", _with_unit(_q(best, "peak_nm"), "peak_nm", 8)),
            ("Peak level", _with_unit(_q(best, "peak_dbm"), "peak_dbm", 4)),
            ("SNR", _with_unit(_q(best, "snr_db"), "snr_db", 3)),
            (
                "Line width",
                _with_unit(_q(best, "width_pm"), "width_pm", 4)
                + (" (RBW limited)" if sp.resolution_limited else ""),
            ),
            ("Line power", _power_text(sp.p_line_mw)),
            ("Total power", _power_text(sp.p_total_mw)),
            (
                "RBW / Δλ",
                f"{_num(sp.rbw_nm)} nm / {sp.step_nm * 1e3:.4g} pm",
            ),
            ("Frequency", _with_unit(_q(best, "frequency"), "frequency", 9)),
            ("Fiber length", _with_unit(_q(best, "length"), "length", 7)),
            (
                "Pulse peak power",
                _power_text(None if best.peak_power_w is None else best.peak_power_w * 1e3),
            ),
        ]
    _key_values(fig.add_subplot(grid[0, 1]), "Key figures of the strongest sweep", figures)

    full = fig.add_subplot(grid[1, :])
    zoom = fig.add_subplot(grid[2, :])
    if best is None:
        full.axis("off")
        zoom.axis("off")
        _text(full, 0, 1, "No sweep could be evaluated (see the warnings).", fontsize=9)
        return fig
    _draw_spectrum(full, res, best, zoom=False)
    _draw_spectrum(zoom, res, best, zoom=True)
    return fig


def _draw_spectrum(ax: Any, res: MeasurementResult, ev: SweepEval, zoom: bool) -> None:
    sp = ev.mf.sweep_spectrum(ev.index)
    r = ev.spectrum
    assert sp is not None
    assert r is not None
    ok = np.isfinite(sp[:, 0]) & np.isfinite(sp[:, 1])
    x, p = sp[ok, 0], sp[ok, 1]
    pk = r.peak
    if not zoom:
        ax.plot(x, p, color=BLUE, lw=0.8)
        ax.plot([pk.wavelength_nm], [pk.power_dbm], "v", color=ORANGE, ms=6)
        _limit_level(ax, p, res.params.detection_limit_dbm)
        _style(ax, "Wavelength [nm]", "Level [dBm]", f"Spectrum of sweep #{ev.index + 1}")
        _offset_free(ax, "x")
        return
    scale, unit = _power_unit(10 ** (pk.power_dbm / 10))
    ax.plot(x, scale * 10 ** (p / 10), color=BLUE, lw=1.2, marker=".", ms=3, label="spectrum")
    if np.any(r.baseline_mw > 0):
        ax.plot(x, scale * r.baseline_mw, color=GREEN, lw=1.2, ls="--", label="ASE baseline")
    if r.width_left_nm is not None and r.width_right_nm is not None and r.width_level_mw:
        lvl = scale * (r.width_level_mw + float(r.baseline_mw[pk.index]))
        ax.plot(
            [r.width_left_nm, r.width_right_nm],
            [lvl, lvl],
            color=ORANGE,
            lw=2,
            label=f"width {(r.width_nm or 0) * 1e3:.4g} pm",
        )
    half = max((r.width_nm or res.params.fwhm_estimate_nm) * 5, 5 * float(np.mean(np.diff(x))))
    ax.set_xlim(pk.wavelength_nm - half, pk.wavelength_nm + half)
    ax.set_ylim(bottom=0)
    _style(ax, "Wavelength [nm]", f"Power [{unit}]", f"Line of sweep #{ev.index + 1}")
    _offset_free(ax, "x")
    ax.legend(fontsize=7, frameon=False)


def _limit_level(ax: Any, p: FloatArray, limit: float) -> None:
    """Y range without the points at the detection limit."""
    ok = np.isfinite(p) & (p > limit + 1e-9)
    if ok.any():
        lo, hi = float(np.percentile(p[ok], 1)), float(p[ok].max())
        ax.set_ylim(lo - 4, hi + 0.08 * (hi - lo) + 1)


def _series_x(res: MeasurementResult) -> tuple[FloatArray, str]:
    """The quantity that was varied in the measurement, for the x axis."""
    for key in ("frequency", "voltage", "pulse_width"):
        if key == "frequency" and res.mf.meta.mode is MeasurementMode.MULTI_FREQUENCY_HOP:
            continue
        v = np.array([np.nan if (a := _q(e, key)) is None else a for e in res.evals], dtype=float)
        if np.unique(v[np.isfinite(v)]).size > 1:
            return v, column_name(QUANTITIES[key])
    return np.arange(1, len(res.evals) + 1, dtype=float), "Sweep number"


def _page_series(res: MeasurementResult) -> Any:
    fig = _figure(res, "All sweeps")
    grid = fig.add_gridspec(
        4, 1, left=0.12, right=0.94, top=0.9, bottom=0.06, height_ratios=(1, 1, 1, 1.5), hspace=0.4
    )
    x, label = _series_x(res)
    lasing = np.array([e.lasing is not None and e.lasing.ok for e in res.evals])
    first = None
    for k, key in enumerate(("peak_nm", "peak_dbm", "p_line_mw")):
        ax = fig.add_subplot(grid[k], sharex=first)
        first = first or ax
        y = np.array([np.nan if (a := _q(e, key)) is None else a for e in res.evals], dtype=float)
        name = column_name(QUANTITIES[key])
        if key == "p_line_mw" and np.isfinite(y).any():
            scale, unit = _power_unit(float(np.nanmax(y)))
            y, name = y * scale, f"Line power P_line [{unit}]"
        if (~lasing).any():
            ax.plot(x[~lasing], y[~lasing], "o", ms=3, mfc="none", color=GRAY, label="not lasing")
        ax.plot(x[lasing], y[lasing], "o", ms=3.5, color=BLUE, label="lasing")
        _style(ax, label if k == 2 else "", name)
        _offset_free(ax, "x")
        if key != "p_line_mw":
            _offset_free(ax, "y")
        if k == 0 and lasing.any() and (~lasing).any():
            ax.legend(fontsize=7, frameon=False, ncols=2, loc="lower right", bbox_to_anchor=(1, 1))
    ax = fig.add_subplot(grid[3])
    _draw_all_spectra(fig, ax, res, x, label)
    return fig


def _draw_all_spectra(fig: Any, ax: Any, res: MeasurementResult, x: FloatArray, label: str) -> None:
    curves = []
    for e in res.evals:
        sp = e.mf.sweep_spectrum(e.index)
        if sp is not None:
            curves.append((e.index, sp[:, 0], sp[:, 1]))
    if not curves:
        ax.axis("off")
        return
    wl = curves[0][1]
    same = all(c[1].shape == wl.shape and np.allclose(c[1], wl, equal_nan=True) for c in curves)
    limit = res.params.detection_limit_dbm
    if len(curves) < 6 or not same:
        for k, (i, a, b) in enumerate(curves[: len(SERIES)]):
            ax.plot(a, b, lw=0.8, color=SERIES[k], label=f"#{i + 1}")
        _limit_level(ax, np.concatenate([c[2] for c in curves]), limit)
        shown = min(len(curves), len(SERIES))
        title = "Spectra" if shown == len(curves) else f"First {shown} of {len(curves)} spectra"
        _style(ax, "Wavelength [nm]", "Level [dBm]", title)
        _offset_free(ax, "x")
        ax.legend(fontsize=7, frameon=False, ncols=4)
        return
    pos = np.array([x[c[0]] for c in curves])
    order = np.argsort(np.where(np.isfinite(pos), pos, np.inf), kind="stable")
    img = np.array([curves[k][2] for k in order])
    ok = np.isfinite(img) & (img > limit + 1e-9)
    lo, hi = (np.percentile(img[ok], 5), img[ok].max()) if ok.any() else (limit, 0.0)
    mesh = ax.imshow(
        img,
        origin="lower",
        aspect="auto",
        interpolation="nearest",
        cmap="viridis",
        vmin=lo,
        vmax=hi,
        extent=(wl[0], wl[-1], 0.5, len(curves) + 0.5),
    )
    _style(ax, "Wavelength [nm]", "Sweep, sorted by x above", "All spectra")
    ax.grid(False)
    _offset_free(ax, "x")
    bar = fig.colorbar(mesh, ax=ax, pad=0.015)
    bar.set_label("Level [dBm]", fontsize=8)
    bar.ax.tick_params(labelsize=7)


def _page_gratings(res: MeasurementResult) -> Any:
    fig = _figure(res, "Gratings (FBG finder)")
    top = fig.add_axes((0.12, 0.62, 0.82, 0.27))
    dips = res.params.fbg_kind == "dips"
    hold: list[tuple[FloatArray, FloatArray]] = []
    for mf, i in res.sel:
        sp = mf.sweep_spectrum(i)
        if sp is None:
            continue
        if hold and hold[-1][0].shape == sp[:, 0].shape and np.allclose(hold[-1][0], sp[:, 0]):
            f = np.fmin if dips else np.fmax
            hold[-1] = (hold[-1][0], f(hold[-1][1], sp[:, 1]))
        else:
            hold.append((sp[:, 0], sp[:, 1]))
    for a, b in hold[:20]:
        top.plot(a, b, color=BLUE, lw=0.8)
    if hold:
        _limit_level(top, np.concatenate([h[1] for h in hold]), res.params.detection_limit_dbm)
    if not dips:
        lo, hi = top.get_ylim()
        top.set_ylim(lo, hi + 0.12 * (hi - lo))
    for k, g in enumerate(res.gratings, 1):
        best = g.best
        top.annotate(
            str(k),
            (best.wavelength_nm, best.level_dbm),
            xytext=(0, -9 if dips else 6),
            textcoords="offset points",
            ha="center",
            va="top" if dips else "bottom",
            fontsize=8,
        )
        top.plot([best.wavelength_nm], [best.level_dbm], "^" if dips else "v", color=ORANGE, ms=5)
    what = "Lowest" if dips else "Highest"
    _style(top, "Wavelength [nm]", "Level [dBm]", f"{what} level of all sweeps")
    _offset_free(top, "x")

    rows = grating_rows(res.sel, res.gratings)
    located = any("L [m]" in r for r in rows)
    cols = [
        ("FBG", "FBG", 1, 3),
        ("wavelength [nm]", "wavelength\n[nm]", 2, 8),
        ("level [dBm]", "level\n[dBm]", 1.5, 4),
        ("height [dB]", "height\n[dB]", 1.4, 3),
        ("width FWHM [pm]", "FWHM\n[pm]", 1.4, 4),
        ("found in sweeps", "in\nsweeps", 1.4, 4),
        ("moves by [pm]", "moves by\n[pm]", 1.6, 3),
    ]
    if located:
        cols += [
            ("f at resonance [Hz]", "f_res\n[Hz]", 2.1, 8),
            ("L [m]", "L\n[m]", 1.9, 7),
            ("ΔL to the nearest [m]", "ΔL\n[m]", 1.5, 4),
            ("± [m]", "±\n[m]", 1.3, 2),
        ]
    # only the first page of the table: more than 20 gratings are in the exported table
    shown = rows[:20]
    ax = fig.add_axes((0.08, 0.06, 0.86, 0.86 * 0.56 * 11.69 / 8.27 * 0.72))
    texts = [[_num(r.get(key), d) for key, _h, _w, d in cols] for r in shown]
    _table_block(ax, [h for _k, h, _w, _d in cols], texts, [w for _k, _h, w, _d in cols])
    notes = []
    if len(rows) > len(shown):
        notes.append(f"{len(rows) - len(shown)} more gratings: see the table of the gratings.")
    if located:
        notes.append(
            "ΔL = distance to the nearest grating; ± = half width of the resonance window plus "
            "1 ps/(nm·km) uncertainty of the dispersion. Only valid if all gratings are resonant "
            "at the same harmonic; gratings that lase in turn can shift each other's resonance."
        )
    notes += [f"FBG {k}: {g.note}" for k, g in enumerate(res.gratings, 1) if g.note]
    y = 0.045 + 0.012 * sum(len(textwrap.wrap(n, 125)) for n in notes[:8])
    for n in notes[:8]:
        for line in textwrap.wrap(n, 125):
            fig.text(0.08, y, line, fontsize=7, color=GRAY, va="top")
            y -= 0.012
    return fig


def _table_block(ax: Any, header: Any, rows: Any, widths: Any) -> None:
    """Table with the line height of the results pages in a smaller block."""
    box = ax.get_position()
    height = 0.86
    ax.set_position((box.x0, 0.56 - height, box.width, height))
    _table(ax, header, rows, widths)


def _page_sensors(res: MeasurementResult) -> Any:
    fig = _figure(res, "Temperature / strain from the stored calibrations")
    kinds = list(dict.fromkeys(s.calibration.quantity for s in res.sensors))
    grid = fig.add_gridspec(3, 1, left=0.12, right=0.94, top=0.9, bottom=0.06, hspace=0.35)
    x, label = _series_x(res)
    for k, kind in enumerate(kinds):
        ax = fig.add_subplot(grid[k])
        for s in res.sensors:
            if s.calibration.quantity != kind:
                continue
            n = (s.number - 1) % len(SERIES)
            order = np.argsort(x, kind="stable")
            ax.plot(
                x[order],
                s.value[order],
                marker=MARKERS[n],
                ms=3.5,
                lw=0.9,
                color=SERIES[n],
                label=s.label,
            )
        unit = next(s.calibration.unit for s in res.sensors if s.calibration.quantity == kind)
        _style(ax, label, f"{kind.capitalize()} [{unit}]")
        _offset_free(ax)
        ax.legend(fontsize=7, frameon=False, ncols=3, loc="lower left", bbox_to_anchor=(0, 1))
    ax = fig.add_subplot(grid[2])
    ax.axis("off")
    y = 1.0
    for s in res.sensors:
        c = s.calibration
        finite = s.value[np.isfinite(s.value)]
        rng = f"{_num(finite.min(), 4)} … {_num(finite.max(), 4)} {c.unit}" if finite.size else "–"
        line = (
            f"{s.label}: {rng};  K₁ = {_num(c.k1_pm, 5)} pm/{c.unit}"
            + (f", K₂ = {_num(c.k2_pm, 3)} pm/{c.unit}²" if c.k2_pm else "")
            + f", λ₀ = {s.lambda0_nm:.4f} nm at {c.value0:g} {c.unit} ({c.source})"
        )
        _text(ax, 0, y, line, fontsize=8)
        y -= 0.07
    _text(
        ax,
        0,
        y - 0.03,
        "One grating cannot tell temperature and strain apart: the other one must be constant.",
        fontsize=7,
        color=GRAY,
    )
    return fig


def _page_scope(res: MeasurementResult) -> Any | None:
    best = res.strongest or (res.evals[0] if res.evals else None)
    sc = None if best is None else best.mf.sweep_scope(best.index)
    if sc is None or best is None:
        return None
    channels = [c for c in range(1, sc.shape[1]) if np.isfinite(sc[:, c]).any()]
    if not channels:
        return None
    names = {c.channel.upper(): c.name for c in best.mf.meta.channels}
    fig = _figure(res, f"Scope traces of sweep #{best.index + 1}")
    rows = max(3, len(channels))
    grid = fig.add_gridspec(rows, 1, left=0.12, right=0.94, top=0.9, bottom=0.06, hspace=0.35)
    first = None
    for k, c in enumerate(channels):
        ax = fig.add_subplot(grid[k], sharex=first)
        first = first or ax
        ax.plot(sc[:, 0] * 1e9, sc[:, c], color=BLUE, lw=0.8)
        name = names.get(f"CH{c}") or ""
        _style(ax, "Time [ns]", "Voltage [V]", f"CH{c}" + (f": {name}" if name else ""))
    return fig


def _pages_results(res: MeasurementResult) -> list[Any]:
    cols = (
        ("sweep", "sweep", 1.0, 4),
        ("frequency", "f\n[Hz]", 2.0, 9),
        ("voltage", "U\n[V]", 1.0, 4),
        ("peak_nm", "peak\n[nm]", 1.7, 8),
        ("peak_dbm", "level\n[dBm]", 1.3, 4),
        ("snr_db", "SNR\n[dB]", 1.1, 3),
        ("width_pm", "width\n[pm]", 1.3, 4),
        ("p_line_mw", "P_line\n[mW]", 1.6, 4),
        ("p_total_mw", "P_total\n[mW]", 1.6, 4),
        ("peak_power_w", "P_peak\n[W]", 1.5, 4),
        ("lasing", "status", 1.4, 0),
    )
    out = []
    for start in range(0, len(res.evals), ROWS_PER_PAGE):
        part = res.evals[start : start + ROWS_PER_PAGE]
        rows = []
        for e in part:
            row = [str(e.index + 1)]
            row += [_num(_q(e, key), d) for key, _h, _w, d in cols[1:-1]]
            rows.append([*row, e.lasing.status if e.lasing is not None else "–"])
        fig = _figure(res, f"Results, sweeps {part[0].index + 1} to {part[-1].index + 1}")
        ax = fig.add_axes((0.08, 0.05, 0.86, 0.86))
        _table(ax, [h for _k, h, _w, _d in cols], rows, [w for _k, _h, w, _d in cols])
        out.append(fig)
    return out


def _page_parameters(res: MeasurementResult) -> Any:
    fig = _figure(res, "Analysis parameters, warnings")
    ax = fig.add_axes((0.08, 0.05, 0.86, 0.86))
    ax.axis("off")
    y, step = 1.0, 0.0165
    for name, value in res.params.as_parameters().items():
        _text(ax, 0, y, name, fontsize=8, color=GRAY)
        _text(ax, 0.42, y, _num(value), fontsize=8)
        y -= step
    lines = [ln for w in res.warnings for ln in textwrap.wrap(f"• {w}", 120)]
    y -= step
    _text(ax, 0, y, "Warnings" if lines else "No warnings", fontsize=10, fontweight="bold")
    y -= 1.5 * step
    room = max(1, int(y / step))
    if len(lines) > room:
        lines = [*lines[: room - 1], f"… {len(lines) - room + 1} more lines"]
    for ln in lines:
        _text(ax, 0, y, ln, fontsize=8)
        y -= step
    return fig


def write_report(res: MeasurementResult, path: str | Path) -> Path:
    """Write the PDF (a partly written file never replaces an older report).

    Raises:
        OSError: If the file cannot be written, e.g. because it is open in a PDF viewer.
        ImportError: If Matplotlib is not installed.
    """
    from matplotlib.backends.backend_pdf import FigureCanvasPdf, PdfPages

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    pages: list[Any] = [_page_summary(res)]
    if len(res.evals) > 1:
        pages.append(_page_series(res))
    if res.gratings:
        pages.append(_page_gratings(res))
    if res.sensors:
        pages.append(_page_sensors(res))
    scope = _page_scope(res)
    if scope is not None:
        pages.append(scope)
    pages += _pages_results(res)
    pages.append(_page_parameters(res))
    tmp = target.with_name(target.name + ".part")
    try:
        meta = {
            "Title": f"Fiber Resonance Suite report: {res.mf.name}",
            "Creator": f"Fiber Resonance Suite {__version__}",
        }
        with PdfPages(tmp, metadata=meta) as pdf:
            for k, fig in enumerate(pages, 1):
                FigureCanvasPdf(fig)
                fig.text(0.94, 0.02, f"{k} / {len(pages)}", fontsize=7, color=GRAY, ha="right")
                pdf.savefig(fig, dpi=200)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return target
