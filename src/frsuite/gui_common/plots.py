"""Shared pyqtgraph helpers: plots that follow the theme, colours, decimation, heat maps."""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
import pyqtgraph as pg
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

__all__ = ["SERIES_COLORS", "PeakImageItem", "decimate", "make_plot", "max_pool", "pen"]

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


def make_plot(
    x_label: str = "", y_label: str = "", title: str | None = None, view_box: Any = None
) -> Any:
    """A :class:`pyqtgraph.PlotWidget` with grid and the colours of the current theme."""
    app = QApplication.instance()
    pal = app.palette() if isinstance(app, QApplication) else QPalette()
    w = pg.PlotWidget() if view_box is None else pg.PlotWidget(viewBox=view_box)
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


def max_pool(image: npt.NDArray[Any], shape: tuple[int, int]) -> npt.NDArray[Any]:
    """Reduce a 2-D image to at most ``shape`` cells; each keeps the maximum of its part."""
    for axis, size in enumerate(shape):
        n = image.shape[axis]
        if 0 < size < n:
            image = np.maximum.reduceat(image, np.arange(size) * n // size, axis=axis)
    return image


class PeakImageItem(pg.ImageItem):  # type: ignore[misc]
    """Heat map that shows every peak, however small it is drawn.

    An image with more points than pixels is normally drawn from every n-th point, so narrow
    lines disappear depending on the window size. Here every pixel shows the maximum of its
    points. ``image`` keeps the full data (export, zoom).
    """

    image: Any

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Create the item (arguments of ``pg.ImageItem``)."""
        self._cells: tuple[int, int] | None = None
        super().__init__(*args, **kwargs)

    def _visible_cells(self) -> tuple[int, int]:
        """Cells per axis: one per pixel, at most one per data point."""
        nx, ny = self.image.shape[:2]
        o, x, y = (self.mapToDevice(pg.Point(*p)) for p in ((0, 0), (nx, 0), (0, ny)))
        if o is None or x is None or y is None:
            return nx, ny
        return (
            min(nx, max(1, int(pg.Point(x - o).length()))),
            min(ny, max(1, int(pg.Point(y - o).length()))),
        )

    def paint(self, painter: Any, *args: Any) -> None:
        """Draw; reduce the data again if the size on the screen has changed."""
        if self.image is not None and self._visible_cells() != self._cells:
            self._renderRequired = True
        super().paint(painter, *args)

    def render(self) -> None:
        """Convert the reduced data to the picture on the screen."""
        full = self.image
        if full is None or full.size == 0:
            super().render()
            return
        self._cells = self._visible_cells()
        self.image = max_pool(full, self._cells)
        try:
            super().render()
        finally:
            self.image = full


def decimate(
    x: npt.NDArray[np.float64], y: npt.NDArray[np.float64], max_points: int = MAX_POINTS
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    """Reduce a curve to about ``max_points`` keeping minima and maxima (performance mode)."""
    n = x.size
    if n <= max_points:
        return x, y
    size = -(-n // max(1, max_points // 2))  # points per part, each part keeps two
    parts = -(-n // size)
    padded = np.full(parts * size, np.nan)
    padded[:n] = y
    block = padded.reshape(parts, size)
    missing = ~np.isfinite(block)
    lowest = np.where(missing, np.inf, block).argmin(axis=1)
    highest = np.where(missing, -np.inf, block).argmax(axis=1)
    pair = np.sort(np.stack([lowest, highest], axis=1), axis=1)
    keep = pair + size * np.arange(parts)[:, None]
    use = np.stack([~missing.all(axis=1), pair[:, 0] != pair[:, 1]], axis=1)
    use[:, 1] &= use[:, 0]
    index = keep[use]
    return x[index], y[index]
