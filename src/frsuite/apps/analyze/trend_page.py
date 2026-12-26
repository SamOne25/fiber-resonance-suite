"""Trend / threshold: one value over another for all selected sweeps, with fits.

X and Y (and optionally a second Y on the right) are chosen from every value the analysis
calculates or the metadata hold (supply voltage, pulse current, frequency, f0, time …).
One curve per file (can be switched off). Fits (:func:`frsuite.analysis.series.fit_trend`)
within an x range: straight line with threshold (zero crossing), through the origin, or
power law.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.resonator import length_from_frequency
from frsuite.analysis.series import TrendFit, fit_trend
from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, ResultTable, fmt
from frsuite.apps.analyze.compute import QUANTITIES, column_name, evaluate
from frsuite.apps.analyze.length_cursor import LengthCursor
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import SERIES_COLORS, make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile

__all__ = ["TrendPage", "parse_float"]


def parse_float(text: str) -> float | None:
    """``"1,5"`` or ``"1.5"`` → 1.5; empty or invalid → ``None``."""
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        return None


class TrendPage(AnalysisPage):
    """A value over another one, per file, with threshold fit."""

    title = "Trend / threshold"
    explain_method = "least-squares fit of the points inside the x range, per file or for all"
    explain_formula = (
        "line: y = a·x + b, threshold x_th = −b/a, σ(x_th) by error propagation;  "
        "through the origin: y = a·x;  power law: y = c·x^b (line in log-log);  R²"
    )
    explain_doc = "series"

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.x_sel = QComboBox()
        self.y_sel = QComboBox()
        self.y2_sel = QComboBox()
        self.y2_sel.addItem("(none)", None)
        for q in QUANTITIES.values():
            self.x_sel.addItem(column_name(q), q.key)
            if not q.x_only:
                self.y_sel.addItem(column_name(q), q.key)
                self.y2_sel.addItem(column_name(q), q.key)
        self.x_sel.setCurrentIndex(self.x_sel.findData("voltage"))
        self.y_sel.setCurrentIndex(self.y_sel.findData("p_line_mw"))
        self.per_file = QCheckBox("One curve per file")
        self.per_file.setChecked(True)
        self.lines = QCheckBox("Connect points")
        self.markers = QCheckBox("Markers A/B (ΔL)")
        set_tip(self.markers, "trend.markers")
        self.fit = QComboBox()
        for value, text in (
            (None, "No fit"),
            ("linear", "Straight line + threshold"),
            ("origin", "Through the origin"),
            ("power", "Power law y = c·x^b"),
        ):
            self.fit.addItem(text, value)
        self.fit.setCurrentIndex(1)
        self.x_lo = QLineEdit()
        self.x_hi = QLineEdit()
        for e in (self.x_lo, self.x_hi):
            e.setPlaceholderText("all")
            e.setMaximumWidth(80)
        set_tip(self.x_sel, "trend.x")
        set_tip(self.y_sel, "trend.y")
        set_tip(self.y2_sel, "trend.y2")
        set_tip(self.per_file, "trend.per_file")
        set_tip(self.lines, "trend.lines")
        set_tip(self.fit, "trend.fit")
        set_tip(self.x_lo, "trend.x_lo")
        set_tip(self.x_hi, "trend.x_hi")
        bar1 = QHBoxLayout()
        bar1.addWidget(QLabel("X:"))
        bar1.addWidget(self.x_sel, 1)
        bar1.addWidget(QLabel("Y:"))
        bar1.addWidget(self.y_sel, 1)
        bar1.addWidget(QLabel("Y right:"))
        bar1.addWidget(self.y2_sel, 1)
        bar2 = QHBoxLayout()
        bar2.addWidget(self.per_file)
        bar2.addWidget(self.lines)
        bar2.addWidget(self.markers)
        bar2.addStretch(1)
        bar2.addWidget(QLabel("Fit:"))
        bar2.addWidget(self.fit)
        bar2.addWidget(QLabel("in X from"))
        bar2.addWidget(self.x_lo)
        bar2.addWidget(QLabel("to"))
        bar2.addWidget(self.x_hi)

        self.plot = make_plot()
        add_plot_help(self.plot, "Trend / threshold")
        self.plot.addLegend(offset=(10, 10))
        item = self.plot.getPlotItem()
        self.vb2 = pg.ViewBox()
        item.showAxis("right")
        item.scene().addItem(self.vb2)
        item.getAxis("right").linkToView(self.vb2)
        self.vb2.setXLink(item)
        item.getViewBox().sigResized.connect(self._sync_vb2)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.results = ResultTable(ctx)
        split = QSplitter()
        split.setOrientation(pg.QtCore.Qt.Orientation.Vertical)
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.plot, 1)
        tl.addWidget(self.result)
        split.addWidget(top)
        split.addWidget(self.results)
        split.setSizes([520, 200])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar1)
        lay.addLayout(bar2)
        lay.addWidget(split, 1)

        self.fits: list[tuple[str, TrendFit | str]] = []
        self.length_cursor = LengthCursor(self.plot, self._length_at_x, "x", "Hz")
        self.markers.toggled.connect(self.length_cursor.show_markers)
        for c in (self.x_sel, self.y_sel, self.y2_sel, self.fit):
            c.currentIndexChanged.connect(self.refresh)
        for b in (self.per_file, self.lines):
            b.toggled.connect(self.refresh)
        for e in (self.x_lo, self.x_hi):
            e.editingFinished.connect(self.refresh)

    def _length_at_x(self, value: float) -> float | None:
        key = self.x_sel.currentData()
        if key == "length":
            return value
        if key == "f0" and value > 0:
            p = self.ctx.params
            return float(length_from_frequency(value, p.group_index, p.resonator_type))
        return None

    def _update_cursor(self) -> None:
        key = self.x_sel.currentData()
        ok = key in ("f0", "length")
        self.length_cursor.enabled = ok
        self.length_cursor.unit = "Hz" if key == "f0" else "m"
        self.markers.setEnabled(ok)
        if not ok and self.markers.isChecked():
            self.markers.setChecked(False)
        if not ok:
            self.length_cursor.hover.setVisible(False)
            self.length_cursor.hover_text = ""
        self.length_cursor.attach()

    def _sync_vb2(self) -> None:
        self.vb2.setGeometry(self.plot.getPlotItem().getViewBox().sceneBoundingRect())

    def series(self) -> list[tuple[str, np.ndarray, np.ndarray, np.ndarray | None, list[int]]]:
        """(name, x, y, y2, sweep numbers) per file or for all sweeps together."""
        sel = self.ctx.selection()
        params = self.ctx.params
        qx = QUANTITIES[str(self.x_sel.currentData())]
        qy = QUANTITIES[str(self.y_sel.currentData())]
        k2 = self.y2_sel.currentData()
        qy2 = QUANTITIES[str(k2)] if k2 else None
        groups: dict[int, tuple[MeasurementFile, list[int]]] = {}
        for mf, i in sel:
            key = id(mf) if self.per_file.isChecked() else 0
            groups.setdefault(key, (mf, []))[1].append(i)
        out = []
        for mf, idx in groups.values():
            refs = [(mf, i) for i in idx] if self.per_file.isChecked() else sel
            evs = [evaluate(m, i, params) for m, i in refs]
            xs = np.array([_num(qx.get(e)) for e in evs])
            ys = np.array([_num(qy.get(e)) for e in evs])
            y2 = np.array([_num(qy2.get(e)) for e in evs]) if qy2 is not None else None
            name = mf.name if self.per_file.isChecked() else f"{len(sel)} sweeps"
            out.append((name, xs, ys, y2, [i + 1 for _, i in refs]))
        return out

    def refresh(self) -> None:
        """Redraw and refit."""
        item = self.plot.getPlotItem()
        item.clear()
        self.vb2.clear()
        if item.legend is not None:
            item.legend.clear()
        qx = QUANTITIES[str(self.x_sel.currentData())]
        qy = QUANTITIES[str(self.y_sel.currentData())]
        k2 = self.y2_sel.currentData()
        item.setLabel("bottom", column_name(qx))
        item.setLabel("left", column_name(qy))
        item.getAxis("right").setLabel(column_name(QUANTITIES[str(k2)]) if k2 else "")
        item.getAxis("right").setStyle(showValues=bool(k2))
        kind = self.fit.currentData()
        rng = (parse_float(self.x_lo.text()), parse_float(self.x_hi.text()))
        self.fits = []
        rows: list[dict[str, Any]] = []
        texts: list[str] = []
        series = self.series()
        if not self.ctx.selection():
            item.setTitle("Select sweeps in the 'Data' panel")
        else:
            item.setTitle(None)
        for k, (name, xs, ys, y2, nums) in enumerate(series):
            color = SERIES_COLORS[k % len(SERIES_COLORS)]
            m = np.isfinite(xs) & np.isfinite(ys)
            order = np.argsort(xs[m])
            item.plot(
                xs[m][order],
                ys[m][order],
                pen=pen(color, 1.0) if self.lines.isChecked() else None,
                symbol="o",
                symbolSize=7,
                symbolBrush=pg.mkBrush(color),
                symbolPen=None,
                name=name,
            )
            if y2 is not None:
                m2 = np.isfinite(xs) & np.isfinite(y2)
                o2 = np.argsort(xs[m2])
                curve = pg.PlotDataItem(
                    xs[m2][o2],
                    y2[m2][o2],
                    pen=pen(color, 1.0, dashed=True) if self.lines.isChecked() else None,
                    symbol="s",
                    symbolSize=6,
                    symbolBrush=pg.mkBrush(None),
                    symbolPen=pg.mkPen(color),
                )
                self.vb2.addItem(curve)
            if kind:
                try:
                    fit = fit_trend(xs, ys, str(kind), rng)
                except ValueError as exc:
                    self.fits.append((name, str(exc)))
                    texts.append(f"{name}: fit not possible ({exc})")
                else:
                    self.fits.append((name, fit))
                    texts.append(f"{name}: {_describe(fit, qx.unit, qy.unit)}")
                    self._draw_fit(fit, xs[m], color)
            for x, y, n in zip(xs, ys, nums, strict=True):
                row = {
                    "series": name,
                    "sweep": n,
                    column_name(qx): _opt(x),
                    column_name(qy): _opt(y),
                }
                rows.append(row)
            if y2 is not None:
                for r, v in zip(rows[-len(nums) :], y2, strict=True):
                    r[column_name(QUANTITIES[str(k2)])] = _opt(v)
        self._sync_vb2()
        self._update_cursor()
        self.result.setText("<br>".join(texts))
        self.results.set_rows(rows)

    def _draw_fit(self, fit: TrendFit, xs: np.ndarray, color: str) -> None:
        if xs.size == 0:
            return
        lo = float(np.nanmin(xs))
        hi = float(np.nanmax(xs))
        if fit.kind == "linear" and fit.threshold is not None and np.isfinite(fit.threshold):
            lo = min(lo, fit.threshold)
        xx = np.linspace(lo, hi, 200)
        if fit.kind == "power":
            xx = xx[xx > 0]
            yy = fit.slope * xx ** (fit.exponent or 1.0)
        else:
            yy = fit.slope * xx + fit.intercept
        self.plot.getPlotItem().plot(xx, yy, pen=pen(color, 1.5, dashed=True))
        if fit.kind == "linear" and fit.threshold is not None:
            self.plot.getPlotItem().addItem(
                pg.InfiniteLine(fit.threshold, angle=90, pen=pen(color, 1, dashed=True))
            )

    def plot_widgets(self) -> list[Any]:
        """The trend plot (the right axis is not exported)."""
        return [self.plot]

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Points of all series plus the fit results as parameters."""
        extra: dict[str, Any] = {
            "x": self.x_sel.currentText(),
            "y": self.y_sel.currentText(),
            "fit": self.fit.currentText(),
            "fit range x": f"{self.x_lo.text() or 'all'} … {self.x_hi.text() or 'all'}",
        }
        for name, fit in self.fits:
            if isinstance(fit, str):
                extra[f"fit {name}"] = f"not possible: {fit}"
                continue
            extra[f"fit {name}: slope"] = fit.slope
            extra[f"fit {name}: slope error"] = fit.slope_err
            extra[f"fit {name}: intercept"] = fit.intercept
            extra[f"fit {name}: R²"] = fit.r_squared
            extra[f"fit {name}: points"] = fit.n_points
            if fit.threshold is not None:
                extra[f"fit {name}: threshold x"] = fit.threshold
                extra[f"fit {name}: threshold error"] = fit.threshold_err
            if fit.exponent is not None:
                extra[f"fit {name}: exponent"] = fit.exponent
                extra[f"fit {name}: exponent error"] = fit.exponent_err
        if self.length_cursor.enabled and self.length_cursor.markers_on:
            la, lb = self.length_cursor.marker_lengths()
            extra["marker A: x"] = self.length_cursor.markers[0].value()
            extra["marker A: L [m]"] = la
            extra["marker B: x"] = self.length_cursor.markers[1].value()
            extra["marker B: L [m]"] = lb
            extra["ΔL = L_B - L_A [m]"] = None if la is None or lb is None else lb - la
        return self.results.rows, extra


def _num(v: float | None) -> float:
    return float("nan") if v is None else float(v)


def _opt(v: float) -> float | None:
    return None if not np.isfinite(v) else float(v)


def _describe(fit: TrendFit, ux: str, uy: str) -> str:
    if fit.kind == "power":
        err = f" ± {fit.exponent_err:.3g}" if fit.exponent_err else ""
        return f"y = {fit.slope:.4g}·x^{fit.exponent:.4g}{err}, R² = {fit.r_squared:.4f}"
    text = f"slope {fmt(fit.slope, 5)} {uy}/{ux}"
    if fit.slope_err:
        text += f" ± {fmt(fit.slope_err, 3)}"
    if fit.kind == "linear":
        text += f", intercept {fmt(fit.intercept, 5)} {uy}"
        if fit.threshold is not None:
            text += f", <b>threshold {fmt(fit.threshold, 5)} {ux}</b>"
            if fit.threshold_err:
                text += f" ± {fmt(fit.threshold_err, 3)}"
    return text + f", R² = {fit.r_squared:.4f}, {fit.n_points} points"
