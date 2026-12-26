"""Temperature / strain: the peak shift of every grating converted with a calibration.

The gratings come from the FBG finder and are followed over the selected sweeps (of one or
several files, in the order of the Data panel). Without a calibration the typical sensitivity
of silica fiber is used and the result is the change since the first sweep. Calibrations are
edited in the table or fitted from known temperatures (:class:`CalibrateDialog`) and stored.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent, QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.sensing import QUANTITY_UNITS, Calibration, fit_calibration
from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, ResultTable, fmt
from frsuite.apps.analyze.compute import (
    QUANTITIES,
    SweepRef,
    column_name,
    evaluate,
    find_fbgs,
    sweep_label,
)
from frsuite.apps.analyze.sensor import (
    SensorSeries,
    load_calibrations,
    save_calibrations,
    sensor_series,
)
from frsuite.apps.analyze.trend_page import parse_float
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import SERIES_COLORS, make_plot, pen
from frsuite.gui_common.tooltips import set_tip

__all__ = ["CalibrateDialog", "SensorPage"]

VIEWS = (
    ("temperature", "Temperature [°C]"),
    ("strain", "Strain [µε]"),
    ("shift", "Peak shift [pm]"),
    ("wavelength", "Wavelength [nm]"),
)
SYMBOLS = ("o", "s", "t", "d", "+", "x", "t1")
COLUMNS = (
    "FBG",
    "Quantity",
    "K₁ [pm/unit]",
    "K₂ [pm/unit²]",
    "λ₀ [nm]",
    "Value at λ₀",
    "Source",
)


class _KnownValues(QTableWidget):
    """Two columns (sweep, wavelength) and the known values; Ctrl+V pastes a column."""

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        """Paste a column of numbers from the clipboard."""
        if not event.matches(QKeySequence.StandardKey.Paste):
            super().keyPressEvent(event)
            return
        lines = QGuiApplication.clipboard().text().splitlines()
        for r, line in enumerate(lines, max(0, self.currentRow())):
            if r < self.rowCount():
                self.setItem(r, 2, QTableWidgetItem(line.split("\t")[0].strip()))


class CalibrateDialog(QDialog):
    """Fit a calibration from known temperatures or strains of the selected sweeps."""

    def __init__(
        self, series: list[SensorSeries], sel: list[SweepRef], parent: QWidget | None = None
    ) -> None:
        """Create the dialog."""
        super().__init__(parent)
        self.setWindowTitle("Calibrate from known values")
        self.resize(620, 560)
        self.series = series
        self.sel = sel
        self.grating = QComboBox()
        for s in series:
            self.grating.addItem(s.label)
        self.quantity = QComboBox()
        for q, unit in QUANTITY_UNITS.items():
            self.quantity.addItem(f"{q.capitalize()} [{unit}]", q)
        self.order = QComboBox()
        self.order.addItem("Straight line", 1)
        self.order.addItem("Parabola", 2)
        set_tip(self.grating, "sensor.cal_grating")
        set_tip(self.quantity, "sensor.cal_quantity")
        set_tip(self.order, "sensor.cal_order")
        self.table = _KnownValues(len(sel), 3)
        self.table.setHorizontalHeaderLabels(["Sweep", "Wavelength [nm]", "Known value"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        set_tip(self.table, "sensor.cal_table")
        self.outcome = QLabel()
        self.outcome.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Grating:", self.grating)
        form.addRow("Known quantity:", self.quantity)
        form.addRow("Model:", self.order)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(
            QLabel("Type the known value of each sweep (empty = not used, Ctrl+V pastes a column).")
        )
        lay.addWidget(self.table, 1)
        lay.addWidget(self.outcome)
        lay.addWidget(self.buttons)
        self.calibration: Calibration | None = None
        self._fill()
        self.grating.currentIndexChanged.connect(self._fill)
        self.quantity.currentIndexChanged.connect(self.fit)
        self.order.currentIndexChanged.connect(self.fit)
        self.table.cellChanged.connect(lambda _r, _c: self.fit())

    def _fill(self) -> None:
        s = self.series[self.grating.currentIndex()]
        self.table.blockSignals(True)
        for r, (mf, i) in enumerate(self.sel):
            w = s.wavelength_nm[r]
            for c, text in enumerate(
                (sweep_label(mf, i), f"{w:.4f}" if np.isfinite(w) else "not found")
            ):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.table.setItem(r, c, item)
        self.table.blockSignals(False)
        self.fit()

    def set_value(self, row: int, value: float) -> None:
        """Set a known value."""
        self.table.setItem(row, 2, QTableWidgetItem(f"{value:g}"))

    def fit(self) -> None:
        """Fit the entered values and show the result."""
        s = self.series[self.grating.currentIndex()]
        values, waves = [], []
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 2)
            v = parse_float(item.text()) if item is not None else None
            if v is not None and np.isfinite(s.wavelength_nm[r]):
                values.append(v)
                waves.append(float(s.wavelength_nm[r]))
        self.calibration = None
        try:
            c = fit_calibration(
                values, waves, str(self.quantity.currentData()), int(self.order.currentData())
            )
        except ValueError as exc:
            self.outcome.setText(f"No fit yet: {exc}")
        else:
            # the calibration is found again by the wavelength the grating is known by
            self.calibration = replace(c, centre_nm=round(s.grating.lines[0].wavelength_nm, 3))
            err = f" ± {fmt(c.k1_err_pm, 3)}" if c.k1_err_pm is not None else ""
            text = f"<b>K₁ = {fmt(c.k1_pm, 5)}{err} pm/{c.unit}</b>"
            if c.k2_pm:
                text += f", K₂ = {fmt(c.k2_pm, 4)} pm/{c.unit}²"
            text += (
                f", λ₀ = {c.lambda0_nm:.4f} nm at {c.value0:g} {c.unit}; "
                f"residual {fmt(c.rms_pm, 3)} pm = {fmt((c.rms_pm or 0) / abs(c.k1_pm), 3)} "
                f"{c.unit}, {len(values)} points"
            )
            self.outcome.setText(text)
        save = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setEnabled(self.calibration is not None)


class SensorPage(AnalysisPage):
    """Temperature or strain of every grating over the selected sweeps."""

    title = "Temperature / strain"
    explain_method = (
        "wavelength of every grating per sweep (FBG finder), converted with its calibration; "
        "temperature and strain cannot be told apart by one grating"
    )
    explain_formula = "λ − λ₀ = K₁·x + K₂·x²;  value = value₀ + x"
    explain_doc = "sensing"

    def __init__(
        self, ctx: AnalysisContext, path: Path | None = None, parent: QWidget | None = None
    ) -> None:
        """Create the page; calibrations are stored in ``path`` (``None`` = not stored)."""
        super().__init__(ctx, parent)
        self.path = path
        self.calibrations = load_calibrations(path)
        self.series: list[SensorSeries] = []
        self._updating = False
        self.view = QComboBox()
        for key, text in VIEWS:
            self.view.addItem(text, key)
        self.x_sel = QComboBox()
        self.x_sel.addItem("Sweep in the selection", None)
        for q in QUANTITIES.values():
            if q.key != "sweep":
                self.x_sel.addItem(column_name(q), q.key)
        cal = QPushButton("Calibrate from known values ...")
        set_tip(self.view, "sensor.view")
        set_tip(self.x_sel, "sensor.x")
        set_tip(cal, "sensor.calibrate")
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Show:"))
        bar.addWidget(self.view)
        bar.addWidget(QLabel("over:"))
        bar.addWidget(self.x_sel)
        bar.addStretch(1)
        bar.addWidget(cal)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.plot = make_plot()
        add_plot_help(self.plot, "Temperature / strain")
        self.plot.addLegend(offset=(10, 10))
        self.cal_table = QTableWidget(0, len(COLUMNS))
        self.cal_table.setHorizontalHeaderLabels(list(COLUMNS))
        self.cal_table.verticalHeader().setVisible(False)
        self.cal_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        set_tip(self.cal_table, "sensor.cal_edit")
        reset = QPushButton("Typical values for the selected grating")
        set_tip(reset, "sensor.typical")
        cal_box = QWidget()
        cl = QVBoxLayout(cal_box)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(self.cal_table, 1)
        cl.addWidget(reset, 0, Qt.AlignmentFlag.AlignLeft)
        self.results = ResultTable(ctx)
        lower = QTabWidget()
        lower.addTab(cal_box, "Calibration")
        lower.addTab(self.results, "Values per sweep")
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.plot, 1)
        tl.addWidget(self.info)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(top)
        split.addWidget(lower)
        split.setSizes([460, 240])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar)
        lay.addWidget(split, 1)

        self.view.currentIndexChanged.connect(self._draw)
        self.x_sel.currentIndexChanged.connect(self._draw)
        self.cal_table.cellChanged.connect(self._cell_edited)
        cal.clicked.connect(self.calibrate_dialog)
        reset.clicked.connect(self._reset_selected)

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        """Follow the gratings over the selected sweeps."""
        sel = self.ctx.selection()
        gratings = find_fbgs(sel, self.ctx.params, locate=False) if sel else []
        self.series = sensor_series(gratings, len(sel), self.calibrations)
        self._fill_calibrations()
        self._draw()

    def _recalculate(self) -> None:
        n = len(self.series[0].wavelength_nm) if self.series else 0
        self.series = sensor_series([s.grating for s in self.series], n, self.calibrations)
        self._fill_calibrations()
        self._draw()

    def _fill_calibrations(self) -> None:
        self._updating = True
        try:
            self.cal_table.setRowCount(len(self.series))
            for r, s in enumerate(self.series):
                c = s.calibration
                name = QTableWidgetItem(s.label)
                name.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                self.cal_table.setItem(r, 0, name)
                box = QComboBox()
                for q, unit in QUANTITY_UNITS.items():
                    box.addItem(f"{q.capitalize()} [{unit}]", q)
                box.setCurrentIndex(box.findData(c.quantity))
                box.currentIndexChanged.connect(lambda _i, row=r: self._quantity_edited(row))
                self.cal_table.setCellWidget(r, 1, box)
                texts = (
                    f"{c.k1_pm:.6g}",
                    f"{c.k2_pm:.4g}",
                    "" if c.lambda0_nm is None else f"{c.lambda0_nm:.4f}",
                    f"{c.value0:g}",
                )
                for col, text in enumerate(texts, 2):
                    self.cal_table.setItem(r, col, QTableWidgetItem(text))
                src = {"fit": "calibration fit", "manual": "typed in"}.get(c.source, "typical")
                if c.source == "fit" and c.k1_err_pm is not None:
                    src += f" (K₁ ± {fmt(c.k1_err_pm, 2)})"
                last = QTableWidgetItem(src)
                last.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.cal_table.setItem(r, 6, last)
        finally:
            self._updating = False

    def x_values(self) -> tuple[np.ndarray, str]:
        """X value of every selected sweep and the axis label."""
        sel = self.ctx.selection()
        key = self.x_sel.currentData()
        if key is None:
            return np.arange(1, len(sel) + 1, dtype=float), "Sweep in the selection"
        q = QUANTITIES[str(key)]
        vals = [q.get(evaluate(mf, i, self.ctx.params)) for mf, i in sel]
        return np.array([np.nan if v is None else v for v in vals], dtype=float), column_name(q)

    def _y(self, s: SensorSeries, view: str) -> np.ndarray | None:
        if view == "shift":
            return s.shift_pm
        if view == "wavelength":
            return s.wavelength_nm
        return s.value if s.calibration.quantity == view else None

    def _draw(self) -> None:
        item = self.plot.getPlotItem()
        item.clear()
        if item.legend is not None:
            item.legend.clear()
        sel = self.ctx.selection()
        view = str(self.view.currentData())
        x, label = self.x_values()
        item.setLabel("bottom", label)
        item.setLabel("left", self.view.currentText())
        drawn = 0
        for k, s in enumerate(self.series):
            y = self._y(s, view)
            if y is None or len(y) != len(x):
                continue
            ok = np.isfinite(x) & np.isfinite(y)
            order = np.argsort(x[ok], kind="stable")
            color = SERIES_COLORS[k % len(SERIES_COLORS)]
            item.plot(
                x[ok][order],
                y[ok][order],
                pen=pen(color, 1.2),
                symbol=SYMBOLS[(k // len(SERIES_COLORS) + k) % len(SYMBOLS)],
                symbolSize=7,
                symbolBrush=pg.mkBrush(color),
                symbolPen=pen(color, 1.0),
                name=s.label,
            )
            drawn += 1
        item.enableAutoRange()
        notes = []
        if not sel:
            notes.append("Select sweeps in the 'Data' panel")
        elif not self.series:
            notes.append("No grating found; see the view 'FBG finder'")
        elif not drawn:
            notes.append(f"No grating is calibrated for {view}; change 'Quantity' in the table")
        elif view in QUANTITY_UNITS:
            if any(s.calibration.source == "typical" for s in self.series):
                notes.append(
                    "⚠ Gratings without calibration use the typical sensitivity of silica fiber; "
                    "the value is the change since the first sweep"
                )
            other = "strain" if view == "temperature" else "temperature"
            notes.append(f"Only valid while the {other} of the grating is constant")
            steps = [
                ev.spectrum.step_nm * 1e3
                for mf, i in sel[:1]
                if (ev := evaluate(mf, i, self.ctx.params)).spectrum is not None
            ]
            cal = next((s.calibration for s in self.series if s.calibration.quantity == view), None)
            if steps and cal is not None:
                notes.append(
                    f"One point spacing ({steps[0]:.3g} pm) corresponds to "
                    f"{steps[0] / abs(cal.k1_pm):.2g} {cal.unit}"
                )
        self.info.setText(". ".join(notes))
        self._fill_results(x, label)

    def _fill_results(self, x: np.ndarray, label: str) -> None:
        rows: list[dict[str, Any]] = []
        for r, (mf, i) in enumerate(self.ctx.selection()):
            row: dict[str, Any] = {"file": mf.name, "sweep": i + 1}
            if self.x_sel.currentData() is not None:
                row[label] = _opt(x[r], 6)
            for s in self.series:
                name = f"FBG {s.number}"
                row[f"{name} wavelength [nm]"] = _opt(s.wavelength_nm[r], 4)
                row[f"{name} shift [pm]"] = _opt(s.shift_pm[r], 2)
                row[f"{name} {s.calibration.quantity} [{s.calibration.unit}]"] = _opt(s.value[r], 3)
            rows.append(row)
        self.results.set_rows(rows if self.series else [], digits=9)

    # ------------------------------------------------------------------ calibrations
    def set_calibration(self, row: int, calibration: Calibration | None) -> None:
        """Store the calibration of a grating (``None`` = back to typical values)."""
        old = self.series[row]
        if old.stored:
            self.calibrations = [c for c in self.calibrations if c is not old.calibration]
        if calibration is not None:
            self.calibrations.append(calibration)
        try:
            save_calibrations(self.path, self.calibrations)
        except OSError as exc:
            QMessageBox.warning(self, "Calibration", f"The calibration cannot be stored: {exc}")
        self._recalculate()

    def _quantity_edited(self, row: int) -> None:
        if self._updating:
            return
        box = self.cal_table.cellWidget(row, 1)
        assert isinstance(box, QComboBox)
        s = self.series[row]
        new = Calibration.typical(s.calibration.centre_nm, str(box.currentData()))
        self.set_calibration(row, new)

    def _cell_edited(self, row: int, col: int) -> None:
        if self._updating or not 2 <= col <= 5:
            return
        item = self.cal_table.item(row, col)
        text = item.text().strip() if item is not None else ""
        value = parse_float(text)
        c = self.series[row].calibration
        name = {2: "k1_pm", 3: "k2_pm", 4: "lambda0_nm", 5: "value0"}[col]
        empty_ok = col == 4 and not text
        if (value is None and not empty_ok) or (col in (2, 4) and value == 0):
            self._fill_calibrations()  # not a usable number: show the old value again
            return
        changes: dict[str, Any] = {name: value}
        if col in (2, 3):
            changes |= {"source": "manual", "k1_err_pm": None, "rms_pm": None}
        self.set_calibration(row, replace(c, **changes))

    def _reset_selected(self) -> None:
        row = self.cal_table.currentRow()
        if 0 <= row < len(self.series):
            self.set_calibration(row, None)

    def calibrate_dialog(self) -> bool:
        """Ask for known values and store the fitted calibration."""
        if not self.series:
            QMessageBox.information(
                self, "Calibrate", "Please select sweeps with at least one grating first."
            )
            return False
        dlg = CalibrateDialog(self.series, self.ctx.selection(), self)
        if dlg.exec() != QDialog.DialogCode.Accepted or dlg.calibration is None:
            return False
        self.set_calibration(dlg.grating.currentIndex(), dlg.calibration)
        self.view.setCurrentIndex(self.view.findData(dlg.calibration.quantity))
        return True

    # ------------------------------------------------------------------ export
    def plot_widgets(self) -> list[Any]:
        """The plot."""
        return [self.plot]

    def table(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Values per sweep plus the calibrations as parameters."""
        extra: dict[str, Any] = {}
        for s in self.series:
            c = s.calibration
            extra[f"{s.label}: calibration"] = (
                f"{c.source}, K1 = {c.k1_pm:.6g} pm/{c.unit}, K2 = {c.k2_pm:.4g} pm/{c.unit}², "
                f"λ0 = {s.lambda0_nm:.4f} nm at {c.value0:g} {c.unit}"
            )
        return self.results.rows, extra


def _opt(v: float, decimals: int) -> float | None:
    return round(float(v), decimals) if np.isfinite(v) else None
