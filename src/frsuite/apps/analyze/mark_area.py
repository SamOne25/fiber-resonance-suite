"""Mark area of the FreqScan view: the one place where ranges are marked and markers are set.

One plot whose background can be switched (it repeats a plot of the view with its options),
three tools for the left mouse button, and the lists of the ranges and of the markers. The
other plots only show what is marked here.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QResizeEvent, QShortcut, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.freqscan_dt import MarkerRow
from frsuite.apps.analyze.distance import DistanceBox
from frsuite.apps.analyze.kinds_dialog import KindsDialog, color_icon
from frsuite.apps.analyze.scan_marks import ScanMarks
from frsuite.apps.analyze.tiles import with_label
from frsuite.gui_common.flow import FlowLayout
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import make_plot
from frsuite.gui_common.theme import show_pressed
from frsuite.gui_common.tooltips import set_tip
from frsuite.io.range_kinds import KindList
from frsuite.io.saved_analysis import AnalysisStore

__all__ = ["MarkArea", "copy_curves"]

HINTS = {
    "range": "Drag with the left mouse button across the sweeps. Click a range to change it.",
    "marker": "Click where the marker belongs. Markers that depend on it follow.",
    "distance": "Drag from A to B, or click twice; the lines can be moved.",
    "sweep": "Click to keep a sweep, drag to move the plot.",
}


def copy_curves(source: Any, target: Any) -> list[Any]:
    """Repeat the content of a plot in another one, without cursors, markers and ranges."""
    made: list[Any] = []
    for item in source.getPlotItem().items:
        new: Any
        if isinstance(item, pg.ImageItem):
            if item.image is None:
                continue
            new = type(item)()
            new.setImage(item.image, levels=item.levels)
            if item.getColorMap() is not None:
                new.setColorMap(item.getColorMap())
            new.setTransform(item.transform())
        elif isinstance(item, pg.PlotDataItem):
            x, y = item.getOriginalDataset()
            if x is None:
                continue
            new = pg.PlotDataItem(
                x, y, pen=item.opts["pen"], connect=item.opts["connect"], name=item.name()
            )
        elif isinstance(item, pg.ScatterPlotItem):
            opts = {k: item.opts[k] for k in ("size", "symbol", "pen", "brush")}
            new = pg.ScatterPlotItem(x=item.data["x"], y=item.data["y"], **opts)
            for key in opts:
                new.data[key] = item.data[key]
            new.updateSpots()
        elif isinstance(item, pg.InfiniteLine) and item.angle == 0:
            new = pg.InfiniteLine(item.value(), angle=0, pen=item.pen)
        else:
            continue
        new.setZValue(item.zValue())
        target.getPlotItem().addItem(new)
        made.append(new)
    return made


class _MarkViewBox(pg.ViewBox):  # type: ignore[misc]
    """Plot area in which dragging with the left button marks a range."""

    def __init__(self) -> None:
        super().__init__()
        self.color: str | None = None  # None: dragging moves the plot
        self.on_range: Callable[[float, float], None] = lambda _a, _b: None
        self._preview: Any = None

    def mouseDragEvent(self, ev: Any, axis: int | None = None) -> None:  # noqa: N802
        """Draw the range while the button is held."""
        if ev.button() != Qt.MouseButton.LeftButton or self.color is None or axis is not None:
            super().mouseDragEvent(ev, axis=axis)
            return
        ev.accept()
        ends = [self.mapSceneToView(p).x() for p in (ev.buttonDownScenePos(), ev.scenePos())]
        if ev.isStart() or self._preview is None:
            self.stop_preview()
            color = pg.mkColor(self.color)
            color.setAlpha(80)
            self._preview = pg.LinearRegionItem(ends, movable=False, brush=color)
            self.addItem(self._preview, ignoreBounds=True)
        self._preview.setRegion(ends)
        if ev.isFinish():
            self.stop_preview()
            self.on_range(min(ends), max(ends))

    def stop_preview(self) -> None:
        """Remove the range being drawn."""
        if self._preview is not None:
            self.removeItem(self._preview)
            self._preview = None


class MarkArea(QWidget):
    """Tile *Mark area* of the FreqScan view."""

    marker_moved = Signal(int, float)
    """Entry of the marker and its new Δt [ns]."""
    marker_renamed = Signal(int, str)
    marker_removed = Signal(int)

    def __init__(
        self,
        store: AnalysisStore,
        kinds: KindList,
        shown_in: Sequence[Any],
        backgrounds: Sequence[tuple[str, Any]],
        parent: QWidget | None = None,
    ) -> None:
        """Create the tile.

        Args:
            store: Analysis files of the opened measurements.
            kinds: Categories of the ranges.
            shown_in: Other plots in which the ranges are drawn.
            backgrounds: ``(name, plot)`` that can be repeated behind the marks.
            parent: Parent widget.
        """
        super().__init__(parent)
        self._sources = [plot for _name, plot in backgrounds]
        self._stale = True
        self._copies: list[Any] = []
        self._busy = False
        self._rows: list[MarkerRow] = []
        self._box = _MarkViewBox()
        self._box.on_range = self._dragged
        self.range_drawn: Callable[[float, float], None] = lambda _a, _b: None
        self.plot = make_plot("", "", view_box=self._box)
        self.plot.addLegend(offset=(-10, 1))
        add_plot_help(self.plot, "Mark area")
        self.marks = ScanMarks(store, kinds, [*shown_in, self.plot], self.plot)
        self.kinds = kinds
        self.kind = kinds.kinds[0].key
        self.distance = DistanceBox(self.plot, self.marks)
        self.marks.changed.connect(self.distance.follow_ranges)

        self.background = QComboBox()
        self.background.addItems([name for name, _plot in backgrounds])
        set_tip(self.background, "marks.background")
        self.background.currentIndexChanged.connect(lambda _i: self.refresh())
        self.tools: dict[str, QToolButton] = {}
        group = QButtonGroup(self)
        for key, text in (
            ("range", "Mark range"),
            ("marker", "Set marker"),
            ("distance", "Distance"),
            ("sweep", "Choose sweep"),
        ):
            button = QToolButton()
            button.setText(text)
            button.setCheckable(True)
            show_pressed(button)
            set_tip(button, f"marks.tool_{key}")
            group.addButton(button)
            button.toggled.connect(lambda _on: self._tool_changed())
            self.tools[key] = button
        self.entry = QComboBox()
        self.entry.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.entry.setMinimumContentsLength(10)
        set_tip(self.entry, "marks.entry")
        self.kind_buttons: dict[str, QToolButton] = {}
        self._kind_group = QButtonGroup(self)
        self.configure_btn = QToolButton()
        self.configure_btn.setText("Categories ...")
        set_tip(self.configure_btn, "marks.configure")
        self.configure_btn.clicked.connect(lambda _on=False: self.configure())
        self.kind_box = QWidget()
        self._kind_row = FlowLayout(self.kind_box)
        self._kind_row.addWidget(self.configure_btn)
        self.entry_box = with_label("Marker:", self.entry)
        self.hint = QLabel("")

        self.lists = QTabWidget()
        self.lists.addTab(self.marks, "Ranges")
        self.lists.addTab(self._marker_list(), "Markers")
        self.lists.addTab(self.distance, "Distance")
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(self.plot)
        self.split.addWidget(self.lists)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.split.setChildrenCollapsible(False)
        self.split.setSizes([3000, 2000])
        self.split.splitterMoved.connect(lambda *_: self._fit_legend())
        row = FlowLayout()
        for part in (
            with_label("Background:", self.background),
            *self.tools.values(),
            self.entry_box,
            self.hint,
        ):
            row.addWidget(part)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addLayout(row)
        lay.addWidget(self.kind_box)
        lay.addWidget(self.split, 1)
        self._list_kinds()
        for n in range(1, 10):
            shortcut = QShortcut(QKeySequence(str(n)), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda i=n - 1: self._key_pressed(i))
        self.tools["range"].setChecked(True)
        self.show_markers([])

    def _marker_list(self) -> QWidget:
        self.marker_table = QTableWidget(0, 3)
        self.marker_table.setHorizontalHeaderLabels(["marker", "Δt [ns]", "ΔL [m]"])
        self.marker_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.marker_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.marker_table.verticalHeader().setVisible(False)
        head = self.marker_table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        head.setStretchLastSection(True)
        self.marker_table.itemChanged.connect(self._marker_edited)
        set_tip(self.marker_table, "marks.markers")
        remove = QPushButton("Remove")
        set_tip(remove, "marks.remove_marker")
        remove.clicked.connect(self._remove_marker)
        row = FlowLayout()
        row.addWidget(remove)
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addLayout(row)
        lay.addWidget(self.marker_table, 1)
        return box

    # ------------------------------------------------------------------ tools
    @property
    def tool(self) -> str:
        """Tool of the left mouse button: ``range``, ``marker``, ``distance`` or ``sweep``."""
        return next((k for k, b in self.tools.items() if b.isChecked()), "sweep")

    def _tool_changed(self) -> None:
        tool = self.tool
        colors = {"range": self.kinds.get(self.kind).color, "distance": "#7f7f7f"}
        self._box.color = colors.get(tool)
        self.kind_box.setVisible(tool == "range")
        self.entry_box.setVisible(tool == "marker")
        self.hint.setText(HINTS[tool])
        if tool != "sweep":
            self.lists.setCurrentIndex(("range", "marker", "distance").index(tool))
        self.marks.active, self.distance.active = tool == "range", tool == "distance"
        self.marks.draw()
        self.distance.draw()
        if tool == "distance":
            self.distance.start()

    def _dragged(self, a: float, b: float) -> None:
        if self.tool == "range":
            self.range_drawn(a, b)
            return
        axis = self.marks.axes[-1] if self.marks.axes else None
        if axis is not None:
            self.distance.put_both(*((x - axis[0]) / axis[1] for x in (a, b)))

    def put_line(self, x: float) -> None:
        """Click with the tool *Distance*."""
        axis = self.marks.axes[-1] if self.marks.axes else None
        if axis is not None:
            self.distance.put((x - axis[0]) / axis[1])

    # ------------------------------------------------------------------ categories
    def _list_kinds(self) -> None:
        """One button per category."""
        for button in self.kind_buttons.values():
            self._kind_group.removeButton(button)
            self._kind_row.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.kind_buttons = {}
        self._kind_row.removeWidget(self.configure_btn)
        for n, kind in enumerate(self.kinds.kinds, start=1):
            button = QToolButton()
            button.setIcon(color_icon(kind.color))
            button.setText(f"{n} {kind.name}" if n < 10 else kind.name)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setCheckable(True)
            show_pressed(button)
            set_tip(button, "marks.kind")
            button.clicked.connect(lambda _on=False, k=kind.key: self.choose_kind(k))
            self._kind_group.addButton(button)
            self._kind_row.addWidget(button)
            self.kind_buttons[kind.key] = button
        self._kind_row.addWidget(self.configure_btn)
        self.choose_kind(self.kind if self.kind in self.kind_buttons else self.kinds.kinds[0].key)

    def choose_kind(self, key: str) -> None:
        """Category of the next range."""
        self.kind = key
        self.kind_buttons[key].setChecked(True)
        self._tool_changed()

    def _key_pressed(self, n: int) -> None:
        if n < len(self.kinds.kinds):
            self.tools["range"].setChecked(True)
            self.choose_kind(self.kinds.kinds[n].key)

    def configure(self) -> None:
        """Dialog for the categories."""
        if KindsDialog(self.kinds, self).exec():
            self.kinds_changed()

    def kinds_changed(self) -> None:
        """Take over other categories."""
        self._list_kinds()
        self.marks.kinds_changed()
        self.distance.list_ranges()

    def select_at(self, x: float) -> bool:
        """Select the range at a position, so that its edges can be moved."""
        axis = self.marks.axes[-1] if self.marks.axes else None
        return axis is not None and self.marks.select_at((x - axis[0]) / axis[1])

    # ------------------------------------------------------------------ markers
    def show_markers(self, rows: Sequence[MarkerRow]) -> None:
        """List the markers of the setup parameters."""
        added = len(self._rows) > 0 and len(rows) == len(self._rows) + 1
        self._rows = list(rows)
        self._busy = True
        wanted = self.entry.currentData()
        self.entry.clear()
        for i, r in enumerate(self._rows):
            if not r.depends:
                self.entry.addItem(r.name, i)
        self.entry.addItem("New marker", -1)
        if wanted == -1 and added:  # the next click moves the new one
            self.entry.setCurrentIndex(self.entry.count() - 2)
        else:
            known = -1 if wanted is None or wanted == -1 else self.entry.findData(wanted)
            self.entry.setCurrentIndex(max(0, known))
        t = self.marker_table
        t.setRowCount(len(self._rows))
        for i, r in enumerate(self._rows):
            sign = "±" if r.both else ""
            for c, text in enumerate((r.name, f"{sign}{r.dt_ns:.4g}", f"{sign}{r.dl_m:.4g}")):
                t.setItem(i, c, QTableWidgetItem(text))
        self._busy = False

    def entry_wanted(self) -> int | None:
        """Marker that a click moves (``None``: a new one)."""
        k = self.entry.currentData()
        return None if k is None or k < 0 else int(k)

    def _marker_edited(self, item: QTableWidgetItem) -> None:
        if self._busy:
            return
        k, text = item.row(), item.text().strip()
        row = self._rows[k]
        if item.column() == 0:
            self.marker_renamed.emit(k, text)
            return
        try:
            value = float(text.lstrip("±").replace(",", "."))
        except ValueError:
            self.show_markers(self._rows)
            return
        if item.column() == 2:
            value *= row.ns_per_m
        self.marker_moved.emit(k, value)

    def _remove_marker(self) -> None:
        k = self.marker_table.currentRow()
        if 0 <= k < len(self._rows):
            self.marker_removed.emit(k)

    # ------------------------------------------------------------------ background
    def cleared(self) -> None:
        """The plots are drawn anew: repeat the background when it is seen."""
        self._copies = []
        self._stale = True
        if self.isVisible():
            self.refresh()

    def refresh(self) -> None:
        """Repeat the chosen plot behind the marks."""
        self._stale = False
        item = self.plot.getPlotItem()
        for old in self._copies:
            item.removeItem(old)
        source = self._sources[self.background.currentIndex()]
        self._copies = copy_curves(source, self.plot)
        item.setLabel("left", source.getPlotItem().getAxis("left").labelText)
        box = source.getPlotItem().vb
        if box.state["autoRange"][1]:
            item.vb.enableAutoRange(axis="y")
        else:
            item.vb.setYRange(*box.state["targetRange"][1], padding=0)
        self._fit_legend()

    def _fit_legend(self) -> None:
        """As many names in a row as there is room for."""
        legend = self.plot.getPlotItem().legend
        fits = max(1, (self.plot.width() - 80) // 100)
        legend.setColumnCount(max(1, min(fits, len(legend.items))))

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt API
        """Draw the background if it changed while the tile was hidden."""
        super().showEvent(event)
        if self._stale:
            self.refresh()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        """Lists beside the plot in a wide tile, else below it."""
        super().resizeEvent(event)
        wide = self.width() > 1.4 * self.height()
        way = Qt.Orientation.Horizontal if wide else Qt.Orientation.Vertical
        if way != self.split.orientation():
            self.split.setOrientation(way)
            self.split.setSizes([3000, 2000])
        self._fit_legend()
