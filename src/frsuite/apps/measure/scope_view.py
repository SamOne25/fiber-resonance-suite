"""Oscilloscope view: channel names and roles, live view, snapshot.

This view and all measurements only read the scope (decision C5); settings are changed in the
instrument control. During a measurement the view shows the
traces recorded with each sweep; outside a measurement "Live" reads the scope periodically.
A snapshot is saved as a normal measurement file with the mode "scope snapshot" (no separate
file type any more).
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.core.model import (
    ChannelInfo,
    ChannelRole,
    FloatArray,
    Measurement,
    MeasurementMeta,
    MeasurementMode,
    MeasurementState,
    Quantity,
    SweepRecord,
)
from frsuite.gui_common.instrument_manager import InstrumentManager
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.instruments.procedures import SCOPE_CHANNELS, read_scope, scope_table

__all__ = ["DEFAULT_ROLES", "ScopeView"]

log = logging.getLogger(__name__)

DEFAULT_ROLES = {
    "CH1": ChannelRole.UNUSED,
    "CH2": ChannelRole.ELECTRICAL_PULSE,
    "CH3": ChannelRole.OPTICAL_PULSE,
    "CH4": ChannelRole.UNUSED,
}
_ROLE_LABELS = {
    ChannelRole.ELECTRICAL_PULSE: "Electrical pulse",
    ChannelRole.OPTICAL_PULSE: "Optical pulse",
    ChannelRole.TRIGGER: "Trigger",
    ChannelRole.OTHER: "Other",
    ChannelRole.UNUSED: "Unused",
}


class ScopeView(QWidget):
    """Scope traces and channel configuration."""

    message = Signal(str, str)
    saved = Signal(object)
    """Path of a saved snapshot."""
    updated = Signal()
    """New traces are shown."""

    def __init__(self, manager: InstrumentManager, parent: QWidget | None = None) -> None:
        """Create the view."""
        super().__init__(parent)
        self.manager = manager
        self.measuring = False
        self.base_dir: Path | None = None
        self.poll_s = 1.0
        self._reading = False
        self.table: FloatArray | None = None
        self.settings: dict[str, Quantity] = {}

        box = QGroupBox("Channels (recorded channels are read with every sweep)")
        grid = QGridLayout(box)
        self.names: dict[str, QLineEdit] = {}
        self.roles: dict[str, QComboBox] = {}
        self.rec: dict[str, QCheckBox] = {}
        for i, ch in enumerate(SCOPE_CHANNELS):
            name = QLineEdit()
            name.setPlaceholderText("name")
            role = QComboBox()
            for r, label in _ROLE_LABELS.items():
                role.addItem(label, r.value)
            role.setCurrentIndex(role.findData(DEFAULT_ROLES[ch].value))
            set_tip(role, "scope.role")
            rec = QCheckBox("record")
            rec.setChecked(DEFAULT_ROLES[ch] is not ChannelRole.UNUSED)
            set_tip(name, "scope.name")
            set_tip(rec, "scope.record")
            grid.addWidget(QLabel(ch), i, 0)
            grid.addWidget(name, i, 1)
            grid.addWidget(role, i, 2)
            grid.addWidget(rec, i, 3)
            self.names[ch], self.roles[ch], self.rec[ch] = name, role, rec
            role.currentIndexChanged.connect(lambda _i, c=ch: self._role_changed(c))
            name.editingFinished.connect(self._redraw)

        self.live = QCheckBox("Live")
        set_tip(self.live, "scope.live")
        snap = QPushButton("Snapshot")
        set_tip(snap, "scope.snapshot")
        self.save_btn = QPushButton("Save snapshot")
        set_tip(self.save_btn, "scope.save")
        self.save_btn.setEnabled(False)
        self.info = QLabel("")
        self.info.setStyleSheet("color: gray;")
        bar = QHBoxLayout()
        bar.addWidget(self.live)
        bar.addWidget(snap)
        bar.addWidget(self.save_btn)
        bar.addStretch(1)
        bar.addWidget(self.info)

        self.plot = make_plot("Time [s]", "Voltage [V]")
        add_plot_help(self.plot, "Scope panel")
        self.plot.addLegend(offset=(5, 5))
        self.curves = {
            ch: self.plot.plot([], [], pen=pen(i), name=ch) for i, ch in enumerate(SCOPE_CHANNELS)
        }
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(box)
        lay.addLayout(bar)
        lay.addWidget(self.plot, 1)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.live.toggled.connect(self._live_toggled)
        snap.clicked.connect(self.snapshot)
        self.save_btn.clicked.connect(self.save_snapshot)

    # ------------------------------------------------------------------ channels
    def _role_changed(self, ch: str) -> None:
        role = ChannelRole(self.roles[ch].currentData())
        self.rec[ch].setChecked(role is not ChannelRole.UNUSED)
        self._redraw()

    def channels(self) -> list[ChannelInfo]:
        """Channel list for the engine and the metadata."""
        return [
            ChannelInfo(
                ch,
                self.names[ch].text().strip(),
                ChannelRole(self.roles[ch].currentData()),
                self.rec[ch].isChecked(),
            )
            for ch in SCOPE_CHANNELS
        ]

    def state(self) -> dict[str, Any]:
        """Channel configuration for ``measure.json``."""
        return {c.channel: c.to_dict() for c in self.channels()}

    def restore(self, state: dict[str, Any]) -> None:
        """Restore :meth:`state`."""
        for ch in SCOPE_CHANNELS:
            entry = state.get(ch)
            if not isinstance(entry, dict):
                continue
            try:
                info = ChannelInfo.from_dict(entry)
            except (ValueError, KeyError, TypeError):
                continue
            self.names[ch].setText(info.name)
            self.roles[ch].setCurrentIndex(self.roles[ch].findData(info.role.value))
            self.rec[ch].setChecked(info.recorded)

    def set_locked(self, locked: bool) -> None:
        """During a measurement the channels are fixed and the GUI does not read the scope."""
        self.measuring = locked
        for ch in SCOPE_CHANNELS:
            for w in (self.names[ch], self.roles[ch], self.rec[ch]):
                w.setEnabled(not locked)
        if locked:
            self.timer.stop()
        elif self.live.isChecked():
            self.timer.start(int(self.poll_s * 1000))

    # ------------------------------------------------------------------ reading
    def _live_toggled(self, on: bool) -> None:
        if on and not self.measuring:
            self.timer.start(int(self.poll_s * 1000))
        else:
            self.timer.stop()

    def _poll(self) -> None:
        if not self.measuring and not self._reading:
            self.snapshot(quiet=True)

    def snapshot(self, quiet: bool = False) -> None:
        """Read the recorded channels once (in a worker thread)."""
        from frsuite.gui_common.worker import run_async

        if self.measuring:
            return
        scope = self.manager.connected().get("scope")
        channels = [c.channel for c in self.channels() if c.recorded]
        if scope is None or not channels:
            if not quiet:
                self.message.emit(
                    "warning", "Connect the oscilloscope and tick at least one channel."
                )
            self.live.setChecked(False)
            return
        self._reading = True

        def work() -> tuple[FloatArray, dict[str, Quantity]]:
            traces, settings = read_scope(scope, channels)
            return scope_table(traces), settings

        def done(result: Any) -> None:
            self._reading = False
            self.show_table(result[0], result[1])

        def failed(exc: BaseException, _tb: str) -> None:
            self._reading = False
            self.live.setChecked(False)
            self.message.emit("error", f"Reading the scope failed: {exc}")

        run_async(work, done, failed, serial=True)

    def show_table(
        self, table: FloatArray | None, settings: dict[str, Quantity] | None = None
    ) -> None:
        """Show traces ``(samples, 5)`` = time, CH1 … CH4."""
        self.table = table
        self.settings = dict(settings or {})
        self.save_btn.setEnabled(table is not None and not self.measuring and table.size > 0)
        self._redraw()
        self.updated.emit()

    def _redraw(self) -> None:
        t = self.table
        for i, ch in enumerate(SCOPE_CHANNELS, start=1):
            curve = self.curves[ch]
            name = self.names[ch].text().strip()
            role = _ROLE_LABELS[ChannelRole(self.roles[ch].currentData())]
            label = f"{ch} {name or role}"
            curve.opts["name"] = label
            if t is None or t.shape[1] <= i or not np.isfinite(t[:, i]).any():
                curve.setData([], [])
            else:
                curve.setData(t[:, 0], t[:, i])
        legend = self.plot.getPlotItem().legend
        if legend is not None:
            for sample, lbl in legend.items:
                item = sample.item
                if hasattr(item, "opts"):
                    lbl.setText(item.opts.get("name", ""))
        n = 0 if t is None else t.shape[0]
        self.info.setText(f"{n} samples" if n else "")

    def save_snapshot(self) -> Path | None:
        """Save the shown traces as a measurement file (mode scope snapshot)."""
        from frsuite.io.format_v2 import save_measurement

        if self.table is None or self.base_dir is None:
            self.message.emit("warning", "Nothing to save or no data folder chosen.")
            return None
        now = datetime.now()
        scope = self.manager.connected().get("scope")
        meta = MeasurementMeta(
            mode=MeasurementMode.SCOPE_SNAPSHOT,
            started=now,
            finished=now,
            instruments=[scope.info] if scope is not None else [],
            channels=self.channels(),
            demo=bool(scope is not None and scope.simulated),
        )
        rec = SweepRecord(0, now, now, label="scope snapshot")
        if self.settings:
            rec.settings["scope"] = dict(self.settings)
        meta.sweeps = [rec]
        meta.status.state = MeasurementState.COMPLETE
        meta.status.sweeps_done = 1
        meta.status.at = now
        path = save_measurement(Measurement(meta, None, self.table[None]), self.base_dir)
        self.message.emit("success", f"Scope snapshot saved: {path}")
        self.saved.emit(path)
        return path
