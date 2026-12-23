"""Physical units: conversion between units of the same dimension and number parsing.

Fiber Resonance Suite stores values together with the unit they were measured or set in
(see :class:`frsuite.core.model.Quantity`). Conversion happens only when a value
is used, through :func:`convert`. Supported dimensions are the ones the instruments
and the analysis need: length, time, frequency, voltage, current, power, energy,
resistance and the logarithmic units dB and dBm.

Logarithmic power units are handled explicitly:

* ``dBm`` ↔ ``mW``:  P[mW] = 10^(P[dBm] / 10),  P[dBm] = 10 · log10(P[mW])
* ``dB`` is a pure ratio and only converts to itself.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

__all__ = [
    "UnitError",
    "convert",
    "dbm_to_mw",
    "dimension_of",
    "is_known_unit",
    "mw_to_dbm",
    "normalize_unit",
    "parse_number",
]


class UnitError(ValueError):
    """Raised for unknown units or conversions between different dimensions."""


# --------------------------------------------------------------------------- unit table
# Every linear unit is described by its dimension and its factor to the SI base unit.
_SI_PREFIXES: dict[str, float] = {
    "T": 1e12,
    "G": 1e9,
    "M": 1e6,
    "k": 1e3,
    "": 1.0,
    "m": 1e-3,
    "µ": 1e-6,
    "n": 1e-9,
    "p": 1e-12,
    "f": 1e-15,
}

_BASE_UNITS: dict[str, str] = {
    "m": "length",
    "s": "time",
    "Hz": "frequency",
    "V": "voltage",
    "A": "current",
    "W": "power",
    "J": "energy",
    "Ω": "resistance",
}

_LINEAR_UNITS: dict[str, tuple[str, float]] = {}
for _base, _dim in _BASE_UNITS.items():
    for _prefix, _factor in _SI_PREFIXES.items():
        _LINEAR_UNITS[_prefix + _base] = (_dim, _factor)
# Non-prefixed extras
_LINEAR_UNITS["min"] = ("time", 60.0)
_LINEAR_UNITS["h"] = ("time", 3600.0)
_LINEAR_UNITS[""] = ("dimensionless", 1.0)
_LINEAR_UNITS["%"] = ("dimensionless", 0.01)

_LOG_UNITS: dict[str, str] = {"dBm": "power", "dB": "ratio_db"}

# Spellings found in instrument answers and old files -> canonical spelling.
_ALIASES: dict[str, str] = {
    "um": "µm",
    "μm": "µm",  # Greek small letter mu
    "us": "µs",
    "μs": "µs",
    "uW": "µW",
    "μW": "µW",
    "uA": "µA",
    "uV": "µV",
    "uJ": "µJ",
    "hz": "Hz",
    "HZ": "Hz",
    "khz": "kHz",
    "KHZ": "kHz",
    "kHZ": "kHz",
    "KHz": "kHz",
    "mhz": "MHz",
    "MHZ": "MHz",
    "ghz": "GHz",
    "GHZ": "GHz",
    "ohm": "Ω",
    "Ohm": "Ω",
    "DBM": "dBm",
    "dbm": "dBm",
    "DB": "dB",
    "db": "dB",
    "-": "",
    "none": "",
}


def normalize_unit(unit: str | None) -> str:
    """Return the canonical spelling of a unit.

    Removes surrounding brackets and spaces (``"[nm]"`` → ``"nm"``) and maps known
    alternative spellings (``"KHZ"`` → ``"kHz"``, ``"us"`` → ``"µs"``).

    Args:
        unit: Unit as written by a user, an instrument or an old file. ``None`` means
            dimensionless.

    Returns:
        The canonical unit string (``""`` for dimensionless).
    """
    if unit is None:
        return ""
    u = unit.strip().strip("[]()").strip()
    return _ALIASES.get(u, u)


def is_known_unit(unit: str | None) -> bool:
    """Return True if :func:`convert` understands the unit."""
    u = normalize_unit(unit)
    return u in _LINEAR_UNITS or u in _LOG_UNITS


def dimension_of(unit: str | None) -> str:
    """Return the physical dimension of a unit, e.g. ``"length"`` for ``"nm"``.

    Raises:
        UnitError: If the unit is unknown.
    """
    u = normalize_unit(unit)
    if u in _LINEAR_UNITS:
        return _LINEAR_UNITS[u][0]
    if u in _LOG_UNITS:
        return _LOG_UNITS[u]
    raise UnitError(f"Unknown unit '{unit}'.")


def dbm_to_mw(p_dbm: float) -> float:
    """Convert a power level from dBm to mW: P[mW] = 10^(P[dBm] / 10)."""
    return float(10.0 ** (p_dbm / 10.0))


def mw_to_dbm(p_mw: float) -> float:
    """Convert a power from mW to dBm: P[dBm] = 10 · log10(P[mW]).

    Returns ``-inf`` for zero power and ``nan`` for negative power.
    """
    if p_mw > 0:
        return 10.0 * math.log10(p_mw)
    if p_mw == 0:
        return -math.inf
    return math.nan


def convert(value: float, from_unit: str | None, to_unit: str | None) -> float:
    """Convert a value between two units of the same dimension.

    Args:
        value: The number in ``from_unit``.
        from_unit: Unit of ``value`` (any spelling accepted by :func:`normalize_unit`).
        to_unit: Target unit.

    Returns:
        The value in ``to_unit``.

    Raises:
        UnitError: If a unit is unknown or the dimensions differ.

    Examples:
        >>> convert(1550.0, "nm", "m")
        1.55e-06
        >>> round(convert(0.0, "dBm", "mW"), 6)
        1.0
    """
    src = normalize_unit(from_unit)
    dst = normalize_unit(to_unit)
    if src == dst:
        return float(value)
    src_dim = dimension_of(src)
    dst_dim = dimension_of(dst)
    if src_dim != dst_dim:
        raise UnitError(f"Cannot convert '{from_unit}' ({src_dim}) to '{to_unit}' ({dst_dim}).")
    if src_dim == "ratio_db":  # only dB, and src == dst was handled above
        raise UnitError(f"Cannot convert '{from_unit}' to '{to_unit}'.")

    # Power may involve the logarithmic unit dBm.
    if src == "dBm":
        value_w = dbm_to_mw(float(value)) * 1e-3
        return value_w / _LINEAR_UNITS[dst][1]
    if dst == "dBm":
        value_mw = float(value) * _LINEAR_UNITS[src][1] * 1e3
        return mw_to_dbm(value_mw)

    return float(value) * _LINEAR_UNITS[src][1] / _LINEAR_UNITS[dst][1]


# --------------------------------------------------------------------------- parsing
_NUMBER_RE = re.compile(r"[-+]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][-+]?\d+)?")
_APPROX_MARKERS = ("~", "≈", "ca.", "approx")


@dataclass(frozen=True)
class ParsedNumber:
    """Result of :func:`parse_number`.

    Attributes:
        value: The number, or ``None`` if no number was found.
        unit: The unit found after the number (canonical spelling), ``""`` if none.
        approximate: True if the text marked the value as approximate (``"~10000"``).
        text: The original text.
    """

    value: float | None
    unit: str
    approximate: bool
    text: str


def parse_number(text: object) -> ParsedNumber:
    """Extract a number and an optional unit from text.

    Accepts the formats found in instrument answers and old metadata files, e.g.
    ``"200040.2"``, ``"~10000"``, ``"1,2 m"``, ``"50 km"``, ``"1KHZ"``, ``"-"``.
    A comma is accepted as decimal separator. Placeholders such as ``"-"``, ``""``,
    ``"None"`` or ``"nan"`` give ``value=None``.

    Args:
        text: Any object; numbers are returned unchanged, everything else is converted
            with ``str``.

    Returns:
        The parsed number, unit and approximation flag.
    """
    if isinstance(text, bool):
        return ParsedNumber(None, "", False, str(text))
    if isinstance(text, int | float):
        v = float(text)
        return ParsedNumber(v if math.isfinite(v) else None, "", False, str(text))
    s = "" if text is None else str(text).strip()
    if s.lower() in ("", "-", "none", "nan", "null", "n/a"):
        return ParsedNumber(None, "", False, s)
    approximate = any(s.lower().startswith(m) for m in _APPROX_MARKERS)
    match = _NUMBER_RE.search(s)
    if match is None:
        return ParsedNumber(None, "", approximate, s)
    value = float(match.group(0).replace(",", "."))
    rest = s[match.end() :].strip()
    unit = normalize_unit(rest) if rest else ""
    if unit and not is_known_unit(unit):
        unit = rest  # keep unknown text as given, the caller decides
    return ParsedNumber(value, unit, approximate, s)
