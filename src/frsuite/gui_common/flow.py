"""Row of small controls that wraps into further lines if the space is narrow."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QWidget

__all__ = ["FlowLayout"]


class FlowLayout(QLayout):
    """Places the widgets from left to right and starts a new line when the width is used up."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 6) -> None:
        """Create an empty layout."""
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._gap = spacing
        self.setContentsMargins(4, 0, 4, 0)

    # ------------------------------------------------------------------ QLayout
    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802, D102 - Qt API
        self._items.append(item)

    def count(self) -> int:  # noqa: D102 - Qt API
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802, D102
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802, D102
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802, D102 - Qt API
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802, D102 - Qt API
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802, D102 - Qt API
        return self._place(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802, D102 - Qt API
        super().setGeometry(rect)
        self._place(rect, move=True)

    def sizeHint(self) -> QSize:  # noqa: N802, D102 - Qt API
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802, D102 - Qt API
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _place(self, rect: QRect, move: bool) -> int:
        """Set the positions; returns the height needed."""
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y = area.x(), area.y()
        line: list[tuple[QLayoutItem, int]] = []
        height = 0

        def finish() -> None:
            if move:
                for item, left in line:
                    hint = item.sizeHint()
                    top = y + (height - hint.height()) // 2
                    item.setGeometry(QRect(QPoint(left, top), hint))

        for item in self._items:
            if item.isEmpty():  # hidden widget
                continue
            hint = item.sizeHint()
            if line and x + hint.width() > area.right() + 1:
                finish()
                x, y, height, line = area.x(), y + height + 2, 0, []
            line.append((item, x))
            x += hint.width() + self._gap
            height = max(height, hint.height())
        finish()
        return y + height - rect.y() + m.bottom()
