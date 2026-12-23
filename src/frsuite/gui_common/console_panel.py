"""SCPI console in the GUI (decision B12).

Choose a connected instrument, send commands or queries, see answers and errors, browse the
history with the arrow keys, insert actions from the profile and read the error queue if the
profile defines it. The work is done by :class:`frsuite.instruments.console.ScpiConsole`
(the same as ``frsuite console``) in a worker thread.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFont, QKeyEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.gui_common.instrument_manager import ROLES, InstrumentManager
from frsuite.gui_common.tooltips import set_tip
from frsuite.gui_common.worker import run_async
from frsuite.instruments.console import ScpiConsole

__all__ = ["ConsolePanel"]

ERROR_ACTIONS = ("read_error", "get_error", "error_query", "read_error_queue")


class ConsolePanel(QWidget):
    """Interactive console for the instruments of an :class:`InstrumentManager`."""

    def __init__(self, manager: InstrumentManager, parent: QWidget | None = None) -> None:
        """Create the panel."""
        super().__init__(parent)
        self.setObjectName("ConsolePanel")
        self.manager = manager
        self.history: list[str] = []
        self._hist_pos = 0
        self.busy = False

        self.target = QComboBox()
        self.action_box = QComboBox()
        set_tip(self.action_box, "console.action")
        self.error_btn = QPushButton("Read error queue")
        set_tip(self.target, "console.target")
        set_tip(self.error_btn, "console.error")
        top = QHBoxLayout()
        top.addWidget(QLabel("Instrument:"))
        top.addWidget(self.target, 1)
        top.addWidget(QLabel("Action:"))
        top.addWidget(self.action_box, 1)
        top.addWidget(self.error_btn)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.output.setFont(mono)
        self.input = QLineEdit()
        self.input.setFont(mono)
        self.input.setPlaceholderText("e.g. *IDN?   CNT 1550   !get_span   help")
        self.input.installEventFilter(self)
        send = QPushButton("Send")
        set_tip(self.input, "console.input")
        set_tip(send, "console.send")
        bottom = QHBoxLayout()
        bottom.addWidget(self.input, 1)
        bottom.addWidget(send)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(top)
        lay.addWidget(self.output, 1)
        lay.addLayout(bottom)

        send.clicked.connect(self.send)
        self.input.returnPressed.connect(self.send)
        self.target.currentIndexChanged.connect(self._fill_actions)
        self.action_box.activated.connect(self._insert_action)
        self.error_btn.clicked.connect(self._read_errors)
        manager.changed.connect(lambda _r: self.refresh_targets())
        self.refresh_targets()

    # ------------------------------------------------------------------ targets
    def refresh_targets(self) -> None:
        """Update the list of connected instruments."""
        current = self.target.currentData()
        self.target.blockSignals(True)
        self.target.clear()
        for role, inst in self.manager.connected().items():
            self.target.addItem(f"{ROLES[role]}: {inst.profile.label}", role)
        idx = self.target.findData(current)
        self.target.setCurrentIndex(max(idx, 0))
        self.target.blockSignals(False)
        if self.target.count() == 0:
            self.target.addItem("(no instrument connected - Tools → Instruments)", None)
        self._fill_actions()

    def select(self, role: str) -> None:
        """Select an instrument by role (e.g. from the "Test in console" button)."""
        idx = self.target.findData(role)
        if idx >= 0:
            self.target.setCurrentIndex(idx)

    def _console(self) -> ScpiConsole | None:
        role = self.target.currentData()
        inst = self.manager.connected().get(str(role)) if role else None
        if inst is None:
            return None
        return ScpiConsole(inst, self.manager.lab if inst.simulated else None)

    def _fill_actions(self) -> None:
        self.action_box.clear()
        con = self._console()
        if con is None:
            self.error_btn.setEnabled(False)
            return
        prof = con.instrument.profile
        for name in sorted(prof.actions):
            self.action_box.addItem(name, name)
        self.error_btn.setEnabled(any(prof.has(a) for a in ERROR_ACTIONS))

    def _insert_action(self, _index: int) -> None:
        name = self.action_box.currentData()
        if name:
            self.input.setText(f"!{name} ")
            self.input.setFocus()

    def _read_errors(self) -> None:
        con = self._console()
        if con is None:
            return
        for a in ERROR_ACTIONS:
            if con.instrument.profile.has(a):
                self.run(f"!{a}")
                return

    # ------------------------------------------------------------------ sending
    def send(self) -> None:
        """Execute the text in the input line."""
        text = self.input.text().strip()
        if not text:
            return
        self.history.append(text)
        self._hist_pos = len(self.history)
        self.input.clear()
        self.run(text)

    def run(self, text: str) -> None:
        """Execute one console line in a worker thread and show the result."""
        con = self._console()
        self.output.appendPlainText(f"> {text}")
        if con is None:
            self.output.appendPlainText("ERROR: no instrument connected")
            return
        self.busy = True

        def done(lines: object) -> None:
            self.busy = False
            for line in lines if isinstance(lines, list) else [str(lines)]:
                self.output.appendPlainText(str(line))

        def failed(exc: BaseException, _tb: str) -> None:
            self.busy = False
            self.output.appendPlainText(f"ERROR: {exc}")

        run_async(lambda: con.execute(text), done, failed, serial=True)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        """History with arrow up/down in the input line."""
        if obj is self.input and event.type() == QEvent.Type.KeyPress:
            assert isinstance(event, QKeyEvent)
            if event.key() == Qt.Key.Key_Up and self.history:
                self._hist_pos = max(0, self._hist_pos - 1)
                self.input.setText(self.history[self._hist_pos])
                return True
            if event.key() == Qt.Key.Key_Down and self.history:
                self._hist_pos = min(len(self.history), self._hist_pos + 1)
                self.input.setText(
                    self.history[self._hist_pos] if self._hist_pos < len(self.history) else ""
                )
                return True
        return super().eventFilter(obj, event)
