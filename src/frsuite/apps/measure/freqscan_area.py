"""Frequency scan area: start/stop/step, live peak plot over frequency and the peak table.

Does not need live mode (decision C1). Every sweep is saved immediately; a stopped or
interrupted scan keeps its data and can be resumed (decisions D2/D3).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from frsuite.acquisition.events import SweepAcquired
from frsuite.acquisition.plan import (
    AdaptiveScanPlan,
    FoundPeak,
    FrequencyScanPlan,
    PlanError,
    pulse_window_hz,
)
from frsuite.analysis.resonator import frequency_from_length, length_from_frequency
from frsuite.apps.measure.control_bar import format_duration
from frsuite.apps.measure.live_eval import quantity_value
from frsuite.core.favorites import FavoriteStore
from frsuite.core.settings import Settings
from frsuite.gui_common.beta import beta_badge
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import make_plot, pen
from frsuite.gui_common.tooltips import set_tip

__all__ = ["FrequencyScanArea"]


def _freq_spin() -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setDecimals(6)
    s.setRange(0.0, 30e6)
    s.setSuffix(" Hz")
    s.setKeyboardTracking(False)
    return s


class FrequencyScanArea(QWidget):
    """Inputs and live view of the frequency scan.

    Args:
        favorites: Favourite frequencies.
        settings: Program settings.
        fiber_length: Returns the fiber length in m (``None`` = not entered).
    """

    frequency_requested = Signal(float)
    message = Signal(str, str)

    def __init__(
        self,
        favorites: FavoriteStore,
        settings: Settings,
        fiber_length: Callable[[], float | None] = lambda: None,
        parent: QWidget | None = None,
    ) -> None:
        """Create the area."""
        super().__init__(parent)
        self._fiber_length = fiber_length
        self.favorites = favorites
        self.settings = settings
        self.start = _freq_spin()
        self.stop = _freq_spin()
        self.step = _freq_spin()
        set_tip(self.start, "fscan.start")
        set_tip(self.stop, "fscan.stop")
        set_tip(self.step, "fscan.step")
        self.start.setValue(200000.0)
        self.stop.setValue(200060.0)
        self.step.setValue(1.0)
        self.step.setMinimum(0.000001)
        self.repeats = QSpinBox()
        self.repeats.setRange(1, 1000)
        set_tip(self.repeats, "fscan.repeats")
        self.fav_start = QComboBox()
        self.fav_stop = QComboBox()
        for box in (self.fav_start, self.fav_stop):
            set_tip(box, "fscan.favorite")
        self.period_btn = QPushButton("Whole period")
        set_tip(self.period_btn, "fscan.period")
        self.adaptive = QCheckBox("Adaptive: coarse first, then fine only where it lases")
        set_tip(self.adaptive, "fscan.adaptive")
        self.fine_step = _freq_spin()
        self.fine_step.setMinimum(0.000001)
        self.fine_step.setValue(0.1)
        set_tip(self.fine_step, "fscan.fine_step")
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(0.1, 80.0)
        self.threshold.setValue(6.0)
        self.threshold.setSuffix(" dB")
        set_tip(self.threshold, "fscan.threshold")
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0.0, 100.0)
        self.margin.setDecimals(1)
        self.margin.setValue(1.0)
        self.margin.setSuffix(" coarse steps")
        set_tip(self.margin, "fscan.margin")
        self.passes = QSpinBox()
        self.passes.setRange(1, 6)
        set_tip(self.passes, "fscan.passes")
        self.search = QCheckBox("Shorten the pulse:")
        set_tip(self.search, "fscan.search")
        self.pulse_start = QDoubleSpinBox()
        self.pulse_end = QDoubleSpinBox()
        for spin, ns, tip in (
            (self.pulse_start, 200.0, "fscan.pulse_start"),
            (self.pulse_end, 45.0, "fscan.pulse_end"),
        ):
            spin.setRange(1.0, 100000.0)
            spin.setDecimals(1)
            spin.setValue(ns)
            spin.setSuffix(" ns")
            spin.setKeyboardTracking(False)
            set_tip(spin, tip)
        self.preview = QLabel("")
        self.preview.setWordWrap(True)

        form = QFormLayout()
        r1 = QHBoxLayout()
        r1.addWidget(self.start, 1)
        r1.addWidget(self.fav_start)
        r2 = QHBoxLayout()
        r2.addWidget(self.stop, 1)
        r2.addWidget(self.period_btn)
        r2.addWidget(self.fav_stop)
        form.addRow("Start:", r1)
        form.addRow("Stop:", r2)
        form.addRow("Step:", self.step)
        form.addRow("Sweeps per frequency:", self.repeats)
        ra = QHBoxLayout()
        ra.addWidget(self.adaptive, 1)
        ra.addWidget(beta_badge("adaptive_scan"))
        form.addRow(ra)
        fine = QHBoxLayout()
        fine.addWidget(self.fine_step, 1)
        fine.addWidget(QLabel("above background:"))
        fine.addWidget(self.threshold)
        fine.addWidget(QLabel("margin:"))
        fine.addWidget(self.margin)
        form.addRow("Fine step:", fine)
        narrow = QHBoxLayout()
        narrow.addWidget(self.passes)
        narrow.addWidget(self.search)
        narrow.addWidget(self.pulse_start, 1)
        narrow.addWidget(QLabel("to"))
        narrow.addWidget(self.pulse_end, 1)
        form.addRow("Fine passes:", narrow)
        form.addRow(self.preview)

        self.plot = make_plot("Frequency [Hz]", "Peak power [dBm]")
        add_plot_help(self.plot, "Running frequency scan")
        self.plot.addLegend(offset=(-5, 5))
        self.curves: list[Any] = []
        self.x_axis = QComboBox()
        self.x_axis.addItems(["Frequency [Hz]", "Peak wavelength [nm]", "Length [m]"])
        set_tip(self.x_axis, "fscan.x_axis")
        self.peaks_only = QCheckBox("Strongest per frequency")
        set_tip(self.peaks_only, "fscan.peaks_only")
        clear = QPushButton("Clear view")
        set_tip(clear, "fscan.clear")
        bar = QHBoxLayout()
        bar.addWidget(QLabel("X axis:"))
        bar.addWidget(self.x_axis)
        bar.addWidget(self.peaks_only)
        bar.addStretch(1)
        bar.addWidget(clear)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["Frequency [Hz]", "Peak λ [nm]", "Peak [dBm]", "Length [m]"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addLayout(form)
        tl.addLayout(bar)
        tl.addWidget(self.plot, 1)
        self.found = QComboBox()
        set_tip(self.found, "fscan.found")
        self.goto_btn = QPushButton("Go to")
        set_tip(self.goto_btn, "fscan.goto")
        self.found_row = QWidget()
        fl = QHBoxLayout(self.found_row)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(QLabel("Found:"))
        fl.addWidget(self.found, 1)
        fl.addWidget(self.goto_btn)
        self.found_row.setVisible(False)
        tl.addWidget(self.found_row)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(top)
        split.addWidget(self.table)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(split)

        self.rows: list[tuple[float, float, float, float]] = []
        self.sweep_s = 1.5
        for w in (
            self.start,
            self.stop,
            self.step,
            self.fine_step,
            self.threshold,
            self.margin,
            self.passes,
            self.pulse_start,
            self.pulse_end,
        ):
            w.valueChanged.connect(self.update_preview)
        self.search.toggled.connect(self._adaptive_toggled)
        self.period_btn.clicked.connect(self.whole_period)
        self.goto_btn.clicked.connect(self._go_to)
        self.repeats.valueChanged.connect(self.update_preview)
        self.adaptive.toggled.connect(self._adaptive_toggled)
        self.fav_start.activated.connect(lambda i: self._take_fav(self.fav_start, self.start, i))
        self.fav_stop.activated.connect(lambda i: self._take_fav(self.fav_stop, self.stop, i))
        self.x_axis.currentIndexChanged.connect(self._redraw)
        self.peaks_only.toggled.connect(self._redraw)
        clear.clicked.connect(self.reset)
        self.refresh_favorites()
        self._locked = False
        self._adaptive_toggled()

    # ------------------------------------------------------------------ inputs
    def _adaptive_toggled(self) -> None:
        on = self.adaptive.isChecked() and not self._locked
        for w in (self.fine_step, self.threshold, self.margin, self.passes, self.search):
            w.setEnabled(on)
        for w in (self.pulse_start, self.pulse_end):
            w.setEnabled(on and self.search.isChecked())
        self.update_preview()

    def fundamental_hz(self) -> float | None:
        """Round-trip frequency f₀ from the fiber length."""
        length = self._fiber_length()
        if not length or length <= 0:
            return None
        return float(
            frequency_from_length(
                length,
                float(self.settings.get("analysis.group_index")),
                str(self.settings.get("analysis.resonator_type")),
            )
        )

    def whole_period(self) -> bool:
        """Set *Stop* so that the scan covers every position of the resonator once."""
        f0 = self.fundamental_hz()
        if f0 is None:
            self.message.emit(
                "info",
                "Enter the fiber length under Measurement settings first; the length of one "
                "period follows from it.",
            )
            return False
        self.stop.setValue(self.start.value() + f0)
        if self.adaptive.isChecked() and self.search.isChecked():
            window = pulse_window_hz(self.start.value(), self.pulse_start.value() * 1e-9, f0)
            self.step.setValue(float(f"{window / 2:.2g}"))
        return True

    def _go_to(self) -> None:
        hz = self.found.currentData()
        if hz is not None:
            self.frequency_requested.emit(float(hz))

    def show_found(self, peaks: Sequence[FoundPeak]) -> None:
        """List the result of an adaptive scan."""
        self.found.clear()
        for p in sorted(peaks, key=lambda p: -p.peak_dbm):
            self.found.addItem(p.text(), p.frequency_hz)
        self.found_row.setVisible(bool(peaks))

    def refresh_favorites(self) -> None:
        """Fill the favourite lists."""
        for box in (self.fav_start, self.fav_stop):
            box.clear()
            box.addItem("★", None)
            for fav in self.favorites:
                box.addItem(fav.label(), fav.frequency_hz)

    @staticmethod
    def _take_fav(box: QComboBox, spin: QDoubleSpinBox, index: int) -> None:
        hz = box.itemData(index)
        if hz is not None:
            spin.setValue(float(hz))
        box.setCurrentIndex(0)

    def plan(self, base: dict[str, dict[str, Any]]) -> FrequencyScanPlan:
        """The plan for the current inputs.

        Raises:
            PlanError: Invalid inputs.
        """
        scan = (
            self.start.value(),
            self.stop.value(),
            self.step.value(),
            base,
            self.repeats.value(),
        )
        p = (
            AdaptiveScanPlan(
                *scan,
                self.fine_step.value(),
                self.threshold.value(),
                self.margin.value(),
                self.passes.value(),
                *(
                    (self.pulse_start.value() * 1e-9, self.pulse_end.value() * 1e-9)
                    if self.search.isChecked()
                    else (None, None)
                ),
            )
            if self.adaptive.isChecked()
            else FrequencyScanPlan(*scan)
        )
        p.check()
        return p

    def update_preview(self) -> None:
        """Number of sweeps and estimated duration."""
        try:
            p = self.plan({})
        except PlanError as exc:
            self.preview.setText(f"<span style='color:#a00000'>{exc}</span>")
            return
        n = p.planned_steps
        settle = float(self.settings.get("timing.settling_time_s"))
        est = n * self.sweep_s + len(p.frequencies_hz) * settle
        text = (
            f"{len(p.frequencies_hz)} frequencies, {n} sweeps, about {format_duration(est)} "
            f"(at {self.sweep_s:.1f} s per sweep)"
        )
        if isinstance(p, AdaptiveScanPlan):
            span = abs(p.stop_hz - p.start_hz)
            full = (int(span / p.fine_step_hz) + 1) * p.repeats
            text = (
                f"Coarse pass: {text}, then the fine passes in the windows found. A complete "
                f"scan with the fine step would need {full} sweeps, about "
                f"{format_duration(full * (self.sweep_s + settle))}. Windows narrower than the "
                "coarse step can be missed."
            )
            text += self._pulse_preview(p)
        self.preview.setText(text)

    def _pulse_preview(self, p: AdaptiveScanPlan) -> str:
        """Pulse per pass, and whether the coarse step fits the first pulse."""
        pulses = [p.pulse_of(k) for k in range(p.passes + 1)]
        if pulses[0] is None:
            return ""
        text = "<br>Pulses: " + ", ".join(
            f"{(pulse or 0) * 1e9:.4g} ns (step {abs(p.step_of(k)):.3g} Hz)"
            for k, pulse in enumerate(pulses)
        )
        f0 = self.fundamental_hz()
        if f0 is None:
            return text + ". With the fiber length the program also checks the coarse step."
        window = pulse_window_hz(min(p.start_hz, p.stop_hz), pulses[0], f0)
        if abs(p.step_hz) > window:
            text += (
                f"<br><span style='color:#a00000'>The coarse step is too large: with the first "
                f"pulse a window reaches at most ±{window:.3g} Hz.</span>"
            )
        else:
            text += f". With the first pulse a window reaches at most ±{window:.3g} Hz."
        return text

    def set_locked(self, locked: bool) -> None:
        """Lock the inputs while a measurement runs."""
        self._locked = locked
        for w in (self.start, self.stop, self.step, self.repeats, self.fav_start, self.fav_stop):
            w.setEnabled(not locked)
        self.period_btn.setEnabled(not locked)
        self.goto_btn.setEnabled(not locked)
        self.adaptive.setEnabled(not locked)
        self._adaptive_toggled()

    def state(self) -> dict[str, Any]:
        """Inputs for ``measure.json``."""
        return {
            "start": self.start.value(),
            "stop": self.stop.value(),
            "step": self.step.value(),
            "repeats": self.repeats.value(),
            "adaptive": self.adaptive.isChecked(),
            "fine_step": self.fine_step.value(),
            "threshold": self.threshold.value(),
            "margin": self.margin.value(),
            "passes": self.passes.value(),
            "search": self.search.isChecked(),
            "pulse_start": self.pulse_start.value(),
            "pulse_end": self.pulse_end.value(),
        }

    def restore(self, state: dict[str, Any]) -> None:
        """Restore :meth:`state`."""
        for key, w in (
            ("start", self.start),
            ("stop", self.stop),
            ("step", self.step),
            ("fine_step", self.fine_step),
            ("threshold", self.threshold),
            ("margin", self.margin),
            ("pulse_start", self.pulse_start),
            ("pulse_end", self.pulse_end),
        ):
            if isinstance(state.get(key), int | float):
                w.setValue(float(state[key]))
        if isinstance(state.get("repeats"), int):
            self.repeats.setValue(state["repeats"])
        if isinstance(state.get("passes"), int):
            self.passes.setValue(state["passes"])
        self.search.setChecked(bool(state.get("search", False)))
        self.adaptive.setChecked(bool(state.get("adaptive", False)))

    # ------------------------------------------------------------------ live view
    def reset(self) -> None:
        """Clear plot and table."""
        self.rows.clear()
        self.table.setRowCount(0)
        self.show_found([])
        self._redraw()

    def on_sweep(self, ev: SweepAcquired) -> None:
        """Add the raw peak of a sweep."""
        rec = ev.record
        f = quantity_value(rec, "generator", "frequency", "Hz")
        q_nm = rec.results.get("peak_wavelength_raw")
        q_db = rec.results.get("peak_power_raw")
        if f is None or q_nm is None or q_db is None or not q_nm.ok or not q_db.ok:
            return
        nm, db = float(q_nm.value), float(q_db.value)  # type: ignore[arg-type]
        pulse = quantity_value(rec, "generator", "pulse_width", "ns")
        self.rows.append((f, nm, db, round(pulse, 2) if pulse is not None else 0.0))
        length = self._length(np.array([f]))[0]
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, text in enumerate((f"{f:.6f}", f"{nm:.4f}", f"{db:.2f}", f"{length:.2f}")):
            self.table.setItem(r, c, QTableWidgetItem(text))
        self.table.scrollToBottom()
        self._redraw()

    def _length(self, f: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
        return length_from_frequency(
            f,
            float(self.settings.get("analysis.group_index")),
            str(self.settings.get("analysis.resonator_type")),
        )

    def _redraw(self) -> None:
        item = self.plot.getPlotItem()
        for curve in self.curves:
            item.removeItem(curve)
        self.curves = []
        if not self.rows:
            return
        rows = np.asarray(self.rows)
        item.setLabel("bottom", self.x_axis.currentText())
        # one curve per pulse width: levels of different pulses are not comparable
        pulses = list(dict.fromkeys(rows[:, 3].tolist()))
        for i, pulse in enumerate(pulses):
            data = rows[rows[:, 3] == pulse]
            if self.peaks_only.isChecked():
                best: dict[float, np.ndarray[Any, Any]] = {}
                for row in data:
                    if row[0] not in best or row[2] > best[row[0]][2]:
                        best[row[0]] = row
                data = np.asarray(list(best.values()))
            data = data[np.argsort(data[:, 0], kind="stable")]  # the fine pass comes afterwards
            mode = self.x_axis.currentIndex()
            x = data[:, 0] if mode == 0 else data[:, 1] if mode == 1 else self._length(data[:, 0])
            name = f"{pulse:g} ns" if len(pulses) > 1 else None
            self.curves.append(
                self.plot.plot(x, data[:, 2], pen=pen(i), symbol="o", symbolSize=4, name=name)
            )
