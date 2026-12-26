"""Multi-frequency hop area (decision C4, formerly "TimeScan").

Up to 6 frequencies A … F (typed in or from favourites), a freely editable sequence in which a
frequency may appear any number of times (``A B A C``), repetitions or endless, delay between
rounds and an optional question after every round. Live: the latest spectrum of every
frequency overlaid, and the peak wavelength of every frequency over time.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frsuite.acquisition.events import SweepAcquired
from frsuite.acquisition.plan import MAX_HOP_FREQUENCIES, HopPlan, PlanError
from frsuite.apps.measure.control_bar import format_duration
from frsuite.apps.measure.live_eval import quantity_value
from frsuite.core.favorites import FavoriteStore
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import make_plot, pen
from frsuite.gui_common.tooltips import set_tip

__all__ = ["HopArea", "parse_sequence"]


def parse_sequence(text: str, n: int) -> list[int] | None:
    """``"A B A C"`` (also ``"ABAC"``, ``"A,B"``) → ``[0, 1, 0, 2]``; empty → ``None``.

    Raises:
        PlanError: Unknown letters.
    """
    letters = [c for c in text.upper() if c.isalpha()]
    if not letters:
        return None
    bad = sorted({c for c in letters if not 0 <= ord(c) - ord("A") < n})
    if bad:
        raise PlanError([f"the sequence uses {', '.join(bad)}, but only {n} frequencies are set"])
    return [ord(c) - ord("A") for c in letters]


class HopArea(QWidget):
    """Inputs and live view of the multi-frequency hop."""

    def __init__(self, favorites: FavoriteStore, parent: QWidget | None = None) -> None:
        """Create the area."""
        super().__init__(parent)
        self.favorites = favorites
        grid = QGridLayout()
        self.use: list[QCheckBox] = []
        self.freq: list[QDoubleSpinBox] = []
        self.fav: list[QComboBox] = []
        for i in range(MAX_HOP_FREQUENCIES):
            use = QCheckBox(HopPlan.letter(i))
            use.setChecked(i < 2)
            spin = QDoubleSpinBox()
            spin.setDecimals(6)
            spin.setRange(0.000001, 30e6)
            spin.setSuffix(" Hz")
            spin.setValue(200032.0 + i * 0.22)
            fav = QComboBox()
            set_tip(fav, "hop.favorite")
            fav.activated.connect(lambda idx, k=i: self._take_fav(k, idx))
            set_tip(use, "hop.use")
            set_tip(spin, "hop.frequency")
            grid.addWidget(use, i, 0)
            grid.addWidget(spin, i, 1)
            grid.addWidget(fav, i, 2)
            self.use.append(use)
            self.freq.append(spin)
            self.fav.append(fav)
        self.sequence = QLineEdit()
        self.sequence.setPlaceholderText("empty = A B C … in order; e.g. A B A C")
        set_tip(self.sequence, "hop.sequence")
        self.rounds = QSpinBox()
        self.rounds.setRange(1, 1_000_000)
        self.rounds.setValue(10)
        self.endless = QCheckBox("Endless (until stopped)")
        self.delay = QDoubleSpinBox()
        self.delay.setRange(0.0, 86400.0)
        self.delay.setSuffix(" s")
        set_tip(self.delay, "hop.delay")
        self.ask = QCheckBox("Ask after every round whether to continue")
        set_tip(self.rounds, "hop.rounds")
        set_tip(self.endless, "hop.endless")
        set_tip(self.ask, "hop.ask")
        self.preview = QLabel("")
        self.preview.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Sequence:", self.sequence)
        rr = QHBoxLayout()
        rr.addWidget(self.rounds)
        rr.addWidget(self.endless)
        form.addRow("Rounds:", rr)
        form.addRow("Delay between rounds:", self.delay)
        form.addRow(self.ask)
        form.addRow(self.preview)

        self.spectra_plot = make_plot(
            "Wavelength [nm]", "Power [dBm]", "Latest spectrum per frequency"
        )
        add_plot_help(self.spectra_plot, "Running frequency hop")
        self.spectra_plot.addLegend(offset=(5, 5))
        self.trend_plot = make_plot(
            "Time [s]", "Peak wavelength [nm]", "Peak wavelength per frequency"
        )
        add_plot_help(self.trend_plot, "Running frequency hop")
        self.trend_plot.addLegend(offset=(5, 5))
        self.spec_curves: dict[int, Any] = {}
        self.trend_curves: dict[int, Any] = {}
        self.trend: dict[int, list[tuple[float, float]]] = {}
        self.t0: float | None = None
        self.sweep_s = 1.5

        inputs = QWidget()
        il = QVBoxLayout(inputs)
        il.setContentsMargins(0, 0, 0, 0)
        il.addLayout(grid)
        il.addLayout(form)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(inputs)
        split.addWidget(self.spectra_plot)
        split.addWidget(self.trend_plot)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(split)

        for w in (*self.use, self.endless, self.ask):
            w.toggled.connect(self.update_preview)
        for s in (*self.freq, self.delay):
            s.valueChanged.connect(self.update_preview)
        self.rounds.valueChanged.connect(self.update_preview)
        self.sequence.textChanged.connect(self.update_preview)
        self.endless.toggled.connect(lambda on: self.rounds.setEnabled(not on))
        self.refresh_favorites()
        self.update_preview()

    # ------------------------------------------------------------------ inputs
    def refresh_favorites(self) -> None:
        """Fill the favourite lists."""
        for box in self.fav:
            box.clear()
            box.addItem("★", None)
            for f in self.favorites:
                box.addItem(f.label(), f.frequency_hz)

    def _take_fav(self, k: int, index: int) -> None:
        hz = self.fav[k].itemData(index)
        if hz is not None:
            self.freq[k].setValue(float(hz))
            self.use[k].setChecked(True)
        self.fav[k].setCurrentIndex(0)

    def frequencies(self) -> list[float]:
        """Ticked frequencies (rows A, B, … ticked from the top)."""
        return [
            round(s.value(), 6) for u, s in zip(self.use, self.freq, strict=True) if u.isChecked()
        ]

    def plan(self, base: dict[str, dict[str, Any]]) -> HopPlan:
        """The plan for the current inputs.

        Raises:
            PlanError: Invalid inputs.
        """
        ticked = [u.isChecked() for u in self.use]
        n = sum(ticked)
        if ticked[:n] != [True] * n:
            raise PlanError(["tick the frequencies from A downwards without gaps"])
        freqs = self.frequencies()
        p = HopPlan(
            freqs,
            parse_sequence(self.sequence.text(), len(freqs)),
            None if self.endless.isChecked() else self.rounds.value(),
            self.delay.value(),
            self.ask.isChecked(),
            base,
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
        seq = " → ".join(HopPlan.letter(i) for i in p.order)
        if p.rounds is None:
            self.preview.setText(f"Round: {seq}; endless until stopped")
            return
        n = p.planned_steps or 0
        est = n * self.sweep_s + (p.rounds - 1) * p.delay_s
        self.preview.setText(f"Round: {seq}; {n} sweeps, about {format_duration(est)}")

    def set_locked(self, locked: bool) -> None:
        """Lock the inputs while a measurement runs."""
        for w in (
            *self.use,
            *self.freq,
            *self.fav,
            self.sequence,
            self.endless,
            self.delay,
            self.ask,
        ):
            w.setEnabled(not locked)
        self.rounds.setEnabled(not locked and not self.endless.isChecked())

    def state(self) -> dict[str, Any]:
        """Inputs for ``measure.json``."""
        return {
            "use": [u.isChecked() for u in self.use],
            "freq": [s.value() for s in self.freq],
            "sequence": self.sequence.text(),
            "rounds": self.rounds.value(),
            "endless": self.endless.isChecked(),
            "delay": self.delay.value(),
            "ask": self.ask.isChecked(),
        }

    def restore(self, state: dict[str, Any]) -> None:
        """Restore :meth:`state`."""
        for u, v in zip(self.use, state.get("use") or [], strict=False):
            u.setChecked(bool(v))
        for s, v in zip(self.freq, state.get("freq") or [], strict=False):
            if isinstance(v, int | float):
                s.setValue(float(v))
        self.sequence.setText(str(state.get("sequence", "")))
        if isinstance(state.get("rounds"), int):
            self.rounds.setValue(state["rounds"])
        self.endless.setChecked(bool(state.get("endless", False)))
        if isinstance(state.get("delay"), int | float):
            self.delay.setValue(float(state["delay"]))
        self.ask.setChecked(bool(state.get("ask", False)))

    # ------------------------------------------------------------------ live view
    def reset(self) -> None:
        """Clear both plots."""
        for c in (*self.spec_curves.values(), *self.trend_curves.values()):
            c.setData([], [])
        self.trend.clear()
        self.t0 = None

    def _group(self, ev: SweepAcquired, freqs: list[float]) -> int | None:
        f = quantity_value(ev.record, "generator", "frequency", "Hz")
        if f is None or not freqs:
            return None
        k = int(np.argmin([abs(f - x) for x in freqs]))
        return k if abs(freqs[k] - f) <= 1e-3 + 1e-6 * abs(f) else None

    def on_sweep(self, ev: SweepAcquired, freqs: list[float]) -> None:
        """Show a new sweep of the running hop (``freqs`` = frequencies of the plan)."""
        k = self._group(ev, freqs)
        if k is None:
            return
        letter = HopPlan.letter(k)
        if ev.spectrum is not None:
            if k not in self.spec_curves:
                self.spec_curves[k] = self.spectra_plot.plot([], [], pen=pen(k), name=letter)
            self.spec_curves[k].setData(ev.spectrum[:, 0], ev.spectrum[:, 1])
        q = ev.record.results.get("peak_wavelength_raw")
        if q is None or not q.ok:
            return
        now = time.monotonic()
        if self.t0 is None:
            self.t0 = now
        self.trend.setdefault(k, []).append((now - self.t0, float(q.value)))  # type: ignore[arg-type]
        if k not in self.trend_curves:
            self.trend_curves[k] = self.trend_plot.plot(
                [],
                [],
                pen=pen(k),
                symbol="o",
                symbolSize=5,
                symbolBrush=pen(k).color(),
                name=letter,
            )
        data = np.asarray(self.trend[k])
        self.trend_curves[k].setData(data[:, 0], data[:, 1])
