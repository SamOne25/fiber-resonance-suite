"""Guided tour: a dark layer over the window with a light place for the explained widgets.

The pages of the tour of the main window are in :mod:`frsuite.apps.suite.tour_pages`. The layer
covers the whole window and takes all keys, so nothing below it (e.g. *Start*) can be triggered
by accident while the tour is open.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import NamedTuple

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

__all__ = ["Step", "Tour"]


class Step(NamedTuple):
    """One page of the tour."""

    title: str
    text: str
    show: Callable[[], object]
    """Opens the tabs and panels in which the widgets are visible."""
    targets: Callable[[], Sequence[QWidget]]
    """Widgets that are framed together; none = the card stands in the middle."""


class Tour(QWidget):
    """Dark layer over the window with a light place for the explained widgets.

    Args:
        window: Window that is covered.
        steps: Pages of the tour.
    """

    closed = Signal(bool)
    """The tour was closed by the user; ``True`` = show it again at the next start."""

    def __init__(self, window: QWidget, steps: Sequence[Step]) -> None:
        """Create the tour and show its first page."""
        super().__init__(window)
        self.steps, self.index = list(steps), 0
        self._window = window
        self._hole = QRect()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.card = QFrame(self)
        self.card.setObjectName("card")
        self.card.setStyleSheet(
            "#card { background: palette(window); border: 1px solid #888888; border-radius: 6px; }"
        )
        self.card.setFixedWidth(400)
        self.title, self.text, self.count = QLabel(), QLabel(), QLabel()
        self.title.setStyleSheet("font-size: 15px; font-weight: bold;")
        self.text.setWordWrap(True)
        self.never = QCheckBox("Do not show again at the start")
        self.never.setChecked(True)
        self.skip = QPushButton("Skip")
        self.back = QPushButton("Back")
        self.next = QPushButton("Next")
        self.next.setDefault(True)
        self.skip.clicked.connect(self.finish)
        self.back.clicked.connect(lambda: self.go(self.index - 1))
        self.next.clicked.connect(lambda: self.go(self.index + 1))
        head = QHBoxLayout()
        head.addWidget(self.title, 1)
        head.addWidget(self.count)
        row = QHBoxLayout()
        row.addWidget(self.skip)
        row.addStretch(1)
        row.addWidget(self.back)
        row.addWidget(self.next)
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)
        lay.addLayout(head)
        lay.addWidget(self.text)
        lay.addWidget(self.never)
        lay.addLayout(row)
        window.installEventFilter(self)
        self.setGeometry(window.rect())
        self.show()
        self.raise_()
        self.setFocus()
        self.go(0)

    def go(self, index: int) -> None:
        """Show a page; behind the last one the tour ends."""
        if index >= len(self.steps):
            self.finish()
            return
        self.index = max(index, 0)
        step = self.steps[self.index]
        step.show()
        self.title.setText(step.title)
        self.text.setText(step.text)
        self.count.setText(f"{self.index + 1} / {len(self.steps)}")
        self.back.setEnabled(self.index > 0)
        self.next.setText("Done" if self.index == len(self.steps) - 1 else "Next")
        self.setFocus()  # not on "Back": Enter always goes on
        self._place()
        QTimer.singleShot(0, self._place)  # panels that were just opened have their size now

    def finish(self) -> None:
        """Close the tour."""
        self._window.removeEventFilter(self)
        self.hide()
        self.closed.emit(not self.never.isChecked())
        self.deleteLater()

    def _place(self) -> None:
        """Find the widgets of the page and put the card where it covers them least."""
        if self.isHidden():
            return
        self.raise_()  # a panel that was just opened lies above the tour
        window = self._window
        hole = QRect()
        for w in self.steps[self.index].targets():
            if w.isVisible() and w.window() is window:  # not in an undocked panel
                hole = hole.united(QRect(w.mapTo(window, QPoint(0, 0)), w.size()))
        self._hole = hole.adjusted(-5, -5, 5, 5).intersected(self.rect()) if hole else hole
        self.card.adjustSize()
        width = self.card.width()
        height = max(self.card.heightForWidth(width), self.card.sizeHint().height())
        self.card.resize(width, height)
        h, gap = self._hole, 14
        middle = self.rect().center() - QPoint(width // 2, height // 2)
        spots = [middle]
        if h:
            spots = [
                QPoint(h.left(), h.bottom() + gap),
                QPoint(h.right() + gap, h.top()),
                QPoint(h.left(), h.top() - gap - height),
                QPoint(h.left() - gap - width, h.top()),
                middle,
            ]
        best, least = middle, None
        for spot in spots:
            x = max(min(spot.x(), self.width() - width - 8), 8)
            y = max(min(spot.y(), self.height() - height - 8), 8)
            over = QRect(x, y, width, height).intersected(h)
            size = over.width() * over.height() if over.isValid() else 0
            if least is None or size < least:
                best, least = QPoint(x, y), size
        self.card.move(best)
        self.update()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        """Follow the size of the window."""
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(self._window.rect())
            self._place()
        return super().eventFilter(watched, event)

    def event(self, event: QEvent) -> bool:
        """Keep the shortcuts of the window (e.g. F5 = start) from working below the tour."""
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        return super().event(event)

    def focusNextPrevChild(self, forward: bool) -> bool:  # noqa: N802 - Qt API
        """Tab stays on the card."""
        items = [w for w in (self.never, self.skip, self.back, self.next) if w.isEnabled()]
        now = self.focusWidget()
        at = items.index(now) if now in items else (-1 if forward else 0)
        items[(at + (1 if forward else -1)) % len(items)].setFocus(Qt.FocusReason.TabFocusReason)
        return True

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        """Darken everything except the explained widgets."""
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark = QPainterPath()
        dark.addRect(QRectF(self.rect()))
        if self._hole:
            hole = QPainterPath()
            hole.addRoundedRect(QRectF(self._hole), 6, 6)
            dark = dark.subtracted(hole)
        q.fillPath(dark, QColor(0, 0, 0, 130))
        if self._hole:
            q.setPen(QPen(QColor("#ff9d3c"), 2.5))
            q.drawRoundedRect(QRectF(self._hole), 6, 6)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        """Arrow keys and Enter turn the pages, Escape skips."""
        key = event.key()
        button = self.focusWidget()
        if key == Qt.Key.Key_Escape:
            self.finish()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and isinstance(button, QPushButton):
            button.click()
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.go(self.index + 1)
        elif key == Qt.Key.Key_Left:
            self.go(self.index - 1)
        event.accept()
