"""Limits of the function generator, so that the current through the light source stays allowed.

The generator only switches the current; its peak value follows from the supply voltage and the
series resistance:

* peak current ``I = (U - U_drop) / R``,
* duty cycle ``D = f · τ`` (frequency times pulse width),
* mean current ``I · D``.

Every limit is optional (``None`` = no limit). **Frequency, duty cycle and mean current** are
hard limits: :class:`GeneratorGuard` is attached to the generator (:attr:`Instrument.guard`) and
checks every action before its command is sent, so they hold for measurements, sequences, the
control panel and console actions alike. The **peak current** does not depend on the generator, so
the program can only warn.

If a limit is set but cannot be checked (pulse width cannot be read, supply voltage missing), the
command is refused: a limit that silently does nothing would be worse than none.

In burst mode the limits stay those of the running pulse train (f · τ, without the pauses). This is
the highest possible value, so the limits hold whatever the burst settings are.

Raw SCPI commands are not analysed. The console reads the values back afterwards and warns
(:meth:`GeneratorGuard.problems`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from frsuite.core.model import Quantity
from frsuite.core.settings import Settings
from frsuite.core.units import UnitError, convert, normalize_unit
from frsuite.instruments.errors import InstrumentError

if TYPE_CHECKING:
    from frsuite.instruments.instrument import Instrument

__all__ = ["GeneratorGuard", "GeneratorLimits"]

_ROUNDING = 1 + 1e-9
_CHECKED = {"set_frequency": "Hz", "set_pulse_width": "s"}


@dataclass(frozen=True)
class GeneratorLimits:
    """Limits and the values needed to compute the current (all optional).

    Attributes:
        max_frequency_hz: Highest generator frequency.
        max_duty: Highest duty cycle (0 … 1).
        max_mean_current_a: Highest mean current.
        max_peak_current_a: Peak current above which the program warns.
        supply_voltage_v: Voltage of the power supply that drives the pulses.
        series_resistance_ohm: Resistance that limits the current.
        voltage_drop_v: Voltage lost at the light source and the driver (``None`` = 0, which
            gives the highest current).
    """

    max_frequency_hz: float | None = None
    max_duty: float | None = None
    max_mean_current_a: float | None = None
    max_peak_current_a: float | None = None
    supply_voltage_v: float | None = None
    series_resistance_ohm: float | None = None
    voltage_drop_v: float | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> GeneratorLimits:
        """Limits of the program settings (group ``limits``)."""

        def get(key: str, factor: float = 1.0) -> float | None:
            value = settings.get(f"limits.{key}")
            return None if value is None else float(value) * factor

        return cls(
            max_frequency_hz=get("max_frequency_hz"),
            max_duty=get("max_duty_percent", 1e-2),
            max_mean_current_a=get("max_mean_current_ma", 1e-3),
            max_peak_current_a=get("max_peak_current_ma", 1e-3),
            supply_voltage_v=get("supply_voltage_v"),
            series_resistance_ohm=get("series_resistance_ohm"),
            voltage_drop_v=get("voltage_drop_v"),
        )

    @property
    def active(self) -> bool:
        """True if at least one hard limit is set."""
        return self.max_frequency_hz is not None or self.needs_duty

    @property
    def needs_duty(self) -> bool:
        """True if frequency and pulse width must both be known."""
        return self.max_duty is not None or self.max_mean_current_a is not None

    def peak_current_a(self, supply_v: float | None = None) -> float | None:
        """Peak current for a supply voltage (default: the one entered), ``None`` if unknown."""
        u = self.supply_voltage_v if supply_v is None else supply_v
        if u is None or not self.series_resistance_ohm:
            return None
        return max(0.0, u - (self.voltage_drop_v or 0.0)) / self.series_resistance_ohm

    def violations(
        self, frequency_hz: float | None, pulse_width_s: float | None, supply_v: float | None = None
    ) -> list[str]:
        """Hard limits that these values exceed (unknown values are skipped)."""
        out = []
        if (
            frequency_hz is not None
            and self.max_frequency_hz is not None
            and frequency_hz > self.max_frequency_hz * _ROUNDING
        ):
            out.append(
                f"frequency {frequency_hz:.10g} Hz is above the limit "
                f"{self.max_frequency_hz:.10g} Hz"
            )
        if frequency_hz is None or pulse_width_s is None:
            return out
        duty = frequency_hz * pulse_width_s
        at = f"{frequency_hz:.10g} Hz and {pulse_width_s * 1e9:.6g} ns"
        if self.max_duty is not None and duty > self.max_duty * _ROUNDING:
            out.append(
                f"duty cycle {duty:.4%} ({at}) is above the limit {self.max_duty * 100:.6g} %"
            )
        peak = self.peak_current_a(supply_v)
        limit = self.max_mean_current_a
        if limit is not None and peak is not None and peak * duty > limit * _ROUNDING:
            out.append(
                f"mean current {peak * duty * 1e3:.4g} mA ({at}, peak {peak * 1e3:.4g} mA) is "
                f"above the limit {limit * 1e3:.6g} mA"
            )
        return out

    def missing(self, supply_v: float | None = None) -> str | None:
        """Why the mean current cannot be computed, or ``None``."""
        if self.max_mean_current_a is None or self.peak_current_a(supply_v) is not None:
            return None
        return (
            "the limit of the mean current needs the supply voltage and the series resistance "
            "(Settings → Generator limits)"
        )

    def peak_warning(self, supply_v: float | None = None) -> str | None:
        """Warning if the computed peak current is above its limit."""
        peak = self.peak_current_a(supply_v)
        if peak is None or self.max_peak_current_a is None:
            return None
        if peak <= self.max_peak_current_a * _ROUNDING:
            return None
        u = self.supply_voltage_v if supply_v is None else supply_v
        return (
            f"The computed peak current {peak * 1e3:.4g} mA at {u:g} V is above "
            f"{self.max_peak_current_a * 1e3:.6g} mA. The generator cannot reduce it: lower the "
            "supply voltage."
        )

    def text(self, supply_v: float | None = None) -> str:
        """One line for the control panel."""
        parts = []
        if self.max_frequency_hz is not None:
            parts.append(f"f ≤ {self.max_frequency_hz:.10g} Hz")
        if self.max_duty is not None:
            parts.append(f"duty cycle ≤ {self.max_duty * 100:.6g} %")
        if self.max_mean_current_a is not None:
            parts.append(f"mean current ≤ {self.max_mean_current_a * 1e3:.6g} mA")
        peak = self.peak_current_a(supply_v)
        if peak is not None:
            parts.append(f"peak current ≈ {peak * 1e3:.4g} mA (computed)")
        return ", ".join(parts) if parts else "none"


class GeneratorGuard:
    """Checks the actions of the generator against :class:`GeneratorLimits`.

    Attributes:
        limits: Limits in effect; replaced as a whole when the settings change.
        supply_voltage_v: Present supply voltage if it is known better than in the limits (entered
            for the measurement or confirmed in a parameter scan).
    """

    def __init__(self, limits: GeneratorLimits | None = None) -> None:
        """Create the guard (without limits it does nothing)."""
        self.limits = limits or GeneratorLimits()
        self.supply_voltage_v: float | None = None

    # ------------------------------------------------------------------ before a command
    def check(self, inst: Instrument, name: str, value: Any, unit: str | None) -> None:
        """Check an action before its command is sent.

        Raises:
            InstrumentError: Kind ``limit``.
        """
        limits = self.limits
        if not limits.active:
            return
        if name == "set_output":
            if not _is_off(value):
                self.check_state(inst, name)
            return
        if name not in _CHECKED:
            return
        new = _convert(inst, name, value, unit, _CHECKED[name])
        frequency = new if name == "set_frequency" else None
        width = new if name == "set_pulse_width" else None
        if limits.needs_duty:
            if frequency is None:
                frequency = self._read(inst, name, "get_frequency", "Hz")
            else:
                width = self._read(inst, name, "get_pulse_width", "s")
        self._refuse(name, frequency, width, self.supply_voltage_v)

    def check_state(self, inst: Instrument, name: str = "set_output") -> None:
        """Check the values the generator has now.

        Raises:
            InstrumentError: Kind ``limit``.
        """
        if not self.limits.active:
            return
        frequency = self._read(inst, name, "get_frequency", "Hz")
        width = self._read(inst, name, "get_pulse_width", "s") if self.limits.needs_duty else None
        self._refuse(name, frequency, width, self.supply_voltage_v)

    def check_running(self, inst: Instrument) -> None:
        """Like :meth:`check_state`, but only if the output is on (or its state is unknown).

        Raises:
            InstrumentError: Kind ``limit``.
        """
        if self.limits.active and not self._output_off(inst):
            self.check_state(inst, "get_frequency")

    def check_supply(self, inst: Instrument, supply_v: float) -> None:
        """Check a new supply voltage before the user is asked to set it.

        Raises:
            InstrumentError: Kind ``limit``.
        """
        if self.limits.max_mean_current_a is None or self._output_off(inst):
            return
        name = "supply_voltage"
        frequency = self._read(inst, name, "get_frequency", "Hz")
        width = self._read(inst, name, "get_pulse_width", "s")
        self._refuse(name, frequency, width, supply_v)

    def problems(self, inst: Instrument) -> list[str]:
        """Limits the generator exceeds now (after connecting or a raw command); never raises."""
        try:
            self.check_running(inst)
        except InstrumentError as exc:
            return [str(exc).split(": ", 1)[-1]]
        return []

    def order(self, inst: Instrument, settings: Mapping[str, Any]) -> dict[str, Any]:
        """Order of the settings that never passes through a higher duty cycle.

        If the pulse gets shorter it is sent before the frequency, otherwise after it.
        """
        out = dict(settings)
        if not self.limits.needs_duty or None in (out.get("frequency"), out.get("pulse_width")):
            return out
        value, unit = out["pulse_width"], None
        if isinstance(value, tuple | list) and len(value) == 2:
            value, unit = value
        new = _convert(inst, "set_pulse_width", value, unit, "s")
        if new >= self._read(inst, "set_pulse_width", "get_pulse_width", "s"):
            first, second = "frequency", "pulse_width"
        else:
            first, second = "pulse_width", "frequency"
        pair = {first: out.pop(first), second: out.pop(second)}
        return {**pair, **out}

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _output_off(inst: Instrument) -> bool:
        if not inst.has("get_output"):
            return False
        q = inst.read_quantity("get_output")
        return q.ok and not q.value

    def _refuse(
        self, name: str, frequency: float | None, width: float | None, supply_v: float | None
    ) -> None:
        missing = self.limits.missing(supply_v)
        problems = self.limits.violations(frequency, width, supply_v)
        if missing is not None:
            problems.append(missing)
        if problems:
            raise InstrumentError("limit", name, "; ".join(problems))

    @staticmethod
    def _read(inst: Instrument, name: str, action: str, unit: str) -> float:
        q = inst.read_quantity(action)
        if not q.ok or not isinstance(q.value, int | float):
            what = "frequency" if action == "get_frequency" else "pulse width"
            raise InstrumentError(
                "limit",
                name,
                f"the generator limits cannot be checked: the {what} cannot be read ({q.reason})",
            )
        return _to(name, float(q.value), q.unit, unit)


def _to(name: str, value: float, unit: str, target: str) -> float:
    if not normalize_unit(unit):
        return value
    try:
        return float(convert(value, unit, target))
    except UnitError as exc:
        raise InstrumentError(
            "limit", name, f"the generator limits cannot be checked: {exc}"
        ) from exc


def _convert(inst: Instrument, name: str, value: Any, unit: str | None, target: str) -> float:
    if isinstance(value, Quantity):
        value, unit = value.value, value.unit
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise InstrumentError("invalid_value", name, f"'{value}' is not a number") from exc
    return _to(name, number, unit or inst.action(name).unit, target)


def _is_off(value: Any) -> bool:
    if isinstance(value, Quantity):
        value = value.value
    return str(value).strip().lower() in ("0", "0.0", "off", "false")
