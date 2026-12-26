"""Title bar and frame of a tile: clear borders, buttons for an own window and the way back.

The bar moves all tiles of its group (:mod:`frsuite.gui_common.tile_area`). It stays when they are
in an own window, so that the button that brings them back is always at the same place.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QMouseEvent, QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.gui_common.tooltips import set_tip

if TYPE_CHECKING:
    from frsuite.gui_common.tile_area import TileGroup

__all__ = ["TileBar", "TileFrame", "tile_colors"]

GAP = 3
"""Free space around a tile [px]."""


def tile_colors(pal: QPalette) -> tuple[QColor, QColor]:
    """Background of the title bar and colour of the border, for light and dark themes."""
    window = pal.color(QPalette.ColorRole.Window)

    def mix(role: QPalette.ColorRole, share: float) -> QColor:
        other = pal.color(role)
        pairs = (
            (window.red(), other.red()),
            (window.green(), other.green()),
            (window.blue(), other.blue()),
        )
        return QColor(*(round(a + (b - a) * share) for a, b in pairs))

    fill = mix(QPalette.ColorRole.Highlight, 0.5 if window.lightness() < 128 else 0.35)
    return fill, mix(QPalette.ColorRole.WindowText, 0.45)


class _Title(QLabel):
    """Bold title that is cut when the tile is narrow (the mouse goes to the bar)."""

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        """Narrow tiles are allowed."""
        return QSize(20, super().minimumSizeHint().height())


class TileFrame(QWidget):
    """Content of a tile with a border at the sides and below."""

    def __init__(self, content: QWidget) -> None:
        """Put ``content`` into the frame."""
        super().__init__()
        self.content = content
        lay = QVBoxLayout(self)
        lay.setContentsMargins(GAP + 2, 2, GAP + 2, GAP + 2)
        lay.addWidget(content)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        """Draw the border."""
        painter = QPainter(self)
        painter.setPen(tile_colors(self.palette())[1])
        painter.drawRect(self.rect().adjusted(GAP, -2, -GAP - 1, -GAP - 1))


class TileBar(QWidget):
    """Title with the buttons *Own window* / *Back to its place*, *Maximise* and *Close*.

    Dragging the bar moves the whole group; a double click makes it an own window or brings it
    back.

    Args:
        group: The tiles below the bar.
    """

    def __init__(self, group: TileGroup) -> None:
        """Create the bar."""
        super().__init__(group)
        self.group = group
        self._pressed: QPoint | None = None
        self._dragging = False
        self.title = _Title("")
        self.title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        self.window_btn = self._button("⧉", "panels.window", group.move_window)
        self.back_btn = self._button("↩ Back to its place", "panels.back", group.move_window)
        self.max_btn = self._button("□", "panels.maximise", group.maximise)
        self.close_btn = self._button("✕", "panels.close", group.close_current)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(GAP + 6, GAP + 1, GAP + 2, 1)
        lay.setSpacing(2)
        lay.addWidget(self.title, 1)
        for button in (self.back_btn, self.window_btn, self.max_btn, self.close_btn):
            lay.addWidget(button)
        set_tip(self, "panels.title")

    def _button(self, text: str, tip: str, action: Callable[[], None]) -> QToolButton:
        button = QToolButton(self)
        button.setText(text)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setFixedHeight(QFontMetrics(button.font()).height() + 4)
        set_tip(button, tip)
        button.clicked.connect(lambda _on=False: action())
        return button

    def show_state(self, own_window: bool) -> None:
        """Buttons for tiles in the view or in an own window."""
        self.window_btn.setVisible(not own_window)
        self.back_btn.setVisible(own_window)
        self.max_btn.setVisible(own_window)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        """A drag may begin."""
        left = event.button() == Qt.MouseButton.LeftButton
        self._pressed = event.globalPosition().toPoint() if left else None
        self._dragging = False

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        """Drag all tiles of the group."""
        where = event.globalPosition().toPoint()
        if self._dragging:
            self.group.area.drag_to(where)
        elif (
            self._pressed is not None
            and (where - self._pressed).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._dragging = True
            self.group.area.start_drag(self.group, self.group.keys, self._pressed)
            self.group.area.drag_to(where)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        """Drop the tiles."""
        dragging, self._dragging, self._pressed = self._dragging, False, None
        if dragging:
            self.group.area.drop(event.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        """Own window, or back."""
        self._pressed = None
        if event.button() == Qt.MouseButton.LeftButton:
            self.group.move_window()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        """Follow the theme."""
        if event.type() == QEvent.Type.PaletteChange:
            self.update()
        super().changeEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        """Filled bar with a border."""
        fill, border = tile_colors(self.palette())
        painter = QPainter(self)
        painter.setPen(border)
        painter.setBrush(fill)
        painter.drawRect(self.rect().adjusted(GAP, GAP, -GAP - 1, 0))
