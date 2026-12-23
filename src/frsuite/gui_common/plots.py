"""Shared pyqtgraph helpers: plot widgets that follow the theme, series colours, decimation."""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np
import numpy.typing as npt
import pyqtgraph as pg
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

__all__ = ["SERIES_COLORS", "decimate", "make_plot", "pen"]

SERIES_COLORS = ("#2f6fb3", "#d55e00", "#009e73", "#cc79a7", "#e69f00", "#56b4e9", "#7f7f7f")
"""Colours for series A, B, C … (colour-blind friendly order)."""

MAX_POINTS = 5000
"""Points drawn per curve in performance mode."""


def pen(index_or_color: int | str, width: float = 1.5, dashed: bool = False) -> Any:
    """Pen for a series (index into :data:`SERIES_COLORS`) or an explicit colour."""
    color = (
        SERIES_COLORS[index_or_color % len(SERIES_COLORS)]
        if isinstance(index_or_color, int)
        else index_or_color
    )
    p = pg.mkPen(color=color, width=width)
    if dashed:
        from PySide6.QtCore import Qt

        p.setStyle(Qt.PenStyle.DashLine)
    return p


def make_plot(x_label: str = "", y_label: str = "", title: str | None = None) -> Any:
    """A :class:`pyqtgraph.PlotWidget` with grid and the colours of the current theme."""
    app = QApplication.instance()
    pal = app.palette() if isinstance(app, QApplication) else QPalette()
    w = pg.PlotWidget()
    w.setBackground(pal.color(QPalette.ColorRole.Base))
    fg = pal.color(QPalette.ColorRole.Text)
    item = w.getPlotItem()
    for name in ("left", "bottom", "top", "right"):
        ax = item.getAxis(name)
        ax.setPen(fg)
        ax.setTextPen(fg)
    item.showGrid(x=True, y=True, alpha=0.25)
    if x_label:
        item.setLabel("bottom", x_label)
    if y_label:
        item.setLabel("left", y_label)
    if title:
        item.setTitle(title)
    return w


def decimate(
    x: npt.NDArray[np.float64], y: npt.NDArray[np.float64], max_points: int = MAX_POINTS
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    """Reduce a curve to about ``max_points`` keeping minima and maxima (performance mode)."""
    n = x.size
    if n <= max_points:
        return x, y
    bins = max_points // 2
    edges = np.linspace(0, n, bins + 1).astype(int)
    xs: list[float] = []
    ys: list[float] = []
    for a, b in itertools.pairwise(edges):
        if b <= a:
            continue
        seg = y[a:b]
        if not np.isfinite(seg).any():
            continue
        i_min = a + int(np.nanargmin(seg))
        i_max = a + int(np.nanargmax(seg))
        for i in sorted({i_min, i_max}):
            xs.append(float(x[i]))
            ys.append(float(y[i]))
    return np.asarray(xs), np.asarray(ys)
