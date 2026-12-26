"""View: spectra (and scope traces) of the selected sweeps with peak marks and a peak table."""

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
    QVBoxLayout,
    QWidget,
)

from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, ResultTable
from frsuite.apps.analyze.compute import evaluate, setting, sweep_label
from frsuite.core.model import ChannelRole
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import SERIES_COLORS, make_plot, pen
from frsuite.gui_common.tooltips import set_tip

__all__ = ["MAX_CURVES", "ViewPage"]

MAX_CURVES = 50
"""Curves drawn at most (the table lists every selected sweep)."""

_LINEAR = (("mW", 1.0), ("µW", 1e-3), ("nW", 1e-6), ("pW", 1e-9))


class ViewPage(AnalysisPage):
    """Spectra of the selection, optional scope traces, peak table."""

    title = "View"

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.unit = QComboBox()
        self.unit.addItems(["dBm", "linear"])
        self.peaks = QCheckBox("Mark peaks")
        self.peaks.setChecked(True)
        self.scope = QCheckBox("Scope traces")
        self.current = QCheckBox("Electrical pulse as current U/R")
        prev_btn = QPushButton("◀ Sweep")
        next_btn = QPushButton("Sweep ▶")
        set_tip(prev_btn, "view.prev")
        set_tip(next_btn, "view.next")
        set_tip(self.unit, "view.unit")
        set_tip(self.peaks, "view.peaks")
        set_tip(self.scope, "view.scope")
        set_tip(self.current, "view.current")
        prev_btn.setShortcut(Qt.Key.Key_PageUp)
        next_btn.setShortcut(Qt.Key.Key_PageDown)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Spectrum:"))
        bar.addWidget(self.unit)
        bar.addWidget(self.peaks)
        bar.addWidget(self.scope)
        bar.addWidget(self.current)
        bar.addStretch(1)
        bar.addWidget(prev_btn)
        bar.addWidget(next_btn)

        self.spec_plot = make_plot("Wavelength [nm]", "Power [dBm]")
        add_plot_help(self.spec_plot, "Spectra (View)")
        self.spec_plot.addLegend(offset=(-10, 10))
        self.scope_plot = make_plot("Time [ns]", "Voltage [V]")
        add_plot_help(self.scope_plot, "Scope traces (View)")
        self.scope_plot.setVisible(False)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.results = ResultTable(ctx)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.spec_plot)
        split.addWidget(self.scope_plot)
        split.addWidget(self.results)
        split.setSizes([500, 250, 180])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar)
        lay.addWidget(split, 1)
        lay.addWidget(self.info)

        for w in (self.unit,):
            w.currentIndexChanged.connect(self.refresh)
        for b in (self.peaks, self.scope, self.current):
            b.toggled.connect(self.refresh)
        prev_btn.clicked.connect(lambda: self.step(-1))
        next_btn.clicked.connect(lambda: self.step(+1))

    def step(self, delta: int) -> None:
        """Select the previous/next sweep of the first selected file."""
        sel = self.ctx.selection()
        if not sel:
            return
        mf, i = sel[0]
        j = min(max(i + delta, 0), mf.n_sweeps - 1)
        self.ctx.select([(mf, j)])

    def refresh(self) -> None:
        """Redraw for the current selection."""
        sel = self.ctx.selection()
        params = self.ctx.params
        sp_item = self.spec_plot.getPlotItem()
        sc_item = self.scope_plot.getPlotItem()
        sp_item.clear()
        sc_item.clear()
        if sp_item.legend is not None:
            sp_item.legend.clear()
        drawn = sel[:MAX_CURVES]
        linear = self.unit.currentText() == "linear"
        # common unit for the linear view
        unit, factor = "mW", 1.0
        if linear:
            mx = 0.0
            for mf, i in drawn:
                s = mf.sweep_spectrum(i)
                if s is not None and s.size:
                    mx = max(mx, float(np.nanmax(s[:, 2])))
            for u, f in _LINEAR:
                unit, factor = u, f
                if mx >= f:
                    break
        sp_item.setLabel("left", f"Power [{unit}]" if linear else "Power [dBm]")
        show_scope = self.scope.isChecked()
        self.scope_plot.setVisible(show_scope)
        rows: list[dict[str, Any]] = []
        warn: list[bool] = []
        messages: list[str] = []
        scope_found = False
        width = 1.2 if len(sel) <= 12 else 1.0  # lines wider than 1 are drawn much more slowly
        for k, (mf, i) in enumerate(sel):
            ev = evaluate(mf, i, params)
            if k < MAX_CURVES:
                color = SERIES_COLORS[k % len(SERIES_COLORS)]
                s = mf.sweep_spectrum(i)
                if s is not None and s.size:
                    y = s[:, 2] / factor if linear else s[:, 1]
                    name = sweep_label(mf, i) if len(sel) <= 12 else None
                    sp_item.plot(s[:, 0], y, pen=pen(color, width), name=name)
                    if self.peaks.isChecked() and ev.spectrum is not None:
                        pk = ev.spectrum.peak
                        py = 10 ** (pk.power_dbm / 10) / factor if linear else pk.power_dbm
                        sp_item.addItem(
                            pg.ScatterPlotItem(
                                [pk.wavelength_nm],
                                [py],
                                symbol="t",
                                size=10,
                                brush=pg.mkBrush(color),
                                pen=pg.mkPen("k", width=0.5),
                            )
                        )
                if show_scope:
                    scope_found |= self._draw_scope(mf, i, color, width)
            peak = ev.spectrum.peak if ev.spectrum is not None else None
            row: dict[str, Any] = {
                "file": mf.name,
                "sweep": i + 1,
                "label": (mf.meta.sweeps[i].label if i < len(mf.meta.sweeps) else "") or "",
                "peak [nm]": None if peak is None else peak.wavelength_nm,
                "± [pm]": None
                if peak is None or peak.uncertainty_nm is None
                else peak.uncertainty_nm * 1e3,
                "method": None
                if peak is None
                else peak.method + (" (fallback)" if peak.fallback else ""),
                "level [dBm]": None if peak is None else peak.power_dbm,
                "SNR [dB]": None if peak is None else peak.snr_db,
                "lasing": ev.lasing.status if ev.lasing is not None else ev.error,
                "spacing [pm]": None if ev.spectrum is None else ev.spectrum.step_nm * 1e3,
                "RBW [nm]": setting(mf, i, "osa", "resolution", "nm"),
                "I_max [mA]": None if ev.i_max_a is None else ev.i_max_a * 1e3,
                "f [Hz]": setting(mf, i, "generator", "frequency", "Hz"),
                "note": (mf.meta.sweeps[i].note if i < len(mf.meta.sweeps) else "") or "",
            }
            bad = ev.error is not None or (ev.lasing is not None and not ev.lasing.ok)
            if ev.lasing is not None and not ev.lasing.ok:
                messages.append(f"{sweep_label(mf, i)}: {ev.lasing.reason}")
            rows.append(row)
            warn.append(bad)
        self.results.set_rows(rows, warn=warn)
        if not sel:
            sp_item.setTitle("Open files and select sweeps in the 'Data' panel")
        elif len(sel) > MAX_CURVES:
            sp_item.setTitle(f"{len(sel)} sweeps selected, the first {MAX_CURVES} are drawn")
        elif len(sel) > 12:
            sp_item.setTitle(f"{len(sel)} curves (legend hidden above 12)")
        else:
            sp_item.setTitle(None)
        if show_scope and not scope_found:
            sc_item.setTitle("No scope traces in the selected sweeps")
        else:
            sc_item.setTitle(None)
        text = " | ".join(messages[:4])
        if len(messages) > 4:
            text += f" | … ({len(messages)} in total)"
        self.info.setText(("⚠ " + text) if text else "")

    def _draw_scope(self, mf: Any, i: int, color: str, width: float) -> bool:
        sc = mf.sweep_scope(i)
        if sc is None or sc.size == 0:
            return False
        item = self.scope_plot.getPlotItem()
        roles = {c.channel.upper(): c for c in mf.meta.channels}
        t = sc[:, 0] * 1e9
        found = False
        r_ohm = self.ctx.params.resistor_ohm
        for col, style in (
            (1, Qt.PenStyle.DotLine),
            (2, Qt.PenStyle.SolidLine),
            (3, Qt.PenStyle.DashLine),
            (4, Qt.PenStyle.DashDotLine),
        ):
            if col >= sc.shape[1] or not np.isfinite(sc[:, col]).any():
                continue
            info = roles.get(f"CH{col}")
            role = info.role if info is not None else None
            if role in (ChannelRole.UNUSED, ChannelRole.TRIGGER):
                continue
            y = sc[:, col]
            if self.current.isChecked() and (
                role is ChannelRole.ELECTRICAL_PULSE or (role is None and col == 2)
            ):
                y = y / r_ohm * 1e3  # mA
            p = pg.mkPen(color=color, width=width)
            p.setStyle(style)
            item.plot(t, y, pen=p)
            found = True
        unit = "Voltage [V] (CH1 dotted, CH2 solid, CH3 dashed, CH4 dash-dot)"
        if self.current.isChecked():
            unit = "V or mA (electrical pulse as I = U/R, voltage drop of the load not subtracted)"
        item.setLabel("left", unit)
        return found

    def plot_widgets(self) -> list[Any]:
        """Spectrum and, if shown, the scope plot."""
        return [self.spec_plot] + ([self.scope_plot] if self.scope_plot.isVisible() else [])

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The peak table."""
        return self.results.rows, {"view": "peaks of the selected sweeps"}
