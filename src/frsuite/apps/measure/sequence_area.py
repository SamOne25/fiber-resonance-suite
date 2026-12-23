"""Sequence editor: put measurements, waiting times and settings into a list (BETA).

A measurement is added from the inputs of its own mode: choose the mode, fill in its panel as
usual and press *Add measurement*. The block keeps a copy of all inputs, so *Edit* can load them
back into the panels and *Replace* stores the changed inputs. The list itself is executed by
:class:`~frsuite.acquisition.sequence.SequenceRunner`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTime, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from frsuite.acquisition.plan import AdaptiveScanPlan, PlanError
from frsuite.acquisition.sequence import (
    Block,
    BlockStarted,
    MeasureBlock,
    Sequence,
    SequenceFinished,
    SequenceWaiting,
    SettingsBlock,
    WaitBlock,
    WaitUntilBlock,
)
from frsuite.apps.measure.control_bar import MODES, format_duration
from frsuite.gui_common.beta import beta_badge
from frsuite.gui_common.tooltips import set_tip

__all__ = ["SequenceArea", "WaitDialog", "describe_block"]

COLUMNS = ("Block", "Name / note", "×", "Details", "State")


def describe_block(block: Block, sweep_s: float = 1.5) -> tuple[str, str]:
    """Kind and details of a block for the table."""
    if isinstance(block, MeasureBlock):
        plan = block.plan
        kind = MODES.get(plan.kind, plan.kind)
        n = plan.planned_steps
        text = f"{n} sweeps, about {format_duration(plan.estimate_s(sweep_s))}"
        if isinstance(plan, AdaptiveScanPlan):
            kind += " (adaptive)"
            text += " + fine pass"
        start, stop = getattr(plan, "start_hz", None), getattr(plan, "stop_hz", None)
        if start is not None and stop is not None:
            text = f"{start:.9g} … {stop:.9g} Hz, {text}"
        return kind, text
    if isinstance(block, SettingsBlock):
        parts = []
        for role, values in block.settings.items():
            for key, value in values.items():
                shown = f"{value[0]} {value[1]}" if isinstance(value, tuple | list) else value
                if key == "output":
                    shown = "ON" if value else "OFF"
                parts.append(f"{role}.{key} = {shown}")
        return "Settings", ", ".join(parts)
    if isinstance(block, WaitBlock):
        return "Wait", format_duration(block.seconds)
    return "Wait until", f"{block.hour:02d}:{block.minute:02d}"


class WaitDialog(QDialog):
    """Duration or time of day of a waiting block."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Create the dialog."""
        super().__init__(parent)
        self.setWindowTitle("Waiting time")
        self.kind = QComboBox()
        self.kind.addItems(["Duration", "Until a time of day"])
        self.minutes = QDoubleSpinBox()
        self.minutes.setRange(0.0, 10080.0)
        self.minutes.setDecimals(2)
        self.minutes.setValue(10.0)
        self.minutes.setSuffix(" min")
        self.time = QTimeEdit(QTime(22, 0))
        self.time.setDisplayFormat("HH:mm")
        form = QFormLayout()
        form.addRow("Wait:", self.kind)
        form.addRow("Duration:", self.minutes)
        form.addRow("Time of day:", self.time)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self._kind_changed()

    def _kind_changed(self) -> None:
        self.minutes.setEnabled(self.kind.currentIndex() == 0)
        self.time.setEnabled(self.kind.currentIndex() == 1)

    def block(self) -> Block:
        """The entered block."""
        if self.kind.currentIndex() == 0:
            return WaitBlock(self.minutes.value() * 60.0)
        t = self.time.time()
        return WaitUntilBlock(t.hour(), t.minute())


class SequenceArea(QWidget):
    """Editor and progress view of a sequence.

    Args:
        make_block: ``mode`` → measurement block from the current inputs (raises
            :class:`PlanError`).
        load_block: Loads the inputs of a block back into the panels.
        make_settings: Current OSA/generator fields as plan settings (raises ``ValueError``).
    """

    message = Signal(str, str)

    def __init__(
        self,
        make_block: Callable[[str], MeasureBlock],
        load_block: Callable[[MeasureBlock], None],
        make_settings: Callable[[], dict[str, dict[str, Any]]],
        parent: QWidget | None = None,
    ) -> None:
        """Create the area."""
        super().__init__(parent)
        self._make_block = make_block
        self._load_block = load_block
        self._make_settings = make_settings
        self.blocks: list[Block] = []
        self.sweep_s = 1.5
        self._filling = False
        self._locked = False
        self._running_row: int | None = None

        self.name = QLineEdit()
        self.name.setPlaceholderText("Name of the sequence (stored as keyword)")
        set_tip(self.name, "seq.name")
        self.rounds = QSpinBox()
        self.rounds.setRange(1, 10000)
        set_tip(self.rounds, "seq.rounds")
        self.unattended = QCheckBox("Unattended (never ask, retry and skip)")
        set_tip(self.unattended, "seq.unattended")
        top = QGridLayout()
        top.addWidget(beta_badge("sequence"), 0, 0)
        top.addWidget(self.name, 0, 1)
        top.addWidget(QLabel("Rounds:"), 0, 2)
        top.addWidget(self.rounds, 0, 3)
        top.addWidget(self.unattended, 1, 1, 1, 3)

        self.source = QComboBox()
        for kind, label in MODES.items():
            if kind not in ("live", "sequence"):
                self.source.addItem(label, kind)
        set_tip(self.source, "seq.source")
        self.add_btn = QPushButton("Add measurement")
        set_tip(self.add_btn, "seq.add")
        self.wait_btn = QPushButton("Add wait ...")
        set_tip(self.wait_btn, "seq.wait")
        self.settings_btn = QPushButton("Add settings")
        set_tip(self.settings_btn, "seq.settings")
        self.output_box = QComboBox()
        self.output_box.addItems(["Add generator output ...", "Output ON", "Output OFF"])
        set_tip(self.output_box, "seq.output")
        add = QGridLayout()
        add.addWidget(self.source, 0, 0)
        add.addWidget(self.add_btn, 0, 1)
        add.addWidget(self.wait_btn, 0, 2)
        add.addWidget(self.settings_btn, 1, 1)
        add.addWidget(self.output_box, 1, 2)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        set_tip(self.table, "seq.table")

        self.up_btn = QPushButton("▲")
        self.down_btn = QPushButton("▼")
        self.copy_btn = QPushButton("Duplicate")
        self.delete_btn = QPushButton("Delete")
        self.edit_btn = QPushButton("Edit")
        self.replace_btn = QPushButton("Replace")
        for b in (self.up_btn, self.down_btn):
            b.setFixedWidth(34)
        set_tip(self.up_btn, "seq.up")
        set_tip(self.down_btn, "seq.down")
        set_tip(self.copy_btn, "seq.duplicate")
        set_tip(self.delete_btn, "seq.delete")
        set_tip(self.edit_btn, "seq.edit")
        set_tip(self.replace_btn, "seq.replace")
        edit = QHBoxLayout()
        for b in (
            self.up_btn,
            self.down_btn,
            self.edit_btn,
            self.replace_btn,
            self.copy_btn,
            self.delete_btn,
        ):
            edit.addWidget(b)
        edit.addStretch(1)

        self.from_selected = QCheckBox("Start at the selected block")
        set_tip(self.from_selected, "seq.from_selected")
        self.load_btn = QPushButton("Load ...")
        self.save_btn = QPushButton("Save ...")
        set_tip(self.load_btn, "seq.load")
        set_tip(self.save_btn, "seq.save")
        files = QHBoxLayout()
        files.addWidget(self.from_selected)
        files.addStretch(1)
        files.addWidget(self.load_btn)
        files.addWidget(self.save_btn)

        self.preview = QLabel("")
        self.preview.setWordWrap(True)
        self.progress = QLabel("")
        self.progress.setWordWrap(True)
        self.progress.setStyleSheet("font-weight: bold;")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(top)
        lay.addLayout(add)
        lay.addWidget(self.table, 1)
        lay.addLayout(edit)
        lay.addLayout(files)
        lay.addWidget(self.preview)
        lay.addWidget(self.progress)

        self.add_btn.clicked.connect(self.add_measurement)
        self.wait_btn.clicked.connect(self._ask_wait)
        self.settings_btn.clicked.connect(self.add_settings)
        self.output_box.activated.connect(self._output_chosen)
        self.up_btn.clicked.connect(lambda: self.move(-1))
        self.down_btn.clicked.connect(lambda: self.move(+1))
        self.copy_btn.clicked.connect(self.duplicate)
        self.delete_btn.clicked.connect(self.delete)
        self.edit_btn.clicked.connect(self.edit)
        self.replace_btn.clicked.connect(self.replace)
        self.load_btn.clicked.connect(self._ask_load)
        self.save_btn.clicked.connect(self._ask_save)
        self.table.itemChanged.connect(self._item_changed)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.rounds.valueChanged.connect(self.update_preview)
        self.unattended.toggled.connect(self.update_preview)
        self.refresh()

    # ------------------------------------------------------------------ data
    def sequence(self) -> Sequence:
        """The entered sequence (a copy, so later edits do not change a running one).

        Raises:
            PlanError: Invalid sequence.
        """
        seq = self._current()
        seq.check()
        return Sequence.from_dict(json.loads(json.dumps(seq.to_dict())))

    def _current(self) -> Sequence:
        return Sequence(
            self.name.text().strip(),
            list(self.blocks),
            self.rounds.value(),
            self.unattended.isChecked(),
        )

    def set_sequence(self, seq: Sequence) -> None:
        """Show a sequence."""
        self.name.setText(seq.name)
        self.rounds.setValue(seq.rounds)
        self.unattended.setChecked(seq.unattended)
        self.blocks = list(seq.blocks)
        self.refresh()

    def first_block(self) -> int:
        """Block to start with."""
        row = self.selected()
        return row if self.from_selected.isChecked() and row is not None else 0

    def state(self) -> dict[str, Any]:
        """Inputs for ``measure.json``."""
        return self._current().to_dict()

    def restore(self, state: dict[str, Any]) -> None:
        """Restore :meth:`state`."""
        self.set_sequence(Sequence.from_dict(state))

    # ------------------------------------------------------------------ editing
    def selected(self) -> int | None:
        """Selected row."""
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def _insert(self, block: Block) -> None:
        row = self.selected()
        pos = len(self.blocks) if row is None else row + 1
        self.blocks.insert(pos, block)
        self.refresh(pos)

    def add_measurement(self) -> bool:
        """Add the measurement described by the inputs of the chosen mode."""
        kind = str(self.source.currentData())
        try:
            block = self._make_block(kind)
        except PlanError as exc:
            self.message.emit("error", f"{MODES[kind]}: " + "; ".join(exc.problems))
            return False
        problems = block.problems()
        if problems:
            self.message.emit("error", f"{MODES[kind]}: " + "; ".join(problems))
            return False
        self._insert(block)
        return True

    def add_wait(self, block: Block) -> None:
        """Add a waiting block."""
        self._insert(block)

    def add_settings(self) -> bool:
        """Add a block that sends the filled OSA and generator fields."""
        try:
            settings = self._make_settings()
        except ValueError as exc:
            self.message.emit("error", str(exc))
            return False
        if not settings:
            self.message.emit(
                "info", "Fill at least one field under Measurement settings (empty = keep)."
            )
            return False
        self._insert(SettingsBlock(settings))
        return True

    def add_output(self, on: bool) -> None:
        """Add a block that switches the generator output."""
        self._insert(SettingsBlock({"generator": {"output": on}}))

    def _output_chosen(self, index: int) -> None:
        if index > 0:
            self.add_output(index == 1)
        self.output_box.setCurrentIndex(0)

    def _ask_wait(self) -> None:
        dlg = WaitDialog(self)
        if dlg.exec():
            self.add_wait(dlg.block())

    def move(self, step: int) -> None:  # type: ignore[override]
        """Move the selected block up or down."""
        row = self.selected()
        if row is None or not 0 <= row + step < len(self.blocks):
            return
        self.blocks.insert(row + step, self.blocks.pop(row))
        self.refresh(row + step)

    def duplicate(self) -> None:
        """Copy the selected block below itself."""
        row = self.selected()
        if row is not None:
            one = Sequence(blocks=[self.blocks[row]])
            self._insert(Sequence.from_dict(json.loads(json.dumps(one.to_dict()))).blocks[0])

    def delete(self) -> None:
        """Remove the selected block."""
        row = self.selected()
        if row is not None:
            del self.blocks[row]
            self.refresh(min(row, len(self.blocks) - 1))

    def edit(self) -> None:
        """Load the inputs of the selected measurement into the panels."""
        row = self.selected()
        block = self.blocks[row] if row is not None else None
        if not isinstance(block, MeasureBlock):
            return
        self.source.setCurrentIndex(max(0, self.source.findData(block.plan.kind)))
        self._load_block(block)
        self.message.emit(
            "info", "The inputs are loaded into the panels. Change them, then press Replace."
        )

    def replace(self) -> bool:
        """Replace the plan of the selected measurement by the current inputs."""
        row = self.selected()
        old = self.blocks[row] if row is not None else None
        if row is None or not isinstance(old, MeasureBlock):
            return False
        kind = old.plan.kind
        try:
            new = self._make_block(kind)
        except PlanError as exc:
            self.message.emit("error", f"{MODES[kind]}: " + "; ".join(exc.problems))
            return False
        new.label, new.repeats = old.label, old.repeats
        self.blocks[row] = new
        self.refresh(row)
        return True

    # ------------------------------------------------------------------ files
    def load_file(self, path: Path) -> bool:
        """Read a sequence file."""
        try:
            seq = Sequence.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError) as exc:
            self.message.emit("error", f"The sequence cannot be loaded: {exc}")
            return False
        self.set_sequence(seq)
        return True

    def save_file(self, path: Path) -> bool:
        """Write a sequence file."""
        try:
            path.write_text(json.dumps(self.state(), indent=2), encoding="utf-8")
        except OSError as exc:
            self.message.emit("error", f"The sequence cannot be saved: {exc}")
            return False
        return True

    def _ask_load(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Load sequence", "", "Sequence (*.json)")
        if name:
            self.load_file(Path(name))

    def _ask_save(self) -> None:
        name, _ = QFileDialog.getSaveFileName(
            self, "Save sequence", "sequence.json", "Sequence (*.json)"
        )
        if name:
            self.save_file(Path(name))

    # ------------------------------------------------------------------ view
    def refresh(self, select: int | None = None) -> None:
        """Fill the table."""
        self._filling = True
        self.table.setRowCount(len(self.blocks))
        for r, block in enumerate(self.blocks):
            kind, details = describe_block(block, self.sweep_s)
            repeats = str(block.repeats) if isinstance(block, MeasureBlock) else ""
            for c, text in enumerate((kind, block.label, repeats, details, "")):
                item = QTableWidgetItem(text)
                if not (c == 1 or (c == 2 and repeats)):
                    item.setFlags(item.flags() & ~item.flags().ItemIsEditable)
                self.table.setItem(r, c, item)
        self._filling = False
        if select is not None and 0 <= select < len(self.blocks):
            self.table.selectRow(select)
        else:
            self.table.clearSelection()
        self._update_buttons()
        self.update_preview()

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling or item.row() >= len(self.blocks):
            return
        block = self.blocks[item.row()]
        if item.column() == 1:
            block.label = item.text().strip()
        elif item.column() == 2 and isinstance(block, MeasureBlock):
            try:
                block.repeats = max(1, int(item.text()))
            except ValueError:
                self.message.emit("warning", "The number of repetitions must be a whole number.")
            self._filling = True
            item.setText(str(block.repeats))
            self._filling = False
        self.update_preview()

    def _update_buttons(self) -> None:
        row = self.selected()
        on = row is not None and not self._locked
        measure = row is not None and isinstance(self.blocks[row], MeasureBlock)
        for b in (self.up_btn, self.down_btn, self.copy_btn, self.delete_btn):
            b.setEnabled(on)
        for b in (self.edit_btn, self.replace_btn):
            b.setEnabled(on and measure)

    def update_preview(self) -> None:
        """Problems, or number of files and estimated duration."""
        seq = self._current()
        if not seq.blocks:
            self.preview.setText(
                "Choose a mode, fill in its panel and press Add measurement. The blocks run "
                "from top to bottom."
            )
            return
        problems = seq.validate()
        if problems:
            self.preview.setText(f"<span style='color:#a00000'>{'; '.join(problems)}</span>")
            return
        files = seq.rounds * sum(b.repeats for b in seq.blocks if isinstance(b, MeasureBlock))
        text = f"{files} file(s), about {format_duration(seq.estimate_s(self.sweep_s))}"
        if any(isinstance(getattr(b, "plan", None), AdaptiveScanPlan) for b in seq.blocks):
            text += " plus the fine passes of the adaptive scans"
        self.preview.setText(text)

    def set_locked(self, locked: bool) -> None:
        """Lock the editor while a measurement runs."""
        self._locked = locked
        for w in (
            self.name,
            self.rounds,
            self.unattended,
            self.source,
            self.add_btn,
            self.wait_btn,
            self.settings_btn,
            self.output_box,
            self.from_selected,
            self.load_btn,
            self.save_btn,
        ):
            w.setEnabled(not locked)
        triggers = QAbstractItemView.EditTrigger
        self.table.setEditTriggers(
            triggers.NoEditTriggers
            if locked
            else triggers.DoubleClicked | triggers.EditKeyPressed | triggers.AnyKeyPressed
        )
        self._update_buttons()

    def _set_state(self, row: int, text: str) -> None:
        item = self.table.item(row, 4)
        if item is not None:
            self._filling = True
            item.setText(text)
            self._filling = False

    def reset(self) -> None:
        """Clear the state column before a start."""
        for r in range(self.table.rowCount()):
            self._set_state(r, "")
        self.progress.setText("")
        self._running_row = None

    def on_block(self, ev: BlockStarted) -> None:
        """A block begins."""
        if self._running_row is not None and self._running_row != ev.index:
            self._set_state(self._running_row, "done")
        self._running_row = ev.index
        self._set_state(ev.index, "running")
        repeats = ev.block.repeats if isinstance(ev.block, MeasureBlock) else 1
        text = f"Round {ev.round + 1}/{ev.rounds}, block {ev.index + 1}/{len(self.blocks)}"
        if repeats > 1:
            text += f", repetition {ev.repeat + 1}/{repeats}"
        self.progress.setText(f"{text}: {describe_block(ev.block, self.sweep_s)[0]}")

    def on_waiting(self, ev: SequenceWaiting) -> None:
        """Remaining time of a waiting block."""
        self._set_state(ev.index, f"{format_duration(ev.remaining_s)} left")

    def on_finished(self, ev: SequenceFinished) -> None:
        """The sequence ended."""
        if self._running_row is not None:
            self._set_state(self._running_row, "done" if ev.state.value == "complete" else "ended")
        text = f"Sequence {ev.state.value}: {len(ev.files)} file(s), {ev.sweeps} sweeps"
        if ev.failed_blocks:
            text += f", {ev.failed_blocks} failed measurement(s)"
        if ev.reason:
            text += f" ({ev.reason})"
        self.progress.setText(text)
