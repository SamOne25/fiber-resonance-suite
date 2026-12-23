"""Conversion of legacy metadata (AIO Control, file format version 1) to schema version 2.

Legacy files store every value as text (``"200040.2"``, ``"~10000"``, ``"1KHZ"``, ``"-"``)
with units in a separate ``param_units`` dictionary. One sweep is a flat dictionary; several
sweeps are stored under ``individual_sweeps``. This module translates them into
:class:`~frsuite.core.model.MeasurementMeta` without losing information:

* every value becomes a :class:`~frsuite.core.model.Quantity` with source ``legacy`` and
  the original text in ``raw``;
* values that are empty or not a number get status ``missing`` (never a made-up value);
* keys that have no place in the new schema are kept under ``settings["legacy"]``;
* the complete original metadata are kept in ``meta.legacy["original_metadata"]``.

Known quirks handled here (documented in ``docs/file_format.md``):

* ``pulse_width`` is an old spelling of ``pulse width``; the newer key wins.
* ``fiberlen`` sometimes carries the unit ``km`` although the value is in metres
  (``"~10000"``); values ≥ 1000 with unit km are therefore read as metres.
* ``"~"`` marks approximate values.
* The legacy timestamp of a sweep was taken *after* the sweep; it is stored as ``finished``.
* Channel names were empty in many files (a bug); the default roles are CH2 = electrical
  pulse and CH3 = optical pulse.
* Old ``TimeScan`` files are multi-frequency hops with two frequencies.
"""

from __future__ import annotations

import ast
import re
from datetime import datetime
from typing import Any

from frsuite.core.model import (
    ChannelInfo,
    ChannelRole,
    InstrumentInfo,
    MeasurementMeta,
    MeasurementMode,
    MeasurementState,
    MeasurementStatus,
    Quantity,
    Source,
    Status,
    SweepRecord,
)
from frsuite.core.units import is_known_unit, normalize_unit, parse_number

__all__ = ["DEFAULT_CHANNEL_ROLES", "LEGACY_KEY_MAP", "LoadNote", "convert_legacy_metadata"]

LoadNote = tuple[str, str]
"""A message from loading: (level, text) with level ``"info"``, ``"warn"`` or ``"error"``."""

LEGACY_KEY_MAP: dict[str, tuple[str, str, str]] = {
    "central_wl": ("osa", "center_wavelength", "nm"),
    "span": ("osa", "span", "nm"),
    "resolution": ("osa", "resolution", "nm"),
    "integration": ("osa", "video_bandwidth", "Hz"),
    "points": ("osa", "sampling_points", ""),
    "offset": ("osa", "level_offset", "dB"),
    "reference_lvl": ("osa", "reference_level", "dBm"),
    "frequency": ("generator", "frequency", "Hz"),
    "pulse width": ("generator", "pulse_width", "ns"),
    "pulse_width": ("generator", "pulse_width", "ns"),
    "voltage": ("manual", "supply_voltage", "V"),
    "fiberlen": ("setup", "fiber_length", "m"),
}
"""Legacy key → (settings group, new key, default unit)."""

DEFAULT_CHANNEL_ROLES: dict[str, ChannelRole] = {
    "CH1": ChannelRole.UNUSED,
    "CH2": ChannelRole.ELECTRICAL_PULSE,
    "CH3": ChannelRole.OPTICAL_PULSE,
    "CH4": ChannelRole.UNUSED,
}

# Keys that carry no information of their own in the new schema.
_IGNORED_KEYS = {
    "measurement nr",
    "timestamp",
    "notes",
    "instrument",
    "osc_ch_name",
    "osa_column_units",
    "osc_column_units",
    "param_units",
    "date",
    "time",
    "scan_start",
    "scan_stop",
    "scan_step",
    "peaks",
    "individual_sweeps",
}
_AUTO_NOTE_RE = re.compile(r"^Sweep \d+$")
_TIMESCAN_NOTE_RE = re.compile(r"^TimeScan iteration (\d+), (f\d) = ([-+.\deE]+) Hz$")


def _parse_timestamp(text: Any) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text))
    except ValueError:
        return None


def legacy_quantity(raw: Any, default_unit: str, file_unit: str | None = None) -> Quantity:
    """Convert one legacy value (usually text) to a :class:`Quantity` with source ``legacy``.

    Args:
        raw: The stored value, e.g. ``"200040.2"``, ``"~10000"``, ``"1KHZ"`` or ``"-"``.
        default_unit: Unit used when neither the text nor the file states one.
        file_unit: Unit from the file's ``param_units``, if any.

    Returns:
        The quantity. Empty or non-numeric values give status ``missing``.
    """
    raw_text = None if raw is None else str(raw)
    parsed = parse_number(raw)
    unit = default_unit
    if file_unit is not None and is_known_unit(file_unit):
        unit = normalize_unit(file_unit)
    if parsed.unit and is_known_unit(parsed.unit):
        unit = parsed.unit  # unit written in the value itself wins (e.g. "1KHZ")
    if parsed.value is None:
        return Quantity(
            None,
            unit,
            Source.LEGACY,
            Status.MISSING,
            reason="empty or not a number in the legacy file",
            raw=raw_text,
        )
    return Quantity(
        parsed.value,
        unit,
        Source.LEGACY,
        Status.OK,
        raw=raw_text,
        approximate=parsed.approximate,
    )


def _channel_names(raw: Any) -> dict[int, str]:
    """Parse ``"{1: 'Ch 1', 2: 'Electric pulse', ...}"`` (Python literal) into a dict."""
    if isinstance(raw, dict):
        data: Any = raw
    else:
        try:
            data = ast.literal_eval(str(raw))
        except (ValueError, SyntaxError):
            return {}
    if not isinstance(data, dict):
        return {}
    out: dict[int, str] = {}
    for key, value in data.items():
        try:
            out[int(key)] = str(value)
        except (TypeError, ValueError):
            continue
    return out


def _convert_sweep(index: int, d: dict[str, Any], top_units: dict[str, Any]) -> SweepRecord:
    units = d.get("param_units", top_units) or {}
    sweep = SweepRecord(index=index, finished=_parse_timestamp(d.get("timestamp")))
    for key, value in d.items():
        if key in _IGNORED_KEYS or isinstance(value, dict | list):
            continue
        if key == "pulse_width" and "pulse width" in d:
            continue  # the newer key wins
        if key in LEGACY_KEY_MAP:
            group, new_key, default_unit = LEGACY_KEY_MAP[key]
            q = legacy_quantity(value, default_unit, units.get(key))
            if (
                key == "fiberlen"
                and q.unit == "km"
                and isinstance(q.value, float)
                and q.value >= 1000
            ):
                q.unit = "m"
                q.reason = "unit 'km' in file, but the value is in metres"
            if new_key == "sampling_points" and isinstance(q.value, float) and q.value.is_integer():
                q.value = int(q.value)
            sweep.set(group, new_key, q)
        else:
            parsed = parse_number(value)
            q = (
                legacy_quantity(value, parsed.unit)
                if parsed.value is not None
                else Quantity(str(value), "", Source.LEGACY, Status.OK, raw=str(value))
            )
            sweep.set("legacy", key, q)
    # Frequency is essential for the analysis: make its absence explicit.
    if sweep.get("generator", "frequency") is None:
        sweep.set("generator", "frequency", Quantity.missing("Hz", "key missing in legacy file"))
    note = d.get("notes")
    if note:
        note = str(note)
        hop = _TIMESCAN_NOTE_RE.match(note)
        if hop:
            sweep.label = f"round {hop.group(1)}, {hop.group(2)}"
        elif not _AUTO_NOTE_RE.match(note):
            sweep.note = note
    return sweep


def convert_legacy_metadata(
    raw: dict[str, Any] | None,
    *,
    n_sweeps: int,
    mode: MeasurementMode,
    file_name: str,
    file_format: str,
    metadata_source: str,
    has_scope: bool,
) -> tuple[MeasurementMeta, list[LoadNote]]:
    """Convert legacy metadata to schema version 2.

    Args:
        raw: Legacy metadata dictionary (``None`` if the file had none).
        n_sweeps: Number of sweeps in the arrays.
        mode: Mode derived from the file name.
        file_name: Stem of the file name.
        file_format: ``"npz_v1"`` or ``"npy_v1"``.
        metadata_source: ``"npz"``, ``"json"`` or ``"none"``.
        has_scope: True if the file contains scope traces.

    Returns:
        The converted metadata and a list of load notes.
    """
    notes: list[LoadNote] = []
    raw = raw or {}
    sweeps_raw = raw.get("individual_sweeps")
    if not isinstance(sweeps_raw, list):
        sweeps_raw = [raw] if raw else []
    else:
        # Settings stored only once at the top apply to every sweep (the sweep's own value wins).
        common = {
            k: v
            for k, v in raw.items()
            if k not in ("individual_sweeps", "peaks") and not isinstance(v, list)
        }
        if common:
            sweeps_raw = [{**common, **d} if isinstance(d, dict) else d for d in sweeps_raw]
    top_units = raw.get("param_units", {}) or {}

    sweeps = [
        _convert_sweep(i, d, top_units) for i, d in enumerate(sweeps_raw) if isinstance(d, dict)
    ]
    if sweeps and len(sweeps) != n_sweeps:
        notes.append(
            ("warn", f"Metadata describe {len(sweeps)} sweeps, the arrays contain {n_sweeps}.")
        )
    while len(sweeps) < n_sweeps:
        missing = SweepRecord(index=len(sweeps))
        missing.set("generator", "frequency", Quantity.missing("Hz", "no metadata for this sweep"))
        sweeps.append(missing)
    sweeps = sweeps[:n_sweeps] if n_sweeps else sweeps

    n_missing_f = sum(
        1 for s in sweeps if not (s.get("generator", "frequency") or Quantity(None)).ok
    )
    if n_missing_f:
        notes.append(
            ("error", f"Generator frequency missing in {n_missing_f} of {len(sweeps)} sweeps.")
        )

    # Instruments
    instruments: list[InstrumentInfo] = []
    first = sweeps_raw[0] if sweeps_raw and isinstance(sweeps_raw[0], dict) else raw
    if first.get("instrument"):
        instruments.append(InstrumentInfo(role="osa", label=str(first["instrument"])))

    # Scope channels with default roles (names from the file if they were saved)
    names = _channel_names(first.get("osc_ch_name", {}))
    channels: list[ChannelInfo] = []
    for nr in range(1, 5):
        ch = f"CH{nr}"
        role = DEFAULT_CHANNEL_ROLES[ch]
        channels.append(
            ChannelInfo(
                channel=ch,
                name=names.get(nr, "").strip(),
                role=role,
                recorded=has_scope and role is not ChannelRole.UNUSED,
            )
        )
    if has_scope and not any(names.get(nr, "").strip() for nr in range(1, 5)):
        notes.append(
            (
                "info",
                "Channel names are empty in this file (known bug of the old program). "
                "Assumed roles: CH2 = electrical pulse, CH3 = optical pulse.",
            )
        )

    # Setup: fiber length if constant over all sweeps
    setup: dict[str, Quantity] = {}
    lengths = {
        (q.value, q.unit) for s in sweeps if (q := s.get("setup", "fiber_length")) is not None
    }
    if len(lengths) == 1:
        q0 = sweeps[0].get("setup", "fiber_length")
        if q0 is not None:
            setup["fiber_length"] = q0
            if q0.approximate:
                notes.append(("info", f"Fiber length only stored as approximation ({q0.raw})."))

    # Plan: which parameters were varied between sweeps
    def _value(sweep: SweepRecord, group: str, key: str) -> str:
        q = sweep.get(group, key)
        return str(q.value) if q is not None else "<absent>"

    keys = {(g, k) for s in sweeps for g, vals in s.settings.items() for k in vals}
    varied = sorted(f"{g}.{k}" for g, k in keys if len({_value(s, g, k) for s in sweeps}) > 1)
    plan: dict[str, Any] = {"legacy": True, "varied_parameters": varied}
    if mode is MeasurementMode.MULTI_FREQUENCY_HOP:
        freqs = [q.value for s in sweeps if (q := s.get("generator", "frequency")) and q.ok]
        plan["frequencies_hz"] = list(dict.fromkeys(freqs))
        plan["sequence"] = list(range(len(plan["frequencies_hz"])))
        notes.append(("info", "Legacy 'TimeScan' file: read as multi-frequency hop."))

    times = [s.finished for s in sweeps if s.finished is not None]
    meta = MeasurementMeta(
        mode=mode,
        measurement_id=file_name,
        started=min(times) if times else None,
        finished=max(times) if times else None,
        status=MeasurementStatus(
            state=MeasurementState.UNKNOWN,
            reason="legacy file: end state was not recorded",
            sweeps_done=len(sweeps),
            sweeps_planned=None,
        ),
        plan=plan,
        instruments=instruments,
        channels=channels,
        setup=setup,
        sweeps=sweeps,
        software={"name": "AIO Control", "version": None},
        legacy={
            "format": file_format,
            "file": file_name,
            "metadata_source": metadata_source,
            "timestamps": "legacy timestamps were taken after each sweep (stored as 'finished')",
            "original_metadata": raw,
        },
    )
    return meta, notes
