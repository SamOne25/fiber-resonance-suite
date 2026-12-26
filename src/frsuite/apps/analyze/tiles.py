"""Building blocks of the tile views: colours, heat map columns, overview map, info line."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QEvent, QPoint, QPointF, QSize, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.freqscan_dt import BAND_COLORS
from frsuite.gui_common.flow import FlowLayout
from frsuite.gui_common.plots import SERIES_COLORS, pen

__all__ = [
    "COLOR_MAPS",
    "PixelMap",
    "SteadyLabel",
    "band_color",
    "band_line",
    "color_map",
    "column_grid",
    "curve_colors",
    "diverging_map",
    "driver_on_pd_scale",
    "plot_box",
    "with_label",
]


LONGEST_TEXTS = 6
"""Texts measured by :class:`SteadyLabel`."""


def band_color(nominal_nm: float, index: int = 0) -> str:
    """Colour of a grating band (5-nm grid: 1530 violet … 1565 dark red; else series colours)."""
    key = float(round(nominal_nm))
    if abs(nominal_nm - key) < 1e-6 and key in BAND_COLORS:
        return BAND_COLORS[key]
    return SERIES_COLORS[index % len(SERIES_COLORS)]


def band_line(nominal_nm: float, index: int = 0) -> Any:
    """Faint line at the centre of a grating band, behind the curves of a spectrum."""
    color = pg.mkColor(band_color(nominal_nm, index))
    color.setAlpha(60)
    line = pg.InfiniteLine(nominal_nm, angle=90, pen=pen(color, 1, dashed=True))
    line.setZValue(-20)
    return line


def column_grid(x: np.ndarray, finest: bool = False) -> tuple[np.ndarray, float, float]:
    """Map values ``x`` (one per column) onto a regular grid for an image.

    Args:
        x: Position per column.
        finest: Use the smallest distance as grid step (unevenly spaced parameter values),
            not the median.

    Returns:
        Index into ``x`` for every grid column (nearest value), grid start and step.
    """
    xs = np.asarray(x, dtype=float)
    order = np.argsort(xs)
    xo = xs[order]
    if xo.size == 1:
        return order, float(xo[0]) - 0.5, 1.0
    d = np.diff(xo)
    d = d[d > 0]
    if d.size == 0:
        return order[:1], float(xo[0]) - 0.5, 1.0
    step = float(np.min(d) if finest else np.median(d)) if d.size else 1.0
    n = min(4000, round((xo[-1] - xo[0]) / step) + 1)
    step = (xo[-1] - xo[0]) / max(1, n - 1)
    grid = xo[0] + step * np.arange(n)
    pos = np.clip(np.searchsorted(xo, grid), 1, xo.size - 1)
    left = xo[pos - 1]
    right = xo[pos]
    nearest = np.where(grid - left <= right - grid, pos - 1, pos)
    return order[nearest], float(xo[0] - step / 2), float(step)


def diverging_map() -> Any:
    """Blue-white-red map for deviations."""
    return pg.ColorMap([0.0, 0.5, 1.0], [(33, 102, 172), (247, 247, 247), (178, 24, 43)])


#: Colour maps offered for the heat maps: label -> pyqtgraph name or colour stops.
COLOR_MAPS: dict[str, Any] = {
    "Viridis (blue-yellow)": "viridis",
    "Inferno (black-yellow)": "inferno",
    "Plasma (blue-yellow)": "plasma",
    "Magma (black-white)": "magma",
    "Cividis (colour-blind safe)": "cividis",
    "Turbo (rainbow)": "turbo",
    "Grey": [(0, 0, 0), (255, 255, 255)],
    "White-red": [(255, 255, 255), (252, 146, 114), (165, 15, 21)],
    "Blue-white-red": [(33, 102, 172), (247, 247, 247), (178, 24, 43)],
}


def color_map(label: str) -> Any:
    """Return the pyqtgraph colour map for a label of COLOR_MAPS (viridis if unknown)."""
    spec = COLOR_MAPS.get(label, "viridis")
    if isinstance(spec, str):
        return pg.colormap.get(spec)
    return pg.ColorMap(np.linspace(0.0, 1.0, len(spec)), spec)


def curve_colors(n: int) -> np.ndarray:
    """RGB of ``n`` curves in order, without the end that vanishes on the background."""
    app = QApplication.instance()
    pal = app.palette() if isinstance(app, QApplication) else QPalette()
    dark = pal.color(QPalette.ColorRole.Base).lightness() < 128
    lo, hi = (0.25, 1.0) if dark else (0.0, 0.9)
    table = color_map("Viridis (blue-yellow)").getLookupTable(lo, hi, n)
    return np.asarray(table)[:, :3]


def plot_box(plot: QWidget, *parts: QWidget, note: str = "") -> QWidget:
    """A plot (or table) with its options, and optionally a short explanation, above it."""
    row = FlowLayout()
    for part in parts:
        row.addWidget(part)
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    if parts:
        lay.addLayout(row)
    if note:
        text = QLabel(note)
        text.setWordWrap(True)
        text.setContentsMargins(4, 0, 4, 0)
        lay.addWidget(text)
    lay.addWidget(plot, 1)
    return box


def with_label(text: str, widget: QWidget) -> QWidget:
    """A control with its name, kept together when a row wraps."""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(QLabel(text))
    lay.addWidget(widget)
    return box


def driver_on_pd_scale(driver: np.ndarray, pd: np.ndarray, k: int) -> np.ndarray | None:
    """Driver trace of sweep k mapped onto the photodiode axis with one fixed scale.

    The scale comes from the ranges over all sweeps, not from sweep k alone, so a
    constant driver pulse keeps its height while the photodiode pulse changes.
    """
    drv = driver[k]
    if not (np.isfinite(drv).any() and np.isfinite(driver).any() and np.isfinite(pd).any()):
        return None
    d_lo, d_hi = float(np.nanmin(driver)), float(np.nanmax(driver))
    p_lo, p_hi = float(np.nanmin(pd)), float(np.nanmax(pd))
    if d_hi <= d_lo:
        return None
    return np.asarray((drv - d_lo) / (d_hi - d_lo) * (p_hi - p_lo) + p_lo)


class SteadyLabel(QWidget):
    """Wrapping text with the height of the longest text it will show.

    The info line changes with every sweep under the mouse. If its number of lines changed
    too, the plots above would be resized and the heat map drawn from other pixels. The text
    sits in a widget of its own without a layout, because a label asks for a new layout of the
    whole view after every new text, which takes longer than drawing the plots.
    """

    def __init__(self) -> None:
        super().__init__()
        self._texts: list[str] = []
        # the layout asks for several widths in turn: one height per width
        self._heights: dict[int, int] = {}
        self._label = QLabel("", self)
        self._probe = QLabel("", self)  # measures the texts, never shown
        self._probe.hide()
        for label in (self._label, self._probe):
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def text(self) -> str:
        """Text shown now."""
        return self._label.text()

    def setText(self, text: str) -> None:  # noqa: N802 - like QLabel
        """Show a text; only one higher than the reserved room changes the layout."""
        self._label.setText(text)
        if self._label.heightForWidth(self.width()) > self.height():
            self._heights.clear()
            self.updateGeometry()

    def reserve(self, texts: list[str]) -> None:
        """Keep room for each of these texts at any width.

        Measuring a text takes about 1 ms, so only the longest ones are measured.
        """
        size = self.fontMetrics().horizontalAdvance
        by_length = sorted(dict.fromkeys(texts), key=size, reverse=True)
        self._texts = by_length[:LONGEST_TEXTS]
        self._heights.clear()
        self.updateGeometry()

    def changeEvent(self, ev: Any) -> None:  # noqa: N802 - Qt API
        """Measure again with the new font."""
        if ev.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._heights.clear()
            self.updateGeometry()
        super().changeEvent(ev)

    def resizeEvent(self, ev: Any) -> None:  # noqa: N802 - Qt API
        """The text fills the widget."""
        self._label.setGeometry(self.rect())
        super().resizeEvent(ev)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        """Size of the text shown (the height depends on the width)."""
        hint = self._label.sizeHint()
        return QSize(hint.width(), max(hint.height(), self.heightForWidth(max(1, self.width()))))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        """The text may be wrapped at any width."""
        return QSize(0, self._label.minimumSizeHint().height())

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API
        """The height depends on the width."""
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        """Height of the longest reserved text and of the text shown."""
        if width not in self._heights:
            height = self._label.heightForWidth(width)
            for text in self._texts:
                self._probe.setText(text)
                height = max(height, self._probe.heightForWidth(width))
            if len(self._heights) > 50:
                self._heights.clear()
            self._heights[width] = height
        return self._heights[width]


class PixelMap(pg.PlotWidget):  # type: ignore[misc]
    """Overview map: one row per measurement, one coloured cell per sweep.

    Args:
        on_hover: ``(row, column)`` -> text of the tooltip.
        on_click: Called with ``(row, column)``.
        on_menu: Called with ``(row, column, position on the screen)`` for a right click.
    """

    def __init__(
        self,
        on_hover: Callable[[int, int], str],
        on_click: Callable[[int, int], None],
        on_menu: Callable[[int, int, QPoint], None] | None = None,
    ) -> None:
        """Create the empty map."""
        super().__init__()
        app = QApplication.instance()
        pal = app.palette() if isinstance(app, QApplication) else QPalette()
        self.text_color = pal.color(QPalette.ColorRole.Text)
        self.setBackground(pal.color(QPalette.ColorRole.Base))
        self.on_hover = on_hover
        self.on_click = on_click
        self.on_menu = on_menu
        item = self.getPlotItem()
        item.invertY(True)
        item.hideAxis("bottom")
        item.getAxis("left").setPen(pg.mkPen(None))
        item.getAxis("left").setTextPen(self.text_color)
        item.setMenuEnabled(False)
        item.vb.setMouseEnabled(x=False, y=True)
        self.setMouseTracking(True)
        self._n_rows = -1

    def draw(
        self, rows: Sequence[tuple[str, Sequence[tuple[Any, bool]]]], chosen: int | None
    ) -> None:
        """Draw ``(text, [(colour, mark), ...])`` per row; ``mark`` = light bar in the cell."""
        item = self.getPlotItem()
        item.clear()
        width = max([len(cells) for _t, cells in rows] or [1])
        x, y, w, brushes, marks = [], [], [], [], []
        for r, (text, cells) in enumerate(rows):
            if not cells:
                head = pg.TextItem(text, color=self.text_color, anchor=(0, 0.5))
                font = head.textItem.font()
                font.setBold(True)
                head.setFont(font)
                head.setPos(0, r)
                item.addItem(head, ignoreBounds=True)
                continue
            size = width / len(cells)
            for c, (color, mark) in enumerate(cells):
                x.append(c * size)
                y.append(r)
                w.append(size)
                brushes.append(pg.mkBrush(color))
                marks.append(mark)
        if x:
            xa, ya, wa = np.array(x), np.array(y, dtype=float), np.array(w)
            item.addItem(
                pg.BarGraphItem(
                    x0=xa, y0=ya - 0.42, width=wa, height=0.84, brushes=brushes, pen=pg.mkPen(None)
                )
            )
            m = np.array(marks)
            if m.any():
                item.addItem(
                    pg.BarGraphItem(
                        x0=xa[m],
                        y0=ya[m] + 0.27,
                        width=wa[m],
                        height=0.15,
                        brush=pg.mkBrush("w"),
                        pen=pg.mkPen(None),
                    )
                )
        if chosen is not None:
            box = pg.PlotDataItem(
                [0, width, width, 0, 0],
                [chosen - 0.46, chosen - 0.46, chosen + 0.46, chosen + 0.46, chosen - 0.46],
                pen=pen("#ff00ff", 2),
            )
            item.addItem(box)
        ticks = [(r, t) for r, (t, cells) in enumerate(rows) if cells]
        item.getAxis("left").setTicks([ticks])
        self._widths = [width / len(c) if c else 0.0 for _t, c in rows]
        if len(rows) != self._n_rows:  # keep the place while the map is being filled
            self._n_rows = len(rows)
            item.setXRange(0, width, padding=0.01)
            item.setYRange(-0.6, max(9.4, min(len(rows), 30) - 0.4), padding=0)

    def cell_at(self, pos: Any) -> tuple[int, int]:
        """Row and column under a position of the widget (column -1: outside)."""
        pt = self.getPlotItem().vb.mapSceneToView(self.mapToScene(pos))
        row = round(pt.y())
        if not 0 <= row < self._n_rows or not self._widths[row]:
            return row, -1
        return row, int(np.floor(pt.x() / self._widths[row]))

    def mouseMoveEvent(self, ev: Any) -> None:  # noqa: N802 - Qt API
        """Tooltip of the cell under the mouse."""
        super().mouseMoveEvent(ev)
        pos = QPointF(ev.position())
        text = self.on_hover(*self.cell_at(pos.toPoint())) if self._n_rows > 0 else ""
        if text:
            QToolTip.showText(ev.globalPosition().toPoint(), text, self)
        else:
            QToolTip.hideText()

    def mousePressEvent(self, ev: Any) -> None:  # noqa: N802 - Qt API
        """Report the clicked cell."""
        if ev.button() == Qt.MouseButton.LeftButton and self._n_rows > 0:
            self.on_click(*self.cell_at(ev.position().toPoint()))
        if ev.button() == Qt.MouseButton.RightButton and self._n_rows > 0 and self.on_menu:
            row, col = self.cell_at(ev.position().toPoint())
            self.on_menu(row, col, ev.globalPosition().toPoint())
        super().mousePressEvent(ev)
