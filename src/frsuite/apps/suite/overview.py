"""Overview tab: all instruments at a glance (OSA spectrum, scope, function generator).

A dashboard of tiles that only shows what the measurement tab and the scope view already
receive, so it never talks to the instruments behind the engine's back:

* **OSA**: the last spectrum (small) with peak, level, width and total power.
* **Scope**: the last traces (recorded with every sweep, or the scope's own "Live").
* **Function generator**: frequency, pulse width, amplitude, offset and output as read back
  with every sweep; "Read" asks the generator directly when no measurement runs; ± steps
  the frequency like the frequency control.
* **Key figures**: peak wavelength and peak power with their trends.
* **Instruments**: connection state of every role, "Connect all".

"Live (all instruments)" starts the live mode of the measurement tab with every connected
instrument: each sweep also reads the recorded scope channels and the generator settings, so
all tiles update together. Nothing here evaluates data; that is the analysis tab.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from typing import Any

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.acquisition.engine import GENERATOR_SETTINGS
from frsuite.acquisition.events import EngineState, SweepAcquired
from frsuite.apps.measure.live_eval import LiveValues
from frsuite.apps.measure.measure_tab import MeasurementTab
from frsuite.apps.measure.spectrum_view import format_power
from frsuite.apps.measure.tiles import Tile, _fmt
from frsuite.core.model import Quantity, Status
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import decimate, make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.instruments.procedures import SCOPE_CHANNELS

__all__ = ["DashTile", "OverviewTab", "format_quantity"]

log = logging.getLogger(__name__)

ROLE_LABELS = {
    "osa": "OSA",
    "generator": "Function generator",
    "scope": "Oscilloscope",
    "manual": "Manual (power supply)",
}
GENERATOR_LABELS = {
    "frequency": ("Frequency", "Hz", ".6f"),
    "pulse_width": ("Pulse width", "ns", ".2f"),
    "amplitude": ("Amplitude", "V", ".3f"),
    "offset": ("Offset", "V", ".3f"),
    "output": ("Output", "", ""),
}


def format_quantity(q: Quantity | None, unit: str, fmt: str, switch: bool = False) -> str:
    """Readback value as text (``-`` if unknown; ``switch``: ON/OFF)."""
    if q is None or not q.ok:
        return "-"
    if isinstance(q.value, bool) or switch:
        on = q.value
        if isinstance(on, str):
            on = on.strip().upper() in ("1", "ON", "TRUE")
        return "ON" if on else "OFF"
    if not unit:
        return str(q.value)
    try:
        v = q.to(unit) if q.unit else q.value
    except (ValueError, TypeError):
        return f"{q.value} {q.unit}"
    return f"{float(v):{fmt}} {unit}" if isinstance(v, int | float) else str(v)


class DashTile(QFrame):
    """A tile with title, state dot, an "Open" button and a body."""

    def __init__(self, title: str, open_slot: Callable[[], object] | None = None) -> None:
        """Create the tile."""
        super().__init__()
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.dot = QLabel("●")
        self.title = QLabel(f"<b>{title}</b>")
        self.state = QLabel("")
        self.state.setStyleSheet("color: gray;")
        head = QHBoxLayout()
        head.addWidget(self.dot)
        head.addWidget(self.title)
        head.addWidget(self.state, 1)
        if open_slot is not None:
            btn = QPushButton("Open")
            set_tip(btn, "overview.open")
            btn.clicked.connect(open_slot)
            head.addWidget(btn)
        self.body = QVBoxLayout()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 6)
        lay.addLayout(head)
        lay.addLayout(self.body, 1)
        self.set_state(False, "")

    def set_state(self, ok: bool | None, text: str) -> None:
        """Green (ok), grey (off) or red (``None`` = error) dot and a short text."""
        color = "#2ca02c" if ok else ("#d62728" if ok is None else "#9a9a9a")
        self.dot.setStyleSheet(f"color: {color};")
        self.state.setText(text)


class OverviewTab(QWidget):
    """Dashboard of all instruments.

    Args:
        measure: The measurement tab (source of sweeps, live mode, frequency control).
        show_panel: Show a dock panel by key (``scope``, ``instruments`` ...).
        show_measure: Switch to the measurement tab.
    """

    def __init__(
        self,
        measure: MeasurementTab,
        show_panel: Callable[[str], None],
        show_measure: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        """Create the tab."""
        super().__init__(parent)
        self.measure = measure
        self.manager = measure.manager
        self.generator: dict[str, Quantity] = {}

        # top bar
        self.live = QPushButton("▶ Live (all instruments)")
        self.live.setMinimumHeight(32)
        self.live.setStyleSheet("font-weight: bold;")
        self.stop = QPushButton("■ Stop")
        self.stop.setMinimumHeight(32)
        connect = QPushButton("Connect all")
        self.status = QLabel("")
        set_tip(self.live, "overview.live")
        set_tip(self.stop, "overview.stop")
        set_tip(connect, "overview.connect")
        bar = QHBoxLayout()
        bar.addWidget(self.live)
        bar.addWidget(self.stop)
        bar.addWidget(connect)
        bar.addSpacing(12)
        bar.addWidget(self.status, 1)

        # OSA tile
        self.osa_tile = DashTile("OSA - spectrum", show_measure)
        self.osa_plot = make_plot("Wavelength [nm]", "Level [dBm]")
        add_plot_help(self.osa_plot, "Instrument window and overview")
        self.osa_curve = self.osa_plot.plot([], [], pen=pen(0, 1.2))
        self.osa_values = QLabel("-")
        self.osa_values.setWordWrap(True)
        self.osa_values.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.osa_tile.body.addWidget(self.osa_plot, 1)
        self.osa_tile.body.addWidget(self.osa_values)

        # scope tile
        self.scope_tile = DashTile("Oscilloscope", lambda: show_panel("scope"))
        self.scope_plot = make_plot("Time [ns]", "Voltage [V]")
        add_plot_help(self.scope_plot, "Instrument window and overview")
        self.scope_plot.addLegend(offset=(5, 5))
        self.scope_curves = {
            ch: self.scope_plot.plot([], [], pen=pen(i, 1.2), name=ch)
            for i, ch in enumerate(SCOPE_CHANNELS)
        }
        self.scope_live = QCheckBox("Scope live (outside measurements)")
        set_tip(self.scope_live, "overview.scope_live")
        self.scope_tile.body.addWidget(self.scope_plot, 1)
        self.scope_tile.body.addWidget(self.scope_live)

        # generator tile
        self.gen_tile = DashTile("Function generator", lambda: show_panel("control"))
        self.gen_freq = QLabel("-")
        self.gen_freq.setStyleSheet("font-size: 20pt; font-weight: bold;")
        self.gen_freq.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid = QGridLayout()
        self.gen_labels: dict[str, QLabel] = {}
        for row, key in enumerate(k for k in GENERATOR_SETTINGS if k != "frequency"):
            title = GENERATOR_LABELS.get(key, (key, "", ""))[0]
            value = QLabel("-")
            grid.addWidget(QLabel(title + ":"), row, 0)
            grid.addWidget(value, row, 1)
            self.gen_labels[key] = value
        minus = QPushButton("−")
        plus = QPushButton("+")
        read = QPushButton("Read")
        for b in (minus, plus):
            b.setFixedWidth(34)
        set_tip(minus, "overview.minus")
        set_tip(plus, "overview.plus")
        set_tip(read, "overview.read")
        self.step_label = QLabel("")
        gb = QHBoxLayout()
        gb.addWidget(minus)
        gb.addWidget(plus)
        gb.addWidget(self.step_label)
        gb.addStretch(1)
        gb.addWidget(read)
        self.gen_tile.body.addWidget(self.gen_freq)
        self.gen_tile.body.addLayout(grid)
        self.gen_tile.body.addStretch(1)
        self.gen_tile.body.addLayout(gb)

        # key figures and instruments
        self.fig_tile = DashTile("Key figures")
        self.fig_tile.dot.setVisible(False)
        self.peak_tile = Tile("Peak wavelength", lambda x: _fmt(x, ".4f", "nm"))
        self.level_tile = Tile("Peak power", lambda x: _fmt(x, ".2f", "dBm"))
        figs = QHBoxLayout()
        figs.addWidget(self.peak_tile)
        figs.addWidget(self.level_tile)
        self.fig_tile.body.addLayout(figs)
        self.inst_labels: dict[str, QLabel] = {}
        ig = QGridLayout()
        for row, (role, label) in enumerate(ROLE_LABELS.items()):
            dot = QLabel("●")
            text = QLabel("")
            text.setStyleSheet("color: gray;")
            ig.addWidget(dot, row, 0)
            ig.addWidget(QLabel(label), row, 1)
            ig.addWidget(text, row, 2)
            self.inst_labels[role] = dot
            self.inst_labels[role + "_text"] = text
        ig.setColumnStretch(2, 1)
        self.fig_tile.body.addLayout(ig)
        self.fig_tile.body.addStretch(1)

        tiles = QGridLayout()
        tiles.addWidget(self.osa_tile, 0, 0)
        tiles.addWidget(self.scope_tile, 0, 1)
        tiles.addWidget(self.gen_tile, 1, 0)
        tiles.addWidget(self.fig_tile, 1, 1)
        tiles.setRowStretch(0, 3)
        tiles.setRowStretch(1, 2)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(bar)
        lay.addLayout(tiles, 1)

        self.live.clicked.connect(self.start_live)
        self.stop.clicked.connect(measure.stop)
        connect.clicked.connect(self.connect_all)
        minus.clicked.connect(lambda: self.step_frequency(-1))
        plus.clicked.connect(lambda: self.step_frequency(+1))
        read.clicked.connect(self.read_generator)
        self.scope_live.toggled.connect(measure.scope.live.setChecked)
        measure.scope.live.toggled.connect(self._scope_live_changed)
        measure.sweep_shown.connect(self.on_sweep)
        measure.scope.updated.connect(self._draw_scope)
        measure.bridge.received.connect(self._on_event)
        measure.frequency.step.currentIndexChanged.connect(lambda _i: self._show_step())
        self.manager.changed.connect(lambda _r: self.update_instruments())
        self._show_step()
        self.update_instruments()
        self._set_running(False)

    # ------------------------------------------------------------------ control
    def start_live(self) -> bool:
        """Start the live mode of the measurement tab (all connected instruments)."""
        if self.measure.busy:
            return False
        self.measure.control.set_mode("live")
        return self.measure.start()

    def connect_all(self) -> None:
        """Connect every role that is not connected (in worker threads)."""
        for role, cfg in self.manager.roles.items():
            if cfg.instrument is None and cfg.profile:
                self.manager.connect_role(role)

    def _show_step(self) -> None:
        self.step_label.setText(f"step {self.measure.frequency.step.currentText()}")

    def step_frequency(self, sign: int) -> None:
        """± one step of the frequency control (sent like the frequency control does)."""
        fc = self.measure.frequency
        step = float(fc.step.currentData())
        base = fc.spin.value()
        q = self.generator.get("frequency")
        if q is not None and q.ok:
            with contextlib.suppress(ValueError, TypeError):
                v = q.to("Hz") if q.unit else q.value
                if isinstance(v, int | float):
                    base = float(v)
        fc.spin.setValue(base + sign * step)
        self.measure.set_frequency(fc.spin.value())

    def read_generator(self) -> None:
        """Read the generator settings directly (only outside measurements)."""
        from frsuite.gui_common.worker import run_async
        from frsuite.instruments.procedures import read_settings

        if self.measure.busy:
            return
        gen = self.manager.connected().get("generator")
        if gen is None:
            self.gen_tile.set_state(False, "not connected")
            return

        def work() -> dict[str, Quantity]:
            return read_settings(gen, [k for k in GENERATOR_SETTINGS if gen.has("get_" + k)])

        def done(values: dict[str, Quantity]) -> None:
            self.show_generator(values)
            bad = [f"{k} ({q.reason})" for k, q in values.items() if q.status is Status.READ_FAILED]
            if bad:
                self.measure.message.emit(
                    "error", "Function generator: could not be read: " + "; ".join(bad)
                )

        def failed(exc: BaseException, _tb: str) -> None:
            self.gen_tile.set_state(None, f"read failed: {exc}")
            self.measure.message.emit("error", f"Function generator: read failed: {exc}")

        run_async(work, done, failed, serial=True)

    # ------------------------------------------------------------------ updates
    def _set_running(self, running: bool) -> None:
        self.live.setEnabled(not running)
        self.stop.setEnabled(running)

    def _on_event(self, ev: Any) -> None:
        from frsuite.acquisition.events import Finished, StateChanged

        if isinstance(ev, StateChanged):
            active = ev.state in (EngineState.RUNNING, EngineState.PAUSED, EngineState.STOPPING)
            self._set_running(active)
            kind = self.measure.plan.kind if self.measure.plan is not None else ""
            self.status.setText(f"{ev.state.value}" + (f" · {kind}" if kind and active else ""))
        elif isinstance(ev, Finished):
            self._set_running(False)
            self.status.setText(f"finished ({ev.state.value}, {ev.sweeps} sweeps)")

    def _scope_live_changed(self, on: bool) -> None:
        self.scope_live.blockSignals(True)
        self.scope_live.setChecked(on)
        self.scope_live.blockSignals(False)

    def update_instruments(self) -> None:
        """Connection state of every role and of the tiles."""
        conn = self.manager.connected()
        for role, cfg in self.manager.roles.items():
            if role not in ROLE_LABELS:
                continue
            ok: bool | None = role in conn
            if cfg.status.startswith("error"):
                ok = None
            color = "#2ca02c" if ok else ("#d62728" if ok is None else "#9a9a9a")
            self.inst_labels[role].setStyleSheet(f"color: {color};")
            text = cfg.status
            self.inst_labels[role + "_text"].setText(text if len(text) < 60 else text[:57] + "...")
        for tile, role in (
            (self.osa_tile, "osa"),
            (self.scope_tile, "scope"),
            (self.gen_tile, "generator"),
        ):
            inst = conn.get(role)
            if inst is not None:
                tile.set_state(True, "demo" if inst.simulated else "connected")
            else:
                status = self.manager.roles[role].status
                tile.set_state(None if status.startswith("error") else False, "not connected")

    def on_sweep(self, ev: SweepAcquired, values: LiveValues | None) -> None:
        """Show a new sweep in the OSA, generator and key figure tiles."""
        sp = ev.spectrum
        if sp is not None and sp.size:
            x, y = np.asarray(sp[:, 0], float), np.asarray(sp[:, 1], float)
            x, y = decimate(x, y, 2000)
            self.osa_curve.setData(x, y)
        if values is not None:
            parts = [
                f"peak {_fmt(values.peak_nm, '.4f', 'nm')}",
                _fmt(values.peak_dbm, ".2f", "dBm"),
                "FWHM "
                + _fmt(None if values.width_nm is None else values.width_nm * 1e3, ".1f", "pm"),
                f"total {format_power(values.total_mw)}",
            ]
            self.osa_values.setText(" · ".join(parts))
            self.peak_tile.add(values.peak_nm)
            self.level_tile.add(values.peak_dbm, show_max=True)
        gen = ev.record.settings.get("generator") if ev.record is not None else None
        if gen:
            self.show_generator(gen)

    def show_generator(self, values: Any) -> None:
        """Show generator readback values (key → :class:`Quantity`)."""
        if not isinstance(values, dict):
            return
        self.generator.update({k: v for k, v in values.items() if isinstance(v, Quantity)})
        _t, unit, fmt = GENERATOR_LABELS["frequency"]
        self.gen_freq.setText(format_quantity(self.generator.get("frequency"), unit, fmt))
        for key, label in self.gen_labels.items():
            _title, unit, fmt = GENERATOR_LABELS.get(key, (key, "", ""))
            label.setText(
                format_quantity(self.generator.get(key), unit, fmt, switch=key == "output")
            )

    def _draw_scope(self) -> None:
        sv = self.measure.scope
        t = sv.table
        for i, ch in enumerate(SCOPE_CHANNELS, start=1):
            curve = self.scope_curves[ch]
            if t is None or t.shape[1] <= i or not np.isfinite(t[:, i]).any():
                curve.setData([], [])
                continue
            x, y = decimate(t[:, 0] * 1e9, t[:, i], 2000)
            curve.setData(x, y)
