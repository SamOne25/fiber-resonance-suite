"""Edit the notes of a measurement afterwards (decision D6).

Note, keywords, a note per sweep and dated comments. Saved in ``<name>.notes.json`` next to
the measurement (:mod:`frsuite.io.notes`); the measured data are not touched.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from frsuite.io import MeasurementFile, open_measurement
from frsuite.io.notes import NotesEdit, notes_path

__all__ = ["EditNotesDialog", "parse_tags"]


def parse_tags(text: str) -> list[str]:
    """Split ``"a, b; c"`` into unique keywords (order kept)."""
    out: list[str] = []
    for part in text.replace(";", ",").split(","):
        tag = part.strip()
        if tag and tag not in out:
            out.append(tag)
    return out


class EditNotesDialog(QDialog):
    """Dialog for the notes of one measurement file."""

    def __init__(self, mf: MeasurementFile, parent: QWidget | None = None) -> None:
        """Create the dialog with the current notes of ``mf``."""
        super().__init__(parent)
        self.mf = mf
        self.setWindowTitle(f"Notes - {mf.name}")
        self.edit = mf.notes_edit or NotesEdit()
        meta = mf.meta
        self.notes = QPlainTextEdit(meta.notes)
        self.tags = QLineEdit(", ".join(meta.tags))
        self.tags.setPlaceholderText("Keywords, separated by commas")
        self.sweeps = QTableWidget(mf.n_sweeps, 2)
        self.sweeps.setHorizontalHeaderLabels(["Sweep", "Note"])
        self.sweeps.verticalHeader().setVisible(False)
        for i in range(mf.n_sweeps):
            rec = meta.sweeps[i] if i < len(meta.sweeps) else None
            label = f"#{i + 1}" + (f" ({rec.label})" if rec is not None and rec.label else "")
            item = QTableWidgetItem(label)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.sweeps.setItem(i, 0, item)
            self.sweeps.setItem(i, 1, QTableWidgetItem((rec.note if rec else None) or ""))
        self.sweeps.resizeColumnToContents(0)
        self.sweeps.horizontalHeader().setStretchLastSection(True)
        self._original_sweep_notes = [self._sweep_note(i) for i in range(mf.n_sweeps)]
        self.comments = QListWidget()
        for a in meta.annotations:
            self.comments.addItem(f"{a.get('at', '')[:16].replace('T', ' ')}  {a.get('text', '')}")
        self.new_comment = QLineEdit()
        self.new_comment.setPlaceholderText("New comment (saved with date and time)")
        add = QPushButton("Add")
        add.clicked.connect(self._add_comment)
        self._added: list[dict[str, str]] = []
        row = QHBoxLayout()
        row.addWidget(self.new_comment, 1)
        row.addWidget(add)
        form = QFormLayout()
        form.addRow("Notes:", self.notes)
        form.addRow("Keywords:", self.tags)
        form.addRow("Sweep notes:", self.sweeps)
        form.addRow("Comments:", self.comments)
        form.addRow("", row)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        info = QLabel(
            f"Saved in {notes_path(mf.path).name} next to the measurement; "
            "the measured data are not changed."
        )
        info.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(info)
        lay.addWidget(buttons)
        self.resize(620, 560)

    def _sweep_note(self, i: int) -> str:
        item = self.sweeps.item(i, 1)
        return item.text().strip() if item is not None else ""

    def _add_comment(self) -> None:
        text = self.new_comment.text().strip()
        if not text:
            return
        at = datetime.now().isoformat(timespec="seconds")
        self._added.append({"at": at, "text": text})
        self.comments.addItem(f"{at[:16].replace('T', ' ')}  {text}")
        self.new_comment.clear()

    def result_edit(self) -> NotesEdit:
        """The notes as they will be saved."""
        self._add_comment()
        e = NotesEdit(
            notes=self.notes.toPlainText().strip(),
            tags=parse_tags(self.tags.text()),
            sweep_notes=dict(self.edit.sweep_notes),
            annotations=[*self.edit.annotations, *self._added],
        )
        for i in range(self.mf.n_sweeps):
            text = self._sweep_note(i)
            if text != self._original_sweep_notes[i] or i in e.sweep_notes:
                e.sweep_notes[i] = text
        return e


def reopen(mf: MeasurementFile) -> MeasurementFile:
    """Open the file again (metadata with the saved notes)."""
    return open_measurement(mf.path)
