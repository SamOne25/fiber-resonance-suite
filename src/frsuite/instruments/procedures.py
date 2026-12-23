"""Measurement procedures built from profile actions (OSA sweep, scope read-out, settings).

The procedures only use the action names of the roles (:mod:`frsuite.instruments.roles`), so
they work with every profile that covers the role. Settings are passed with keys without the
``set_``/``get_`` prefix, e.g. ``{"center_wavelength": 1550.0, "span": (2, "nm")}``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import numpy.typing as npt

from frsuite.core.model import Quantity, Source, Status
from frsuite.core.units import UnitError, convert
from frsuite.instruments.instrument import Instrument, InstrumentError

__all__ = [
    "BURST_SETTINGS",
    "OSA_SETTINGS",
    "SCOPE_CHANNELS",
    "SCOPE_CHANNEL_SETTINGS",
    "SCOPE_SETTINGS",
    "ScopeTrace",
    "apply_each",
    "apply_settings",
    "osa_sweep",
    "read_scope",
    "read_scope_channel",
    "read_settings",
    "scope_table",
    "select_transfer_format",
]

FloatArray = npt.NDArray[np.float64]

#: OSA settings in the order they are sent (points before span like the old program).
OSA_SETTINGS = (
    "center_wavelength",
    "sampling_points",
    "span",
    "resolution",
    "video_bandwidth",
    "smoothing",
    "reference_level",
    "level_offset",
)
#: Burst mode of the generator in the order it is sent (switched on last).
BURST_SETTINGS = ("burst_cycles", "burst_period", "burst")
SCOPE_CHANNELS = ("CH1", "CH2", "CH3", "CH4")
#: Scope settings of the control panel in the order they are sent (mode before averages).
SCOPE_SETTINGS = (
    "time_scale",
    "time_position",
    "trigger_source",
    "trigger_slope",
    "trigger_level",
    "trigger_mode",
    "acquisition_mode",
    "averages",
)
SCOPE_CHANNEL_SETTINGS = (
    "channel_display",
    "channel_coupling",
    "channel_scale",
    "channel_offset",
    "channel_position",
)


def apply_settings(inst: Instrument, settings: Mapping[str, Any]) -> dict[str, Quantity]:
    """Send settings and return the values in effect (read back where the profile allows).

    Args:
        inst: Instrument.
        settings: ``key → value``; the value may be a number, a :class:`Quantity`, a
            ``(value, unit)`` tuple or ``None`` (= keep the current value, nothing is sent).

    Raises:
        InstrumentError: On the first failing setting (the caller shows the pause dialog).
    """
    result: dict[str, Quantity] = {}
    if inst.guard is not None:
        settings = inst.guard.order(inst, settings)
    for key, value in settings.items():
        result.update(_apply_one(inst, key, value))
    return result


def apply_each(
    inst: Instrument, settings: Mapping[str, Any], *, channel: str | None = None
) -> tuple[dict[str, Quantity], dict[str, InstrumentError]]:
    """Like :func:`apply_settings`, but one failing setting does not stop the others.

    Used outside measurements, where every setting gets its own result.

    Returns:
        ``(values in effect, errors)`` by key.
    """
    result: dict[str, Quantity] = {}
    errors: dict[str, InstrumentError] = {}
    if inst.guard is not None:
        try:
            settings = inst.guard.order(inst, settings)
        except InstrumentError as exc:
            return result, dict.fromkeys(settings, exc)
    for key, value in settings.items():
        try:
            result.update(_apply_one(inst, key, value, channel))
        except InstrumentError as exc:
            errors[key] = exc
    return result, errors


def _apply_one(
    inst: Instrument, key: str, value: Any, channel: str | None = None
) -> dict[str, Quantity]:
    if value is None:
        return {}
    unit = None
    if isinstance(value, tuple) or (isinstance(value, list) and len(value) == 2):
        value, unit = value  # a list after reading a plan from JSON (resumed measurement)
    if key == "burst" and value and inst.has("prepare_burst"):
        inst.run_checked("prepare_burst")
    return {key: inst.set(f"set_{key}", value, unit, channel=channel)}


def read_settings(
    inst: Instrument, keys: Iterable[str], *, channel: str | None = None
) -> dict[str, Quantity]:
    """Read settings via ``get_<key>``; never raises (missing actions give ``not_supported``)."""
    return {key: inst.read_quantity(f"get_{key}", channel=channel) for key in keys}


def osa_sweep(osa: Instrument, *, start: bool = True) -> FloatArray:
    """Run one OSA sweep and return the spectrum.

    Args:
        osa: OSA instrument.
        start: Start a single sweep and wait for it; ``False`` reads the current trace
            (live view with repeat sweep).

    Returns:
        Array ``(points, 3)``: wavelength [nm], power [dBm], power [mW].
    """
    if start:
        if osa.has("clear_status"):
            osa.run("clear_status")
        osa.run("start_single_sweep")
        osa.run("wait_complete")
    axis = osa.run("read_axis")
    trace = np.asarray(osa.run("read_trace"), dtype=float)
    if not isinstance(axis, dict) or "start" not in axis or "stop" not in axis:
        raise InstrumentError(
            "parse_error", "read_axis", "answer needs the fields 'start' and 'stop'"
        )
    start_nm, stop_nm = (_axis_nm(osa, axis, key) for key in ("start", "stop"))
    n = trace.size
    if n == 0:
        raise InstrumentError("parse_error", "read_trace", "empty trace")
    points = axis.get("points")
    if points is not None and int(points) != n:
        osa.log(
            "warning", f"axis reports {points} points, trace has {n}; axis rebuilt for {n} points"
        )
    wavelength = np.linspace(start_nm, stop_nm, n)
    return np.column_stack([wavelength, trace, 10.0 ** (trace / 10.0)])


def _axis_nm(osa: Instrument, axis: Mapping[str, Any], key: str) -> float:
    """End of the wavelength axis in nm; the profile gives the unit of the field (default nm)."""
    fields = (osa.action("read_axis").returns or {}).get("fields", [])
    unit = next((str(f.get("unit", "")) for f in fields if f.get("name") == key), "") or "nm"
    try:
        return float(convert(float(axis[key]), unit, "nm"))
    except UnitError as exc:
        raise InstrumentError("parse_error", "read_axis", str(exc)) from exc


@dataclass
class ScopeTrace:
    """One oscilloscope channel read from the instrument.

    Attributes:
        channel: Channel name (``CH1`` …).
        time_s: Time axis [s].
        volts: Voltage [V].
        settings: Channel/time base settings read with the curve (scales, trigger, …).
    """

    channel: str
    time_s: FloatArray
    volts: FloatArray
    settings: dict[str, Quantity] = field(default_factory=dict)


def select_transfer_format(scope: Instrument, name: str | None = None) -> dict[str, Any] | None:
    """Send the commands of a transfer format and return its decode spec.

    Args:
        scope: Scope instrument.
        name: Format name from the profile; ``None`` = default of the profile.

    Returns:
        The ``decode`` spec (override for ``read_curve``) or ``None`` if the profile has no
        transfer formats.
    """
    formats = scope.profile.transfer_formats
    if not formats:
        return None
    key = name or scope.profile.default_transfer_format or next(iter(formats))
    if key not in formats:
        raise InstrumentError(
            "invalid_value", "transfer_format", f"'{key}' is not one of: {', '.join(formats)}"
        )
    for command in formats[key].get("commands", []):
        scope.write_raw(command)
    decode: dict[str, Any] = dict(formats[key]["decode"])
    return decode


def _number(inst: Instrument, action: str) -> float:
    value = inst.get(action).value
    if not isinstance(value, int | float):
        raise InstrumentError("parse_error", action, f"expected a number, got {value!r}")
    return float(value)


def read_scope_channel(
    scope: Instrument,
    channel: str,
    *,
    decode: dict[str, Any] | None = None,
    start: int | None = None,
    stop: int | None = None,
) -> ScopeTrace:
    """Read one channel and scale it: V = (raw − YOFF)·YMULT + YZERO, t = XZERO + i·XINCR.

    ``XZERO`` is optional; without it the time axis starts at 0 and the setting is marked
    ``not_supported`` (the pulse analysis only uses time differences).
    """
    scope.run("select_channel", channel)
    if start is not None and scope.has("set_data_start"):
        scope.run("set_data_start", start)
    if stop is not None and scope.has("set_data_stop"):
        scope.run("set_data_stop", stop)
    raw = np.asarray(scope.run("read_curve", returns=decode), dtype=float)
    ymult = _number(scope, "read_y_multiplier")
    yzero = _number(scope, "read_y_zero")
    yoff = _number(scope, "read_y_offset")
    xincr = _number(scope, "read_x_increment")
    xzero_q = scope.read_quantity("read_x_zero")
    x0 = (
        float(xzero_q.value)
        if xzero_q.status is Status.OK and isinstance(xzero_q.value, int | float)
        else 0.0
    )
    volts = np.asarray((raw - yoff) * ymult + yzero, dtype=float)
    time_s = np.asarray(x0 + np.arange(raw.size) * xincr, dtype=float)
    settings = {
        "y_multiplier": Quantity(ymult, "V", Source.READBACK),
        "y_zero": Quantity(yzero, "V", Source.READBACK),
        "y_offset": Quantity(yoff, "", Source.READBACK),
        "x_increment": Quantity(xincr, "s", Source.READBACK),
        "x_zero": xzero_q,
        "channel_scale": scope.read_quantity("read_channel_scale", channel),
    }
    return ScopeTrace(channel, time_s, volts, settings)


def read_scope(
    scope: Instrument,
    channels: Iterable[str],
    *,
    transfer_format: str | None = None,
    single_acquisition: bool = False,
    start: int | None = None,
    stop: int | None = None,
) -> tuple[dict[str, ScopeTrace], dict[str, Quantity]]:
    """Read several channels (read only; acquisition stopped only in single-acquisition mode).

    Args:
        scope: Scope instrument.
        channels: Channels to read.
        transfer_format: Name of the transfer format (``None`` = profile default).
        single_acquisition: Stop the acquisition while reading so that all channels belong to
            the same trigger event, then restart it (decision C5, off by default).
        start: First sample (1-based), optional.
        stop: Last sample, optional.

    Returns:
        ``(traces, scope_settings)`` with time base, trigger level and record length.
    """
    decode = select_transfer_format(scope, transfer_format)
    stopped = False
    if single_acquisition and scope.has("stop_acquisition"):
        scope.run("stop_acquisition")
        stopped = True
    try:
        traces = {
            ch: read_scope_channel(scope, ch, decode=decode, start=start, stop=stop)
            for ch in channels
        }
    finally:
        if stopped and scope.has("start_acquisition"):
            scope.run("start_acquisition")
    settings = {
        "time_scale": scope.read_quantity("read_time_scale"),
        "trigger_level": scope.read_quantity("read_trigger_level"),
        "record_length": scope.read_quantity("read_record_length"),
    }
    return traces, settings


def scope_table(
    traces: Mapping[str, ScopeTrace], channels: Iterable[str] = SCOPE_CHANNELS
) -> FloatArray:
    """Arrange traces as in file format v2: ``(samples, 5)`` = time, CH1…CH4 (missing = NaN).

    The time axis is taken from the first trace; channels with another length are padded
    with NaN or cut.
    """
    channels = list(channels)
    if not traces:
        return np.full((0, 1 + len(channels)), np.nan)
    first = next(iter(traces.values()))
    n = first.time_s.size
    table = np.full((n, 1 + len(channels)), np.nan)
    table[:, 0] = first.time_s
    for i, ch in enumerate(channels, start=1):
        if ch in traces:
            v = traces[ch].volts[:n]
            table[: v.size, i] = v
    return table
