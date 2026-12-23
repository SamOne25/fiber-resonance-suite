"""Generator frequency: field, step size, ± buttons, mouse wheel and favourites.

The frequency is sent when the user presses Enter, a ± button, "Set" or chooses a favourite.
Outside a measurement it is sent directly; in live mode it is handed to the running live plan
and sent before the next sweep. Other measurements lock the control (settings only change
through the plan).
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QWidget,
)

from frsuite.core.favorites import FavoriteStore
from frsuite.gui_common.tooltips import set_tip

__all__ = ["FrequencyControl", "FrequencySpin"]

STEPS = (0.001, 0.01, 0.1, 1.0, 10.0, 100.0, 1000.0)
MAX_HZ = 30e6


class FrequencySpin(QDoubleSpinBox):
    """Frequency field in Hz with 1 mHz resolution; the step follows the chosen step size."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Create the field."""
        super().__init__(parent)
        self.setDecimals(3)
        self.setRange(0.001, MAX_HZ)
        self.setSuffix(" Hz")
        self.setKeyboardTracking(False)
        self.setGroupSeparatorShown(False)
        self.setValue(1000.0)
        set_tip(self, "freq.value")


class FrequencyControl(QGroupBox):
    """Frequency field with step size, ± and favourites.

    Signals:
        frequency_requested: The user wants this frequency sent to the generator.
        favorites_changed: The favourites list changed (other panels refresh their lists).
    """

    frequency_requested = Signal(float)
    favorites_changed = Signal()

    def __init__(self, favorites: FavoriteStore, parent: QWidget | None = None) -> None:
        """Create the control."""
        super().__init__("Generator frequency", parent)
        self.favorites = favorites
        self.spin = FrequencySpin()
        self.step = QComboBox()
        for s in STEPS:
            self.step.addItem(f"{s:g} Hz", s)
        self.step.setCurrentIndex(STEPS.index(1.0))
        set_tip(self.step, "freq.step")
        minus = QPushButton("−")
        plus = QPushButton("+")
        for b in (minus, plus):
            b.setFixedWidth(34)
        set_tip(minus, "freq.minus")
        set_tip(plus, "freq.plus")
        self.set_btn = QPushButton("Set")
        set_tip(self.set_btn, "freq.set")
        self.readback = QLabel("Generator: -")
        self.readback.setStyleSheet("color: gray;")

        self.fav_box = QComboBox()
        set_tip(self.fav_box, "freq.favorites")
        add = QPushButton("★ Save")
        set_tip(add, "freq.fav_save")
        remove = QPushButton("Remove")
        set_tip(remove, "freq.fav_remove")

        grid = QGridLayout(self)
        row = QHBoxLayout()
        row.addWidget(minus)
        row.addWidget(self.spin, 1)
        row.addWidget(plus)
        grid.addLayout(row, 0, 0, 1, 3)
        grid.addWidget(QLabel("Step:"), 1, 0)
        grid.addWidget(self.step, 1, 1)
        grid.addWidget(self.set_btn, 1, 2)
        grid.addWidget(self.readback, 2, 0, 1, 3)
        grid.addWidget(QLabel("Favourites:"), 3, 0)
        grid.addWidget(self.fav_box, 3, 1, 1, 2)
        fav_btns = QHBoxLayout()
        fav_btns.addStretch(1)
        fav_btns.addWidget(add)
        fav_btns.addWidget(remove)
        grid.addLayout(fav_btns, 4, 0, 1, 3)

        self._shortcuts: list[QShortcut] = []
        self.step.currentIndexChanged.connect(self._step_changed)
        minus.clicked.connect(lambda: self.nudge(-1))
        plus.clicked.connect(lambda: self.nudge(+1))
        self.set_btn.clicked.connect(self.request)
        self.spin.lineEdit().returnPressed.connect(self.request)
        self.fav_box.activated.connect(self._fav_chosen)
        add.clicked.connect(self.add_favorite_dialog)
        remove.clicked.connect(self.remove_selected)
        self._step_changed()
        self.refresh_favorites()

    # ------------------------------------------------------------------ frequency
    def _step_changed(self) -> None:
        self.spin.setSingleStep(float(self.step.currentData()))

    def value(self) -> float:
        """Current field value in Hz."""
        return float(self.spin.value())

    def set_value(self, hz: float) -> None:
        """Show a frequency (no command sent)."""
        self.spin.setValue(hz)

    def nudge(self, direction: int) -> None:
        """± one step and send."""
        self.spin.setValue(round(self.value() + direction * float(self.step.currentData()), 6))
        self.request()

    def request(self) -> None:
        """Ask for the field value to be sent."""
        self.frequency_requested.emit(round(self.value(), 6))

    def show_readback(self, hz: float | None) -> None:
        """Show the frequency the generator reports."""
        self.readback.setText("Generator: -" if hz is None else f"Generator: {hz:.6f} Hz")

    # ------------------------------------------------------------------ favourites
    def refresh_favorites(self) -> None:
        """Rebuild the list and the keyboard shortcuts."""
        self.fav_box.clear()
        self.fav_box.addItem("(choose)", None)
        for sc in self._shortcuts:
            sc.setEnabled(False)
            sc.deleteLater()
        self._shortcuts.clear()
        for fav in self.favorites:
            text = fav.label() + (f"   [{fav.shortcut}]" if fav.shortcut else "")
            self.fav_box.addItem(text, fav.name)
            if fav.shortcut:
                sc = QShortcut(QKeySequence(fav.shortcut), self.window())
                sc.activated.connect(lambda name=fav.name: self.choose_favorite(name))
                self._shortcuts.append(sc)

    def _fav_chosen(self, index: int) -> None:
        name = self.fav_box.itemData(index)
        if name:
            self.choose_favorite(str(name))

    def choose_favorite(self, name: str) -> None:
        """Set the field to a favourite and send it."""
        fav = self.favorites.by_name(name)
        if fav is not None and self.isEnabled():
            self.set_value(fav.frequency_hz)
            self.request()

    def add_favorite(self, name: str, hz: float, shortcut: str = "") -> None:
        """Add or update a favourite and save the list.

        Raises:
            ValueError: Invalid name, frequency or shortcut.
        """
        self.favorites.add(name, hz, shortcut)
        self.favorites.save()
        self.refresh_favorites()
        self.favorites_changed.emit()

    def add_favorite_dialog(self) -> None:
        """Ask name and shortcut for the current frequency."""
        hz = self.value()
        name, ok = QInputDialog.getText(
            self, "Save favourite", f"Name for {hz:.6g} Hz:", QLineEdit.EchoMode.Normal
        )
        if not ok or not name.strip():
            return
        shortcut, ok = QInputDialog.getText(
            self,
            "Save favourite",
            "Keyboard shortcut (optional, e.g. Ctrl+1):",
            QLineEdit.EchoMode.Normal,
        )
        try:
            self.add_favorite(name, hz, shortcut if ok else "")
        except ValueError as exc:
            QMessageBox.warning(self, "Save favourite", str(exc))

    def remove_selected(self) -> None:
        """Remove the favourite selected in the list."""
        name = self.fav_box.currentData()
        if name and self.favorites.remove(str(name)):
            self.favorites.save()
            self.refresh_favorites()
            self.favorites_changed.emit()
