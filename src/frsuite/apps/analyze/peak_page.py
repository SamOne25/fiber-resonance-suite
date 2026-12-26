"""Peak / line width: detailed evaluation of one sweep and a results table for the selection.

The plot shows the spectrum (linear or dBm), the ASE baseline, the points used for the
baseline, the exclusion zone (shaded), the width at the chosen level and the peak. The
exclusion zone can be drawn with the mouse (decision E2). Below: results of all selected
sweeps and the processing log of the shown sweep ("how was this calculated", decision E11).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, ResultTable, fmt
from frsuite.apps.analyze.calc_dialog import open_help_link
from frsuite.apps.analyze.compute import (
    QUANTITIES,
    SweepEval,
    column_name,
    evaluate,
    result_row,
    sweep_label,
)
from frsuite.apps.analyze.explain import explain_sweep, to_html
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import make_plot, pen
from frsuite.gui_common.tooltips import set_tip

__all__ = ["PeakPage"]

TABLE_KEYS = (
    "peak_nm",
    "peak_err_pm",
    "peak_dbm",
    "snr_db",
    "width_pm",
    "width_deconv_pm",
    "p_total_mw",
    "p_line_mw",
    "p_window_mw",
    "ase_mw",
    "energy_nj",
    "peak_power_w",
    "frequency",
    "voltage",
)


class PeakPage(AnalysisPage):
    """Detailed evaluation of one sweep and results of all selected sweeps."""

    title = "Peak / line width"

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.sweep = QComboBox()
        self.sweep.setMinimumContentsLength(30)
        self.db = QCheckBox("dBm scale")
        self.zoom = QCheckBox("Zoom to the peak")
        self.zoom.setChecked(True)
        self.draw = QPushButton("Draw exclusion zone")
        self.draw.setCheckable(True)
        set_tip(self.draw, "peak.draw")
        bar = QHBoxLayout()
        set_tip(self.sweep, "peak.sweep")
        set_tip(self.db, "peak.db")
        set_tip(self.zoom, "peak.zoom")
        bar.addWidget(QLabel("Sweep:"))
        bar.addWidget(self.sweep, 1)
        bar.addWidget(self.db)
        bar.addWidget(self.zoom)
        bar.addWidget(self.draw)

        self.plot = make_plot("Wavelength [nm]", "Power [mW]")
        add_plot_help(self.plot, "Peak / line width")
        self.plot.addLegend(offset=(-10, 10))
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.results = ResultTable(ctx)
        self.log = QTextBrowser()
        self.log.setOpenLinks(False)
        self.log.anchorClicked.connect(lambda url: open_help_link(url, self.ctx.show_help))
        lower = QTabWidget()
        lower.addTab(self.results, "Results of the selected sweeps")
        lower.addTab(self.log, "How was this calculated")
        split = QSplitter(Qt.Orientation.Vertical)
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.plot, 1)
        tl.addWidget(self.summary)
        split.addWidget(top)
        split.addWidget(lower)
        split.setSizes([520, 260])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar)
        lay.addWidget(split, 1)

        self.region: Any = None
        self._refs: list[tuple[Any, int]] = []
        self.sweep.currentIndexChanged.connect(self._draw_current)
        self.db.toggled.connect(self._draw_current)
        self.zoom.toggled.connect(self._draw_current)
        self.draw.toggled.connect(self._toggle_draw)

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        """Results for all selected sweeps; detail for the chosen one."""
        sel = self.ctx.selection()
        params = self.ctx.params
        current = self.sweep.currentIndex()
        old = self._refs[current] if 0 <= current < len(self._refs) else None
        self._refs = list(sel)
        self.sweep.blockSignals(True)
        self.sweep.clear()
        for mf, i in sel:
            self.sweep.addItem(sweep_label(mf, i))
        idx = next((k for k, r in enumerate(sel) if old and r[0] is old[0] and r[1] == old[1]), 0)
        self.sweep.setCurrentIndex(idx if sel else -1)
        self.sweep.blockSignals(False)
        cols = ["file", "sweep"] + [column_name(QUANTITIES[k]) for k in TABLE_KEYS]
        cols += ["lasing", "warnings"]
        rows = []
        warn = []
        for mf, i in sel:
            ev = evaluate(mf, i, params)
            rows.append(result_row(ev))
            warn.append(bool(rows[-1].get("warnings")))
        self.results.set_rows(rows, cols, warn)
        self._draw_current()

    def current_eval(self) -> SweepEval | None:
        """Evaluation of the shown sweep."""
        k = self.sweep.currentIndex()
        if not 0 <= k < len(self._refs):
            return None
        mf, i = self._refs[k]
        return evaluate(mf, i, self.ctx.params)

    def _draw_current(self) -> None:
        item = self.plot.getPlotItem()
        item.clear()
        if item.legend is not None:
            item.legend.clear()
        self.region = None
        ev = self.current_eval()
        if ev is None:
            item.setTitle("Select sweeps in the 'Data' panel")
            self.summary.setText("")
            self.log.setPlainText("")
            return
        item.setTitle(None)
        sp = ev.mf.sweep_spectrum(ev.index)
        r = ev.spectrum
        if sp is None or r is None:
            self.summary.setText(f"No evaluation: {ev.error}")
            self.log.setPlainText(ev.error or "")
            if sp is not None:
                item.plot(sp[:, 0], sp[:, 1], pen=pen(0))
            return
        ok = np.isfinite(sp[:, 0]) & np.isfinite(sp[:, 1])
        x, p_dbm = sp[ok, 0], sp[ok, 1]
        y_mw = 10 ** (p_dbm / 10)
        db = self.db.isChecked()

        def tr(v: Any) -> Any:
            v = np.asarray(v, dtype=float)
            return 10 * np.log10(np.clip(v, 1e-30, None)) if db else v

        item.setLabel("left", "Power [dBm]" if db else "Power [mW]")
        item.plot(x, tr(y_mw), pen=pen(0, 1.3), name="spectrum")
        if r.baseline_mw is not None and np.any(r.baseline_mw > 0):
            item.plot(x, tr(r.baseline_mw), pen=pen(2, 1.2, dashed=True), name="ASE baseline")
            m = r.baseline_fit_mask
            if m is not None and m.any():
                item.plot(
                    x[m],
                    tr(y_mw[m]),
                    pen=None,
                    symbol="o",
                    symbolSize=3,
                    symbolBrush=pg.mkBrush(0, 158, 115, 120),
                    symbolPen=None,
                    name="baseline points",
                )
        # exclusion zone (shaded; movable when drawing)
        params = self.ctx.params
        lo_hi = self._exclusion_zone(ev)
        if lo_hi is not None:
            movable = self.draw.isChecked()
            self.region = pg.LinearRegionItem(
                values=lo_hi,
                movable=movable,
                brush=pg.mkBrush(213, 94, 0, 40 if not movable else 70),
            )
            self.region.setZValue(-10)
            item.addItem(self.region)
            if movable:
                self.region.sigRegionChangeFinished.connect(self._region_moved)
        # width at level
        if r.width_left_nm is not None and r.width_right_nm is not None and r.width_level_mw:
            i_pk = r.peak.index
            lvl = r.width_level_mw + float(r.baseline_mw[i_pk])
            item.plot(
                [r.width_left_nm, r.width_right_nm],
                tr([lvl, lvl]),
                pen=pen(1, 2.5),
                name=f"width at {r.level_fraction:.3g} of the peak",
            )
        pk = r.peak
        item.addItem(
            pg.ScatterPlotItem(
                [pk.wavelength_nm],
                tr([10 ** (pk.power_dbm / 10)]),
                symbol="t",
                size=12,
                brush=pg.mkBrush("#d55e00"),
            )
        )
        item.addItem(pg.InfiniteLine(pk.wavelength_nm, angle=90, pen=pen("#d55e00", 1, True)))
        if self.zoom.isChecked():
            half = max(
                (r.width_nm or params.fwhm_estimate_nm) * 6,
                params.fwhm_estimate_nm * params.k_exclude * 1.5,
            )
            if lo_hi is not None:
                half = max(
                    half,
                    abs(lo_hi[0] - pk.wavelength_nm) * 1.3,
                    abs(lo_hi[1] - pk.wavelength_nm) * 1.3,
                )
            item.setXRange(pk.wavelength_nm - half, pk.wavelength_nm + half, padding=0)
        else:
            item.enableAutoRange()
        self.summary.setText(self._summary(ev))
        self.log.setHtml(to_html(explain_sweep(ev, self.ctx.params)))

    def _exclusion_zone(self, ev: SweepEval) -> tuple[float, float] | None:
        p = self.ctx.params
        if p.baseline_mode == "none" or ev.spectrum is None:
            return None
        if p.exclude_range_nm is not None:
            return p.exclude_range_nm
        x0 = ev.spectrum.peak.wavelength_nm
        hw = p.exclude_halfwidth_nm or p.k_exclude * p.fwhm_estimate_nm
        return (x0 - hw, x0 + hw)

    def _toggle_draw(self, on: bool) -> None:
        self.draw.setText("Use this exclusion zone" if on else "Draw exclusion zone")
        if not on and self.region is not None and self.region.movable:
            self.ctx.set_exclusion_range(tuple(self.region.getRegion()))
            return
        self._draw_current()

    def _region_moved(self) -> None:
        if self.region is not None:
            lo, hi = self.region.getRegion()
            self.summary.setText(f"Exclusion zone {lo:.4f} … {hi:.4f} nm (press 'Use this …')")

    def _summary(self, ev: SweepEval) -> str:
        r = ev.spectrum
        assert r is not None
        pk = r.peak
        parts = [
            f"<b>{ev.label}</b>",
            f"Peak {pk.wavelength_nm:.4f} nm"
            + (f" ± {pk.uncertainty_nm * 1e3:.2f} pm" if pk.uncertainty_nm else "")
            + f" ({pk.method}{', fallback' if pk.fallback else ''}), {pk.power_dbm:.2f} dBm",
            f"width {fmt(None if r.width_nm is None else r.width_nm * 1e3, 4)} pm"
            + (" (limited by the RBW)" if r.resolution_limited else ""),
            f"P_total {fmt(r.p_total_mw, 4)} mW, P_line {fmt(r.p_line_mw, 4)} mW, "
            f"P_FWHM {fmt(r.p_window_mw, 4)} mW",
            f"Δλ {r.step_nm * 1e3:.3g} pm"
            + (" (manual)" if self.ctx.params.points_manual is not None else "")
            + f", RBW {fmt(r.rbw_nm, 3)} nm"
            + (" (manual)" if self.ctx.params.rbw_manual_nm is not None else "")
            + ", "
            f"factor Δλ/RBW {r.oversampling_factor:.3g}",
        ]
        if ev.lasing is not None:
            parts.append(
                f"lasing: {ev.lasing.status}"
                + (f" ({ev.lasing.reason})" if ev.lasing.reason else "")
            )
        warn = list(dict.fromkeys(r.log.warnings + ev.warnings))
        text = " · ".join(parts)
        if warn:
            text += "<br><span style='color:#c06000'>⚠ " + " | ".join(warn) + "</span>"
        return text

    def plot_widgets(self) -> list[Any]:
        """The detail plot."""
        return [self.plot]

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """All result columns of the selected sweeps."""
        sel = self.ctx.selection()
        return [result_row(evaluate(mf, i, self.ctx.params)) for mf, i in sel], {}
