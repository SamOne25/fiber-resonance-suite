"""Distance between two lines A and B in the mark area, in frequency, time and length."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLabel, QVBoxLayout, QWidget

from frsuite.apps.analyze.scan_marks import ScanMarks
from frsuite.apps.analyze.tiles import with_label
from frsuite.gui_common.flow import FlowLayout
from frsuite.gui_common.plots import pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.io.saved_analysis import ScanRange

__all__ = ["DistanceBox"]

COLORS = ("#ff7f0e", "#17becf")
POINTS = ("middle", "strongest sweep", "facing edges")
"""Point of a range at which a line is put."""


class DistanceBox(QWidget):
    """List *Distance* of the mark area; it also draws the two lines.

    Args:
        plot: The plot of the mark area.
        marks: Marked ranges and the sweeps of the scan.
    """

    def __init__(self, plot: Any, marks: ScanMarks, parent: QWidget | None = None) -> None:
        """Create the box without lines."""
        super().__init__(parent)
        self.plot, self.marks = plot, marks
        self.at: list[float | None] = [None, None]  # positions [Hz] or sweep number
        self.on_range: list[ScanRange | None] = [None, None]
        self.offset: Callable[[float, float], tuple[float, float] | None] = lambda _a, _b: None
        self._items: list[Any] = []
        self._text: Any = None
        self.active = False  # the lines can be moved
        self.pick = [QComboBox(), QComboBox()]
        self.point = QComboBox()
        self.point.addItems(POINTS)
        set_tip(self.point, "distance.point")
        row = FlowLayout()
        for k, (name, box) in enumerate(zip("AB", self.pick, strict=True)):
            box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            set_tip(box, "distance.pick")
            box.activated.connect(lambda _i, n=k: self._picked(n))
            row.addWidget(with_label(f"{name}:", box))
        row.addWidget(with_label("Range at:", self.point))
        self.point.activated.connect(lambda _i: self.follow_ranges())
        self.result = QLabel("")
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.result.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addLayout(row)
        lay.addWidget(self.result, 1)
        plot.getPlotItem().vb.sigYRangeChanged.connect(lambda *_: self._place_text())
        self.list_ranges()

    # ------------------------------------------------------------------ positions
    def forget(self) -> None:
        """No lines (another measurement)."""
        self.at, self.on_range = [None, None], [None, None]
        self.list_ranges()
        self.draw()

    def start(self) -> None:
        """First use: the lines go to the two ranges marked last."""
        usable = [r for r in self.marks.ranges if r.unit == self.marks.unit]
        if self.at == [None, None] and len(usable) >= 2:
            self.on_range = [usable[-2], usable[-1]]
            self.follow_ranges()

    def put(self, value: float) -> None:
        """Click: first A, then B, then the nearer line."""
        if self.at[0] is None:
            k = 0
        elif self.at[1] is None:
            k = 1
        else:
            k = int(abs(value - self.at[1]) < abs(value - self.at[0]))
        self.set_line(k, value)

    def put_both(self, a: float, b: float) -> None:
        """Dragged from A to B."""
        self.at, self.on_range = [a, b], [None, None]
        self.list_ranges()
        self.draw()

    def set_line(self, k: int, value: float | None) -> None:
        """Free position of one line."""
        self.at[k], self.on_range[k] = value, None
        self.list_ranges()
        self.draw()

    def _picked(self, k: int) -> None:
        n = self.pick[k].currentData()
        if n == -2:
            self.set_line(k, None)
        elif n >= 0:
            self.on_range[k] = self.marks.ranges[n]
            self.follow_ranges()

    def follow_ranges(self) -> None:
        """Put the lines that belong to a range to the chosen point of it."""
        for k, r in enumerate(self.on_range):
            if r is None:
                continue
            if self._number(r) < 0:  # removed
                self.on_range[k] = None
                continue
            self.at[k] = (r.start + r.stop) / 2
            if self.point.currentIndex() == 1:
                inside = self.marks.inside(r)
                level = self.marks.level[inside]
                if np.isfinite(level).any():
                    self.at[k] = float(self.marks.values[inside[int(np.nanargmax(level))]])
        a, b = self.on_range
        if self.point.currentIndex() == 2 and a is not None and b is not None and a is not b:
            forward = a.start + a.stop <= b.start + b.stop
            self.at = [a.stop, b.start] if forward else [a.start, b.stop]
        self.list_ranges()
        self.draw()

    def _number(self, wanted: ScanRange | None) -> int:
        """Place of a range in the list (-1: none)."""
        return next((n for n, r in enumerate(self.marks.ranges) if r is wanted), -1)

    def list_ranges(self) -> None:
        """Entries of the two boxes."""
        for k, box in enumerate(self.pick):
            box.blockSignals(True)
            box.clear()
            box.addItem("no line" if self.at[k] is None else "free line", -1)
            for n, r in enumerate(self.marks.ranges):
                if r.unit == self.marks.unit:
                    box.addItem(f"{n + 1}: {self.marks.name_of(r)}", n)
            if self.at[k] is not None:
                box.addItem("remove the line", -2)
            box.setCurrentIndex(max(0, box.findData(self._number(self.on_range[k]))))
            box.blockSignals(False)

    # ------------------------------------------------------------------ drawing
    def _axis(self) -> tuple[float, float] | None:
        return self.marks.axes[-1] if self.marks.axes else None

    def draw(self) -> None:
        """Draw the lines and their distance (also after the plot was cleared)."""
        item = self.plot.getPlotItem()
        for old in self._items:
            item.removeItem(old)
        self._items, self._text = [], None
        axis = self._axis()
        if axis is not None:
            for k, value in enumerate(self.at):
                if value is None:
                    continue
                line = pg.InfiniteLine(
                    axis[0] + axis[1] * value,
                    angle=90,
                    movable=self.active,
                    pen=pen(COLORS[k], 2),
                    label="AB"[k],
                    labelOpts={"position": 0.88, "color": COLORS[k], "movable": False},
                )
                line.setZValue(25)
                line.sigPositionChanged.connect(lambda ln, n=k: self._moved(n, ln))
                line.sigPositionChangeFinished.connect(lambda _ln: self.list_ranges())
                item.addItem(line, ignoreBounds=True)
                self._items.append(line)
            if None not in self.at:
                self._text = pg.TextItem(anchor=(0.5, 0), color="#ffffff", fill=(0, 0, 0, 170))
                self._text.setZValue(30)
                item.addItem(self._text, ignoreBounds=True)
                self._items.append(self._text)
        self._show()

    def _moved(self, k: int, line: Any) -> None:
        axis = self._axis()
        if axis is not None:
            self.at[k], self.on_range[k] = (line.value() - axis[0]) / axis[1], None
            self._show()

    # ------------------------------------------------------------------ values
    def values(self) -> dict[str, Any]:
        """Positions and differences B − A (empty without two lines)."""
        a, b = self.at
        if a is None or b is None:
            return {}
        unit = "Hz" if self.marks.unit == "Hz" else "sweep"
        out: dict[str, Any] = {f"A [{unit}]": a, f"B [{unit}]": b, f"B − A [{unit}]": b - a}
        found = self.offset(a, b) if unit == "Hz" else None
        if found is not None:
            out["B − A Δt [ns]"], out["B − A ΔL [m]"] = found
        near = [self._nearest(v) for v in (a, b)]
        if None not in near:
            i, j = (int(n) for n in near if n is not None)
            out["sweeps A, B"] = f"{i + 1}, {j + 1}"
            out["B − A peak level [dB]"] = float(self.marks.level[j] - self.marks.level[i])
            out["B − A wavelength of the peak [nm]"] = float(self.marks.nm[j] - self.marks.nm[i])
        return out

    def _nearest(self, value: float) -> int | None:
        d = np.abs(self.marks.values - value)
        return int(np.nanargmin(d)) if np.isfinite(d).any() else None

    def _show(self) -> None:
        v = self.values()
        if not v:
            self.result.setText("Set two lines in the plot, or choose two marked ranges above.")
            return
        unit = "Hz" if self.marks.unit == "Hz" else "sweep"
        digits = 4 if unit == "Hz" else 1
        parts = [f"{v[f'B − A [{unit}]']:+.{digits}f} {unit}"]
        if "B − A Δt [ns]" in v:
            parts += [f"{v['B − A Δt [ns]']:+.2f} ns", f"{v['B − A ΔL [m]']:+.3f} m"]
        rows = [
            ("A", f"{v[f'A [{unit}]']:.{digits}f} {unit}"),
            ("B", f"{v[f'B [{unit}]']:.{digits}f} {unit}"),
            ("<b>B − A</b>", "<b>" + "<br>".join(parts) + "</b>"),
        ]
        if "sweeps A, B" in v:
            level, nm = v["B − A peak level [dB]"], v["B − A wavelength of the peak [nm]"]
            rows += [
                ("nearest sweeps", v["sweeps A, B"]),
                ("strongest peak, B − A", f"{level:+.2f} dB, {nm:+.3f} nm"),
            ]
        cells = "".join(f"<tr><td>{a}&nbsp;&nbsp;</td><td>{b}</td></tr>" for a, b in rows)
        if "B − A Δt [ns]" not in v and unit == "Hz":
            cells += "<tr><td colspan=2>Time and length need the harmonic of the scan.</td></tr>"
        self.result.setText(f"<table>{cells}</table>")
        if self._text is not None:
            self._text.setText(" · ".join(parts))
            self._place_text()

    def _place_text(self) -> None:
        """The distance stands between the lines, inside the plot."""
        axis = self._axis()
        if self._text is None or axis is None:
            return
        x = [axis[0] + axis[1] * p for p in self.at if p is not None]
        (left, right), (low, top) = self.plot.getPlotItem().vb.viewRange()
        middle = sum(x) / len(x)
        share = (middle - left) / (right - left)
        self._text.setAnchor((0.0 if share < 0.3 else 1.0 if share > 0.7 else 0.5, 1.0))
        self._text.setPos(middle, low + 0.12 * (top - low))
