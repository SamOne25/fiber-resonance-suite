"""Compare sweeps: a list of single sweeps of any measurement, on top of each other or in turn.

Sweeps are added with a right click in the *Data* panel or in a tile (*Add this sweep to
Compare*, *Compare all sweeps*). Ticked sweeps are drawn on top of each other, the current one
(arrow keys, slider or play button) is drawn on top. For a figure with own axis names and
legend the list can be handed over to the plot builder.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QKeySequence, QPalette, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, ResultTable
from frsuite.apps.analyze.compute import SweepRef
from frsuite.apps.analyze.player import SweepPlayer
from frsuite.apps.analyze.plot_spec import (
    KINDS,
    Curve,
    CurveRow,
    PlotSpec,
    build_curves,
    default_labels,
)
from frsuite.apps.analyze.series import Varied, varied
from frsuite.apps.analyze.tiles import curve_colors
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import SERIES_COLORS, decimate, make_plot
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile

__all__ = ["SweepsPage"]

FEW = len(SERIES_COLORS)
"""Up to this many sweeps have an own colour and a legend, more run dark to light."""


@dataclass
class _Entry:
    mf: MeasurementFile
    index: int
    ticked: bool = True


class SweepsPage(AnalysisPage):
    """List of sweeps to compare."""

    title = "Compare sweeps"
    explain_method = (
        "curves as measured; maximum = highest point, width at half of the maximum by linear "
        "interpolation; differences to the first sweep of the list"
    )
    explain_doc = "spectrum"

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.entries: list[_Entry] = []
        self.curves: dict[int, Curve] = {}
        self._loading = False
        self._problems = ""
        self.kind = QComboBox()
        for key in ("spectra", "pd", "driver"):
            self.kind.addItem(KINDS[key], key)
        self.overlay = QCheckBox("Ticked sweeps on top of each other")
        self.overlay.setChecked(True)
        self.normalize = QCheckBox("Normalize to the maximum")
        self.linear = QCheckBox("Linear (nW)")
        self.add_btn = QPushButton("Add selected sweeps")
        self.all_btn, self.none_btn = QPushButton("Tick all"), QPushButton("Untick all")
        self.remove_btn, self.clear_btn = QPushButton("Remove"), QPushButton("Clear")
        self.builder_btn = QPushButton("To the plot builder")
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for w, key in (
            (self.kind, "sweeps.kind"),
            (self.overlay, "sweeps.overlay"),
            (self.normalize, "plot.normalize"),
            (self.linear, "sweeps.linear"),
            (self.add_btn, "sweeps.add"),
            (self.all_btn, "sweeps.all"),
            (self.none_btn, "sweeps.none"),
            (self.remove_btn, "sweeps.remove"),
            (self.clear_btn, "sweeps.clear"),
            (self.builder_btn, "sweeps.builder"),
            (self.list, "sweeps.list"),
        ):
            set_tip(w, key)
        self.plot = make_plot()
        add_plot_help(self.plot, "Compare sweeps")
        self.plot.addLegend(offset=(-10, 10))
        self.player = SweepPlayer()
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.values = ResultTable(ctx)

        def row(*widgets: QWidget) -> QHBoxLayout:
            h = QHBoxLayout()
            for w in widgets:
                h.addWidget(w)
            return h

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 4, 0)
        ll.addWidget(self.add_btn)
        ll.addWidget(self.list, 1)
        ll.addLayout(row(self.all_btn, self.none_btn))
        ll.addLayout(row(self.remove_btn, self.clear_btn))
        ll.addWidget(self.builder_btn)
        bar = row(QLabel("Show:"), self.kind, self.overlay, self.normalize, self.linear)
        bar.addStretch(1)
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addLayout(bar)
        tl.addWidget(self.plot, 1)
        tl.addWidget(self.player)
        tl.addWidget(self.message)
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(top)
        right.addWidget(self.values)
        right.setSizes([600, 160])
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([300, 1000])
        split.setStretchFactor(1, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(split)

        self._current = pg.PlotDataItem(connect="finite")
        self._current.setZValue(20)
        self.kind.currentIndexChanged.connect(lambda _i: self.draw())
        for box in (self.overlay, self.normalize, self.linear):
            box.toggled.connect(lambda _on: self.draw())
        self.list.itemChanged.connect(self._ticked)
        self.list.currentRowChanged.connect(self._row_changed)
        self.player.moved.connect(self.list.setCurrentRow)
        self.add_btn.clicked.connect(lambda: self.add(self.ctx.selection()))
        self.all_btn.clicked.connect(lambda: self.tick_all(True))
        self.none_btn.clicked.connect(lambda: self.tick_all(False))
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn.clicked.connect(self.clear)
        delete = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.list)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self.remove_selected)

    # ------------------------------------------------------------------ list
    def add(self, refs: Sequence[SweepRef], kind: str | None = None) -> int:
        """Add sweeps (each one only once, ticked); returns how many are new."""
        known = {(id(e.mf), e.index) for e in self.entries}
        new = [r for r in refs if (id(r[0]), r[1]) not in known]
        wanted = {(id(mf), i) for mf, i in refs}
        for e in self.entries:
            if (id(e.mf), e.index) in wanted:
                e.ticked = True
        self.entries += [_Entry(mf, i) for mf, i in new]
        if kind is not None:
            self.kind.blockSignals(True)
            self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
            self.kind.blockSignals(False)
        first = next((k for k, e in enumerate(self.entries) if (id(e.mf), e.index) in wanted), None)
        self._fill(first)
        return len(new)

    def tick_all(self, on: bool) -> None:
        """Tick or untick every sweep."""
        for e in self.entries:
            e.ticked = on
        self._fill(self.list.currentRow())

    def remove_selected(self) -> None:
        """Take the selected sweeps from the list."""
        rows = {i.row() for i in self.list.selectedIndexes()}
        k = min(rows, default=0)
        self.entries = [e for r, e in enumerate(self.entries) if r not in rows]
        self._fill(k)

    def clear(self) -> None:
        """Empty the list."""
        self.entries = []
        self._fill(None)

    def _labels(self) -> list[str]:
        params: dict[int, Varied] = {}
        out = []
        for e in self.entries:
            if id(e.mf) not in params:
                params[id(e.mf)] = varied(e.mf)[0]
            v = params[id(e.mf)]
            value = f" · {v.text(e.index)}" if v.name else ""
            out.append(f"#{e.index + 1}{value} · {e.mf.name}")
        return out

    def _fill(self, current: int | None) -> None:
        self._loading = True
        self.list.clear()
        for text, e in zip(self._labels(), self.entries, strict=True):
            item = QListWidgetItem(text)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if e.ticked else Qt.CheckState.Unchecked)
            item.setToolTip(text)
            self.list.addItem(item)
        n = len(self.entries)
        k = -1 if n == 0 else min(max(0, current or 0), n - 1)
        self.list.setCurrentRow(k)
        self.player.set_steps(n, max(0, k))
        self._loading = False
        self.draw()

    def _ticked(self, item: QListWidgetItem) -> None:
        if self._loading:
            return
        self.entries[self.list.row(item)].ticked = item.checkState() == Qt.CheckState.Checked
        self.draw()

    def _row_changed(self, k: int) -> None:
        if self._loading or k < 0:
            return
        self.player.set_position(k)
        self._show_current()

    def refresh(self) -> None:
        """Drop the sweeps of closed measurements and draw again."""
        by_path = {mf.path: mf for mf in self.ctx.files()}
        kept = []
        for e in self.entries:
            mf = by_path.get(e.mf.path)
            if mf is not None and e.index < mf.n_sweeps:
                kept.append(_Entry(mf, e.index, e.ticked))
        self.entries = kept
        self._fill(self.list.currentRow())

    # ------------------------------------------------------------------ drawing
    def _spec(self) -> PlotSpec:
        s = PlotSpec(kind=str(self.kind.currentData()), normalize=self.normalize.isChecked())
        s.y_scale = "linear" if self.linear.isChecked() else "db"
        s.rows = [
            CurveRow(str(k), str(e.index + 1), legend=text)
            for k, (e, text) in enumerate(zip(self.entries, self._labels(), strict=True))
        ]
        return s

    def _colors(self) -> dict[int, QColor]:
        """Colour of every ticked sweep."""
        rows = [k for k in self.curves if self.entries[k].ticked]
        if len(rows) <= FEW:
            return {k: QColor(SERIES_COLORS[c]) for c, k in enumerate(rows)}
        table = curve_colors(len(rows))
        return {k: QColor(*(int(v) for v in table[c])) for c, k in enumerate(rows)}

    def draw(self) -> None:
        """Read all curves and draw the ticked ones."""
        self.linear.setEnabled(self.kind.currentData() == "spectra")
        spec = self._spec()
        found, problems = build_curves(spec, lambda key: self.entries[int(key)].mf, self.ctx.params)
        self.curves = {c.row: c for c in found}
        item = self.plot.getPlotItem()
        item.clear()
        item.legend.clear()
        x_name, y_name = default_labels(spec)
        item.setLabel("bottom", x_name)
        item.setLabel("left", y_name)
        colors = self._colors()
        for k, color in colors.items():
            swatch = QPixmap(12, 12)
            swatch.fill(color)
            self._loading = True
            self.list.item(k).setIcon(swatch)
            self._loading = False
            if not self.overlay.isChecked():
                continue
            c = self.curves[k]
            few = len(colors) <= FEW
            item.plot(
                *decimate(c.x, c.y, 2000),
                pen=pg.mkPen(color, width=1.4 if few else 1),
                name=c.name if few else None,
                connect="finite",
            )
        item.addItem(self._current)
        item.enableAutoRange()
        if not self.entries:
            problems = [
                "Right-click a sweep in the Data panel or a tile in FreqScan or ParamScan and "
                "choose 'Add to Compare', or select sweeps and press 'Add selected sweeps'."
            ]
        self._problems = "; ".join(problems[:3]) + (" ..." if len(problems) > 3 else "")
        self.values.set_rows(self.table()[0], digits=8)
        self._show_current()

    def _show_current(self) -> None:
        """Draw the current sweep on top (called for every step of the play bar)."""
        k = self.list.currentRow()
        c = self.curves.get(k)
        ticked = [r for r in self.curves if self.entries[r].ticked]
        if c is None:
            self._current.setData([], [])
        else:
            color = self._colors().get(k) if len(ticked) <= FEW else None
            color = color or self.palette().color(QPalette.ColorRole.Text)
            self._current.setData(c.x, c.y)
            self._current.setPen(pg.mkPen(color, width=2.2))
        text = "" if c is None else f"<b>{c.name}</b>"
        if c is not None:
            text += "".join(
                f" · {key} {v:.7g}" for key, v in c.values.items() if isinstance(v, float)
            )
        self.message.setText(" · ".join(t for t in (text, self._problems) if t))

    # ------------------------------------------------------------------ export
    def ticked_groups(self) -> list[tuple[MeasurementFile, list[int]]]:
        """Ticked sweeps, grouped by measurement (for the plot builder)."""
        groups: dict[int, tuple[MeasurementFile, list[int]]] = {}
        for e in self.entries:
            if e.ticked:
                groups.setdefault(id(e.mf), (e.mf, []))[1].append(e.index)
        return list(groups.values())

    def plot_widgets(self) -> list[Any]:
        """The plot."""
        return [self.plot] if self.curves else []

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Values of the ticked sweeps."""
        rows = [
            {"sweep": c.name, **c.values} for k, c in self.curves.items() if self.entries[k].ticked
        ]
        return rows, {"curves": self.kind.currentText()}
