"""Start dialog: measurement, analysis or both, normally or in demo mode.

Shown when ``frsuite`` is started without an application and the setting "At start" is
"Ask". Each button corresponds to a start parameter (``frsuite measure``, ``frsuite
analyze``, ``frsuite``; ``--demo``), which the dialog shows so the same start can be typed
directly. The legacy mode is not offered here; it is only started with ``--legacy`` and then
stays on whatever is chosen in the dialog.
"""

from __future__ import annotations

import contextlib

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.core.settings import Settings
from frsuite.gui_common.tooltips import set_tip

__all__ = ["CHOICES", "StartDialog", "command_line"]

CHOICES = (
    ("measure", "Measure", "Instruments, live view and measurements"),
    ("analyze", "Analyse", "Open and evaluate measurement files"),
    ("suite", "Both", "Measurement and analysis in one window"),
)


def command_line(app: str, demo: bool, legacy: bool) -> str:
    """The start parameters for a choice, e.g. ``frsuite analyze --legacy``."""
    parts = ["frsuite", app]
    if demo:
        parts.append("--demo")
    if legacy:
        parts.append("--legacy")
    return " ".join(parts)


class StartDialog(QDialog):
    """Choose what to start.

    Attributes:
        choice: ``(app, demo, legacy)`` after a button was pressed, else ``None``.
    """

    def __init__(
        self,
        settings: Settings,
        demo: bool = False,
        legacy: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        """Create the dialog (``demo`` is preset, ``legacy`` kept from the command line)."""
        super().__init__(parent)
        self.settings = settings
        self.choice: tuple[str, bool, bool] | None = None
        self.setWindowTitle("Fiber Resonance Suite - start")
        title = QLabel("<h2>What would you like to do?</h2>")
        self.demo = QCheckBox("Demo mode (simulated instruments, no hardware)")
        self.demo.setChecked(demo)
        self.legacy = legacy
        self.remember = QCheckBox("Don't ask again (Settings → At start)")
        set_tip(self.demo, "start.demo")
        set_tip(self.remember, "start.remember")
        self.buttons: dict[str, QPushButton] = {}
        row = QHBoxLayout()
        for key, label, text in CHOICES:
            b = QPushButton(f"{label}\n\n{text}")
            b.setMinimumSize(190, 90)
            b.setStyleSheet("font-size: 11pt;")
            set_tip(b, f"start.{key}")
            b.clicked.connect(lambda _=False, k=key: self.choose(k))
            self.buttons[key] = b
            row.addWidget(b)
        self.buttons["suite"].setDefault(True)
        self.cmd = QLabel("")
        self.cmd.setStyleSheet("color: gray;")
        self.cmd.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay = QVBoxLayout(self)
        lay.addWidget(title)
        lay.addLayout(row)
        lay.addWidget(self.demo)
        lay.addWidget(self.remember)
        lay.addWidget(self.cmd)
        self.demo.toggled.connect(lambda _on: self._update_cmd())
        self._update_cmd()

    def _update_cmd(self) -> None:
        d, lg = self.demo.isChecked(), self.legacy
        self.cmd.setText(
            "Same as: " + " · ".join(f"<code>{command_line(k, d, lg)}</code>" for k, *_ in CHOICES)
        )

    def choose(self, app: str) -> None:
        """Accept with an application (and save it if "Don't ask again" is ticked)."""
        self.choice = (app, self.demo.isChecked(), self.legacy)
        if self.remember.isChecked():
            self.settings.set("general.start_choice", app)
            with contextlib.suppress(OSError):
                self.settings.save()
        self.accept()
