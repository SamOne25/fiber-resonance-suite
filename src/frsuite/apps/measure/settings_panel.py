"""Instrument settings of the measurement (OSA, generator) and manual setup values.

Fields are built from the device profile (unit, range, choices). An **empty field means
"keep the current value"**: nothing is sent (same rule as the parameter scan, decision C3).
"Read from instruments" fills the fields with the values in effect, "Apply now" sends them
(outside a measurement); a measurement sends them before its first sweep.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.acquisition.engine import GENERATOR_SETTINGS
from frsuite.core.model import Quantity, Status
from frsuite.core.units import UnitError, convert, parse_number
from frsuite.gui_common.beta import beta_badge
from frsuite.gui_common.instrument_manager import InstrumentManager
from frsuite.gui_common.tooltips import set_tip
from frsuite.instruments.procedures import BURST_SETTINGS, OSA_SETTINGS, apply_each, read_settings
from frsuite.instruments.profile import Action

__all__ = ["DISPLAY_UNITS", "SettingField", "SettingsPanel", "burst_heading"]

log = logging.getLogger(__name__)

DISPLAY_UNITS: dict[str, str] = {
    "pulse_width": "ns",
    "time_scale": "ns",
    "burst_period": "ms",
}
"""Keys shown in another unit than the instrument uses (conversion is automatic)."""

LABELS: dict[str, str] = {
    "center_wavelength": "Centre wavelength",
    "sampling_points": "Sampling points",
    "span": "Span",
    "resolution": "Resolution (RBW)",
    "video_bandwidth": "Video bandwidth",
    "smoothing": "Smoothing",
    "reference_level": "Reference level",
    "level_offset": "Level offset",
    "pulse_width": "Pulse width",
    "amplitude": "Amplitude (Vpp)",
    "offset": "Offset",
    "frequency": "Frequency",
    "output": "Output",
    "burst": "Burst mode",
    "burst_cycles": "Pulses per burst",
    "burst_period": "Burst period",
    "time_scale": "Time per division",
    "time_position": "Trigger position",
    "trigger_source": "Trigger source",
    "trigger_level": "Trigger level",
    "trigger_slope": "Trigger slope",
    "trigger_mode": "Trigger mode",
    "acquisition_mode": "Acquisition",
    "averages": "Averages",
    "channel_display": "On",
    "channel_scale": "Scale",
    "channel_offset": "Offset",
    "channel_position": "Position",
    "channel_coupling": "Coupling",
}

ROLE_KEYS: dict[str, tuple[str, ...]] = {
    "osa": OSA_SETTINGS,
    "generator": (
        *(k for k in GENERATOR_SETTINGS if k not in ("frequency", "output")),
        *BURST_SETTINGS,
    ),
}

_ERROR_STYLE = "border: 1px solid #a00000;"


class SettingField:
    """Input for one profile action; empty = keep (nothing is sent)."""

    def __init__(self, key: str, action: Action) -> None:
        """Create the widget from the action's value specification."""
        self.key = key
        spec = action.value or {}
        self.unit = str(spec.get("unit", "") or "")
        self.display_unit = DISPLAY_UNITS.get(key, self.unit)
        self.minimum = spec.get("min")
        self.maximum = spec.get("max")
        self.choices: list[dict[str, Any]] = list(spec.get("choices") or [])
        if spec.get("type") == "bool":
            self.choices = [{"value": 1, "label": "on"}, {"value": 0, "label": "off"}]
        self.description = action.description
        self.widget: QComboBox | QLineEdit
        if self.choices:
            combo = QComboBox()
            combo.addItem("(keep)", None)
            for c in self.choices:
                value = c.get("value", c.get("command"))
                text = str(c.get("label") or f"{value} {self.unit}".strip())
                combo.addItem(text, value)
            self.widget = combo
        else:
            edit = QLineEdit()
            edit.setPlaceholderText("keep")
            if self.minimum is not None and self.maximum is not None:
                lo = self._to_display(float(self.minimum))
                hi = self._to_display(float(self.maximum))
                edit.setPlaceholderText(f"keep ({lo:g} … {hi:g} {self.display_unit})".strip())
            self.widget = edit
        set_tip(self.widget, "settings.field", extra=self.command_text(action))

    def command_text(self, action: Action) -> str:
        """Extended tooltip part from the profile: description, range, unit and commands."""
        parts = []
        if self.description:
            parts.append(self.description)
        if self.minimum is not None and self.maximum is not None:
            lo = self._to_display(float(self.minimum))
            hi = self._to_display(float(self.maximum))
            parts.append(f"Range of the profile: {lo:g} … {hi:g} {self.display_unit}.")
        cmds = []
        if action.write:
            unit = f" (value in {self.unit})" if self.unit else ""
            cmds.append(f"- set: `{action.write}`{unit}")
        if action.readback:
            cmds.append(f"- read back with the action `{action.readback}`")
        text = "\n\n".join(parts)
        if cmds:
            text += "\n\nCommands of the profile:\n\n" + "\n".join(cmds)
        return text

    def _to_display(self, v: float) -> float:
        if self.unit and self.display_unit != self.unit:
            return convert(v, self.unit, self.display_unit)
        return v

    def value(self) -> Any:
        """Value to send: ``None`` (keep), a choice value or ``(number, display unit)``.

        Raises:
            ValueError: Not a number or out of range.
        """
        if isinstance(self.widget, QComboBox):
            return self.widget.currentData()
        text = self.widget.text().strip()
        self.widget.setStyleSheet("")
        if not text:
            return None
        parsed = parse_number(text)
        if parsed.value is None:
            self.widget.setStyleSheet(_ERROR_STYLE)
            raise ValueError(f"{LABELS.get(self.key, self.key)}: '{text}' is not a number")
        unit = parsed.unit or self.display_unit
        try:
            in_unit = convert(parsed.value, unit, self.unit) if self.unit else parsed.value
        except UnitError as exc:
            self.widget.setStyleSheet(_ERROR_STYLE)
            raise ValueError(f"{LABELS.get(self.key, self.key)}: {exc}") from exc
        lo, hi = self.minimum, self.maximum
        if (lo is not None and in_unit < float(lo)) or (hi is not None and in_unit > float(hi)):
            self.widget.setStyleSheet(_ERROR_STYLE)
            raise ValueError(
                f"{LABELS.get(self.key, self.key)}: {parsed.value:g} {unit} is outside the "
                f"range of the instrument"
            )
        return (parsed.value, unit) if unit else parsed.value

    def set_text(self, value: Any) -> None:
        """Show a value (from read-back or a saved state); ``None`` clears the field."""
        if isinstance(self.widget, QComboBox):
            idx = 0
            for i in range(1, self.widget.count()):
                data = self.widget.itemData(i)
                if data == value or str(data) == str(value):
                    idx = i
                    break
                try:
                    if float(data) == float(value):
                        idx = i
                        break
                except (TypeError, ValueError):
                    pass
            self.widget.setCurrentIndex(idx)
            return
        if value is None or value == "":
            self.widget.setText("")
        elif isinstance(value, int | float):
            self.widget.setText(f"{value:.12g}")
        else:
            self.widget.setText(str(value))

    def show_quantity(self, q: Quantity) -> None:
        """Show a value read from the instrument (converted to the display unit)."""
        if not q.ok or q.value is None:
            return
        v = q.value
        if isinstance(v, int | float) and not isinstance(v, bool) and not self.choices:
            with contextlib.suppress(UnitError):
                v = convert(float(v), q.unit or self.unit, self.display_unit)
        self.set_text(v)

    def text(self) -> Any:
        """Raw field content for saving the panel state."""
        if isinstance(self.widget, QComboBox):
            return self.widget.currentData()
        return self.widget.text()


def burst_heading() -> QWidget:
    """Heading of the burst settings with their warning."""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 6, 0, 0)
    label = QLabel("<b>Burst mode</b>")
    set_tip(label, "settings.burst")
    lay.addWidget(label)
    lay.addWidget(beta_badge("burst"))
    lay.addStretch(1)
    return box


class SettingsPanel(QWidget):
    """OSA and generator settings plus manual setup values."""

    message = Signal(str, str)
    """(level, text) for the notification bar."""
    command_failed = Signal(str, str, str)
    """(text, instrument label, command): error with the button "Test in console"."""

    def __init__(self, manager: InstrumentManager, parent: QWidget | None = None) -> None:
        """Create the panel."""
        super().__init__(parent)
        self.manager = manager
        self.fields: dict[str, dict[str, SettingField]] = {}
        self.boxes: dict[str, QGroupBox] = {}
        self._profiles: dict[str, object] = {}
        self._saved: dict[str, dict[str, Any]] = {}
        self.read_btn = QPushButton("Read from instruments")
        set_tip(self.read_btn, "settings.read")
        self.apply_btn = QPushButton("Apply now")
        set_tip(self.apply_btn, "settings.apply")
        self.clear_btn = QPushButton("Clear")
        set_tip(self.clear_btn, "settings.clear")
        buttons = QHBoxLayout()
        buttons.addWidget(self.read_btn)
        buttons.addWidget(self.apply_btn)
        buttons.addWidget(self.clear_btn)

        self.supply = QLineEdit()
        self.supply.setPlaceholderText("not recorded")
        set_tip(self.supply, "settings.supply")
        self.fiber = QLineEdit()
        self.fiber.setPlaceholderText("not recorded")
        set_tip(self.fiber, "settings.fiber")
        setup = QGroupBox("Setup (entered by hand)")
        sf = QFormLayout(setup)
        sf.addRow("Power supply voltage [V]:", self.supply)
        sf.addRow("Fiber length [m]:", self.fiber)

        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(4, 4, 4, 4)
        self._lay.addLayout(buttons)
        for role, title in (("osa", "OSA"), ("generator", "Generator")):
            box = QGroupBox(title)
            QFormLayout(box)
            self.boxes[role] = box
            self._lay.addWidget(box)
        self._lay.addWidget(setup)
        self._lay.addStretch(1)

        self.read_btn.clicked.connect(self.read_from_instruments)
        self.apply_btn.clicked.connect(self.apply_now)
        self.clear_btn.clicked.connect(self.clear)
        manager.changed.connect(lambda _r: self.rebuild())
        self.rebuild()

    # ------------------------------------------------------------------ fields
    def rebuild(self) -> None:
        """Create the fields from the chosen profiles (kept values survive)."""
        for role, box in self.boxes.items():
            prof = self.manager.profiles.get(self.manager.roles[role].profile)
            if self._profiles.get(role) is prof and role in self.fields:
                continue
            old = {k: f.text() for k, f in self.fields.get(role, {}).items()}
            old.update(self._saved.pop(role, {}))
            form = box.layout()
            assert isinstance(form, QFormLayout)
            while form.rowCount():
                form.removeRow(0)
            self.fields[role] = {}
            self._profiles[role] = prof
            if prof is None:
                form.addRow(QLabel("No profile chosen (Tools → Instruments)"))
                continue
            for key in ROLE_KEYS[role]:
                if not prof.has(f"set_{key}"):
                    continue
                f = SettingField(key, prof.actions[f"set_{key}"])
                self.fields[role][key] = f
                if key == BURST_SETTINGS[0]:
                    form.addRow(burst_heading())
                unit = f" [{f.display_unit}]" if f.display_unit and not f.choices else ""
                form.addRow(f"{LABELS.get(key, key)}{unit}:", f.widget)
                if key in old:
                    f.set_text(old[key])

    def settings(self) -> dict[str, dict[str, Any]]:
        """Filled fields as plan settings ``{"osa": {...}, "generator": {...}}``.

        Raises:
            ValueError: With all invalid fields.
        """
        out: dict[str, dict[str, Any]] = {}
        problems = []
        for role, fields in self.fields.items():
            for key, f in fields.items():
                try:
                    v = f.value()
                except ValueError as exc:
                    problems.append(str(exc))
                    continue
                if v is not None:
                    out.setdefault(role, {})[key] = v
        if problems:
            raise ValueError("; ".join(problems))
        return out

    def setup(self) -> dict[str, Quantity]:
        """Manual setup values for the metadata (empty fields are left out)."""
        out: dict[str, Quantity] = {}
        for key, edit, unit in (
            ("supply_voltage", self.supply, "V"),
            ("fiber_length", self.fiber, "m"),
        ):
            p = parse_number(edit.text())
            if p.value is not None:
                q = Quantity.manual(p.value, p.unit or unit)
                q.approximate = p.approximate
                out[key] = q
        return out

    def supply_voltage(self) -> float | None:
        """Entered supply voltage in V."""
        return parse_number(self.supply.text()).value

    def clear(self) -> None:
        """Empty all fields."""
        for fields in self.fields.values():
            for f in fields.values():
                f.set_text(None)

    # ------------------------------------------------------------------ state
    def state(self) -> dict[str, Any]:
        """Field contents for ``measure.json``."""
        return {
            "fields": {r: {k: f.text() for k, f in fs.items()} for r, fs in self.fields.items()},
            "supply": self.supply.text(),
            "fiber": self.fiber.text(),
        }

    def restore(self, state: dict[str, Any]) -> None:
        """Restore :meth:`state`."""
        for role, values in (state.get("fields") or {}).items():
            if not isinstance(values, dict):
                continue
            for key, value in values.items():
                f = self.fields.get(role, {}).get(key)
                if f is not None:
                    f.set_text(value)
            if role not in self.fields:
                self._saved[role] = dict(values)
        self.supply.setText(str(state.get("supply", "")))
        self.fiber.setText(str(state.get("fiber", "")))

    # ------------------------------------------------------------------ instruments
    def read_from_instruments(self) -> None:
        """Fill the fields with the values in effect (in a worker thread)."""
        from frsuite.gui_common.worker import run_async

        connected = self.manager.connected()
        roles = [r for r in self.fields if r in connected]
        if not roles:
            self.message.emit("warning", "No instrument connected (Tools → Instruments).")
            return

        def work() -> dict[str, dict[str, Quantity]]:
            return {r: read_settings(connected[r], self.fields[r].keys()) for r in roles}

        def done(result: Any) -> None:
            failed_reads = []
            for role, values in result.items():
                for key, q in values.items():
                    self.fields[role][key].show_quantity(q)
                    if q.status is Status.READ_FAILED:
                        failed_reads.append(f"{LABELS.get(key, key)} ({q.reason})")
            if failed_reads:
                self.message.emit("error", "Could not be read: " + "; ".join(failed_reads))

        def failed(exc: BaseException, _tb: str) -> None:
            self.message.emit("error", f"Reading the settings failed: {exc}")

        run_async(work, done, failed, serial=True)

    def apply_now(self) -> None:
        """Send all filled fields to the connected instruments (in a worker thread)."""
        from frsuite.gui_common.worker import run_async

        try:
            settings = self.settings()
        except ValueError as exc:
            self.message.emit("error", str(exc))
            return
        connected = self.manager.connected()
        todo = {r: v for r, v in settings.items() if r in connected}
        if not todo:
            self.message.emit("info", "Nothing to send (fields empty or instruments missing).")
            return

        def work() -> dict[str, Any]:
            return {r: apply_each(connected[r], v) for r, v in todo.items()}

        def done(result: Any) -> None:
            n = sum(len(values) for values, _errors in result.values())
            if n:
                self.message.emit("success", f"{n} setting(s) sent and read back.")
            for role, (_values, errors) in result.items():
                for key, exc in errors.items():
                    label = connected[role].profile.label
                    self.command_failed.emit(
                        f"{label}: {LABELS.get(key, key)} was not accepted: {exc}",
                        label,
                        exc.command or "",
                    )

        def failed(exc: BaseException, _tb: str) -> None:
            self.message.emit("error", f"Sending the settings failed: {exc}")

        run_async(work, done, failed, serial=True)
