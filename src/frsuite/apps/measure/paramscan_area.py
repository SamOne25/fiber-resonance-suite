"""Parameter scan editor (decision C3, Phase 1 section 4.2).

One sweep per row. Columns are any settable instrument action of the connected profiles
(``osa.resolution``, ``generator.frequency`` …) or a manual parameter (``manual.supply_voltage``).

* Empty cell of an **instrument** column = keep the value of the row above (nothing is sent).
* **Manual** column: a value asks "Please set to X"; an empty cell asks "Has it changed?".
* Extra columns: delay per row and note per row.
* Rows can be added, duplicated, moved and removed; "Fill column" generates linear ranges or
  lists, optionally for every existing row (all combinations).
* The table is checked against the profile ranges before the start and can be saved/loaded.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.acquisition.plan import ParameterScanPlan, ParamRow, PlanError
from frsuite.apps.measure.control_bar import format_duration
from frsuite.apps.measure.settings_panel import DISPLAY_UNITS, LABELS
from frsuite.core.units import UnitError, convert, parse_number
from frsuite.gui_common.instrument_manager import InstrumentManager
from frsuite.gui_common.tooltips import set_tip

__all__ = ["ColumnSpec", "FillDialog", "ParameterScanArea", "fill_values"]

FIXED = ("Delay [s]", "Note")
_ROLE_TITLES = {"osa": "OSA", "generator": "Generator", "manual": "Manual"}
_EMPTY = QBrush(QColor(128, 128, 128, 40))

HELP = (
    "<b>How the parameter scan works</b><br>"
    "Each row is one sweep (or several with 'Sweeps per row'). "
    "An <b>empty instrument cell</b> keeps the value of the row above - nothing is sent. "
    "A <b>manual</b> column (e.g. power supply voltage) asks you to set the value; an empty "
    "manual cell asks whether it has changed. 'Fill column' creates value ranges; with "
    "'for every existing row' all combinations are created."
)


class ColumnSpec:
    """Unit, range and label of one column ``role.key``."""

    def __init__(self, column: str, manager: InstrumentManager) -> None:
        """Look the column up in the chosen profiles."""
        self.column = column
        self.role, _, self.key = column.partition(".")
        self.unit = ""
        self.minimum: float | None = None
        self.maximum: float | None = None
        self.choices: list[Any] = []
        self.label = LABELS.get(self.key, self.key.replace("_", " "))
        rc = manager.roles.get(self.role)
        prof = manager.profiles.get(rc.profile) if rc is not None else None
        if self.role == "manual" and prof is not None:
            for p in prof.manual_parameters:
                if p.get("name") == self.key:
                    self.label = str(p.get("label", self.label))
                    self.unit = str(p.get("unit", ""))
                    self.minimum, self.maximum = p.get("min"), p.get("max")
        elif prof is not None and prof.has(f"set_{self.key}"):
            spec = prof.actions[f"set_{self.key}"].value or {}
            self.unit = str(spec.get("unit", "") or "")
            self.minimum, self.maximum = spec.get("min"), spec.get("max")
            for c in spec.get("choices") or []:
                self.choices += [c.get("value", c.get("command")), c.get("command")]
        self.display_unit = DISPLAY_UNITS.get(self.key, self.unit)

    def title(self) -> str:
        """Header text."""
        unit = f" [{self.display_unit}]" if self.display_unit else ""
        return f"{_ROLE_TITLES.get(self.role, self.role)}: {self.label}{unit}"

    def convert(self, text: str) -> Any:
        """Cell text → plan value in the instrument unit (``None`` for an empty cell).

        Raises:
            ValueError: Not a number or outside the instrument range.
        """
        text = text.strip()
        if not text:
            return None
        p = parse_number(text)
        if self.choices:
            for c in self.choices:
                same_text = str(c).strip().lower() == text.lower()
                if same_text or (p.value is not None and _num_eq(c, p.value)):
                    return c
            allowed = ", ".join(str(c) for c in self.choices[::2])
            raise ValueError(f"'{text}' is not one of {allowed}")
        if p.value is None:
            raise ValueError(f"'{text}' is not a number")
        unit = p.unit or self.display_unit
        try:
            v = convert(p.value, unit, self.unit) if self.unit and unit else p.value
        except UnitError as exc:
            raise ValueError(str(exc)) from exc
        if (self.minimum is not None and v < float(self.minimum)) or (
            self.maximum is not None and v > float(self.maximum)
        ):
            raise ValueError(f"{text} is outside the range of {self.label}")
        return round(v, 12)

    def to_text(self, value: Any) -> str:
        """Plan value → cell text in the display unit."""
        if value is None:
            return ""
        if isinstance(value, int | float) and self.unit and self.display_unit != self.unit:
            value = convert(float(value), self.unit, self.display_unit)
        return f"{value:g}" if isinstance(value, int | float) else str(value)


def _num_eq(a: Any, b: float) -> bool:
    try:
        return abs(float(a) - b) <= 1e-9 * max(1.0, abs(b))
    except (TypeError, ValueError):
        return False


def fill_values(start: float, stop: float, step: float) -> list[float]:
    """Linear values from start to stop (inclusive if on the grid), exact decimals."""
    if step == 0:
        raise ValueError("the step must not be 0")
    n = int(np.floor(abs(stop - start) / abs(step) + 1e-9)) + 1
    sign = 1.0 if stop >= start else -1.0
    return [round(start + sign * i * abs(step), 9) for i in range(n)]


class FillDialog(QDialog):
    """Generate values for one column."""

    def __init__(self, titles: list[str], parent: QWidget | None = None) -> None:
        """Create the dialog."""
        super().__init__(parent)
        self.setWindowTitle("Fill column")
        self.column = QComboBox()
        self.column.addItems(titles)
        self.mode = QComboBox()
        self.mode.addItems(["Linear range", "List of values"])
        self.start = QDoubleSpinBox()
        self.stop = QDoubleSpinBox()
        self.step = QDoubleSpinBox()
        for s in (self.start, self.stop, self.step):
            s.setDecimals(6)
            s.setRange(-1e9, 1e9)
        self.step.setValue(1.0)
        self.values = QLineEdit()
        self.values.setPlaceholderText("e.g. 0.03, 0.05, 0.1")
        self.combine = QCheckBox("For every existing row (all combinations)")
        form = QFormLayout()
        form.addRow("Column:", self.column)
        form.addRow("Values:", self.mode)
        form.addRow("Start:", self.start)
        form.addRow("Stop:", self.stop)
        form.addRow("Step:", self.step)
        form.addRow("List:", self.values)
        form.addRow(self.combine)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)

    def result_values(self) -> list[str]:
        """Generated cell texts.

        Raises:
            ValueError: Invalid input.
        """
        if self.mode.currentIndex() == 0:
            vals = fill_values(self.start.value(), self.stop.value(), self.step.value())
            return [f"{v:g}" for v in vals]
        parts = [p.strip() for p in self.values.text().replace(";", ",").split(",")]
        out = [p for p in parts if p]
        if not out:
            raise ValueError("the list is empty")
        return out


class ParameterScanArea(QWidget):
    """Table editor of the parameter scan."""

    def __init__(self, manager: InstrumentManager, parent: QWidget | None = None) -> None:
        """Create the editor."""
        super().__init__(parent)
        self.manager = manager
        self.columns: list[str] = []
        self.table = QTableWidget(0, len(FIXED))
        self.table.setHorizontalHeaderLabels(list(FIXED))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        set_tip(self.table, "pscan.table")
        self.add_col = QComboBox()
        set_tip(self.add_col, "pscan.add_col")
        self.repeats = QSpinBox()
        self.repeats.setRange(1, 1000)
        set_tip(self.repeats, "pscan.repeats")
        self.preview = QLabel("")
        self.preview.setWordWrap(True)
        self.sweep_s = 1.5
        help_btn = QToolButton()
        help_btn.setText("?")
        set_tip(help_btn, "pscan.help")
        self.help = QLabel(HELP)
        self.help.setWordWrap(True)
        self.help.setVisible(False)
        help_btn.clicked.connect(lambda: self.help.setVisible(not self.help.isVisible()))

        self.buttons: list[QPushButton] = []

        def button(text: str, tip: str, slot: Any) -> QPushButton:
            b = QPushButton(text)
            set_tip(b, tip)
            b.clicked.connect(slot)
            self.buttons.append(b)
            return b

        cols = QHBoxLayout()
        cols.addWidget(QLabel("Column:"))
        cols.addWidget(self.add_col, 1)
        cols.addWidget(button("Add", "pscan.add", self._add_chosen_column))
        cols.addWidget(button("Remove", "pscan.remove_col", self.remove_column))
        cols.addWidget(button("Fill ...", "pscan.fill", self.fill_dialog))
        cols.addWidget(help_btn)
        rows = QHBoxLayout()
        rows.addWidget(button("+ Row", "pscan.add_row", lambda: self.add_row()))
        rows.addWidget(button("Duplicate", "pscan.duplicate", self.duplicate_row))
        rows.addWidget(button("▲", "pscan.up", lambda: self.move_row(-1)))
        rows.addWidget(button("▼", "pscan.down", lambda: self.move_row(1)))
        rows.addWidget(button("Delete", "pscan.delete", self.delete_rows))
        rows.addStretch(1)
        rows.addWidget(QLabel("Sweeps per row:"))
        rows.addWidget(self.repeats)
        files = QHBoxLayout()
        files.addWidget(button("Load table ...", "pscan.load", self.load_dialog))
        files.addWidget(button("Save table ...", "pscan.save", self.save_dialog))
        files.addStretch(1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(cols)
        lay.addWidget(self.help)
        lay.addLayout(rows)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.preview)
        lay.addLayout(files)

        self.table.itemChanged.connect(lambda _i: self._changed())
        self.repeats.valueChanged.connect(lambda _v: self.update_preview())
        manager.changed.connect(lambda _r: self.refresh_columns())
        self.refresh_columns()
        self.add_column("generator.frequency")
        self.add_row()

    # ------------------------------------------------------------------ columns
    def available_columns(self) -> list[str]:
        """All columns the chosen profiles offer."""
        out = []
        for role in ("osa", "generator"):
            prof = self.manager.profiles.get(self.manager.roles[role].profile)
            if prof is None:
                continue
            for name in prof.actions:
                if name.startswith("set_") and name != "set_output":
                    out.append(f"{role}.{name[4:]}")
        manual = self.manager.profiles.get(self.manager.roles["manual"].profile)
        if manual is not None:
            out += [f"manual.{p['name']}" for p in manual.manual_parameters if p.get("name")]
        return out

    def refresh_columns(self) -> None:
        """Fill the 'add column' list and update the headers."""
        self.add_col.clear()
        for col in self.available_columns():
            if col not in self.columns:
                self.add_col.addItem(ColumnSpec(col, self.manager).title(), col)
        self._headers()

    def _headers(self) -> None:
        titles = list(FIXED) + [ColumnSpec(c, self.manager).title() for c in self.columns]
        self.table.setHorizontalHeaderLabels(titles)

    def _add_chosen_column(self) -> None:
        col = self.add_col.currentData()
        if col:
            self.add_column(str(col))

    def add_column(self, column: str) -> None:
        """Add a parameter column (``role.key``)."""
        if column in self.columns:
            return
        self.columns.append(column)
        self.table.insertColumn(self.table.columnCount())
        self.refresh_columns()
        self._changed()

    def remove_column(self) -> None:
        """Remove the column of the current cell (fixed columns stay)."""
        c = self.table.currentColumn()
        if c < len(FIXED):
            return
        del self.columns[c - len(FIXED)]
        self.table.removeColumn(c)
        self.refresh_columns()
        self._changed()

    # ------------------------------------------------------------------ rows
    def add_row(
        self, values: dict[str, Any] | None = None, delay: float = 0.0, note: str = ""
    ) -> None:
        """Append a row (values as cell texts or plan values)."""
        self.table.blockSignals(True)
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(f"{delay:g}" if delay else ""))
        self.table.setItem(r, 1, QTableWidgetItem(note))
        for i, col in enumerate(self.columns):
            v = (values or {}).get(col)
            text = v if isinstance(v, str) else ColumnSpec(col, self.manager).to_text(v)
            self.table.setItem(r, len(FIXED) + i, QTableWidgetItem(text))
        self.table.blockSignals(False)
        self._changed()

    def _row_texts(self, r: int) -> list[str]:
        out = []
        for c in range(self.table.columnCount()):
            item = self.table.item(r, c)
            out.append(item.text() if item is not None else "")
        return out

    def _set_row_texts(self, r: int, texts: list[str]) -> None:
        for c, t in enumerate(texts):
            self.table.setItem(r, c, QTableWidgetItem(t))

    def duplicate_row(self) -> None:
        """Insert a copy of the current row below it."""
        r = self.table.currentRow()
        if r < 0:
            return
        texts = self._row_texts(r)
        self.table.blockSignals(True)
        self.table.insertRow(r + 1)
        self._set_row_texts(r + 1, texts)
        self.table.blockSignals(False)
        self._changed()

    def move_row(self, delta: int) -> None:
        """Move the current row up (−1) or down (+1)."""
        r = self.table.currentRow()
        t = r + delta
        if r < 0 or not 0 <= t < self.table.rowCount():
            return
        a, b = self._row_texts(r), self._row_texts(t)
        self.table.blockSignals(True)
        self._set_row_texts(r, b)
        self._set_row_texts(t, a)
        self.table.blockSignals(False)
        self.table.setCurrentCell(t, self.table.currentColumn())
        self._changed()

    def delete_rows(self) -> None:
        """Delete the selected rows."""
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        if not rows and self.table.currentRow() >= 0:
            rows = [self.table.currentRow()]
        for r in rows:
            self.table.removeRow(r)
        self._changed()

    def fill_column(self, column: str, texts: list[str], combine: bool = False) -> None:
        """Write values into a column.

        Args:
            column: ``role.key``.
            texts: Cell texts.
            combine: Repeat all existing rows for every value (all combinations); otherwise
                the values are written from the first row on and rows are added as needed.
        """
        c = len(FIXED) + self.columns.index(column)
        self.table.blockSignals(True)
        if combine and self.table.rowCount():
            old = [self._row_texts(r) for r in range(self.table.rowCount())]
            self.table.setRowCount(0)
            for t in texts:
                for row in old:
                    r = self.table.rowCount()
                    self.table.insertRow(r)
                    new = list(row)
                    new[c] = t
                    self._set_row_texts(r, new)
        else:
            while self.table.rowCount() < len(texts):
                r = self.table.rowCount()
                self.table.insertRow(r)
                self._set_row_texts(r, [""] * self.table.columnCount())
            for r, t in enumerate(texts):
                self.table.setItem(r, c, QTableWidgetItem(t))
        self.table.blockSignals(False)
        self._changed()

    def fill_dialog(self) -> None:
        """Ask for values and fill a column."""
        if not self.columns:
            QMessageBox.information(self, "Fill column", "Add a column first.")
            return
        dlg = FillDialog([ColumnSpec(c, self.manager).title() for c in self.columns], self)
        cur = self.table.currentColumn() - len(FIXED)
        if 0 <= cur < len(self.columns):
            dlg.column.setCurrentIndex(cur)
        if not dlg.exec():
            return
        try:
            texts = dlg.result_values()
        except ValueError as exc:
            QMessageBox.warning(self, "Fill column", str(exc))
            return
        self.fill_column(self.columns[dlg.column.currentIndex()], texts, dlg.combine.isChecked())

    # ------------------------------------------------------------------ plan
    def rows(self) -> list[ParamRow]:
        """Table as plan rows.

        Raises:
            PlanError: With every invalid cell.
        """
        problems = []
        out = []
        specs = [ColumnSpec(c, self.manager) for c in self.columns]
        for r in range(self.table.rowCount()):
            texts = self._row_texts(r)
            delay_p = parse_number(texts[0])
            delay = delay_p.value or 0.0
            if texts[0].strip() and (delay_p.value is None or delay < 0):
                problems.append(f"row {r + 1}: delay '{texts[0]}' is not a valid number")
            values: dict[str, Any] = {}
            for i, spec in enumerate(specs):
                try:
                    values[spec.column] = spec.convert(texts[len(FIXED) + i])
                except ValueError as exc:
                    problems.append(f"row {r + 1}, {spec.title()}: {exc}")
            out.append(ParamRow(values, float(delay), texts[1].strip() or None))
        if problems:
            raise PlanError(problems)
        return out

    def plan(self, base: dict[str, dict[str, Any]]) -> ParameterScanPlan:
        """The plan for the table.

        Raises:
            PlanError: Invalid table.
        """
        p = ParameterScanPlan(list(self.columns), self.rows(), base, self.repeats.value())
        p.check()
        return p

    def _changed(self) -> None:
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            for c in range(len(FIXED), self.table.columnCount()):
                item = self.table.item(r, c)
                if item is None:
                    item = QTableWidgetItem("")
                    self.table.setItem(r, c, item)
                empty = not item.text().strip()
                item.setBackground(_EMPTY if empty else QBrush())
                manual = self.columns[c - len(FIXED)].startswith("manual.")
                item.setToolTip(
                    ("empty: ask whether it has changed" if manual else "empty: keep (not sent)")
                    if empty
                    else ""
                )
        self.table.blockSignals(False)
        self.update_preview()

    def update_preview(self) -> None:
        """Number of sweeps, estimated duration, problems."""
        try:
            p = self.plan({})
        except PlanError as exc:
            self.preview.setText(
                "<span style='color:#a00000'>" + "<br>".join(exc.problems[:6]) + "</span>"
            )
            return
        n = p.planned_steps
        manual = sum(1 for c in p.columns if c.startswith("manual.")) * len(p.rows)
        est = n * self.sweep_s + sum(r.delay_s for r in p.rows)
        text = f"{n} sweeps, about {format_duration(est)}"
        if manual:
            text += f" plus {manual} manual step(s)"
        self.preview.setText(text)

    def set_locked(self, locked: bool) -> None:
        """Lock the editor while a measurement runs."""
        self.table.setEnabled(not locked)
        for b in self.buttons:
            b.setEnabled(not locked)
        self.add_col.setEnabled(not locked)
        self.repeats.setEnabled(not locked)

    # ------------------------------------------------------------------ files / state
    def state(self) -> dict[str, Any]:
        """Table as cell texts (for ``measure.json`` and table files)."""
        return {
            "columns": list(self.columns),
            "rows": [self._row_texts(r) for r in range(self.table.rowCount())],
            "repeats": self.repeats.value(),
        }

    def restore(self, state: dict[str, Any]) -> None:
        """Restore :meth:`state`."""
        columns = [str(c) for c in state.get("columns") or [] if "." in str(c)]
        rows = state.get("rows") or []
        self.columns = []
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setColumnCount(len(FIXED))
        self.table.blockSignals(False)
        for c in columns:
            self.add_column(c)
        self.table.blockSignals(True)
        for texts in rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            texts = [str(t) for t in texts][: self.table.columnCount()]
            self._set_row_texts(r, texts + [""] * (self.table.columnCount() - len(texts)))
        self.table.blockSignals(False)
        if isinstance(state.get("repeats"), int):
            self.repeats.setValue(state["repeats"])
        self._changed()

    def save_file(self, path: Path) -> None:
        """Save the table as JSON."""
        path.write_text(json.dumps(self.state(), indent=2, ensure_ascii=False), encoding="utf-8")

    def load_file(self, path: Path) -> None:
        """Load a table saved with :meth:`save_file`.

        Raises:
            ValueError: Not a table file.
        """
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "columns" not in data:
            raise ValueError("not a parameter scan table")
        self.restore(data)

    def save_dialog(self) -> None:
        """Ask for a file name and save."""
        name, _ = QFileDialog.getSaveFileName(
            self, "Save table", "paramscan.json", "Table (*.json)"
        )
        if name:
            self.save_file(Path(name))

    def load_dialog(self) -> None:
        """Ask for a file and load it."""
        name, _ = QFileDialog.getOpenFileName(self, "Load table", "", "Table (*.json)")
        if not name:
            return
        try:
            self.load_file(Path(name))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Load table", f"The table cannot be loaded: {exc}")
