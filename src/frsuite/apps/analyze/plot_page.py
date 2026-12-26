"""Plot builder: put curves of several measurements into one plot and label it.

Every row of the list is a measurement with its sweeps ("2-5, 8" or "all"), how they are
drawn (each, mean, maximum), a legend text and a colour. Range, axis names, title and legend
are free. Below the plot the values of every curve and the difference to the first one. The
figure export of the toolbar saves the plot as PNG, PDF or SVG; the settings can be stored
and opened again. The plot itself is described in :mod:`frsuite.apps.analyze.plot_spec`.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, ResultTable
from frsuite.apps.analyze.compute import QUANTITIES, column_name
from frsuite.apps.analyze.plot_spec import (
    DRAW,
    KINDS,
    Curve,
    CurveRow,
    PlotSpec,
    build_curves,
    default_labels,
)
from frsuite.apps.analyze.tiles import curve_colors
from frsuite.apps.analyze.trend_page import parse_float
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import SERIES_COLORS, make_plot
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile

__all__ = ["PlotPage"]

LEGEND = {
    "off": None,
    "top right": ((-10, 10), "upper right"),
    "top left": ((10, 10), "upper left"),
    "bottom right": ((-10, -10), "lower right"),
    "bottom left": ((10, -10), "lower left"),
}
COLUMNS = ("Measurement", "Sweeps", "Draw", "Legend text", "Colour")
MAX_LEGEND = 25
"""More legend entries would cover the plot."""


def sweeps_text(indices: Sequence[int], n: int) -> str:
    """Zero-based sweeps as text: ``[1, 2, 3, 7]`` → ``"2-4, 8"``; all → ``"all"``."""
    idx = sorted(set(indices))
    if len(idx) == n:
        return "all"
    parts: list[list[int]] = []
    for i in idx:
        if parts and i == parts[-1][1] + 1:
            parts[-1][1] = i
        else:
            parts.append([i, i])
    return ", ".join(f"{a + 1}" if a == b else f"{a + 1}-{b + 1}" for a, b in parts)


class PlotPage(AnalysisPage):
    """Plot builder."""

    title = "Plot builder"
    explain_method = (
        "maximum of every curve inside the x range; width at half of the maximum by linear "
        "interpolation; mean of spectra in mW, not in dB; differences to the first curve"
    )
    explain_doc = "spectrum"

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page."""
        super().__init__(ctx, parent)
        self.spec = PlotSpec()
        self.curves: list[Curve] = []
        self._loading = False

        # measurements
        self.kind = QComboBox()
        for key, text in KINDS.items():
            self.kind.addItem(text, key)
        self.x_sel, self.y_sel = QComboBox(), QComboBox()
        for q in QUANTITIES.values():
            self.x_sel.addItem(column_name(q), q.key)
            if not q.x_only:
                self.y_sel.addItem(column_name(q), q.key)
        self.add_btn = QPushButton("Add selected sweeps")
        self.add_menu_btn = QPushButton("Add measurement")
        self.add_menu = QMenu(self.add_menu_btn)
        self.add_menu.aboutToShow.connect(self._fill_menu)
        self.add_menu_btn.setMenu(self.add_menu)
        self.up_btn, self.down_btn = QPushButton("▲"), QPushButton("▼")
        self.remove_btn, self.clear_btn = QPushButton("Remove"), QPushButton("Clear")
        self.list = QTableWidget(0, len(COLUMNS))
        self.list.setHorizontalHeaderLabels(list(COLUMNS))
        self.list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list.verticalHeader().setVisible(False)
        self.list.setMinimumHeight(170)
        header = self.list.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for c, width in ((1, 64), (2, 92), (4, 54)):
            self.list.setColumnWidth(c, width)

        # texts and range
        self.title_edit, self.x_label, self.y_label = QLineEdit(), QLineEdit(), QLineEdit()
        self.title_edit.setPlaceholderText("no title")
        self.limits = {k: QLineEdit() for k in ("x_from", "x_to", "y_from", "y_to")}
        for e in self.limits.values():
            e.setPlaceholderText("auto")
        self.y_scale = QComboBox()
        self.y_scale.addItem("dB", "db")
        self.y_scale.addItem("linear", "linear")
        self.normalize = QCheckBox("Normalize to the maximum")
        self.offset = QDoubleSpinBox()
        self.offset.setRange(-1000, 1000)
        self.offset.setDecimals(3)
        self.offset.setKeyboardTracking(False)
        self.legend = QComboBox()
        self.legend.addItems(list(LEGEND))
        self.grid = QCheckBox("Grid")
        self.lines = QCheckBox("Lines")
        self.markers = QCheckBox("Points")
        self.save_btn, self.load_btn = QPushButton("Save plot ..."), QPushButton("Open plot ...")
        for w, key in (
            (self.kind, "plot.kind"),
            (self.x_sel, "plot.x"),
            (self.y_sel, "plot.y"),
            (self.add_btn, "plot.add"),
            (self.add_menu_btn, "plot.add_file"),
            (self.up_btn, "plot.up"),
            (self.down_btn, "plot.down"),
            (self.remove_btn, "plot.remove"),
            (self.clear_btn, "plot.clear"),
            (self.list, "plot.list"),
            (self.title_edit, "plot.title"),
            (self.x_label, "plot.x_label"),
            (self.y_label, "plot.y_label"),
            (self.limits["x_from"], "plot.x_range"),
            (self.limits["x_to"], "plot.x_range"),
            (self.limits["y_from"], "plot.y_range"),
            (self.limits["y_to"], "plot.y_range"),
            (self.y_scale, "plot.y_scale"),
            (self.normalize, "plot.normalize"),
            (self.offset, "plot.offset"),
            (self.legend, "plot.legend"),
            (self.markers, "plot.markers"),
            (self.save_btn, "plot.save"),
            (self.load_btn, "plot.load"),
        ):
            set_tip(w, key)

        def row(*widgets: QWidget) -> QHBoxLayout:
            h = QHBoxLayout()
            for w in widgets:
                h.addWidget(w)
            return h

        what = QGroupBox("Curves")
        wl = QVBoxLayout(what)
        form = QFormLayout()
        form.addRow("Show:", self.kind)
        self.xy_box = QWidget()
        xy = QFormLayout(self.xy_box)
        xy.setContentsMargins(0, 0, 0, 0)
        xy.addRow("X:", self.x_sel)
        xy.addRow("Y:", self.y_sel)
        for combo in (self.x_sel, self.y_sel):
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(16)
        wl.addLayout(form)
        wl.addWidget(self.xy_box)
        wl.addLayout(row(self.add_btn, self.add_menu_btn))
        wl.addWidget(self.list, 1)
        for b in (self.up_btn, self.down_btn):
            b.setMaximumWidth(34)
        wl.addLayout(row(self.up_btn, self.down_btn, self.remove_btn, self.clear_btn))
        look = QGroupBox("Axes and labels")
        lf = QFormLayout(look)
        lf.addRow("Title:", self.title_edit)
        lf.addRow("x axis name:", self.x_label)
        lf.addRow("y axis name:", self.y_label)
        lf.addRow("x from / to:", row(self.limits["x_from"], self.limits["x_to"]))
        lf.addRow("y from / to:", row(self.limits["y_from"], self.limits["y_to"]))
        lf.addRow("Level:", self.y_scale)
        lf.addRow(self.normalize)
        lf.addRow("Shift per curve:", self.offset)
        lf.addRow("Legend:", self.legend)
        lf.addRow(row(self.grid, self.lines, self.markers))
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 4, 0)
        ll.addWidget(what, 1)
        ll.addWidget(look)
        ll.addLayout(row(self.load_btn, self.save_btn))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(left)

        self.plot = make_plot()
        add_plot_help(self.plot, "Plot builder")
        self.plot.addLegend(offset=(-10, 10))
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.values = ResultTable(ctx)
        right = QSplitter(Qt.Orientation.Vertical)
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.plot, 1)
        tl.addWidget(self.message)
        right.addWidget(top)
        right.addWidget(self.values)
        right.setSizes([560, 180])
        split = QSplitter()
        split.addWidget(scroll)
        split.addWidget(right)
        split.setSizes([430, 900])
        split.setStretchFactor(1, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(split)

        self.show_spec()
        self.kind.currentIndexChanged.connect(self._edited)
        for box in (self.x_sel, self.y_sel, self.y_scale, self.legend):
            box.currentIndexChanged.connect(self._edited)
        for e in (self.title_edit, self.x_label, self.y_label, *self.limits.values()):
            e.editingFinished.connect(self._edited)
        for check in (self.normalize, self.grid, self.lines, self.markers):
            check.toggled.connect(self._edited)
        self.offset.valueChanged.connect(self._edited)
        self.list.itemChanged.connect(self._item_changed)
        self.list.cellDoubleClicked.connect(self._cell_opened)
        self.add_btn.clicked.connect(lambda: self.add_selection())
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn.clicked.connect(lambda: self._move(1))
        self.remove_btn.clicked.connect(self._remove)
        self.clear_btn.clicked.connect(self._clear)
        self.save_btn.clicked.connect(lambda: self.save_plot())
        self.load_btn.clicked.connect(lambda: self.load_plot())

    # ------------------------------------------------------------------ form
    def show_spec(self) -> None:
        """Fill the form from :attr:`spec`."""
        s = self.spec
        self._loading = True
        for combo, value in (
            (self.kind, s.kind),
            (self.x_sel, s.x_key),
            (self.y_sel, s.y_key),
            (self.y_scale, s.y_scale),
        ):
            combo.setCurrentIndex(max(0, combo.findData(value)))
        self.legend.setCurrentIndex(max(0, self.legend.findText(s.legend)))
        for edit, text in (
            (self.title_edit, s.title),
            (self.x_label, s.x_label),
            (self.y_label, s.y_label),
        ):
            edit.setText(text)
        for key, edit in self.limits.items():
            v = getattr(s, key)
            edit.setText("" if v is None else f"{v:.10g}")
        for box, on in (
            (self.normalize, s.normalize),
            (self.grid, s.grid),
            (self.lines, s.lines),
            (self.markers, s.markers),
        ):
            box.setChecked(on)
        self.offset.setValue(s.offset)
        self._loading = False
        self._show_rows()

    def _show_rows(self) -> None:
        self._loading = True
        self.list.setRowCount(len(self.spec.rows))
        for r, row in enumerate(self.spec.rows):
            name = QTableWidgetItem(Path(row.file).stem)
            name.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            name.setCheckState(Qt.CheckState.Checked if row.show else Qt.CheckState.Unchecked)
            name.setToolTip(row.file)
            self.list.setItem(r, 0, name)
            self.list.setItem(r, 1, QTableWidgetItem(row.sweeps))
            draw = QComboBox()
            for key, text in DRAW.items():
                draw.addItem(text, key)
            draw.setCurrentIndex(max(0, draw.findData(row.draw)))
            draw.currentIndexChanged.connect(
                lambda _i, rw=row, box=draw: self._set_draw(rw, str(box.currentData()))
            )
            set_tip(draw, "plot.draw")
            self.list.setCellWidget(r, 2, draw)
            legend = QTableWidgetItem(row.legend)
            legend.setToolTip("Empty = name of the measurement and the varied value")
            self.list.setItem(r, 3, legend)
            color = QTableWidgetItem("" if row.color else "auto")
            color.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            color.setToolTip("Double-click to choose a colour; cancel = automatic")
            if row.color:
                color.setBackground(QColor(row.color))
            self.list.setItem(r, 4, color)
        self._loading = False

    def _edited(self, *_: Any) -> None:
        """Read the form and draw again."""
        if self._loading:
            return
        s = self.spec
        s.kind = str(self.kind.currentData())
        s.x_key, s.y_key = str(self.x_sel.currentData()), str(self.y_sel.currentData())
        s.y_scale, s.legend = str(self.y_scale.currentData()), self.legend.currentText()
        s.title = self.title_edit.text().strip()
        s.x_label, s.y_label = self.x_label.text().strip(), self.y_label.text().strip()
        for key, edit in self.limits.items():
            setattr(s, key, parse_float(edit.text()))
        s.normalize, s.grid = self.normalize.isChecked(), self.grid.isChecked()
        s.lines, s.markers = self.lines.isChecked(), self.markers.isChecked()
        s.offset = self.offset.value()
        self.draw()

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._loading or item.row() >= len(self.spec.rows):
            return
        row = self.spec.rows[item.row()]
        if item.column() == 0:
            row.show = item.checkState() == Qt.CheckState.Checked
        elif item.column() == 1:
            row.sweeps = item.text().strip() or "all"
        elif item.column() == 3:
            row.legend = item.text()
        else:
            return
        self.draw()

    def _set_draw(self, row: CurveRow, how: str) -> None:
        row.draw = how
        self.draw()

    def _cell_opened(self, r: int, c: int) -> None:
        if c != 4 or r >= len(self.spec.rows):
            return
        color = QColorDialog.getColor(QColor(self.spec.rows[r].color or SERIES_COLORS[0]), self)
        self.set_color(r, color.name() if color.isValid() else "")

    def set_color(self, r: int, color: str) -> None:
        """Colour of a row (empty = automatic)."""
        self.spec.rows[r].color = color
        self._show_rows()
        self.draw()

    # ------------------------------------------------------------------ rows
    def _fill_menu(self) -> None:
        self.add_menu.clear()
        for mf in self.ctx.files():
            action = self.add_menu.addAction(f"{mf.name} ({mf.n_sweeps} sweeps)")
            action.triggered.connect(lambda _on=False, m=mf: self.add_rows([(m, None)]))
        if not self.ctx.files():
            self.add_menu.addAction("Open a measurement first").setEnabled(False)

    def add_rows(self, items: Sequence[tuple[MeasurementFile, Sequence[int] | None]]) -> None:
        """Add measurements with their sweeps (``None`` = all)."""
        for mf, sweeps in items:
            text = "all" if sweeps is None else sweeps_text(sweeps, mf.n_sweeps)
            self.spec.rows.append(CurveRow(str(mf.path), text))
        self._show_rows()
        self.draw()

    def take(
        self, items: Sequence[tuple[MeasurementFile, Sequence[int]]], kind: str = "spectra"
    ) -> None:
        """Show these sweeps (one row per measurement) instead of the present rows."""
        self.spec.rows = []
        self.spec.kind = kind
        self.show_spec()
        self.add_rows(items)

    def add_selection(self) -> None:
        """Add the sweeps selected in the Data panel, one row per measurement."""
        groups: dict[int, tuple[MeasurementFile, list[int]]] = {}
        for mf, i in self.ctx.selection():
            groups.setdefault(id(mf), (mf, []))[1].append(i)
        if not groups:
            self.message.setText("Select sweeps in the 'Data' panel first.")
            return
        self.add_rows(list(groups.values()))

    def _move(self, by: int) -> None:
        r = self.list.currentRow()
        rows = self.spec.rows
        if 0 <= r < len(rows) and 0 <= r + by < len(rows):
            rows[r], rows[r + by] = rows[r + by], rows[r]
            self._show_rows()
            self.list.selectRow(r + by)
            self.draw()

    def _remove(self) -> None:
        for r in sorted({i.row() for i in self.list.selectedIndexes()}, reverse=True):
            if r < len(self.spec.rows):
                del self.spec.rows[r]
        self._show_rows()
        self.draw()

    def _clear(self) -> None:
        self.spec.rows = []
        self._show_rows()
        self.draw()

    # ------------------------------------------------------------------ drawing
    def _find(self, path: str) -> MeasurementFile | None:
        files = self.ctx.files()
        for mf in files:
            if str(mf.path) == path:
                return mf
        # moved folder or another computer: the same file name
        return next((mf for mf in files if mf.path.name == Path(path).name), None)

    def refresh(self) -> None:
        """Draw with the current files and parameters."""
        self.draw()

    def _colors(self) -> list[Any]:
        """Colour per curve: one per row; many sweeps of a single row run dark to light."""
        rows = list(dict.fromkeys(c.row for c in self.curves))
        out: list[Any] = []
        table = curve_colors(256)
        for c in self.curves:
            own = self.spec.rows[c.row].color
            if len(rows) == 1 and not c.alone and not own:
                out.append(pg.mkColor(tuple(int(v) for v in table[int(c.part * 255)])))
                continue
            base = QColor(own or SERIES_COLORS[rows.index(c.row) % len(SERIES_COLORS)])
            out.append(base if c.alone else base.darker(150).lighter(int(100 + 130 * c.part)))
        return out

    def draw(self) -> None:
        """Draw all curves and read their values."""
        s = self.spec
        values = s.kind == "values"
        self.xy_box.setVisible(values)
        self.y_scale.setEnabled(s.kind == "spectra")
        self.markers.setEnabled(values)
        self.lines.setEnabled(values)
        x_name, y_name = default_labels(s)
        self.x_label.setPlaceholderText(x_name)
        self.y_label.setPlaceholderText(y_name)
        self.curves, problems = build_curves(s, self._find, self.ctx.params)
        item = self.plot.getPlotItem()
        item.clear()
        item.legend.clear()
        place = LEGEND.get(s.legend)
        item.legend.setVisible(place is not None)
        if place is not None:
            item.legend.setOffset(place[0])
            item.legend.export_loc = place[1]
        for k, (c, color) in enumerate(zip(self.curves, self._colors(), strict=True)):
            points = values and (s.markers or not s.lines)
            item.plot(
                c.x,
                c.y,
                pen=pg.mkPen(color, width=1.5) if not values or s.lines else None,
                symbol="o" if points else None,
                symbolSize=7,
                symbolBrush=pg.mkBrush(color),
                symbolPen=None,
                name=c.name if k < MAX_LEGEND else None,
                connect="finite",
            )
        item.setTitle(s.title or None)
        item.setLabel("bottom", s.x_label or x_name)
        item.setLabel("left", s.y_label or y_name)
        item.showGrid(x=s.grid, y=s.grid, alpha=0.25)
        self._set_range(item)
        if len(self.curves) > MAX_LEGEND:
            problems.append(f"legend: only the first {MAX_LEGEND} of {len(self.curves)} curves")
        if not s.rows:
            problems = ["Add measurements on the left. Sweeps: all, or e.g. 2-5, 8."]
        self.message.setText("; ".join(problems))
        self.values.set_rows(self.table()[0], digits=8)

    def _set_range(self, item: Any) -> None:
        s = self.spec
        item.enableAutoRange()
        item.autoRange()
        (x0, x1), (y0, y1) = item.vb.viewRange()
        if s.x_from is not None or s.x_to is not None:
            lo = x0 if s.x_from is None else s.x_from
            hi = x1 if s.x_to is None else s.x_to
            if lo != hi:
                item.setXRange(min(lo, hi), max(lo, hi), padding=0)
        if s.y_from is not None or s.y_to is not None:
            lo = y0 if s.y_from is None else s.y_from
            hi = y1 if s.y_to is None else s.y_to
            if lo != hi:
                item.setYRange(min(lo, hi), max(lo, hi), padding=0)

    # ------------------------------------------------------------------ store
    def save_plot(self, path: str | Path | None = None) -> bool:
        """Store the settings of the plot (not the data) as JSON."""
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Save plot", "plot.json", "Plot (*.json)")
            if not path:
                return False
        try:
            self.spec.save(Path(path))
        except OSError as exc:
            self.message.setText(f"Not saved: {exc}")
            return False
        self.message.setText(f"Saved: {path}")
        return True

    def load_plot(self, path: str | Path | None = None) -> bool:
        """Open a stored plot; its measurements must be opened in the Data panel."""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Open plot", "", "Plot (*.json)")
            if not path:
                return False
        try:
            self.spec = PlotSpec.load(Path(path))
        except (OSError, ValueError, TypeError) as exc:
            self.message.setText(f"Cannot be opened: {exc}")
            return False
        self.show_spec()
        self.draw()
        return True

    # ------------------------------------------------------------------ export
    def plot_widgets(self) -> list[Any]:
        """The plot."""
        return [self.plot] if self.curves else []

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Values of every curve."""
        rows = [{"curve": c.name, **c.values} for c in self.curves]
        s = self.spec
        extra = {
            "plot": KINDS[s.kind],
            "x from": s.x_from,
            "x to": s.x_to,
            "measurements": "; ".join(f"{Path(r.file).stem} [{r.sweeps}]" for r in s.rows),
        }
        return rows, extra
