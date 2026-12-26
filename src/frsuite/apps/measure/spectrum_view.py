"""Live spectrum with reference curve and live evaluation overlays."""

from __future__ import annotations

from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from frsuite.apps.measure.live_eval import LiveValues
from frsuite.core.model import FloatArray
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import decimate, make_plot, pen
from frsuite.gui_common.tooltips import set_tip

__all__ = ["SpectrumView", "format_power", "linear_scale"]

_LINEAR_UNITS = (("mW", 1.0), ("µW", 1e-3), ("nW", 1e-6), ("pW", 1e-9))


def linear_scale(max_mw: float) -> tuple[str, float]:
    """Unit and factor (mW per unit) so that ``max_mw`` shows as 1 … 1000."""
    for unit, factor in _LINEAR_UNITS:
        if max_mw >= factor:
            return unit, factor
    return _LINEAR_UNITS[-1]


def format_power(mw: float | None) -> str:
    """``0.0012`` → ``"1.2 µW (-29.21 dBm)"``."""
    if mw is None or not np.isfinite(mw) or mw <= 0:
        return "-"
    unit, factor = linear_scale(mw)
    return f"{mw / factor:.3g} {unit} ({10 * np.log10(mw):.2f} dBm)"


class SpectrumView(QWidget):
    """Spectrum plot (dBm or linear) with reference curve and evaluation overlays.

    Signals:
        resolution_changed: RBW or points for Δλ/RBW were changed (evaluate again).
    """

    resolution_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        """Create the view."""
        super().__init__(parent)
        self.plot = make_plot("Wavelength [nm]", "Power [dBm]")
        add_plot_help(self.plot, "Live spectrum")
        item = self.plot.getPlotItem()
        self.curve = item.plot([], [], pen=pen(0))
        self.ref_curve = item.plot([], [], pen=pen("#7f7f7f", 1.2, dashed=True))
        self.baseline_curve = item.plot([], [], pen=pen(2, 1.0, dashed=True))
        self.width_line = item.plot([], [], pen=pen(1, 2.0))
        self.peak_marker = pg.ScatterPlotItem(size=10, brush=pg.mkBrush("#d55e00"), symbol="t")
        item.addItem(self.peak_marker)
        self.info = pg.TextItem(anchor=(0, 0))
        item.addItem(self.info, ignoreBounds=True)
        item.sigRangeChanged.connect(self._place_info)

        self.unit = QComboBox()
        self.unit.addItems(["dBm", "linear"])
        set_tip(self.unit, "spectrum.unit")
        self.hold_y = QCheckBox("Hold Y range")
        set_tip(self.hold_y, "spectrum.hold_y")
        self.overlays = QCheckBox("Live evaluation")
        self.overlays.setChecked(True)
        set_tip(self.overlays, "spectrum.overlays")
        set_ref = QPushButton("Set reference")
        set_tip(set_ref, "spectrum.set_ref")
        clear_ref = QPushButton("Clear reference")
        set_tip(clear_ref, "spectrum.clear_ref")
        self.legend = QLabel("")
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Axis:"))
        bar.addWidget(self.unit)
        bar.addWidget(self.hold_y)
        bar.addWidget(self.overlays)
        bar.addStretch(1)
        bar.addWidget(self.legend)
        bar.addWidget(set_ref)
        bar.addWidget(clear_ref)
        self.rbw_mode = QComboBox()
        self.rbw_mode.addItems(["Auto", "Manual"])
        self.rbw = QDoubleSpinBox()
        self.rbw.setRange(0.001, 10.0)
        self.rbw.setDecimals(3)
        self.rbw.setSingleStep(0.01)
        self.rbw.setValue(0.03)
        self.rbw.setSuffix(" nm")
        self.points_mode = QComboBox()
        self.points_mode.addItems(["Auto", "Manual"])
        self.points = QSpinBox()
        self.points.setRange(2, 1000000)
        self.points.setValue(1001)
        set_tip(self.rbw_mode, "spectrum.rbw")
        set_tip(self.rbw, "spectrum.rbw")
        set_tip(self.points_mode, "spectrum.points")
        set_tip(self.points, "spectrum.points")
        self.rbw.setKeyboardTracking(False)
        self.points.setKeyboardTracking(False)
        self.resolution_info = QLabel("")
        res = QHBoxLayout()
        res.addWidget(QLabel("RBW:"))
        res.addWidget(self.rbw_mode)
        res.addWidget(self.rbw)
        res.addSpacing(12)
        res.addWidget(QLabel("Points:"))
        res.addWidget(self.points_mode)
        res.addWidget(self.points)
        res.addSpacing(12)
        res.addWidget(self.resolution_info, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(bar)
        lay.addLayout(res)
        lay.addWidget(self.plot, 1)

        self.spectrum: FloatArray | None = None
        self.reference: FloatArray | None = None
        self.values: LiveValues | None = None
        self.decimate = False
        set_ref.clicked.connect(self.set_reference)
        clear_ref.clicked.connect(self.clear_reference)
        self.unit.currentIndexChanged.connect(self._redraw)
        self.hold_y.toggled.connect(self._hold)
        self.overlays.toggled.connect(self._redraw)
        self.rbw_mode.currentIndexChanged.connect(self._resolution_edited)
        self.points_mode.currentIndexChanged.connect(self._resolution_edited)
        self.rbw.valueChanged.connect(self._resolution_edited)
        self.points.valueChanged.connect(self._resolution_edited)
        self._filling = False
        self._resolution_edited()

    # ------------------------------------------------------------------ RBW and points
    def manual_resolution(self) -> tuple[float | None, int | None]:
        """RBW [nm] and points typed in (``None`` = automatic)."""
        return (
            self.rbw.value() if self.rbw_mode.currentIndex() == 1 else None,
            self.points.value() if self.points_mode.currentIndex() == 1 else None,
        )

    def _resolution_edited(self) -> None:
        if self._filling:
            return
        self.rbw.setEnabled(self.rbw_mode.currentIndex() == 1)
        self.points.setEnabled(self.points_mode.currentIndex() == 1)
        self.resolution_changed.emit()

    def _show_resolution(self) -> None:
        """Show the values in effect; automatic ones also in their (locked) fields."""
        v = self.values
        if v is None or v.step_nm is None:
            self.resolution_info.setText("")
            return
        rbw, points = self.manual_resolution()
        self._filling = True
        if rbw is None and v.rbw_nm is not None:
            self.rbw.setValue(v.rbw_nm)
        if points is None and self.spectrum is not None:
            self.points.setValue(int(self.spectrum.shape[0]))
        self._filling = False
        text = f"Δλ = {v.step_nm * 1e3:.3g} pm"
        text += (
            f", Δλ/RBW = {v.step_nm / v.rbw_nm:.3g}"
            if v.rbw_nm
            else ", RBW not read: not corrected"
        )
        self.resolution_info.setText(text)

    def state(self) -> dict[str, Any]:
        """RBW and points for ``measure.json``."""
        rbw, points = self.manual_resolution()
        return {"rbw_nm": rbw, "points": points}

    def restore(self, state: dict[str, Any]) -> None:
        """Restore :meth:`state`."""
        rbw, points = state.get("rbw_nm"), state.get("points")
        # the modes first: in Auto the fields follow the shown sweep
        self.rbw_mode.setCurrentIndex(int(isinstance(rbw, int | float)))
        self.points_mode.setCurrentIndex(int(isinstance(points, int)))
        if isinstance(rbw, int | float):
            self.rbw.setValue(float(rbw))
        if isinstance(points, int):
            self.points.setValue(points)

    # ------------------------------------------------------------------ public
    def show_sweep(self, spectrum: FloatArray | None, values: LiveValues | None = None) -> None:
        """Draw a new sweep."""
        self.spectrum = spectrum
        self.values = values
        self._show_resolution()
        self._redraw()

    def set_reference(self) -> None:
        """Use the current spectrum as reference."""
        if self.spectrum is not None:
            self.reference = self.spectrum.copy()
            self._redraw()

    def clear_reference(self) -> None:
        """Remove the reference curve."""
        self.reference = None
        self._redraw()

    def set_performance(self, on: bool) -> None:
        """Performance mode: decimate curves, no antialiasing."""
        self.decimate = on
        self.plot.setAntialiasing(not on)
        self._redraw()

    # ------------------------------------------------------------------ drawing
    def _hold(self, on: bool) -> None:
        self.plot.getPlotItem().enableAutoRange(axis="y", enable=not on)

    def _y(self, mw: FloatArray, factor: float) -> FloatArray:
        if self.unit.currentText() == "dBm":
            with np.errstate(divide="ignore", invalid="ignore"):
                return np.asarray(10.0 * np.log10(mw), dtype=float)
        return np.asarray(mw / factor, dtype=float)

    def _set(self, curve: Any, x: FloatArray, y: FloatArray) -> None:
        if self.decimate:
            x, y = decimate(x, y)
        curve.setData(x, y)

    def _redraw(self) -> None:
        sp = self.spectrum
        empty = np.array([])
        if sp is None:
            for c in (self.curve, self.baseline_curve, self.width_line):
                c.setData(empty, empty)
            self.peak_marker.setData([], [])
            self.info.setText("")
            return
        linear = self.unit.currentText() != "dBm"
        mw = sp[:, 2] if sp.shape[1] > 2 else 10.0 ** (sp[:, 1] / 10.0)
        unit, factor = linear_scale(float(np.nanmax(mw))) if linear else ("dBm", 1.0)
        self.plot.getPlotItem().setLabel("left", f"Power [{unit}]")
        self._set(self.curve, sp[:, 0], self._y(mw, factor))
        if self.reference is not None:
            ref = self.reference
            ref_mw = ref[:, 2] if ref.shape[1] > 2 else 10.0 ** (ref[:, 1] / 10.0)
            self._set(self.ref_curve, ref[:, 0], self._y(ref_mw, factor))
        else:
            self.ref_curve.setData(empty, empty)
        v = self.values
        res = v.result if v is not None else None
        show = self.overlays.isChecked() and res is not None
        if show and res is not None:
            self._set(self.baseline_curve, sp[:, 0], self._y(res.baseline_mw, factor))
            if res.width_left_nm is not None and res.width_right_nm is not None:
                lvl = float(res.width_level_mw or np.nan) + res.ase_at_peak_mw
                y = self._y(np.array([lvl, lvl]), factor)
                self.width_line.setData([res.width_left_nm, res.width_right_nm], y)
            else:
                self.width_line.setData(empty, empty)
            pk_mw = 10.0 ** (res.peak.power_dbm / 10.0)
            self.peak_marker.setData(
                [res.peak.wavelength_nm], list(self._y(np.array([pk_mw]), factor))
            )
        else:
            self.baseline_curve.setData(empty, empty)
            self.width_line.setData(empty, empty)
            self.peak_marker.setData([], [])
        lines = []
        if v is not None:
            lines.append(f"Total power: {format_power(v.total_mw)}")
            if v.factor != 1.0:
                by_hand = ", set by hand" if v.manual else ""
                lines.append(f"(corrected with Δλ/RBW = {v.factor:.3g}{by_hand})")
        self.info.setText("\n".join(lines))
        self.legend.setText("dashed grey: reference" if self.reference is not None else "")
        self._place_info()

    def _place_info(self, *_: Any) -> None:
        (x0, _x1), (_y0, y1) = self.plot.getPlotItem().viewRange()
        self.info.setPos(x0, y1)
