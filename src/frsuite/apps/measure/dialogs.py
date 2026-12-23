"""Dialogs for the questions of a running measurement (answered in the GUI thread).

* manual parameters (decision C3): "Please set …" and "Has … changed?",
* failed instrument command (decision B11): retry, skip, skip always, test in the SCPI
  console, abort and save,
* "continue after this round?" (hop), "save what was measured?" (safety prompt, cannot be
  disabled),
* note dialog before saving (decision D6, can be disabled).
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from frsuite.acquisition.events import ErrorDecision, StepFailure
from frsuite.core.settings import Settings
from frsuite.gui_common.tooltips import set_tip

__all__ = ["MeasureAsker", "NotesDialog", "parse_tags"]


def parse_tags(text: str) -> list[str]:
    """Split ``"a, b; c"`` into unique tags (order kept)."""
    out: list[str] = []
    for part in text.replace(";", ",").split(","):
        tag = part.strip()
        if tag and tag not in out:
            out.append(tag)
    return out


class NotesDialog(QDialog):
    """Notes and keywords of a measurement before it is saved (decision D6).

    Notes can be changed later without touching the measured data (annotations).
    """

    def __init__(
        self,
        notes: str,
        tags: list[str],
        sweeps: int,
        parent: QWidget | None = None,
    ) -> None:
        """Create the dialog."""
        super().__init__(parent)
        self.setWindowTitle("Notes for this measurement")
        self.notes = QPlainTextEdit(notes)
        self.notes.setPlaceholderText("What was measured, what was special (optional)")
        self.tags = QLineEdit(", ".join(tags))
        self.tags.setPlaceholderText("Keywords, separated by commas (optional)")
        self.dont_ask = QCheckBox("Don't ask before saving")
        set_tip(self.dont_ask, "notes.dont_ask")
        form = QFormLayout()
        form.addRow("Notes:", self.notes)
        form.addRow("Keywords:", self.tags)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Save without notes")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"{sweeps} sweep(s) will be saved."))
        lay.addLayout(form)
        lay.addWidget(self.dont_ask)
        lay.addWidget(buttons)
        self.resize(480, 300)

    def values(self) -> tuple[str, list[str]]:
        """Entered notes and keywords."""
        return self.notes.toPlainText().strip(), parse_tags(self.tags.text())


class MeasureAsker:
    """Shows the dialogs; used by :class:`~frsuite.gui_common.engine_bridge.GuiInteraction`.

    Args:
        parent: Parent widget of the dialogs.
        settings: Program settings (note dialog on/off).
        open_console: Callback ``(instrument label, command)`` that shows the SCPI console
            prefilled with the failed command.
    """

    def __init__(
        self,
        parent: QWidget | None,
        settings: Settings,
        open_console: Callable[[str, str], None] | None = None,
    ) -> None:
        """Create the asker."""
        self.parent = parent
        self.settings = settings
        self.open_console = open_console

    def set_manual(self, key: str, label: str, value: float, unit: str) -> bool:
        """'Please set …'; Cancel aborts the measurement."""
        answer = QMessageBox.question(
            self.parent,
            "Manual setting",
            f"Please set <b>{label}</b> to <b>{value:g} {unit}</b>.<br>Press OK when done.",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Abort,
            QMessageBox.StandardButton.Ok,
        )
        return answer == QMessageBox.StandardButton.Ok

    def ask_manual_changed(
        self, key: str, label: str, previous: float | None, unit: str
    ) -> float | None:
        """'Has … changed?' → new value or ``None`` (keep previous)."""
        prev = "unknown" if previous is None else f"{previous:g} {unit}"
        box = QMessageBox(self.parent)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Manual setting")
        box.setText(f"Has the <b>{label}</b> changed?<br>Previous value: {prev}")
        yes = box.addButton("Yes, enter the new value", QMessageBox.ButtonRole.YesRole)
        box.addButton("Keep previous", QMessageBox.ButtonRole.NoRole)
        box.exec()
        if box.clickedButton() is not yes:
            return None
        value, ok = QInputDialog.getDouble(
            self.parent,
            "Manual setting",
            f"New value of {label} [{unit}]:",
            previous if previous is not None else 0.0,
            -1e12,
            1e12,
            4,
        )
        return float(value) if ok else None

    def on_error(self, failure: StepFailure) -> ErrorDecision:
        """Decision B11: the measurement is paused until the user decides."""
        while True:
            box = QMessageBox(self.parent)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Instrument command failed - measurement paused")
            cmd = failure.command or failure.action or "-"
            box.setText(
                f"<b>{failure.instrument}</b> - step {failure.step_index + 1}"
                f"{f' ({failure.step_label})' if failure.step_label else ''}<br>"
                f"Command: <code>{cmd}</code><br>Error: {failure.message}"
                + (f"<br>Attempt {failure.attempt}" if failure.attempt > 1 else "")
            )
            skip_all = QCheckBox("Don't ask again for this measurement (skip all failing steps)")
            set_tip(skip_all, "error.skip_all")
            box.setCheckBox(skip_all)
            retry = box.addButton("Retry", QMessageBox.ButtonRole.AcceptRole)
            skip = box.addButton("Skip and continue", QMessageBox.ButtonRole.ActionRole)
            console = box.addButton("Test in SCPI console", QMessageBox.ButtonRole.HelpRole)
            box.addButton("Abort and save", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(retry)
            box.exec()
            clicked = box.clickedButton()
            if clicked is console:
                if self.open_console is not None:
                    self.open_console(failure.instrument, failure.command or "")
                QMessageBox.information(
                    self.parent,
                    "Measurement paused",
                    "The measurement stays paused while you test in the SCPI console. "
                    "Press OK to decide how to continue.",
                )
                continue
            if clicked is retry:
                return ErrorDecision.RETRY
            if clicked is skip:
                return ErrorDecision.SKIP_ALWAYS if skip_all.isChecked() else ErrorDecision.SKIP
            return ErrorDecision.ABORT

    def continue_after_round(self, round_index: int) -> bool:
        """Hop with 'ask after every round'."""
        answer = QMessageBox.question(
            self.parent,
            "Frequency hop",
            f"Round {round_index + 1} is finished. Continue with the next round?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return answer == QMessageBox.StandardButton.Yes

    def save_on_stop(self, sweeps: int) -> bool:
        """Safety prompt after a stop (cannot be disabled)."""
        answer = QMessageBox.question(
            self.parent,
            "Measurement stopped",
            f"Save the {sweeps} sweep(s) measured so far?<br>The file is marked as <i>aborted</i>.",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard,
            QMessageBox.StandardButton.Save,
        )
        return answer != QMessageBox.StandardButton.Discard

    def edit_notes(self, notes: str, tags: list[str], sweeps: int) -> tuple[str, list[str]] | None:
        """Note dialog before saving (if enabled in the settings)."""
        if not bool(self.settings.get("general.note_before_save")):
            return None
        dlg = NotesDialog(notes, tags, sweeps, self.parent)
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        if dlg.dont_ask.isChecked():
            self.settings.set("general.note_before_save", False)
            self.settings.save()
        return dlg.values() if accepted else None
