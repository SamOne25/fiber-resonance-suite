"""Program log: rotating log file and a log panel in the GUI.

All modules log through the standard :mod:`logging` module. :func:`setup_logging` writes a
rotating file in the configuration folder (size and number of old files from the advanced
settings); :class:`LogPanel` shows the messages live with a level filter.
"""

from __future__ import annotations

import contextlib
import functools
import logging
import logging.handlers
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.gui_common.tooltips import set_tip

__all__ = ["LogPanel", "QtLogHandler", "setup_logging"]

_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(log_dir: Path, max_mb: float = 5.0, backups: int = 5) -> Path:
    """Write the program log to ``log_dir/frsuite.log`` with rotation.

    Returns:
        Path of the log file.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / "frsuite.log"
    root = logging.getLogger()
    for h in list(root.handlers):
        if isinstance(h, logging.handlers.RotatingFileHandler):
            root.removeHandler(h)
            h.close()
    handler = logging.handlers.RotatingFileHandler(
        path, maxBytes=int(max_mb * 1e6), backupCount=backups, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter(_FORMAT))
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    return path


def _detach(handler: logging.Handler, *_: object) -> None:
    logging.getLogger().removeHandler(handler)
    if isinstance(handler, QtLogHandler):
        handler.alive = False


class _Bridge(QObject):
    record = Signal(int, str)


class QtLogHandler(logging.Handler):
    """Logging handler that forwards records to the GUI thread as a Qt signal."""

    def __init__(self) -> None:
        """Create the handler."""
        super().__init__()
        self.alive = True
        self.bridge = _Bridge()
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        """Send the formatted record (thread-safe through the queued signal)."""
        if not self.alive:
            return
        with contextlib.suppress(RuntimeError):  # the panel was deleted
            self.bridge.record.emit(record.levelno, self.format(record))


_COLORS = {
    logging.DEBUG: QColor("#808080"),
    logging.INFO: QColor(),
    logging.WARNING: QColor("#b36b00"),
    logging.ERROR: QColor("#c00000"),
    logging.CRITICAL: QColor("#c00000"),
}


class LogPanel(QWidget):
    """Live view of the program log with level filter, search and "save as"."""

    MAX_LINES = 5000

    def __init__(self, parent: QWidget | None = None) -> None:
        """Create the panel and attach it to the root logger."""
        super().__init__(parent)
        self.setObjectName("LogPanel")
        self._entries: list[tuple[int, str]] = []
        self.level = QComboBox()
        for name, lv in (("Debug", 10), ("Info", 20), ("Warnings", 30), ("Errors", 40)):
            self.level.addItem(name, lv)
        self.level.setCurrentIndex(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter text ...")
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(self.MAX_LINES)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        save = QPushButton("Save as ...")
        clear = QPushButton("Clear")
        set_tip(self.level, "log.level")
        set_tip(self.search, "log.search")
        set_tip(save, "log.save")
        set_tip(clear, "log.clear")
        top = QHBoxLayout()
        top.addWidget(QLabel("Show:"))
        top.addWidget(self.level)
        top.addWidget(self.search, 1)
        top.addWidget(save)
        top.addWidget(clear)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(top)
        lay.addWidget(self.view)
        self.level.currentIndexChanged.connect(self._refill)
        self.search.textChanged.connect(self._refill)
        save.clicked.connect(self._save)
        clear.clicked.connect(self.clear)

        self.handler = QtLogHandler()
        self.handler.setLevel(logging.DEBUG)
        self.handler.bridge.record.connect(self.append, Qt.ConnectionType.QueuedConnection)
        logging.getLogger().addHandler(self.handler)
        self.destroyed.connect(functools.partial(_detach, self.handler))

    def append(self, level: int, text: str) -> None:
        """Add one log line."""
        self._entries.append((level, text))
        if len(self._entries) > self.MAX_LINES:
            del self._entries[: len(self._entries) - self.MAX_LINES]
        if self._visible(level, text):
            self._write(level, text)

    def clear(self) -> None:
        """Remove all lines from the view."""
        self._entries.clear()
        self.view.clear()

    def text(self) -> str:
        """Visible text (used by tests and "save as")."""
        return self.view.toPlainText()

    def _visible(self, level: int, text: str) -> bool:
        needle = self.search.text().strip().lower()
        return level >= int(self.level.currentData()) and (not needle or needle in text.lower())

    def _write(self, level: int, text: str) -> None:
        cursor = self.view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        fmt = QTextCharFormat()
        color = _COLORS.get(level)
        if color is not None and color.isValid():
            fmt.setForeground(color)
        cursor.insertText(text + "\n", fmt)
        self.view.setTextCursor(cursor)
        self.view.ensureCursorVisible()

    def _refill(self) -> None:
        self.view.clear()
        for level, text in self._entries:
            if self._visible(level, text):
                self._write(level, text)

    def _save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save log", "frsuite_log.txt", "Text (*.txt)")
        if path:
            Path(path).write_text(self.text(), encoding="utf-8")
