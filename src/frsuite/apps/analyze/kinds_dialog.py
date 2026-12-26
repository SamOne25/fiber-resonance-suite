"""Dialog for the categories of marked ranges: names, colours, order."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.gui_common.tooltips import set_tip
from frsuite.io.range_kinds import DEFAULT_KINDS, NEW_COLORS, KindList, RangeKind, new_key

__all__ = ["KindsDialog", "color_icon"]


def color_icon(color: str) -> QIcon:
    """Filled square."""
    pix = QPixmap(14, 14)
    pix.fill(QColor(color))
    return QIcon(pix)


class KindsDialog(QDialog):
    """Edit the categories; they are stored with OK."""

    def __init__(self, kinds: KindList, parent: QWidget | None = None) -> None:
        """Create the dialog."""
        super().__init__(parent)
        self.setWindowTitle("Categories of ranges")
        self.store = kinds
        self._shown: list[RangeKind] = []
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.list.itemDoubleClicked.connect(self.list.editItem)
        set_tip(self.list, "kinds.list")
        side = QVBoxLayout()
        for text, tip, action in (
            ("New", "kinds.new", self.add),
            ("Colour ...", "kinds.color", self.choose_color),
            ("Up", "kinds.up", lambda: self.move_by(-1)),
            ("Down", "kinds.down", lambda: self.move_by(1)),
            ("Remove", "kinds.remove", self.remove),
            ("Default", "kinds.default", lambda: self.show_kinds(DEFAULT_KINDS)),
        ):
            button = QPushButton(text)
            button.setAutoDefault(False)
            set_tip(button, tip)
            button.clicked.connect(lambda _on=False, a=action: a())
            side.addWidget(button)
        side.addStretch(1)
        row = QHBoxLayout()
        row.addWidget(self.list, 1)
        row.addLayout(side)
        self.error = QLabel("")
        self.error.setStyleSheet("color: #c00000")
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        note = QLabel(
            "Double-click a name to change it. The first nine have the keys 1 to 9 in the mark "
            "area. Ranges of a removed category keep its name and become grey."
        )
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addLayout(row, 1)
        lay.addWidget(self.error)
        lay.addWidget(buttons)
        self.resize(440, 360)
        self.show_kinds(kinds.kinds)

    # ------------------------------------------------------------------ list
    def show_kinds(self, kinds: Sequence[RangeKind], current: int = 0) -> None:
        """Fill the list."""
        self._shown = list(kinds)
        self.list.clear()
        for k in self._shown:
            item = QListWidgetItem(color_icon(k.color), k.name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            self.list.addItem(item)
        self.list.setCurrentRow(min(current, len(self._shown) - 1))

    def edited(self) -> list[RangeKind]:
        """The categories as they stand in the list; new ones get their key from the name."""
        out: list[RangeKind] = []
        used = [k.key for k in self._shown if k.key]
        for i, k in enumerate(self._shown):
            item = self.list.item(i)
            name = item.text().strip() if item is not None else k.name
            out.append(RangeKind(k.key or new_key(name, used), name, k.color))
            used.append(out[-1].key)
        return out

    def _names_kept(self) -> list[RangeKind]:
        names = [k.name for k in self.edited()]
        return [RangeKind(k.key, n, k.color) for k, n in zip(self._shown, names, strict=True)]

    # ------------------------------------------------------------------ actions
    def add(self) -> None:
        """New category with the next free colour; its name is edited at once."""
        kinds = self._names_kept()
        used = {k.color for k in kinds}
        color = next((c for c in NEW_COLORS if c not in used), NEW_COLORS[0])
        self.show_kinds([*kinds, RangeKind("", "New category", color)], len(kinds))
        item = self.list.currentItem()
        if item is not None and self.isVisible():
            self.list.editItem(item)

    def choose_color(self) -> None:
        """Colour of the selected category."""
        k = self.list.currentRow()
        if k < 0:
            return
        color = QColorDialog.getColor(QColor(self._shown[k].color), self)
        if color.isValid():
            self.set_color(k, color.name())

    def set_color(self, k: int, color: str) -> None:
        """Change the colour of category ``k``."""
        kinds = self._names_kept()
        kinds[k] = RangeKind(kinds[k].key, kinds[k].name, color)
        self.show_kinds(kinds, k)

    def move_by(self, step: int) -> None:
        """Move the selected category in the order of the buttons."""
        k, kinds = self.list.currentRow(), self._names_kept()
        if k >= 0 and 0 <= k + step < len(kinds):
            kinds.insert(k + step, kinds.pop(k))
            self.show_kinds(kinds, k + step)

    def remove(self) -> None:
        """Remove the selected category."""
        k, kinds = self.list.currentRow(), self._names_kept()
        if k >= 0:
            del kinds[k]
            self.show_kinds(kinds, k)

    def accept(self) -> None:
        """Store the categories, or say what is wrong."""
        try:
            self.store.set(self.edited())
        except (ValueError, OSError) as exc:
            self.error.setText(str(exc))
            return
        super().accept()
