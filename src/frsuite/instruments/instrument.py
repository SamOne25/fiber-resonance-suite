"""Generic instrument: executes the actions of a device profile.

Every action is turned into a command string, sent through a transport and its answer is
parsed according to the profile. Setting a value with a ``readback`` action reads the value
back and compares it with the tolerance of the profile (absolute and/or relative). The value
actually in effect is returned as a :class:`~frsuite.core.model.Quantity` with source
``readback``.

Failures raise :class:`InstrumentError` with a ``kind``:

=================== =========================================================================
``not_supported``   the profile has no such action
``invalid_value``   value outside the range of the profile or not one of its choices
``timeout``         no answer in time
``device_error``    communication failed or the instrument rejected the command
``parse_error``     the answer does not match the expected format
``verify_failed``   the read-back value differs from the requested value
``rejected``        the instrument reports an error after the command (``*ESR?``)
``limit``           a limit set by the user would be exceeded (nothing was sent)
=================== =========================================================================

:meth:`Instrument.read_quantity` never raises for these: it returns a quantity with status
``not_supported`` or ``read_failed`` and the reason (decision: never store a made-up value).

Every command and answer is passed to an optional log callback (event log).
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from frsuite.core.model import InstrumentInfo, Quantity, Source, Status
from frsuite.core.units import UnitError, convert, normalize_unit
from frsuite.instruments.errors import InstrumentError
from frsuite.instruments.limits import GeneratorGuard
from frsuite.instruments.profile import Action, DeviceProfile
from frsuite.instruments.transport import Transport, TransportError, TransportTimeoutError

__all__ = ["Instrument", "InstrumentError", "LogCallback"]

LogCallback = Callable[[str, str, str], None]
"""``log(level, source, message)``; levels: send, answer, info, warning, error."""


_ESR_ERRORS = {32: "command error", 16: "execution error", 8: "device error", 4: "query error"}
"""Error bits of the standard event status register (IEEE 488.2)."""


def _num_equal(a: Any, b: Any) -> bool:
    try:
        return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)
    except (TypeError, ValueError):
        return False


class Instrument:
    """An instrument controlled through a device profile.

    Args:
        profile: The device profile.
        transport: Connection to the instrument.
        log: Optional event log callback.
        timing: Overrides of the profile timing (``command_delay_s``, ``readback_delay_s``).
        address: Address used to connect (stored in the metadata).
        simulated: True for simulated instruments (demo mode).
        guard: Limits checked before every action (function generator only).
    """

    def __init__(
        self,
        profile: DeviceProfile,
        transport: Transport,
        *,
        log: LogCallback | None = None,
        timing: dict[str, float] | None = None,
        address: str | None = None,
        simulated: bool = False,
        guard: GeneratorGuard | None = None,
    ) -> None:
        """Create the instrument (no communication yet, see :meth:`connect`)."""
        self.profile = profile
        self.transport = transport
        self._log_cb = log
        self.timing = {
            "command_delay_s": 0.0,
            "readback_delay_s": 0.0,
            **profile.timing,
            **(timing or {}),
        }
        self.address = address
        self.simulated = simulated
        self.guard = guard if profile.role == "generator" else None
        self.info = InstrumentInfo(
            role=profile.role,
            label=profile.label,
            profile_id=profile.id,
            profile_version=profile.version,
            address=address,
            simulated=simulated,
        )

    # ------------------------------------------------------------------ helpers
    @property
    def name(self) -> str:
        """Label used in the log."""
        return self.profile.label

    def log(self, level: str, message: str) -> None:
        """Pass a message to the event log."""
        if self._log_cb is not None:
            self._log_cb(level, self.name, message)

    def has(self, action: str) -> bool:
        """True if the profile defines the action."""
        return self.profile.has(action)

    def action(self, name: str) -> Action:
        """Return an action or raise ``not_supported``."""
        try:
            return self.profile.actions[name]
        except KeyError as exc:
            raise InstrumentError(
                "not_supported", name, "not defined in the device profile"
            ) from exc

    def _pause(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)

    # ------------------------------------------------------------------ connection
    def connect(self) -> InstrumentInfo:
        """Send the init commands and read the identification.

        Returns:
            Instrument information including vendor, model, serial and firmware.
        """
        for cmd in self.profile.connection.get("init", []):
            self.write_raw(cmd)
        if self.has("identify"):
            idn = str(self.run("identify"))
            info = InstrumentInfo.from_idn(
                self.profile.role,
                idn,
                label=self.profile.label,
                profile_id=self.profile.id,
                profile_version=self.profile.version,
                address=self.address,
                simulated=self.simulated,
            )
            self.info = info
            expected = self.profile.connection.get("idn_contains")
            if expected and expected.lower() not in idn.lower():
                self.log(
                    "warning", f"*IDN? answer '{idn}' does not contain '{expected}': wrong profile?"
                )
        self.log("info", f"connected ({self.address or 'no address'})")
        return self.info

    def close(self) -> None:
        """Close the connection."""
        self.transport.close()
        self.log("info", "disconnected")

    def safe_state(self) -> list[str]:
        """Run the profile's safe-state actions; returns the error messages (if any)."""
        errors: list[str] = []
        for name in self.profile.safe_state:
            try:
                self.run(name)
            except InstrumentError as exc:
                errors.append(str(exc))
                self.log("error", f"safe state: {exc}")
        return errors

    # ------------------------------------------------------------------ raw access
    def write_raw(self, command: str) -> None:
        """Send any command (SCPI console, transfer formats)."""
        self._pause(self.timing["command_delay_s"])
        self.log("send", command)
        try:
            self.transport.write(command)
        except TransportTimeoutError as exc:
            raise InstrumentError("timeout", "raw", str(exc), command) from exc
        except TransportError as exc:
            raise InstrumentError("device_error", "raw", str(exc), command) from exc

    def query_raw(self, command: str, timeout_ms: int | None = None, summary: bool = False) -> str:
        """Send any query and return the text answer."""
        self._pause(self.timing["command_delay_s"])
        self.log("send", command)
        try:
            answer = self.transport.query(command, timeout_ms).strip()
        except TransportTimeoutError as exc:
            raise InstrumentError("timeout", "raw", str(exc), command) from exc
        except TransportError as exc:
            raise InstrumentError("device_error", "raw", str(exc), command) from exc
        self.log("answer", f"{len(answer)} characters" if summary else answer)
        return answer

    # ------------------------------------------------------------------ values
    def _choices(self, act: Action) -> list[dict[str, Any]]:
        ref = (act.returns or {}).get("choices_from")
        spec = self.action(ref).value if ref else act.value
        return list((spec or {}).get("choices", []))

    def _resolve_choice(self, act: Action, value: Any) -> dict[str, Any]:
        choices = self._choices(act)
        for c in choices:
            if "value" in c and (_num_equal(c["value"], value) or c["value"] == value):
                return c
        text = str(value).strip().lower()
        for c in choices:
            if str(c["command"]).lower() == text or str(c.get("label", "")).lower() == text:
                return c
        for c in choices:
            if _num_equal(c["command"], value):
                return c
        if len(text) >= 3 and text.isalpha():  # SCPI short form, e.g. "RIS" for "RISE"
            short = [c for c in choices if str(c["command"]).lower().startswith(text)]
            if len(short) == 1:
                return short[0]
        allowed = ", ".join(str(c.get("label", c["command"])) for c in choices)
        raise InstrumentError("invalid_value", act.name, f"'{value}' is not one of: {allowed}")

    def format_command(
        self, name: str, value: Any = None, unit: str | None = None, channel: str | None = None
    ) -> str:
        """Build the command string of an action (value converted and checked).

        ``{channel}`` in the command is replaced by ``channel`` (e.g. ``CH1``).

        Raises:
            InstrumentError: ``not_supported`` or ``invalid_value``.
        """
        act = self.action(name)
        template = act.write if act.write is not None else act.query
        assert template is not None
        if "{channel}" in template:
            if not channel:
                raise InstrumentError("invalid_value", name, "a channel is required")
            name_format = str(self.profile.properties.get("channel_format", ""))
            if name_format:  # e.g. "CHAN{n}" for instruments that do not write CH1
                channel = name_format.replace("{n}", channel.removeprefix("CH"))
            template = template.replace("{channel}", channel)
        if act.value is None:
            return template
        if value is None:
            raise InstrumentError("invalid_value", name, "a value is required")
        spec = act.value
        kind = spec["type"]
        target_unit = normalize_unit(spec.get("unit", ""))
        if isinstance(value, Quantity):
            value, unit = value.value, value.unit
        if (
            unit is not None
            and normalize_unit(unit) != target_unit
            and kind in ("float", "int", "choice")
        ):
            try:
                value = convert(float(value), unit, target_unit)
            except (UnitError, TypeError, ValueError) as exc:
                raise InstrumentError(
                    "invalid_value", name, f"cannot convert {value} {unit} to {target_unit}"
                ) from exc
        if kind == "choice":
            cmd_value: Any = self._resolve_choice(act, value)["command"]
        elif kind == "bool":
            truthy = (
                value
                if isinstance(value, bool)
                else str(value).strip().lower() in ("1", "on", "true", "yes")
            )
            cmd_value = spec.get("true_command", "1") if truthy else spec.get("false_command", "0")
        elif kind in ("float", "int"):
            try:
                num = float(value)
            except (TypeError, ValueError) as exc:
                raise InstrumentError("invalid_value", name, f"'{value}' is not a number") from exc
            if not math.isfinite(num):
                raise InstrumentError("invalid_value", name, "value is not finite")
            lo, hi = spec.get("min"), spec.get("max")
            if (lo is not None and num < lo) or (hi is not None and num > hi):
                raise InstrumentError(
                    "invalid_value",
                    name,
                    f"{num:g} {target_unit} outside {lo}…{hi} {target_unit}".strip(),
                )
            cmd_value = round(num) if kind == "int" else num
        else:
            cmd_value = str(value)
        try:
            return template.format(value=cmd_value)
        except (ValueError, KeyError, IndexError) as exc:
            raise InstrumentError(
                "invalid_value", name, f"cannot format '{cmd_value}': {exc}"
            ) from exc

    def _parse(self, act: Action, spec: dict[str, Any], answer: str) -> Any:
        kind = spec["type"]
        text = answer.strip().strip('"')
        try:
            if kind == "float":
                return float(text)
            if kind == "int":
                return int(float(text))
            if kind in ("string", "idn"):
                return text
            if kind == "bool":
                t = text.lower()
                if t in ("1", "on", "true"):
                    return True
                if t in ("0", "off", "false"):
                    return False
                raise ValueError(f"'{text}' is not a boolean")
            if kind == "choice":
                c = self._resolve_choice(act, text)
                return c.get("value", c["command"])
            if kind == "csv":
                parts = [p.strip() for p in text.split(spec.get("separator", ","))]
                fields = spec.get("fields", [])
                if fields and len(parts) != len(fields):
                    raise ValueError(f"expected {len(fields)} values, got {len(parts)}")
                out: dict[str, Any] = {}
                for f, p in zip(fields, parts, strict=False):
                    ftype = f.get("type", "float")
                    out[f["name"]] = (
                        int(float(p)) if ftype == "int" else (p if ftype == "string" else float(p))
                    )
                return out
            if kind == "float_list":
                sep = spec.get("separator", ",")
                items = text.split() if sep == "whitespace" else text.split(sep)
                return np.asarray([float(x) for x in items if x.strip()], dtype=float)
        except InstrumentError as exc:
            raise InstrumentError("parse_error", act.name, str(exc)) from exc
        except ValueError as exc:
            raise InstrumentError(
                "parse_error", act.name, f"unexpected answer '{text[:80]}': {exc}"
            ) from exc
        raise InstrumentError("parse_error", act.name, f"unsupported answer type '{kind}'")

    # ------------------------------------------------------------------ actions
    def run(
        self,
        name: str,
        value: Any = None,
        unit: str | None = None,
        *,
        returns: dict[str, Any] | None = None,
        channel: str | None = None,
    ) -> Any:
        """Execute an action. Returns the parsed answer of a query, ``None`` for writes.

        Args:
            name: Action name.
            value: Value for actions with ``{value}``.
            unit: Unit of ``value`` (converted to the unit of the profile).
            returns: Override of the answer format (used for transfer formats).
            channel: Channel for commands with ``{channel}``.
        """
        act = self.action(name)
        command = self.format_command(name, value, unit, channel)
        if self.guard is not None and act.write is not None:
            try:
                self.guard.check(self, name, value, unit)
            except InstrumentError as exc:
                self.log("error", str(exc))
                raise
        timeout = act.timeout_ms
        try:
            if act.write is not None:
                self.write_raw(command)
                result: Any = None
            else:
                spec = returns or act.returns or {"type": "string"}
                if spec["type"] == "binary_block":
                    self._pause(self.timing["command_delay_s"])
                    self.log("send", command)
                    try:
                        result = self.transport.query_binary(
                            command,
                            spec.get("datatype", "H"),
                            bool(spec.get("big_endian", True)),
                            timeout,
                        )
                    except TransportTimeoutError as exc:
                        raise InstrumentError("timeout", name, str(exc), command) from exc
                    except TransportError as exc:
                        raise InstrumentError("device_error", name, str(exc), command) from exc
                    self.log("answer", f"{result.size} values")
                else:
                    answer = self.query_raw(command, timeout, summary=act.log == "summary")
                    result = self._parse(act, spec, answer)
        except InstrumentError as exc:
            if exc.action == "raw":
                exc = InstrumentError(exc.kind, name, str(exc).split(": ", 1)[-1], command)
            self.log("error", str(exc))
            raise exc from None
        self._pause(act.delay_after_s)
        return result

    def get(self, name: str, value: Any = None, *, channel: str | None = None) -> Quantity:
        """Read a value as a quantity (source ``readback``). Raises :class:`InstrumentError`."""
        act = self.action(name)
        result = self.run(name, value, channel=channel)
        unit = normalize_unit((act.returns or {}).get("unit", ""))
        if isinstance(result, bool):
            result = int(result)
        if not isinstance(result, int | float | str):
            raise InstrumentError("parse_error", name, "the answer is not a single value")
        return Quantity(result, unit, Source.READBACK, Status.OK)

    def read_quantity(
        self, name: str, value: Any = None, *, channel: str | None = None
    ) -> Quantity:
        """Like :meth:`get`, but never raises: failures give ``not_supported``/``read_failed``."""
        if not self.has(name):
            unit = ""
            return Quantity(
                None,
                unit,
                Source.READBACK,
                Status.NOT_SUPPORTED,
                "not defined in the device profile",
            )
        try:
            return self.get(name, value, channel=channel)
        except InstrumentError as exc:
            status = Status.NOT_SUPPORTED if exc.kind == "not_supported" else Status.READ_FAILED
            unit = normalize_unit((self.action(name).returns or {}).get("unit", ""))
            return Quantity(None, unit, Source.READBACK, status, f"{exc.kind}: {exc}")

    # ------------------------------------------------------------------ accepted?
    def reported_error(self) -> str | None:
        """Error the instrument reports since the last check, or ``None``.

        Real instruments ignore a command they do not accept without an answer. They only set
        a bit in the standard event status register (IEEE 488.2, ``*ESR?``: command, execution,
        device or query error) and put a text into the error queue. Reading clears both.
        Never raises; without the optional action ``read_event_status`` the result is ``None``.
        """
        if not self.has("read_event_status"):
            return None
        try:
            status = int(self.run("read_event_status"))
        except (InstrumentError, TypeError, ValueError):
            return None
        names = [text for bit, text in _ESR_ERRORS.items() if status & bit]
        if not names:
            return None
        text = ", ".join(names)
        if self.has("read_error"):
            try:
                answer = str(self.run("read_error"))
            except InstrumentError:
                return text
            if answer.strip().lstrip("+").split(",")[0].strip() != "0":
                text += f": {answer[:200]}"
        return text

    def run_checked(
        self,
        name: str,
        value: Any = None,
        unit: str | None = None,
        *,
        channel: str | None = None,
    ) -> Any:
        """Like :meth:`run`, then ask the instrument whether it accepted the command.

        For commands without read-back (run, stop, force trigger ...).

        Raises:
            InstrumentError: Including ``rejected`` if the instrument reports an error.
        """
        self.reported_error()  # clears errors of earlier commands
        result = self.run(name, value, unit, channel=channel)
        problem = self.reported_error()
        if problem is not None:
            command = self.format_command(name, value, unit, channel)
            exc = InstrumentError(
                "rejected", name, f"not accepted by the instrument ({problem})", command
            )
            self.log("error", str(exc))
            raise exc
        return result

    def set(
        self, name: str, value: Any, unit: str | None = None, *, channel: str | None = None
    ) -> Quantity:
        """Set a value and return the value in effect.

        With a ``readback`` action the value is read back and compared with the tolerance of
        the profile; the result has source ``readback`` and keeps the requested value in
        ``setpoint`` if it differs. Without read-back the result has source ``setpoint``.

        Raises:
            InstrumentError: Including ``verify_failed`` if the read-back value differs.
        """
        act = self.action(name)
        if act.readback:
            self.run(name, value, unit, channel=channel)
        else:
            self.run_checked(name, value, unit, channel=channel)
        spec = act.value or {}
        target_unit = normalize_unit(spec.get("unit", ""))
        requested: Any = value.value if isinstance(value, Quantity) else value
        req_unit = value.unit if isinstance(value, Quantity) else unit
        if (
            spec.get("type") in ("float", "int")
            and req_unit
            and normalize_unit(req_unit) != target_unit
        ):
            requested = convert(float(requested), req_unit, target_unit)
        if spec.get("type") == "choice":
            c = self._resolve_choice(act, requested)
            requested = c.get("value", c["command"])
        if not act.readback:
            return Quantity(requested, target_unit, Source.SETPOINT, Status.OK)
        self._pause(self.timing["readback_delay_s"])
        back = self.get(act.readback, channel=channel)
        try:
            self._verify(act, requested, back.value)
        except InstrumentError as exc:
            problem = self.reported_error()
            text = str(exc).split(": ", 1)[-1]
            if problem is not None:
                text += f" - the instrument reports: {problem}"
            command = self.format_command(name, value, unit, channel)
            failed = InstrumentError(exc.kind, name, text, command, actual=back)
            self.log("error", str(failed))
            raise failed from None
        setpoint = (
            None if _num_equal(requested, back.value) or requested == back.value else requested
        )
        return Quantity(
            back.value, target_unit or back.unit, Source.READBACK, Status.OK, setpoint=setpoint
        )

    def _verify(self, act: Action, requested: Any, read: Any) -> None:
        tol = act.tolerance or {}
        try:
            req_f, read_f = float(requested), float(read)
        except (TypeError, ValueError):
            if str(requested).strip().lower() != str(read).strip().lower():
                raise InstrumentError(
                    "verify_failed", act.name, f"set {requested}, read back {read}"
                ) from None
            return
        allowed = max(tol.get("abs", 0.0), tol.get("rel", 0.0) * abs(req_f))
        if not tol:
            allowed = 1e-9 * max(abs(req_f), 1.0)
        if abs(read_f - req_f) <= allowed:
            return
        hint = ""
        if req_f != 0 and read_f != 0:
            exponent = math.log10(abs(read_f / req_f))
            if abs(exponent) >= 2.5 and abs(exponent - round(exponent / 3) * 3) < 0.05:
                hint = (
                    f" - the values differ by a factor 1e{round(exponent):d}: the instrument "
                    "probably uses another unit than the profile; check the units in the "
                    "instrument settings"
                )
        unit = act.unit
        raise InstrumentError(
            "verify_failed",
            act.name,
            f"set {req_f:g} {unit}, read back {read_f:g} {unit} (tolerance {allowed:g}){hint}",
        )
