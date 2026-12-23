"""SCPI console: send raw commands or profile actions to one instrument.

The console is used from the command line (``frsuite console``), later from the GUI and from
the pause dialog after a failed command ("Test in console"). :meth:`ScpiConsole.execute` never
raises; it returns the lines to show.

Input:

* ``*IDN?`` / ``CNT 1550`` - raw command; a ``?`` makes it a query.
* ``!set_center_wavelength 1550.1 nm`` - run a profile action (with read-back check).
* ``!get_span`` - read a value.
* ``actions`` - list the actions of the profile, ``info`` - instrument information.
* ``demo supply 18`` - demo mode only: change the simulated supply voltage.
* ``help``, ``quit``.

Actions of the function generator respect the limits of the settings. A raw command is sent as it
is; the console then reads the generator back and warns if a limit is exceeded.
"""

from __future__ import annotations

import re
import shlex
from typing import Any

import numpy as np

from frsuite.core.model import Quantity
from frsuite.instruments.instrument import Instrument, InstrumentError
from frsuite.instruments.simulation import SimLab

__all__ = ["HELP", "ScpiConsole"]

HELP = """\
Commands:
  <SCPI command>          send a raw command, e.g.  CNT 1550   (a '?' makes it a query: CNT?)
  !<action> [value unit]  run a profile action, e.g. !set_span 2 nm   !get_span   !read_trace
  actions                 list the actions of the profile
  info                    instrument and profile information
  demo supply <V>         demo mode: set the simulated supply voltage
  help                    this text
  quit                    leave the console"""


_PLAIN_QUERY = re.compile(r"^[^;\s]+\?$")


def _format_result(result: Any) -> str:
    if isinstance(result, Quantity):
        text = f"{result.value} {result.unit}".strip()
        if result.setpoint is not None:
            text += f"  (requested {result.setpoint})"
        return text
    if isinstance(result, np.ndarray):
        if result.size == 0:
            return "0 values"
        return (
            f"{result.size} values, min {np.nanmin(result):.6g}, max {np.nanmax(result):.6g}, "
            f"first {result.flat[0]:.6g}"
        )
    if isinstance(result, dict):
        return ", ".join(f"{k}={v}" for k, v in result.items())
    return str(result)


class ScpiConsole:
    """Interactive access to one instrument.

    Args:
        instrument: Connected instrument.
        lab: Simulated setup in the demo mode (enables the ``demo`` command).
    """

    def __init__(self, instrument: Instrument, lab: SimLab | None = None) -> None:
        """Create the console."""
        self.instrument = instrument
        self.lab = lab
        self.finished = False

    @property
    def prompt(self) -> str:
        """Prompt text with the instrument label."""
        return f"{self.instrument.profile.label}> "

    def execute(self, line: str) -> list[str]:
        """Execute one input line and return the output lines (never raises)."""
        text = line.strip()
        if not text or text.startswith("#"):
            return []
        word = text.split()[0].lower()
        try:
            if word in ("quit", "exit", "q"):
                self.finished = True
                return []
            if word in ("help", "?"):
                return HELP.splitlines()
            if word == "actions":
                return self._actions()
            if word == "info":
                return self._info()
            if word == "demo":
                return self._demo(text.split()[1:])
            if text.startswith("!"):
                return [self._action(text[1:])]
            if "?" in text:
                lines = [self.instrument.query_raw(text)]
            else:
                self.instrument.write_raw(text)
                lines = ["(sent)"]
            guard = self.instrument.guard
            if guard is not None and not _PLAIN_QUERY.match(text):
                lines += [f"WARNING: {p}" for p in guard.problems(self.instrument)]
            return lines
        except InstrumentError as exc:
            message = str(exc).removeprefix("raw: ") if exc.action == "raw" else str(exc)
            return [f"ERROR ({exc.kind}): {message}"]
        except (ValueError, TypeError) as exc:
            return [f"ERROR: {exc}"]

    def _action(self, text: str) -> str:
        parts = shlex.split(text)
        if not parts:
            return "ERROR: action name missing"
        name, args = parts[0], parts[1:]
        act = self.instrument.action(name)
        value: Any = args[0] if args else None
        unit = args[1] if len(args) > 1 else None
        if (
            value is not None
            and act.value is not None
            and act.value.get("type") in ("float", "int")
        ):
            value = float(value)
        if act.write is not None and act.value is not None:
            return _format_result(self.instrument.set(name, value, unit))
        result = self.instrument.run(name, value, unit)
        if result is None:
            return "(done)"
        if isinstance(result, dict | np.ndarray):
            return _format_result(result)
        return f"{_format_result(result)} {act.unit}".strip()

    def _actions(self) -> list[str]:
        lines = []
        for name, act in sorted(self.instrument.profile.actions.items()):
            command = act.write if act.write is not None else act.query
            lines.append(f"  {name:<26} {command}")
        return lines or ["(this profile has no actions)"]

    def _info(self) -> list[str]:
        p = self.instrument.profile
        info = self.instrument.info
        return [
            f"profile:  {p.id} {p.version or ''} ({p.source or 'shipped'})".rstrip(),
            f"role:     {p.role}",
            f"address:  {info.address or '-'}{'  [simulated]' if info.simulated else ''}",
            f"IDN:      {info.idn_raw or '-'}",
        ]

    def _demo(self, args: list[str]) -> list[str]:
        if self.lab is None:
            return ["ERROR: 'demo' is only available in the demo mode"]
        if len(args) == 2 and args[0].lower() == "supply":
            self.lab.supply_voltage_v = float(args[1])
            return [f"simulated supply voltage: {self.lab.supply_voltage_v:g} V"]
        return ["usage: demo supply <V>"]
