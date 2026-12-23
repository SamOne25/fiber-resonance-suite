"""Notification bar shown above the main area (decision B11: messages outside a measurement).

Messages do not block the work. Each one has a level, a text, optionally an action button
(e.g. "Test in console") and a close button. Several messages stack; identical messages are
not repeated.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

__all__ = ["NotificationBar"]

_STYLE = {
    "info": ("#e8f1fb", "#1d4f91", "i"),
    "success": ("#e7f6ea", "#1e6b30", "✓"),
    "warning": ("#fff4df", "#8a5a00", "!"),
    "error": ("#fde8e8", "#a00000", "✖"),
}


class _Message(QFrame):
    closed = Signal()

    def __init__(
        self,
        level: str,
        text: str,
        action: tuple[str, Callable[[], None]] | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        bg, fg, sym = _STYLE.get(level, _STYLE["info"])
        self.level = level
        self.text = text
        self.setObjectName("notification")
        self.setStyleSheet(
            f"QFrame#notification {{ background: {bg}; border: 1px solid {fg}; "
            f"border-radius: 4px; }} QLabel {{ color: {fg}; }}"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 4, 4, 4)
        icon = QLabel(sym)
        icon.setStyleSheet("font-weight: bold;")
        label = QLabel(text)
        label.setWordWrap(True)
        lay.addWidget(icon)
        lay.addWidget(label, 1)
        if action is not None:
            btn = QPushButton(action[0])
            btn.clicked.connect(action[1])
            lay.addWidget(btn)
        close = QPushButton("✕")
        close.setFlat(True)
        close.setToolTip("Close this message")
        close.setFixedWidth(28)
        close.clicked.connect(self._close)
        lay.addWidget(close)

    def _close(self) -> None:
        self.closed.emit()
        self.deleteLater()


class NotificationBar(QWidget):
    """Stack of non-blocking messages."""

    MAX = 5

    def __init__(self, parent: QWidget | None = None) -> None:
        """Create an empty bar (hidden while there is no message)."""
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(4, 2, 4, 2)
        self._layout.setSpacing(2)
        self._messages: list[_Message] = []
        self.setVisible(False)

    def notify(
        self,
        text: str,
        level: str = "info",
        action: tuple[str, Callable[[], None]] | None = None,
    ) -> None:
        """Show a message.

        Args:
            text: Message text.
            level: ``info``, ``success``, ``warning`` or ``error``.
            action: Optional (button text, callback).
        """
        if any(m.text == text and m.level == level for m in self._messages):
            return
        msg = _Message(level, text, action, self)
        msg.closed.connect(lambda m=msg: self._remove(m))
        self._messages.append(msg)
        self._layout.addWidget(msg)
        while len(self._messages) > self.MAX:
            old = self._messages.pop(0)
            old.deleteLater()
        self.setVisible(True)

    def messages(self) -> list[tuple[str, str]]:
        """Current messages as (level, text)."""
        return [(m.level, m.text) for m in self._messages]

    def clear(self) -> None:
        """Remove all messages."""
        for m in self._messages:
            m.deleteLater()
        self._messages.clear()
        self.setVisible(False)

    def _remove(self, msg: _Message) -> None:
        if msg in self._messages:
            self._messages.remove(msg)
        self.setVisible(bool(self._messages))
