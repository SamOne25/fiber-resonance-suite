"""Key figure tiles below the spectrum, each with a small trend line."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from frsuite.apps.measure.live_eval import LiveValues
from frsuite.apps.measure.spectrum_view import format_power
from frsuite.gui_common.plots import make_plot, pen
from frsuite.gui_common.tooltips import set_tip

__all__ = ["TILES", "Tile", "TilePanel"]

HISTORY = 300


def _fmt(value: float | None, fmt: str, unit: str) -> str:
    if value is None or not np.isfinite(value):
        return "-"
    return f"{value:{fmt}} {unit}".strip()


TILES: dict[
    str, tuple[str, Callable[[LiveValues], float | None], Callable[[float | None], str]]
] = {
    "peak_nm": (
        "Peak wavelength",
        lambda v: v.peak_nm,
        lambda x: _fmt(x, ".4f", "nm"),
    ),
    "peak_dbm": ("Peak power", lambda v: v.peak_dbm, lambda x: _fmt(x, ".2f", "dBm")),
    "width_nm": (
        "Line width (FWHM)",
        lambda v: None if v.width_nm is None else v.width_nm * 1e3,
        lambda x: _fmt(x, ".1f", "pm"),
    ),
    "total_mw": ("Total power", lambda v: v.total_mw, format_power),
    "snr_db": ("SNR", lambda v: v.snr_db, lambda x: _fmt(x, ".1f", "dB")),
    "frequency_hz": ("Frequency", lambda v: v.frequency_hz, lambda x: _fmt(x, ".6g", "Hz")),
}
"""Tile id → (title, value from :class:`LiveValues`, text)."""


class Tile(QFrame):
    """One key figure with its trend."""

    def __init__(self, title: str, fmt: Callable[[float | None], str]) -> None:
        """Create the tile."""
        super().__init__()
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.fmt = fmt
        self.title = QLabel(title)
        self.title.setStyleSheet("color: gray;")
        self.value = QLabel("-")
        self.value.setStyleSheet("font-size: 15pt; font-weight: bold;")
        self.value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.extra = QLabel("")
        self.extra.setStyleSheet("color: gray;")
        self.spark = make_plot()
        self.spark.setFixedHeight(46)
        self.spark.hideAxis("left")
        self.spark.hideAxis("bottom")
        self.spark.setMouseEnabled(False, False)
        self.spark.getPlotItem().hideButtons()
        self.curve = self.spark.plot([], [], pen=pen(0, 1.2))
        self.history: deque[float] = deque(maxlen=HISTORY)
        self.maximum: float | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(1)
        lay.addWidget(self.title)
        lay.addWidget(self.value)
        lay.addWidget(self.extra)
        lay.addWidget(self.spark)

    def add(self, value: float | None, show_max: bool = False) -> None:
        """Show a new value and extend the trend."""
        self.value.setText(self.fmt(value))
        if value is not None and np.isfinite(value):
            self.history.append(float(value))
            self.maximum = value if self.maximum is None else max(self.maximum, value)
            self.curve.setData(np.arange(len(self.history)), np.asarray(self.history))
        if show_max:
            self.extra.setText(f"max {self.fmt(self.maximum)}")

    def reset(self) -> None:
        """Clear trend and maximum."""
        self.history.clear()
        self.maximum = None
        self.curve.setData([], [])
        self.extra.setText("")
        self.value.setText("-")


class TilePanel(QWidget):
    """All tiles plus "Reset max"."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Create the tiles."""
        super().__init__(parent)
        self.tiles: dict[str, Tile] = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        for i, (key, (title, _get, fmt)) in enumerate(TILES.items()):
            tile = Tile(title, fmt)
            set_tip(tile, f"tiles.{key}")
            self.tiles[key] = tile
            grid.addWidget(tile, 0, i)
        reset = QPushButton("Reset")
        set_tip(reset, "tiles.reset")
        reset.clicked.connect(self.reset)
        grid.addWidget(reset, 0, len(TILES))

    def add(self, values: LiveValues) -> None:
        """Show the values of a new sweep."""
        for key, (_title, get, _fmt) in TILES.items():
            self.tiles[key].add(get(values), show_max=key == "peak_dbm")

    def update_values(self, values: LiveValues) -> None:
        """Show the same sweep evaluated again (the trends stay as they are)."""
        for key, (_title, get, _fmt) in TILES.items():
            self.tiles[key].value.setText(self.tiles[key].fmt(get(values)))

    def reset(self) -> None:
        """Clear all tiles."""
        for t in self.tiles.values():
            t.reset()
