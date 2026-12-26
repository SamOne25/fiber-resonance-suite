"""Marked ranges of a frequency scan: tile with the list, and the ranges in the scan plots.

The ranges and the settings of the view are stored next to the measurement, see
:mod:`frsuite.io.saved_analysis`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHeaderView,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from frsuite.apps.analyze.kinds_dialog import color_icon
from frsuite.gui_common.flow import FlowLayout
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile
from frsuite.io.range_kinds import KindList
from frsuite.io.saved_analysis import (
    AnalysisStore,
    SavedAnalysis,
    ScanRange,
)

__all__ = ["Axis", "ScanMarks"]

Axis = tuple[float, float]
"""Position in a plot = offset + factor · frequency (or sweep number)."""
COLUMNS = ("kind", "from", "to", "sweeps", "strongest [dBm]", "at [nm]", "note")


class ScanMarks(QWidget):
    """List of the marked ranges; also draws them and keeps the analysis files."""

    changed = Signal()

    def __init__(
        self,
        store: AnalysisStore,
        kinds: KindList,
        plots: Sequence[Any],
        edit_in: Any,
        parent: QWidget | None = None,
    ) -> None:
        """Create the tile.

        Args:
            store: Analysis files of the opened measurements.
            kinds: Categories of the ranges.
            plots: Scan plots in which the ranges are drawn; first and last one with names.
            edit_in: The plot in which the edges of the selected range can be moved.
            parent: Parent widget.
        """
        super().__init__(parent)
        self.store_ = store
        self.kinds = kinds
        self.plots = list(plots)
        self.edit_in = edit_in
        self.active = True  # the edges can be moved
        self.mf: MeasurementFile | None = None
        self.unit = "Hz"
        self.values = np.zeros(0)
        self.level = np.zeros(0)
        self.nm = np.zeros(0)
        self.axes: list[Axis | None] = []
        self._regions: list[tuple[int, int, Any]] = []  # range, plot, item
        self._busy = False

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self._cell_changed)
        self.table.itemSelectionChanged.connect(self.draw)
        set_tip(self.table, "marks.table")
        remove = QPushButton("Remove")
        set_tip(remove, "marks.remove")
        remove.clicked.connect(self.remove_selected)
        delete = QShortcut(QKeySequence.StandardKey.Delete, self.table)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self.remove_selected)
        row = FlowLayout()
        row.addWidget(remove)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addLayout(row)
        lay.addWidget(self.table, 1)

    # ------------------------------------------------------------------ files
    def saved(self, mf: MeasurementFile) -> SavedAnalysis:
        """Stored analysis of a measurement."""
        return self.store_.get(mf.path)

    def store(self) -> bool:
        """Write the analysis file of the measurement shown."""
        return self.mf is not None and self.store_.write(self.mf.path)

    @property
    def ranges(self) -> list[ScanRange]:
        """Ranges of the measurement shown."""
        return [] if self.mf is None else self.saved(self.mf).ranges

    # ------------------------------------------------------------------ content
    def show_scan(
        self,
        mf: MeasurementFile | None,
        values: np.ndarray,
        unit: str,
        level: np.ndarray,
        nm: np.ndarray,
    ) -> None:
        """Show the ranges of a scan.

        Args:
            mf: The measurement.
            values: Frequency (or sweep number) of every sweep.
            unit: ``"Hz"`` or ``"sweep"``.
            level: Highest level of every sweep [dBm].
            nm: Its wavelength.
        """
        new = mf is not self.mf
        self.mf, self.values, self.unit = mf, np.asarray(values, dtype=float), unit
        self.level, self.nm = np.asarray(level, dtype=float), np.asarray(nm, dtype=float)
        self._fill(-1 if new else self.table.currentRow())

    def set_axes(self, axes: Sequence[Axis | None]) -> None:
        """Scales of the plots (``None`` = no ranges in this plot), then draw."""
        self.axes = list(axes)
        self.draw()

    def inside(self, r: ScanRange) -> np.ndarray:
        """Sweeps in a range."""
        if r.unit != self.unit:
            return np.zeros(0, dtype=int)
        tol = 1e-9 * max(1.0, abs(r.stop))
        return np.flatnonzero((self.values >= r.start - tol) & (self.values <= r.stop + tol))

    def names(self, sweep: int) -> str:
        """Names of the ranges a sweep lies in."""
        return ", ".join(self.name_of(r) for r in self.ranges if sweep in self.inside(r))

    def name_of(self, r: ScanRange) -> str:
        """Category and note of a range."""
        return self.kinds.get(r.kind, r.kind_name).name + (f": {r.text}" if r.text else "")

    def rows(self) -> list[dict[str, Any]]:
        """Values of every range."""
        out = []
        for r in self.ranges:
            k = self.inside(r)
            k = k[np.isfinite(self.level[k])] if k.size else k
            best = int(k[np.argmax(self.level[k])]) if k.size else None
            out.append(
                {
                    "kind": self.kinds.get(r.kind, r.kind_name).name,
                    "from": r.start,
                    "to": r.stop,
                    "sweeps": int(self.inside(r).size),
                    "strongest [dBm]": None if best is None else float(self.level[best]),
                    "at [nm]": None if best is None else float(self.nm[best]),
                    "note": r.text,
                }
            )
        return out

    def _fill(self, current: int) -> None:
        self._busy = True
        t = self.table
        head = [f"{c} [{'Hz' if self.unit == 'Hz' else 'sweep'}]" for c in ("from", "to")]
        t.setHorizontalHeaderLabels(["kind", *head, *COLUMNS[3:]])
        t.setRowCount(len(self.ranges))
        for i, (r, row) in enumerate(zip(self.ranges, self.rows(), strict=True)):
            box = QComboBox()
            own = self.kinds.get(r.kind, r.kind_name)
            for kind in self.kinds.kinds:
                box.addItem(color_icon(kind.color), kind.name, kind.key)
            if box.findData(r.kind) < 0:  # category that was removed
                box.addItem(color_icon(own.color), own.name, own.key)
            box.setCurrentIndex(box.findData(r.kind))
            box.currentIndexChanged.connect(lambda _k, b=box, x=r: self._set_kind(x, b))
            t.setCellWidget(i, 0, box)
            for c, key in enumerate(COLUMNS[1:], start=1):
                v = row[key]
                text = "–" if v is None else f"{v:.10g}" if isinstance(v, float) else str(v)
                item = QTableWidgetItem(text)
                if key not in ("from", "to", "note"):
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                t.setItem(i, c, item)
        if 0 <= current < len(self.ranges):
            t.selectRow(current)
        else:
            t.clearSelection()
            t.setCurrentCell(-1, -1)
        self._busy = False

    def _update(self, current: int) -> None:
        """After a change: store, show and tell the view."""
        self.store()
        self._fill(current)
        self.draw()
        self.changed.emit()

    def _set_kind(self, r: ScanRange, box: QComboBox) -> None:
        r.kind, r.kind_name = str(box.currentData()), box.currentText()
        self._update(self.table.currentRow())

    def _cell_changed(self, item: QTableWidgetItem) -> None:
        if self._busy:
            return
        r, key = self.ranges[item.row()], COLUMNS[item.column()]
        if key == "note":
            r.text = item.text().strip()
        else:
            try:
                value = float(item.text().replace(",", "."))
            except ValueError:
                value = float("nan")
            if np.isfinite(value):
                ends = (value, r.stop) if key == "from" else (r.start, value)
                r.start, r.stop = min(ends), max(ends)
        self._update(item.row())

    # ------------------------------------------------------------------ actions
    def add(self, kind: str, start: float, stop: float) -> None:
        """Mark a range and select it, so that its edges can be moved."""
        if self.mf is None:
            return
        name = self.kinds.get(kind).name
        self.ranges.append(ScanRange(start, stop, kind, unit=self.unit, kind_name=name))
        self._update(len(self.ranges) - 1)

    def remove_selected(self) -> None:
        """Delete the selected range."""
        k = self.table.currentRow()
        if 0 <= k < len(self.ranges):
            del self.ranges[k]
            self._update(-1)

    def select_at(self, value: float) -> bool:
        """Select the narrowest range around a frequency (or sweep number)."""
        hits = [
            (r.stop - r.start, k)
            for k, r in enumerate(self.ranges)
            if r.unit == self.unit and r.start <= value <= r.stop
        ]
        if hits:
            self.table.selectRow(min(hits)[1])
        return bool(hits)

    def kinds_changed(self) -> None:
        """Other names or colours of the categories."""
        self._fill(self.table.currentRow())
        self.draw()

    def fill_menu(self, menu: QMenu, mark: Callable[[str], None]) -> None:
        """One entry per category."""
        menu.clear()
        for kind in self.kinds.kinds:
            menu.addAction(color_icon(kind.color), kind.name).triggered.connect(
                lambda _on=False, k=kind.key: mark(k)
            )

    # ------------------------------------------------------------------ plots
    def draw(self) -> None:
        """Draw all ranges; the edges of the selected one can be moved."""
        if self._busy:
            return
        for _r, p, item in self._regions:
            self.plots[p].getPlotItem().removeItem(item)
        self._regions = []
        selected = self.table.currentRow() if self.table.selectedItems() else -1
        for i, r in enumerate(self.ranges):
            if r.unit != self.unit:
                continue
            color = pg.mkColor(self.kinds.get(r.kind, r.kind_name).color)
            for p, axis in enumerate(self.axes):
                if axis is None:
                    continue
                fill, edge = pg.mkColor(color), pg.mkColor(color)
                fill.setAlpha(70 if i == selected else 40)
                edge.setAlpha(255 if i == selected else 170)
                item = pg.LinearRegionItem(
                    (axis[0] + axis[1] * r.start, axis[0] + axis[1] * r.stop),
                    movable=False,
                    brush=fill,
                    pen=pg.mkPen(edge, width=2 if i == selected else 1),
                )
                item.setZValue(8 if i == selected else 1)
                if i == selected and self.active and self.plots[p] is self.edit_in:
                    for line in item.lines:
                        line.setMovable(True)
                    item.sigRegionChanged.connect(lambda it, k=i, q=p: self._moved(k, q, it))
                    item.sigRegionChangeFinished.connect(lambda _it, k=i: self._drop(k))
                if p in (0, len(self.plots) - 1):
                    pg.InfLineLabel(
                        item.lines[0],
                        self.name_of(r),
                        position=0.96,
                        color=color,
                        anchors=[(0, 0), (0, 0)],
                    )
                self.plots[p].getPlotItem().addItem(item, ignoreBounds=True)
                self._regions.append((i, p, item))

    def _moved(self, k: int, plot: int, item: Any) -> None:
        """An edge is being moved: the other plots follow."""
        axis = self.axes[plot]
        if self._busy or axis is None or k >= len(self.ranges):
            return
        a, b = ((v - axis[0]) / axis[1] for v in item.getRegion())
        r = self.ranges[k]
        r.start, r.stop = min(a, b), max(a, b)
        self._busy = True
        try:
            for i, p, other in self._regions:
                ax = self.axes[p]
                if i == k and p != plot and ax is not None:
                    other.setRegion((ax[0] + ax[1] * r.start, ax[0] + ax[1] * r.stop))
        finally:
            self._busy = False

    def _drop(self, k: int) -> None:
        """The edge was released: the range ends at the outermost sweeps in it."""
        if not self._busy and k < len(self.ranges):
            inside = self.values[self.inside(self.ranges[k])]
            if inside.size:
                self.ranges[k].start, self.ranges[k].stop = float(inside.min()), float(inside.max())
            # after the mouse event: the lines are drawn again
            pg.QtCore.QTimer.singleShot(0, self, lambda: self._update(k))
