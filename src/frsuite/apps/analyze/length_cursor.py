"""Fiber length and distances directly in a plot (decision L1).

A :class:`LengthCursor` is attached to a plot whose axis is a frequency (the fundamental
f_GF, converted with L = c₀ / (k · n_g · f_GF)) or already a length. It shows

* under the mouse: the axis value and the fiber length at that position (dashed line),
* two movable markers A and B (optional): L_A, L_B and the distance ΔL = L_B − L_A,
* the distance of marker A (and B) to every reference point, e.g. the detected gratings.

The page calls :meth:`attach` after every redraw (``PlotItem.clear`` removes the items).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import QPointF

from frsuite.gui_common.plots import pen

__all__ = ["LengthCursor", "format_length"]


def format_length(m: float | None) -> str:
    """``1234.567`` → ``"1234.57 m"``; small values in mm or cm, large in km."""
    if m is None or not math.isfinite(m):
        return "–"
    a = abs(m)
    if a >= 10_000:
        return f"{m / 1000:.4f} km"
    if a >= 1:
        return f"{m:.2f} m"
    if a >= 0.01:
        return f"{m * 100:.2f} cm"
    return f"{m * 1000:.2f} mm"


class LengthCursor:
    """Length readout, markers A/B and distances in a pyqtgraph plot.

    Args:
        plot: The ``PlotWidget``.
        to_length: Axis value → fiber length [m] (``None`` if not defined there).
        axis: ``"x"`` (vertical lines) or ``"y"`` (horizontal lines, e.g. heatmap).
        unit: Unit of the axis value for the readout (``"Hz"`` or ``"m"``).
    """

    def __init__(
        self,
        plot: Any,
        to_length: Callable[[float], float | None],
        axis: str = "x",
        unit: str = "Hz",
    ) -> None:
        """Create the cursor (markers off)."""
        self.plot = plot
        self.to_length = to_length
        self.axis = axis
        self.unit = unit
        angle = 90 if axis == "x" else 0
        self.hover = pg.InfiniteLine(angle=angle, pen=pen("#7f7f7f", 1, dashed=True))
        self.hover.setVisible(False)
        self.markers = [
            pg.InfiniteLine(
                angle=angle,
                movable=True,
                pen=pen(color, 2.0),
                label=name,
                labelOpts={"position": 0.05, "color": color, "movable": False},
            )
            for name, color in (("A", "#d62728"), ("B", "#e377c2"))
        ]
        for m in self.markers:
            m.setVisible(False)
            m.sigPositionChanged.connect(self._update_text)
        self.label = pg.TextItem(anchor=(0, 0), color="#d0d0d0", fill=pg.mkBrush(0, 0, 0, 140))
        self.label.setZValue(100)
        self.references: list[tuple[str, float]] = []
        self.hover_text = ""
        self.marker_text = ""
        self.enabled = True
        plot.scene().sigMouseMoved.connect(self._mouse_moved)
        plot.getPlotItem().sigRangeChanged.connect(self._place_label)

    # ------------------------------------------------------------------ items
    def attach(self) -> None:
        """Add the cursor items to the plot again (after ``clear``)."""
        item = self.plot.getPlotItem()
        for it in (self.hover, *self.markers):
            if it not in item.items:
                item.addItem(it, ignoreBounds=True)
        if self.label not in item.items:
            item.addItem(self.label, ignoreBounds=True)
        self._place_label()
        self._update_text()

    @property
    def markers_on(self) -> bool:
        """True if the markers A and B are shown."""
        return bool(self.markers[0].isVisible())

    def show_markers(self, on: bool) -> None:
        """Show the markers A and B (placed at 1/3 and 2/3 of the view if new)."""
        vb = self.plot.getPlotItem().getViewBox()
        (x0, x1), (y0, y1) = vb.viewRange()
        lo, hi = (x0, x1) if self.axis == "x" else (y0, y1)
        for k, m in enumerate(self.markers):
            if on and not (min(lo, hi) <= m.value() <= max(lo, hi)):
                m.setValue(lo + (hi - lo) * (k + 1) / 3)
            m.setVisible(on)
        self._update_text()

    def set_markers(self, a: float, b: float) -> None:
        """Put the markers at two axis values (and show them)."""
        self.markers[0].setValue(a)
        self.markers[1].setValue(b)
        for m in self.markers:
            m.setVisible(True)
        self._update_text()

    def set_references(self, refs: Sequence[tuple[str, float]]) -> None:
        """Reference points (name, length [m]) for distances from the markers."""
        self.references = list(refs)
        self._update_text()

    # ------------------------------------------------------------------ readout
    def length_at(self, value: float) -> float | None:
        """Fiber length at an axis value."""
        try:
            v = self.to_length(value)
        except (ValueError, ZeroDivisionError):
            return None
        return v if v is not None and math.isfinite(v) else None

    def marker_lengths(self) -> tuple[float | None, float | None]:
        """L at marker A and B."""
        return self.length_at(self.markers[0].value()), self.length_at(self.markers[1].value())

    def _axis_text(self, value: float) -> str:
        if self.unit == "Hz":
            return f"f = {value:.6g} Hz"
        return f"{value:.6g} {self.unit}"

    def _mouse_moved(self, pos: QPointF) -> None:
        item = self.plot.getPlotItem()
        vb = item.getViewBox()
        if not self.enabled or not vb.sceneBoundingRect().contains(pos):
            self.hover.setVisible(False)
            self.hover_text = ""
            self._show_text()
            return
        p = vb.mapSceneToView(pos)
        self.hover_at(p.x() if self.axis == "x" else p.y())

    def hover_at(self, value: float) -> None:
        """Show the readout for an axis value (also used by the mouse)."""
        self.hover.setValue(value)
        self.hover.setVisible(True)
        length = self.length_at(value)
        self.hover_text = (
            "" if self.unit == "m" else self._axis_text(value) + "  →  "
        ) + f"L = {format_length(length)}"
        self._show_text()

    def _update_text(self) -> None:
        if not self.markers_on:
            self.marker_text = ""
        else:
            la, lb = self.marker_lengths()
            lines = [f"A: L = {format_length(la)}   B: L = {format_length(lb)}"]
            if la is not None and lb is not None:
                lines.append(f"ΔL = L_B − L_A = {format_length(lb - la)}")
            for name, lr in self.references:
                parts = []
                for mk, lm in (("A", la), ("B", lb)):
                    if lm is not None:
                        parts.append(f"{mk}: {format_length(lm - lr)}")
                lines.append(f"to {name}: " + ", ".join(parts))
            self.marker_text = "\n".join(lines)
        self._show_text()

    def _show_text(self) -> None:
        text = "\n".join(t for t in (self.hover_text, self.marker_text) if t)
        self.label.setText(text)
        self.label.setVisible(bool(text))

    def text(self) -> str:
        """The readout as shown."""
        return "\n".join(t for t in (self.hover_text, self.marker_text) if t)

    def _place_label(self, *_: Any) -> None:
        (x0, _x1), (_y0, y1) = self.plot.getPlotItem().getViewBox().viewRange()
        self.label.setPos(x0, y1)
