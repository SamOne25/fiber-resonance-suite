"""Instrument control: OSA, oscilloscope and function generator in one panel (BETA).

Works like the front panels, outside measurements:

* *Read* shows the values in effect, *Send changes* sends only the fields that were changed.
  Every setting is read back. A setting the instrument does not accept is marked in red, the
  other settings are still sent.
* Buttons for the actions without a value (sweep, run, stop, single, force trigger, output).
  After these the instrument is asked whether it accepted the command (``*ESR?``).

The fields come from the device profiles; what a profile does not define is not shown or
disabled. While a measurement runs the panel is locked, so a measurement still never changes
the oscilloscope (decision C5, revised 21.12.2026).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from frsuite.apps.measure.scope_view import ScopeView
from frsuite.apps.measure.settings_panel import LABELS, SettingField, burst_heading
from frsuite.core.model import Quantity, Status
from frsuite.gui_common.beta import beta_badge
from frsuite.gui_common.instrument_manager import InstrumentManager
from frsuite.gui_common.plot_help import add_plot_help
from frsuite.gui_common.plots import decimate, make_plot, pen
from frsuite.gui_common.tooltips import set_tip
from frsuite.gui_common.worker import run_async
from frsuite.instruments.instrument import Instrument, InstrumentError
from frsuite.instruments.procedures import (
    BURST_SETTINGS,
    OSA_SETTINGS,
    SCOPE_CHANNEL_SETTINGS,
    SCOPE_CHANNELS,
    SCOPE_SETTINGS,
    apply_each,
    osa_sweep,
    read_settings,
)
from frsuite.instruments.profile import used_before

__all__ = ["InstrumentControl", "InstrumentSection"]

log = logging.getLogger(__name__)

FieldKey = tuple[str | None, str]
"""``(channel or None, setting)``."""

_REJECTED = "border: 1px solid #a00000;"
_ADJUSTED = "border: 1px solid #c77700;"

_SETTINGS = {
    "osa": OSA_SETTINGS,
    "scope": SCOPE_SETTINGS,
    "generator": ("frequency", "pulse_width", "amplitude", "offset", *BURST_SETTINGS),
}
_TITLES = {
    "osa": "Optical spectrum analyzer",
    "scope": "Oscilloscope",
    "generator": "Function generator",
}


class InstrumentSection(QGroupBox):
    """Settings and buttons of one instrument.

    Signals:
        message: ``(level, text)`` for the notification bar.
        command_failed: ``(text, instrument label, command)``.
        values_read: ``(role, {setting: Quantity})`` after reading or sending.
        changed: Something was sent.
    """

    message = Signal(str, str)
    command_failed = Signal(str, str, str)
    values_read = Signal(str, object)
    changed = Signal()
    feedback_requested = Signal(str)
    """Role of an instrument the program has not been used with yet."""

    def __init__(self, role: str, manager: InstrumentManager) -> None:
        """Create the section."""
        super().__init__(_TITLES[role])
        self.role = role
        self.manager = manager
        self.fields: dict[FieldKey, SettingField] = {}
        self.shown: dict[FieldKey, Any] = {}
        self.action_buttons: list[tuple[QPushButton, str]] = []
        self.working = False
        self.locked = False
        self._profile: object = None
        self._was_connected = False

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.connect_btn = QPushButton("Connect")
        self.read_btn = QPushButton("Read")
        self.send_btn = QPushButton("Send changes")
        set_tip(self.connect_btn, "control.connect")
        set_tip(self.read_btn, "control.read")
        set_tip(self.send_btn, "control.send")
        head = QHBoxLayout()
        head.addWidget(self.status, 1)
        head.addWidget(self.connect_btn)
        row = QHBoxLayout()
        row.addWidget(self.read_btn)
        row.addWidget(self.send_btn)
        self.buttons = QHBoxLayout()
        self.form_box = QWidget()
        self.form = QFormLayout(self.form_box)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.channel_box = QWidget()
        self.channel_grid = QGridLayout(self.channel_box)
        self.channel_grid.setContentsMargins(0, 0, 0, 0)
        self.channel_box.setVisible(role == "scope")
        self.extra = QVBoxLayout()
        self.new_box = QWidget()
        new_lay = QHBoxLayout(self.new_box)
        new_lay.setContentsMargins(0, 0, 0, 0)
        new_text = QLabel(
            "Not used with this program so far: please compare the values with the instrument."
        )
        new_text.setWordWrap(True)
        self.feedback_btn = QPushButton("Tell us if it works ...")
        set_tip(self.feedback_btn, "control.feedback")
        self.feedback_btn.clicked.connect(lambda: self.feedback_requested.emit(self.role))
        new_lay.addWidget(beta_badge("other_instrument"), 0, Qt.AlignmentFlag.AlignTop)
        new_lay.addWidget(new_text, 1)
        new_lay.addWidget(self.feedback_btn)
        self.new_box.setVisible(False)
        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addWidget(self.new_box)
        lay.addLayout(self.buttons)
        lay.addWidget(self.form_box)
        lay.addWidget(self.channel_box)
        lay.addLayout(row)
        lay.addLayout(self.extra, 1)

        self.connect_btn.clicked.connect(lambda: manager.connect_role(role))
        self.read_btn.clicked.connect(self.read)
        self.send_btn.clicked.connect(self.send)
        manager.changed.connect(self._manager_changed)
        self.rebuild()

    # ------------------------------------------------------------------ building
    def add_action(self, text: str, action: str, tip: str, value: Any = None) -> QPushButton:
        """Button that runs a profile action without read-back."""
        btn = QPushButton(text)
        set_tip(btn, tip)
        btn.clicked.connect(lambda: self.run_action(action, value))
        self.buttons.addWidget(btn)
        self.action_buttons.append((btn, action))
        self.update_state()
        return btn

    def rebuild(self) -> None:
        """Create the fields from the chosen profile."""
        prof = self.manager.profiles.get(self.manager.roles[self.role].profile)
        if prof is self._profile:
            return
        self._profile = prof
        self.fields.clear()
        self.shown.clear()
        while self.form.rowCount():
            self.form.removeRow(0)
        while (item := self.channel_grid.takeAt(0)) is not None:
            if (w := item.widget()) is not None:
                w.deleteLater()
        if prof is None:
            return
        for key in _SETTINGS[self.role]:
            if prof.has(f"set_{key}"):
                f = SettingField(key, prof.actions[f"set_{key}"])
                self.fields[(None, key)] = f
                if key == BURST_SETTINGS[0]:
                    self.form.addRow(burst_heading())
                self.form.addRow(self._label(f), f.widget)
        if self.role != "scope":
            return
        keys = [k for k in SCOPE_CHANNEL_SETTINGS if prof.has(f"set_{k}")]
        for col, ch in enumerate(SCOPE_CHANNELS, start=1):
            if keys:
                self.channel_grid.addWidget(QLabel(f"<b>{ch}</b>"), 0, col)
            for r, key in enumerate(keys, start=1):
                f = SettingField(key, prof.actions[f"set_{key}"])
                f.widget.setMinimumWidth(60)
                if not isinstance(f.widget, QComboBox):
                    f.widget.setPlaceholderText("")
                self.fields[(ch, key)] = f
                if col == 1:
                    self.channel_grid.addWidget(QLabel(self._label(f)), r, 0)
                self.channel_grid.addWidget(f.widget, r, col)

    @staticmethod
    def _label(f: SettingField) -> str:
        unit = f" [{f.display_unit}]" if f.display_unit and not f.choices else ""
        return f"{LABELS.get(f.key, f.key)}{unit}:"

    # ------------------------------------------------------------------ state
    @property
    def instrument(self) -> Instrument | None:
        """The connected instrument."""
        return self.manager.connected().get(self.role)

    def _manager_changed(self, role: str) -> None:
        if role != self.role:
            return
        self.rebuild()
        self.update_state()
        connected = self.instrument is not None
        if connected and not self._was_connected and self.isVisible():
            self.read()
        elif not connected:
            self.shown.clear()
        self._was_connected = connected

    def update_state(self) -> None:
        """Enable what is possible now."""
        inst = self.instrument
        ready = inst is not None and not self.working and not self.locked
        for w in (self.form_box, self.channel_box, self.read_btn, self.send_btn):
            w.setEnabled(ready)
        for btn, action in self.action_buttons:
            btn.setEnabled(ready and inst is not None and inst.has(action))
        self.connect_btn.setVisible(inst is None)
        self.new_box.setVisible(
            inst is not None and not used_before(inst.profile, inst.info.idn_raw or "")
        )
        if inst is None:
            text = self.manager.roles[self.role].status
        elif self.locked:
            text = "Locked while a measurement is running"
        elif self.working:
            text = "Working ..."
        else:
            text = inst.profile.label + (" (demo)" if inst.simulated else "")
        self.status.setText(text)

    def set_locked(self, locked: bool) -> None:
        """Lock during measurements."""
        self.locked = locked
        self.update_state()

    # ------------------------------------------------------------------ commands
    def run(
        self, work: Callable[[Instrument], Any], done: Callable[[Any], None], what: str
    ) -> bool:
        """Run ``work`` with the instrument in a worker thread; errors are always shown."""
        inst = self.instrument
        if inst is None or self.working or self.locked:
            return False
        self.working = True
        self.update_state()

        def finished(result: Any) -> None:
            self.working = False
            self.update_state()
            done(result)

        def failed(exc: BaseException, tb: str) -> None:
            self.working = False
            self.update_state()
            if not isinstance(exc, InstrumentError):
                log.error("%s failed:\n%s", what, tb)
            self._report(inst, what, exc)

        run_async(lambda: work(inst), finished, failed, serial=True)
        return True

    def _report(self, inst: Instrument, what: str, exc: BaseException) -> None:
        label = inst.profile.label
        command = getattr(exc, "command", None) or ""
        self.command_failed.emit(f"{label}: {what}: {exc}", label, command)

    def run_action(self, action: str, value: Any = None) -> bool:
        """Run an action and ask the instrument whether it accepted it."""

        def work(inst: Instrument) -> Any:
            if value is not None:
                return {action.removeprefix("set_"): inst.set(action, value)}
            inst.run_checked(action)
            return {}

        def done(values: Any) -> None:
            if values:
                self.values_read.emit(self.role, values)
            self.changed.emit()

        return self.run(work, done, action.replace("_", " "))

    def _groups(self, keys: list[FieldKey]) -> dict[str | None, list[str]]:
        groups: dict[str | None, list[str]] = {}
        for ch, key in keys:
            groups.setdefault(ch, []).append(key)
        return groups

    def read(self) -> bool:
        """Read all settings (nothing is changed on the instrument)."""
        groups = self._groups(list(self.fields))
        with_output = self.role == "generator"

        def work(inst: Instrument) -> dict[FieldKey, Quantity]:
            out: dict[FieldKey, Quantity] = {}
            for ch, keys in groups.items():
                for key, q in read_settings(inst, keys, channel=ch).items():
                    out[(ch, key)] = q
            if with_output and inst.has("get_output"):
                out[(None, "output")] = inst.read_quantity("get_output")
            return out

        return self.run(work, self._show_read, "read")

    def _show_read(self, result: dict[FieldKey, Quantity]) -> None:
        problems = []
        for key, q in result.items():
            if q.status is Status.READ_FAILED:
                problems.append(f"{self._name(key)} ({q.reason})")
            self._show(key, q)
        if problems:
            self.message.emit(
                "error", f"{_TITLES[self.role]}: could not be read: " + "; ".join(problems)
            )
        self._emit_values(result)

    def _emit_values(self, result: dict[FieldKey, Quantity]) -> None:
        self.values_read.emit(self.role, {k: q for (ch, k), q in result.items() if ch is None})

    @staticmethod
    def _name(key: FieldKey) -> str:
        label = LABELS.get(key[1], key[1])
        return f"{key[0]} {label.lower()}" if key[0] else label

    def _show(self, key: FieldKey, q: Quantity) -> None:
        f = self.fields.get(key)
        if f is None or not q.ok:
            return
        f.show_quantity(q)
        f.widget.setStyleSheet("")
        self.shown[key] = f.text()

    def changes(self) -> dict[FieldKey, Any]:
        """Fields that differ from the values last read.

        Raises:
            ValueError: With all invalid fields.
        """
        out: dict[FieldKey, Any] = {}
        problems = []
        for key, f in self.fields.items():
            text = f.text()
            if text in (None, "") or text == self.shown.get(key):
                continue
            try:
                out[key] = f.value()
            except ValueError as exc:
                problems.append(f"{key[0]} {exc}" if key[0] else str(exc))
        if problems:
            raise ValueError("; ".join(problems))
        return out

    def send(self) -> bool:
        """Send the changed fields; every setting gets its own result."""
        try:
            changes = self.changes()
        except ValueError as exc:
            self.message.emit("error", str(exc))
            return False
        if not changes:
            self.message.emit("info", f"{_TITLES[self.role]}: no field was changed.")
            return False
        groups = self._groups(list(changes))

        def work(inst: Instrument) -> tuple[dict[FieldKey, Quantity], dict[FieldKey, Any]]:
            values: dict[FieldKey, Quantity] = {}
            errors: dict[FieldKey, Any] = {}
            for ch, keys in groups.items():
                ok, bad = apply_each(inst, {k: changes[(ch, k)] for k in keys}, channel=ch)
                values |= {(ch, k): q for k, q in ok.items()}
                errors |= {(ch, k): e for k, e in bad.items()}
            return values, errors

        return self.run(work, self._show_sent, "send")

    def _show_sent(self, result: Any) -> None:
        values, errors = result
        for key, q in values.items():
            self._show(key, q)
        inst = self.instrument
        for key, exc in errors.items():
            f = self.fields.get(key)
            if exc.actual is not None and exc.actual.ok:
                self._show(key, exc.actual)
            if f is not None:
                f.widget.setStyleSheet(_REJECTED if exc.actual is None else _ADJUSTED)
            if inst is not None:
                kept = (
                    ""
                    if exc.actual is None
                    else " - the field now shows the value the instrument uses"
                )
                self.command_failed.emit(
                    f"{inst.profile.label}: {self._name(key)} was not accepted: {exc}{kept}",
                    inst.profile.label,
                    exc.command or "",
                )
        if values:
            self.message.emit(
                "success", f"{_TITLES[self.role]}: {len(values)} setting(s) sent and read back."
            )
        self._emit_values(values)
        self.changed.emit()


class InstrumentControl(QWidget):
    """The three instruments: generator and OSA on the left, oscilloscope on the right.

    Args:
        manager: Instruments of the setup.
        scope_view: Scope view; its traces are shown here too and are refreshed after a change.
    """

    message = Signal(str, str)
    command_failed = Signal(str, str, str)
    generator_read = Signal(object)
    """Generator settings ``{key: Quantity}`` after reading or sending."""
    limits_requested = Signal()
    """The settings of the generator limits should open."""
    feedback_requested = Signal(str)
    """Role of an instrument the program has not been used with yet."""

    def __init__(
        self, manager: InstrumentManager, scope_view: ScopeView, parent: QWidget | None = None
    ) -> None:
        """Create the panel."""
        super().__init__(parent)
        self.manager = manager
        self.scope_view = scope_view
        self.sections = {role: InstrumentSection(role, manager) for role in _SETTINGS}
        osa, scope, gen = (self.sections[r] for r in ("osa", "scope", "generator"))

        self.sweep_btn = QPushButton("Single sweep")
        set_tip(self.sweep_btn, "control.osa_sweep")
        self.sweep_btn.clicked.connect(self.sweep)
        osa.buttons.addWidget(self.sweep_btn)
        osa.action_buttons.append((self.sweep_btn, "start_single_sweep"))
        osa.add_action("Repeat", "start_repeat_sweep", "control.osa_repeat")
        osa.add_action("Stop", "stop_sweep", "control.osa_stop")
        self.osa_plot = make_plot("Wavelength [nm]", "Level [dBm]")
        add_plot_help(self.osa_plot, "Instrument window and overview")
        self.osa_plot.setMinimumHeight(160)
        self.osa_curve = self.osa_plot.plot([], [], pen=pen(0, 1.2))
        osa.extra.addWidget(self.osa_plot, 1)

        scope.add_action("Run", "run_continuous", "control.scope_run")
        scope.add_action("Stop", "stop_acquisition", "control.scope_stop")
        scope.add_action("Single", "run_single", "control.scope_single")
        scope.add_action("Force trigger", "force_trigger", "control.scope_force")
        scope.buttons.addWidget(beta_badge("scope_control"))
        self.scope_plot = make_plot("Time [ns]", "Voltage [V]")
        add_plot_help(self.scope_plot, "Instrument window and overview")
        self.scope_plot.setMinimumHeight(160)
        self.scope_curves = {
            ch: self.scope_plot.plot([], [], pen=pen(i, 1.2)) for i, ch in enumerate(SCOPE_CHANNELS)
        }
        scope.extra.addWidget(self.scope_plot, 1)

        self.output = QLabel("Output: -")
        self.output.setStyleSheet("font-weight: bold;")
        gen.buttons.addWidget(self.output)
        self.on_btn = gen.add_action("Output ON", "set_output", "control.gen_on", 1)
        self.off_btn = gen.add_action("Output OFF", "set_output", "control.gen_off", 0)

        self.limits = QLabel()
        self.limits.setWordWrap(True)
        set_tip(self.limits, "control.limits")
        limits_btn = QPushButton("Limits ...")
        set_tip(limits_btn, "control.limits")
        limits_btn.clicked.connect(self.limits_requested)
        limits_row = QHBoxLayout()
        limits_row.addWidget(self.limits, 1)
        limits_row.addWidget(limits_btn)
        gen.extra.addLayout(limits_row)

        intro = QLabel(
            "Settings like on the front panels. <b>Send changes</b> sends only the changed "
            "fields and reads them back. Locked while a measurement is running."
        )
        intro.setWordWrap(True)
        head = QHBoxLayout()
        head.addWidget(beta_badge("control_panel"), 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(intro, 1)
        split = QSplitter(Qt.Orientation.Horizontal)
        for column in ((gen, osa), (scope,)):
            box = QWidget()
            box_lay = QVBoxLayout(box)
            box_lay.setContentsMargins(0, 0, 0, 0)
            for section in column:
                box_lay.addWidget(section, 0 if section is gen else 1)
                section.message.connect(self.message)
                section.command_failed.connect(self.command_failed)
                section.feedback_requested.connect(self.feedback_requested)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QScrollArea.Shape.NoFrame)
            area.setWidget(box)
            split.addWidget(area)
        for i, stretch in enumerate((3, 4)):
            split.setStretchFactor(i, stretch)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(head)
        lay.addWidget(split, 1)

        gen.values_read.connect(self._generator_values)
        manager.limits_changed.connect(self._show_limits)
        self._show_limits()
        scope.changed.connect(lambda: scope_view.snapshot(quiet=True))
        scope_view.updated.connect(self._draw_scope)
        for section in self.sections.values():
            section.update_state()

    def _show_limits(self) -> None:
        guard = self.manager.guard
        warning = guard.limits.peak_warning(guard.supply_voltage_v)
        self.limits.setText(
            f"Limits: {guard.limits.text(guard.supply_voltage_v)}"
            + (f"\n{warning}" if warning else "")
        )
        self.limits.setStyleSheet("color: #a00000;" if warning else "")

    @property
    def sweeping(self) -> bool:
        """An OSA sweep started here is still running."""
        return self.sections["osa"].working

    def set_locked(self, locked: bool) -> None:
        """Lock all sections during a measurement."""
        for section in self.sections.values():
            section.set_locked(locked)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt API
        """Read the values when the panel is opened for the first time."""
        super().showEvent(event)
        for section in self.sections.values():
            if section.instrument is not None and not section.shown:
                section.read()

    def sweep(self) -> bool:
        """One OSA sweep with the current settings; the spectrum is shown, not saved."""

        def done(spectrum: Any) -> None:
            x, y = decimate(np.asarray(spectrum[:, 0]), np.asarray(spectrum[:, 1]), 4000)
            self.osa_curve.setData(x, y)

        return self.sections["osa"].run(osa_sweep, done, "single sweep")

    def _generator_values(self, _role: str, values: Any) -> None:
        q = values.get("output")
        if q is not None:
            on = q.ok and bool(q.value)
            self.output.setText("Output: " + (("ON" if on else "OFF") if q.ok else "?"))
            self.output.setStyleSheet(
                "font-weight: bold;" + (" color: #1e6b30;" if on else " color: #a00000;")
            )
        self.generator_read.emit(values)

    def _draw_scope(self) -> None:
        t = self.scope_view.table
        for i, ch in enumerate(SCOPE_CHANNELS, start=1):
            if t is None or t.shape[1] <= i or not np.isfinite(t[:, i]).any():
                self.scope_curves[ch].setData([], [])
            else:
                self.scope_curves[ch].setData(*decimate(t[:, 0] * 1e9, t[:, i], 2000))
