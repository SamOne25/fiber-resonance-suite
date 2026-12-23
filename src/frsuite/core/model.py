"""Data model of a measurement: typed metadata (schema version 2) and the measured arrays.

The structure is described in ``docs/metadata_schema.md``. In short:

* :class:`Quantity` - one value with unit, source and status. Missing or failed values are
  stored as ``value=None`` with a status that says why, never as an empty or made-up number.
* :class:`SweepRecord` - everything about one sweep: timing, instrument settings, results.
* :class:`MeasurementMeta` - everything about the whole measurement: mode, plan, status,
  instruments, scope channels, setup fields, notes, annotations and the list of sweeps.
* :class:`Measurement` - metadata plus the arrays ``spectra``, ``scope`` and ``peaks``.

All classes convert to and from plain JSON-compatible dictionaries
(:meth:`MeasurementMeta.to_dict`, :meth:`MeasurementMeta.from_dict`).
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np
import numpy.typing as npt

from frsuite import __version__
from frsuite.core.units import convert, normalize_unit

__all__ = [
    "ARRAY_COLUMNS",
    "SCHEMA_NAME",
    "SCHEMA_NAMES",
    "SCHEMA_VERSION",
    "ChannelInfo",
    "ChannelRole",
    "InstrumentInfo",
    "Measurement",
    "MeasurementMeta",
    "MeasurementMode",
    "MeasurementState",
    "MeasurementStatus",
    "Quantity",
    "SchemaError",
    "Source",
    "Status",
    "SweepRecord",
]

SCHEMA_NAME = "frsuite.measurement"
SCHEMA_NAMES = (SCHEMA_NAME, "fbgsuite.measurement")  # also files of the former FBG Suite
SCHEMA_VERSION = 2

FloatArray = npt.NDArray[np.float64]
JSONDict = dict[str, Any]


class SchemaError(ValueError):
    """Raised when metadata do not follow the expected schema."""


# --------------------------------------------------------------------------- enums
class Status(enum.StrEnum):
    """Status of a single value."""

    OK = "ok"
    """The value was read, set or calculated successfully."""
    MANUAL = "manual"
    """The value was entered by hand (e.g. power supply voltage, optical pulse width)."""
    NOT_SUPPORTED = "not_supported"
    """The instrument (profile) does not support reading or setting this value."""
    READ_FAILED = "read_failed"
    """Reading or setting failed (error answer or timeout); ``reason`` says why."""
    MISSING = "missing"
    """The value is absent (typically in legacy files)."""


class Source(enum.StrEnum):
    """Where a value comes from."""

    READBACK = "readback"
    """Read back from the instrument after setting it (the value actually in effect)."""
    SETPOINT = "setpoint"
    """Value the program asked for (used when no read-back is possible)."""
    MEASURED = "measured"
    """Measured quantity (e.g. pulse width from the scope trace)."""
    MANUAL = "manual"
    """Entered by the user."""
    DERIVED = "derived"
    """Calculated from other values."""
    CONFIG = "config"
    """Program or profile configuration (e.g. a delay)."""
    LEGACY = "legacy"
    """Converted from an old file; the original text is kept in ``raw``."""


class MeasurementMode(enum.StrEnum):
    """Measurement modes. Legacy names are mapped in :meth:`from_legacy_name`."""

    LIVE = "live"
    SINGLE_SWEEP = "single_sweep"
    FREQUENCY_SCAN = "frequency_scan"
    PARAMETER_SCAN = "parameter_scan"
    MULTI_FREQUENCY_HOP = "multi_frequency_hop"
    SCOPE_SNAPSHOT = "scope_snapshot"
    UNKNOWN = "unknown"

    @property
    def label(self) -> str:
        """Short label used in folder and file names."""
        return _MODE_LABELS[self]

    @classmethod
    def from_legacy_name(cls, name: str | None) -> MeasurementMode:
        """Map a mode name from an old file name (``Spectra``, ``FreqScan`` ...) to a mode."""
        key = (name or "").strip().lower()
        return _LEGACY_MODE_NAMES.get(key, cls.UNKNOWN)


_MODE_LABELS = {
    MeasurementMode.LIVE: "Live",
    MeasurementMode.SINGLE_SWEEP: "Spectra",
    MeasurementMode.FREQUENCY_SCAN: "FreqScan",
    MeasurementMode.PARAMETER_SCAN: "ParamScan",
    MeasurementMode.MULTI_FREQUENCY_HOP: "FreqHop",
    MeasurementMode.SCOPE_SNAPSHOT: "Scope",
    MeasurementMode.UNKNOWN: "Measurement",
}

_LEGACY_MODE_NAMES = {
    "spectra": MeasurementMode.SINGLE_SWEEP,
    "singlesweep": MeasurementMode.SINGLE_SWEEP,
    "single": MeasurementMode.SINGLE_SWEEP,
    "freqscan": MeasurementMode.FREQUENCY_SCAN,
    "paramscan": MeasurementMode.PARAMETER_SCAN,
    "timescan": MeasurementMode.MULTI_FREQUENCY_HOP,
    "freqhop": MeasurementMode.MULTI_FREQUENCY_HOP,
    "scope": MeasurementMode.SCOPE_SNAPSHOT,
}


class MeasurementState(enum.StrEnum):
    """Overall state of a measurement."""

    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"
    ABORTED = "aborted"
    """Stopped by the user."""
    FAILED = "failed"
    """Stopped by an error."""
    RECOVERED = "recovered"
    """Rescued from the journal after an unexpected end (crash, power loss)."""
    UNKNOWN = "unknown"
    """Not recorded (legacy files)."""


class ChannelRole(enum.StrEnum):
    """Meaning of an oscilloscope channel. Calculations select signals by role."""

    ELECTRICAL_PULSE = "electrical_pulse"
    OPTICAL_PULSE = "optical_pulse"
    TRIGGER = "trigger"
    OTHER = "other"
    UNUSED = "unused"


# --------------------------------------------------------------------------- helpers
def _opt_str(value: Any) -> str | None:
    return None if value is None else str(value)


def _parse_time(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except ValueError as exc:
        raise SchemaError(f"Invalid timestamp '{value}'.") from exc


def _fmt_time(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _require(data: JSONDict, key: str, where: str) -> Any:
    if key not in data:
        raise SchemaError(f"Missing key '{key}' in {where}.")
    return data[key]


# --------------------------------------------------------------------------- Quantity
@dataclass
class Quantity:
    """A single value with unit, source and status.

    Attributes:
        value: The value. ``None`` if it could not be obtained; ``status`` and
            ``reason`` explain why. Text values (e.g. an instrument mode such as
            ``"OFF"``) are allowed.
        unit: Unit of ``value`` (canonical spelling, ``""`` for dimensionless).
        source: Where the value comes from.
        status: Whether the value is valid.
        reason: Explanation for a status other than ``OK`` (or other remarks).
        raw: Original text as received from an instrument or old file, if different.
        approximate: True if the value is only approximate (e.g. ``"~10000"``).
        setpoint: The requested value, if it differs from the read-back value.
    """

    value: float | int | str | None
    unit: str = ""
    source: Source = Source.SETPOINT
    status: Status = Status.OK
    reason: str | None = None
    raw: str | None = None
    approximate: bool = False
    setpoint: float | int | str | None = None

    def __post_init__(self) -> None:
        self.unit = normalize_unit(self.unit)
        if isinstance(self.value, float) and not math.isfinite(self.value):
            self.value = None
            if self.status is Status.OK:
                self.status = Status.MISSING

    @property
    def ok(self) -> bool:
        """True if the value is usable (status OK or MANUAL and not None)."""
        return self.value is not None and self.status in (Status.OK, Status.MANUAL)

    def to(self, unit: str) -> float | None:
        """Return the numeric value converted to ``unit``, or ``None`` if not available.

        Raises:
            frsuite.core.units.UnitError: If the units are incompatible.
            TypeError: If the value is text.
        """
        if self.value is None:
            return None
        if isinstance(self.value, str):
            raise TypeError(f"Value '{self.value}' is text and cannot be converted.")
        return convert(float(self.value), self.unit, unit)

    @classmethod
    def missing(cls, unit: str = "", reason: str | None = None) -> Quantity:
        """Create a placeholder for a value that is absent."""
        return cls(None, unit, Source.LEGACY, Status.MISSING, reason)

    @classmethod
    def manual(cls, value: float | str, unit: str = "") -> Quantity:
        """Create a manually entered value."""
        return cls(value, unit, Source.MANUAL, Status.MANUAL)

    def to_dict(self) -> JSONDict:
        """Convert to a JSON-compatible dictionary (optional fields only when set)."""
        out: JSONDict = {
            "value": self.value,
            "unit": self.unit,
            "source": self.source.value,
            "status": self.status.value,
        }
        if self.reason:
            out["reason"] = self.reason
        if self.raw is not None:
            out["raw"] = self.raw
        if self.approximate:
            out["approximate"] = True
        if self.setpoint is not None:
            out["setpoint"] = self.setpoint
        return out

    @classmethod
    def from_dict(cls, data: JSONDict) -> Quantity:
        """Create from a dictionary written by :meth:`to_dict`."""
        if not isinstance(data, dict) or "value" not in data:
            raise SchemaError(f"Not a quantity: {data!r}")
        try:
            return cls(
                value=data["value"],
                unit=data.get("unit", ""),
                source=Source(data.get("source", Source.SETPOINT.value)),
                status=Status(data.get("status", Status.OK.value)),
                reason=data.get("reason"),
                raw=data.get("raw"),
                approximate=bool(data.get("approximate", False)),
                setpoint=data.get("setpoint"),
            )
        except ValueError as exc:
            raise SchemaError(f"Invalid quantity {data!r}: {exc}") from exc


Settings = dict[str, dict[str, Quantity]]
"""Settings grouped by instrument role, e.g. ``settings["osa"]["resolution"]``."""


def _settings_to_dict(settings: Settings) -> JSONDict:
    return {
        group: {k: q.to_dict() for k, q in values.items()} for group, values in settings.items()
    }


def _settings_from_dict(data: Any, where: str) -> Settings:
    if not isinstance(data, dict):
        raise SchemaError(f"'{where}' must be an object.")
    out: Settings = {}
    for group, values in data.items():
        if not isinstance(values, dict):
            raise SchemaError(f"'{where}.{group}' must be an object.")
        out[group] = {k: Quantity.from_dict(v) for k, v in values.items()}
    return out


# --------------------------------------------------------------------------- records
@dataclass
class InstrumentInfo:
    """One instrument used in the measurement.

    Attributes:
        role: Role in the setup (``"osa"``, ``"generator"``, ``"scope"``, ``"manual"`` ...).
        label: Human-readable name (e.g. ``"Anritsu MS9740A"``).
        profile_id: ID of the device profile used.
        profile_version: Version of the device profile used.
        address: Connection address (VISA resource string).
        vendor: Vendor from ``*IDN?``.
        model: Model from ``*IDN?``.
        serial: Serial number from ``*IDN?``.
        firmware: Firmware version from ``*IDN?``.
        idn_raw: Complete ``*IDN?`` answer.
        simulated: True if the instrument was simulated (demo mode).
    """

    role: str
    label: str = ""
    profile_id: str | None = None
    profile_version: str | None = None
    address: str | None = None
    vendor: str | None = None
    model: str | None = None
    serial: str | None = None
    firmware: str | None = None
    idn_raw: str | None = None
    simulated: bool = False

    @classmethod
    def from_idn(cls, role: str, idn: str, **kwargs: Any) -> InstrumentInfo:
        """Create from an ``*IDN?`` answer (``vendor,model,serial,firmware``)."""
        parts = [p.strip() for p in idn.split(",")] + [""] * 4
        return cls(
            role=role,
            vendor=parts[0] or None,
            model=parts[1] or None,
            serial=parts[2] or None,
            firmware=parts[3] or None,
            idn_raw=idn.strip(),
            **kwargs,
        )

    def to_dict(self) -> JSONDict:
        """Convert to a JSON-compatible dictionary."""
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, data: JSONDict) -> InstrumentInfo:
        """Create from a dictionary written by :meth:`to_dict`."""
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        if "role" not in known:
            raise SchemaError("Instrument entry without 'role'.")
        return cls(**known)


@dataclass
class ChannelInfo:
    """One oscilloscope channel.

    Attributes:
        channel: Channel name on the instrument (``"CH1"`` ...).
        name: Free name given by the user.
        role: Meaning of the signal; calculations select channels by role.
        recorded: True if the channel was recorded in this measurement.
    """

    channel: str
    name: str = ""
    role: ChannelRole = ChannelRole.UNUSED
    recorded: bool = False

    def to_dict(self) -> JSONDict:
        """Convert to a JSON-compatible dictionary."""
        return {
            "channel": self.channel,
            "name": self.name,
            "role": self.role.value,
            "recorded": self.recorded,
        }

    @classmethod
    def from_dict(cls, data: JSONDict) -> ChannelInfo:
        """Create from a dictionary written by :meth:`to_dict`."""
        try:
            return cls(
                channel=str(_require(data, "channel", "channel entry")),
                name=str(data.get("name", "")),
                role=ChannelRole(data.get("role", ChannelRole.UNUSED.value)),
                recorded=bool(data.get("recorded", False)),
            )
        except ValueError as exc:
            raise SchemaError(f"Invalid channel entry {data!r}: {exc}") from exc


@dataclass
class MeasurementStatus:
    """Overall result of a measurement.

    Attributes:
        state: Final (or current) state.
        reason: Why the measurement ended this way (abort reason, error message).
        at: When the state was reached.
        sweeps_done: Number of finished sweeps.
        sweeps_planned: Number of planned sweeps (``None`` for endless modes).
    """

    state: MeasurementState = MeasurementState.IN_PROGRESS
    reason: str | None = None
    at: datetime | None = None
    sweeps_done: int = 0
    sweeps_planned: int | None = None

    def to_dict(self) -> JSONDict:
        """Convert to a JSON-compatible dictionary."""
        return {
            "state": self.state.value,
            "reason": self.reason,
            "at": _fmt_time(self.at),
            "sweeps_done": self.sweeps_done,
            "sweeps_planned": self.sweeps_planned,
        }

    @classmethod
    def from_dict(cls, data: JSONDict) -> MeasurementStatus:
        """Create from a dictionary written by :meth:`to_dict`."""
        try:
            return cls(
                state=MeasurementState(data.get("state", MeasurementState.UNKNOWN.value)),
                reason=data.get("reason"),
                at=_parse_time(data.get("at")),
                sweeps_done=int(data.get("sweeps_done", 0)),
                sweeps_planned=data.get("sweeps_planned"),
            )
        except ValueError as exc:
            raise SchemaError(f"Invalid status {data!r}: {exc}") from exc


@dataclass
class SweepRecord:
    """Everything about one sweep.

    Attributes:
        index: Zero-based position in the arrays.
        started: Start of the sweep (before the first instrument command).
        finished: End of the sweep (after the last data was read).
        settings: Instrument settings in effect, grouped by role
            (``osa``, ``generator``, ``scope``, ``manual``, ``timing``, ``setup``).
        results: Values calculated during the measurement (e.g. raw peak).
        label: Short description (e.g. ``"f = 2000.318 Hz"`` or ``"hop B"``).
        note: Note for this sweep (e.g. from the parameter scan table).
        n_points: Number of valid spectrum points (arrays may be padded with NaN).
        n_samples: Number of valid scope samples.
    """

    index: int
    started: datetime | None = None
    finished: datetime | None = None
    settings: Settings = field(default_factory=dict)
    results: dict[str, Quantity] = field(default_factory=dict)
    label: str | None = None
    note: str | None = None
    n_points: int | None = None
    n_samples: int | None = None

    def get(self, group: str, key: str) -> Quantity | None:
        """Return a setting, e.g. ``sweep.get("generator", "frequency")``, or ``None``."""
        return self.settings.get(group, {}).get(key)

    def set(self, group: str, key: str, quantity: Quantity) -> None:
        """Store a setting in a group (the group is created if needed)."""
        self.settings.setdefault(group, {})[key] = quantity

    def to_dict(self) -> JSONDict:
        """Convert to a JSON-compatible dictionary."""
        return {
            "index": self.index,
            "started": _fmt_time(self.started),
            "finished": _fmt_time(self.finished),
            "label": self.label,
            "note": self.note,
            "n_points": self.n_points,
            "n_samples": self.n_samples,
            "settings": _settings_to_dict(self.settings),
            "results": {k: q.to_dict() for k, q in self.results.items()},
        }

    @classmethod
    def from_dict(cls, data: JSONDict) -> SweepRecord:
        """Create from a dictionary written by :meth:`to_dict`."""
        where = "sweep"
        index = _require(data, "index", where)
        results = data.get("results", {}) or {}
        if not isinstance(results, dict):
            raise SchemaError("'sweep.results' must be an object.")
        return cls(
            index=int(index),
            started=_parse_time(data.get("started")),
            finished=_parse_time(data.get("finished")),
            settings=_settings_from_dict(data.get("settings", {}) or {}, "sweep.settings"),
            results={k: Quantity.from_dict(v) for k, v in results.items()},
            label=_opt_str(data.get("label")),
            note=_opt_str(data.get("note")),
            n_points=data.get("n_points"),
            n_samples=data.get("n_samples"),
        )


ARRAY_COLUMNS: dict[str, list[JSONDict]] = {
    "spectra": [
        {"name": "wavelength", "unit": "nm"},
        {"name": "power", "unit": "dBm"},
        {"name": "power_linear", "unit": "mW"},
    ],
    "scope": [
        {"name": "time", "unit": "s"},
        {"name": "CH1", "unit": "V"},
        {"name": "CH2", "unit": "V"},
        {"name": "CH3", "unit": "V"},
        {"name": "CH4", "unit": "V"},
    ],
    "peaks": [
        {"name": "frequency", "unit": "Hz"},
        {"name": "peak_power", "unit": "dBm"},
        {"name": "peak_wavelength", "unit": "nm"},
    ],
}
"""Column layout of the arrays (last axis). Shapes: spectra (sweeps, points, 3),
scope (sweeps, samples, 5), peaks (sweeps, 3)."""


@dataclass
class MeasurementMeta:
    """Metadata of a whole measurement (schema version 2).

    Attributes:
        mode: Measurement mode.
        measurement_id: File name stem, e.g. ``"0002_FreqScan_120000"``.
        started: Start of the measurement.
        finished: End of the measurement.
        status: Final state, reason and sweep counts.
        plan: Mode-specific parameters (frequency list, parameter table, hop sequence ...).
        instruments: Instruments used.
        channels: Oscilloscope channels with names and roles.
        setup: Free fields describing the setup (grating, fiber length, sample ...).
        notes: Free text note for the whole measurement.
        tags: Keywords.
        sweeps: One record per sweep.
        annotations: Notes added later, each ``{"at": iso time, "text": str}``.
        demo: True if the data come from simulated instruments.
        software: Name and version of the software that wrote the file.
        array_columns: Column layout of the arrays.
        legacy: Information about the original file if converted from an old format.
    """

    mode: MeasurementMode = MeasurementMode.UNKNOWN
    measurement_id: str | None = None
    started: datetime | None = None
    finished: datetime | None = None
    status: MeasurementStatus = field(default_factory=MeasurementStatus)
    plan: JSONDict = field(default_factory=dict)
    instruments: list[InstrumentInfo] = field(default_factory=list)
    channels: list[ChannelInfo] = field(default_factory=list)
    setup: dict[str, Quantity] = field(default_factory=dict)
    notes: str = ""
    tags: list[str] = field(default_factory=list)
    sweeps: list[SweepRecord] = field(default_factory=list)
    annotations: list[JSONDict] = field(default_factory=list)
    demo: bool = False
    software: JSONDict = field(default_factory=lambda: {"name": "frsuite", "version": __version__})
    array_columns: dict[str, list[JSONDict]] = field(
        default_factory=lambda: {k: [dict(c) for c in v] for k, v in ARRAY_COLUMNS.items()}
    )
    legacy: JSONDict | None = None

    @property
    def duration_s(self) -> float | None:
        """Duration in seconds, if start and end are known."""
        if self.started is None or self.finished is None:
            return None
        return (self.finished - self.started).total_seconds()

    def instrument(self, role: str) -> InstrumentInfo | None:
        """Return the first instrument with the given role, or ``None``."""
        return next((i for i in self.instruments if i.role == role), None)

    def channel_for_role(self, role: ChannelRole) -> ChannelInfo | None:
        """Return the first recorded channel with the given role, or ``None``."""
        return next((c for c in self.channels if c.role == role and c.recorded), None)

    def add_annotation(self, text: str, at: datetime | None = None) -> None:
        """Append a note without changing measured data."""
        self.annotations.append({"at": (at or datetime.now()).isoformat(), "text": text})

    def to_dict(self) -> JSONDict:
        """Convert to a JSON-compatible dictionary (the ``metadata`` stored in files)."""
        out: JSONDict = {
            "schema": SCHEMA_NAME,
            "schema_version": SCHEMA_VERSION,
            "software": dict(self.software),
            "demo": self.demo,
            "measurement": {
                "id": self.measurement_id,
                "mode": self.mode.value,
                "started": _fmt_time(self.started),
                "finished": _fmt_time(self.finished),
                "duration_s": self.duration_s,
                "status": self.status.to_dict(),
                "plan": self.plan,
                "setup": {k: q.to_dict() for k, q in self.setup.items()},
                "notes": self.notes,
                "tags": list(self.tags),
            },
            "instruments": [i.to_dict() for i in self.instruments],
            "channels": [c.to_dict() for c in self.channels],
            "arrays": {k: {"columns": v} for k, v in self.array_columns.items()},
            "sweeps": [s.to_dict() for s in self.sweeps],
            "annotations": list(self.annotations),
        }
        if self.legacy is not None:
            out["legacy"] = self.legacy
        return out

    @classmethod
    def from_dict(cls, data: JSONDict) -> MeasurementMeta:
        """Create from a dictionary written by :meth:`to_dict`.

        Raises:
            SchemaError: If the dictionary is not schema version 2 metadata.
        """
        if not isinstance(data, dict):
            raise SchemaError("Metadata must be a JSON object.")
        if data.get("schema") not in SCHEMA_NAMES:
            raise SchemaError(
                f"Not Fiber Resonance Suite metadata (schema = {data.get('schema')!r})."
            )
        version = data.get("schema_version")
        if version != SCHEMA_VERSION:
            raise SchemaError(
                f"Unsupported schema version {version!r} (this program reads {SCHEMA_VERSION})."
            )
        m = _require(data, "measurement", "metadata")
        try:
            mode = MeasurementMode(m.get("mode", MeasurementMode.UNKNOWN.value))
        except ValueError as exc:
            raise SchemaError(f"Unknown measurement mode {m.get('mode')!r}.") from exc
        arrays = data.get("arrays", {}) or {}
        columns = {k: v.get("columns", []) for k, v in arrays.items() if isinstance(v, dict)}
        return cls(
            mode=mode,
            measurement_id=m.get("id"),
            started=_parse_time(m.get("started")),
            finished=_parse_time(m.get("finished")),
            status=MeasurementStatus.from_dict(m.get("status", {}) or {}),
            plan=dict(m.get("plan", {}) or {}),
            instruments=[InstrumentInfo.from_dict(i) for i in data.get("instruments", [])],
            channels=[ChannelInfo.from_dict(c) for c in data.get("channels", [])],
            setup={k: Quantity.from_dict(v) for k, v in (m.get("setup", {}) or {}).items()},
            notes=str(m.get("notes", "") or ""),
            tags=[str(t) for t in m.get("tags", []) or []],
            sweeps=[SweepRecord.from_dict(s) for s in data.get("sweeps", [])],
            annotations=list(data.get("annotations", []) or []),
            demo=bool(data.get("demo", False)),
            software=dict(data.get("software", {}) or {}),
            array_columns=columns or {k: list(v) for k, v in ARRAY_COLUMNS.items()},
            legacy=data.get("legacy"),
        )


@dataclass
class Measurement:
    """A measurement in memory: metadata plus arrays.

    Attributes:
        meta: The metadata.
        spectra: Array (sweeps, points, 3): wavelength [nm], power [dBm], power [mW].
        scope: Array (sweeps, samples, 5): time [s], CH1-CH4 [V]; ``None`` if not recorded.
        peaks: Array (sweeps, 3): frequency [Hz], peak power [dBm], peak wavelength [nm];
            ``None`` if not present.
    """

    meta: MeasurementMeta
    spectra: FloatArray | None = None
    scope: FloatArray | None = None
    peaks: FloatArray | None = None

    @property
    def n_sweeps(self) -> int:
        """Number of sweeps (from the arrays, otherwise from the metadata)."""
        for arr in (self.spectra, self.scope, self.peaks):
            if arr is not None:
                return int(arr.shape[0])
        return len(self.meta.sweeps)

    def arrays(self) -> dict[str, FloatArray]:
        """Return the arrays that are present, keyed by their file name."""
        out: dict[str, FloatArray] = {}
        for name in ("spectra", "scope", "peaks"):
            arr = getattr(self, name)
            if arr is not None:
                out[name] = arr
        return out

    def validate(self) -> list[str]:
        """Check shapes and consistency. Returns a list of problems (empty if fine)."""
        problems: list[str] = []
        expected = {"spectra": (3, 3), "scope": (3, 5), "peaks": (2, 3)}
        n = None
        for name, arr in self.arrays().items():
            ndim, ncol = expected[name]
            if arr.ndim != ndim or arr.shape[-1] != ncol:
                problems.append(
                    f"'{name}' has shape {arr.shape}, expected {ndim} axes, {ncol} columns."
                )
            if n is None:
                n = arr.shape[0]
            elif arr.shape[0] != n:
                problems.append(f"'{name}' has {arr.shape[0]} sweeps, other arrays have {n}.")
        if n is not None and len(self.meta.sweeps) != n:
            problems.append(
                f"Metadata describe {len(self.meta.sweeps)} sweeps, arrays contain {n}."
            )
        return problems
