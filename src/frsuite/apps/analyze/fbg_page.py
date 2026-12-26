"""FBG finder: all gratings in the selected sweeps with wavelength, level, width and position.

The plot shows the highest (transmission: lowest) level of every wavelength over all selected
sweeps with the gratings numbered; the table lists them. The search parameters are in the
*Analysis parameters* panel (group *FBG finder*). See :mod:`frsuite.analysis.fbg_finder`.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.fbg_finder import Grating
from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, ResultTable, fmt
from frsuite.apps.analyze.compute import SweepRef, find_fbgs, grating_rows
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import decimate, make_plot, pen
from frsuite.gui_common.tooltips import set_tip

__all__ = ["FbgPage", "hold_spectrum"]

FloatArray = npt.NDArray[np.float64]


def hold_spectrum(sel: list[SweepRef], dips: bool = False) -> list[tuple[FloatArray, FloatArray]]:
    """Highest (``dips``: lowest) level per wavelength; one curve per wavelength axis."""
    groups: list[tuple[FloatArray, FloatArray]] = []
    for mf, i in sel:
        sp = mf.sweep_spectrum(i)
        if sp is None:
            continue
        x, p = sp[:, 0], sp[:, 1]
        for k, (gx, gp) in enumerate(groups):
            if gx.shape == x.shape and np.allclose(gx, x, atol=1e-6, equal_nan=True):
                groups[k] = (gx, np.fmin(gp, p) if dips else np.fmax(gp, p))
                break
        else:
            groups.append((x, p.copy()))
    return groups


class FbgPage(AnalysisPage):
    """Finds the gratings in the selected sweeps."""

    title = "FBG finder"
    explain_method = (
        "every sweep is searched for lines above (transmission: below) the running median; "
        "lines are followed from sweep to sweep; the values are those of the strongest sweep"
    )
    explain_formula = (
        "h = |P − floor| ≥ h_min;  L = c₀ / (k·n_g·f_res/n) − dispersion;  ΔL = L − min(L)"
    )
    explain_doc = "finder"

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.names = QCheckBox("Label the gratings")
        self.names.setChecked(True)
        set_tip(self.names, "fbg.names")
        bar = QHBoxLayout()
        bar.addWidget(self.summary, 1)
        bar.addWidget(self.names)
        self.plot = make_plot("Wavelength [nm]", "Level [dBm]")
        add_plot_help(self.plot, "FBG finder")
        self.results = ResultTable(ctx)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.plot)
        split.addWidget(self.results)
        split.setSizes([480, 220])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar)
        lay.addWidget(split, 1)
        self.gratings: list[Grating] = []
        self.names.toggled.connect(self._draw)

    def refresh(self) -> None:
        """Search the selected sweeps."""
        sel = self.ctx.selection()
        self.gratings = find_fbgs(sel, self.ctx.params) if sel else []
        rows = grating_rows(sel, self.gratings)
        self.results.set_rows(rows, warn=[bool(r.get("note")) for r in rows], digits=9)
        self._draw()
        if not sel:
            self.summary.setText("Select sweeps in the 'Data' panel")
        elif not self.gratings:
            p = self.ctx.params
            self.summary.setText(
                f"No grating found with at least {p.fbg_min_height_db:g} dB. Lower the minimum "
                "height or check peaks / dips in 'Analysis parameters' → 'FBG finder'."
            )
        else:
            text = f"<b>{len(self.gratings)} grating(s)</b> in {len(sel)} sweep(s)"
            if any(g.length_m is not None for g in self.gratings):
                text += "; positions from the resonance frequencies of the scan"
            self.summary.setText(text)

    def _draw(self) -> None:
        item = self.plot.getPlotItem()
        item.clear()
        sel = self.ctx.selection()
        for k, (x, p) in enumerate(hold_spectrum(sel, self.ctx.params.fbg_kind == "dips")):
            xs, ys = decimate(x, p)
            item.plot(xs, ys, pen=pen(k, 1.2))
        if not self.gratings:
            return
        dips = self.ctx.params.fbg_kind == "dips"
        best = [g.best for g in self.gratings]
        item.addItem(
            pg.ScatterPlotItem(
                [b.wavelength_nm for b in best],
                [b.level_dbm for b in best],
                symbol="t1" if dips else "t",
                size=11,
                brush=pg.mkBrush("#d55e00"),
            )
        )
        if self.names.isChecked():
            for k, b in enumerate(best, 1):
                label = pg.TextItem(
                    f"{k}: {b.wavelength_nm:.3f} nm",
                    color=item.getAxis("left").textPen().color(),
                    anchor=(0.5, 0.0 if dips else 1.0),
                )
                label.setPos(b.wavelength_nm, b.level_dbm)
                item.addItem(label)
        item.enableAutoRange()

    def plot_widgets(self) -> list[Any]:
        """The spectrum with the gratings."""
        return [self.plot]

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The gratings."""
        p = self.ctx.params
        return self.results.rows, {
            "gratings found": len(self.gratings),
            "searched for": p.fbg_kind,
            "minimum height": f"{fmt(p.fbg_min_height_db)} dB",
        }
