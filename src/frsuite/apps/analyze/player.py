"""Play bar: runs through the sweeps of a measurement like a film."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QHideEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QWidget,
)

from frsuite.gui_common.tooltips import set_tip

__all__ = ["SweepPlayer"]

SPEEDS = (2, 5, 10, 20)
"""Sweeps per second."""


class SweepPlayer(QWidget):
    """Play button, slider and speed; :attr:`moved` gives the new position (from 0)."""

    moved = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        """Create the bar (switched off until :meth:`set_steps`)."""
        super().__init__(parent)
        self.button = QPushButton("▶ Play")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setPageStep(1)
        self.position = QLabel("–")
        self.position.setMinimumWidth(70)
        self.speed = QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"{s} per second", s)
        self.speed.setCurrentIndex(1)
        self.loop = QCheckBox("Repeat")
        set_tip(self.button, "player.play")
        set_tip(self.slider, "player.slider")
        set_tip(self.speed, "player.speed")
        set_tip(self.loop, "player.loop")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.button)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.position)
        lay.addWidget(self.speed)
        lay.addWidget(self.loop)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._next)
        self.button.clicked.connect(self.toggle)
        self.slider.valueChanged.connect(self._slider_moved)
        self.speed.currentIndexChanged.connect(lambda _i: self._set_interval())
        self._set_interval()
        self.set_steps(0)

    @property
    def playing(self) -> bool:
        """True while the sweeps are running."""
        return self._timer.isActive()

    def set_steps(self, n: int, position: int = 0) -> None:
        """Number of sweeps and the one shown now; stops."""
        self.stop()
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, n - 1))
        self.slider.blockSignals(False)
        self.setEnabled(n > 1)
        self.set_position(position)

    def set_position(self, k: int) -> None:
        """Follow a sweep chosen elsewhere (no signal)."""
        self.slider.blockSignals(True)
        self.slider.setValue(k)
        self.slider.blockSignals(False)
        self._show_position()

    def _show_position(self) -> None:
        n = self.slider.maximum() + 1
        self.position.setText(f"{self.slider.value() + 1} / {n}" if self.isEnabled() else "–")

    def _set_interval(self) -> None:
        self._timer.setInterval(round(1000 / int(self.speed.currentData())))

    def toggle(self) -> None:
        """Play or pause; at the end it starts from the first sweep again."""
        if self.playing:
            self.stop()
            return
        if not self.isEnabled():
            return
        if self.slider.value() == self.slider.maximum():
            self.slider.setValue(0)
        self._timer.start()
        self.button.setText("⏸ Pause")

    def stop(self) -> None:
        """Pause."""
        self._timer.stop()
        self.button.setText("▶ Play")

    def _next(self) -> None:
        if self.slider.value() < self.slider.maximum():
            self.slider.setValue(self.slider.value() + 1)
        elif self.loop.isChecked():
            self.slider.setValue(0)
        else:
            self.stop()

    def _slider_moved(self, k: int) -> None:
        self._show_position()
        self.moved.emit(k)

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802 - Qt API
        """Pause when another tab is opened."""
        self.stop()
        super().hideEvent(event)
