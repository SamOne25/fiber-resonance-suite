"""Tests for unit conversion and number parsing (known results)."""

from __future__ import annotations

import math

import pytest

from frsuite.core.units import (
    UnitError,
    convert,
    dbm_to_mw,
    dimension_of,
    mw_to_dbm,
    normalize_unit,
    parse_number,
)


@pytest.mark.parametrize(
    ("value", "src", "dst", "expected"),
    [
        (1550.0, "nm", "m", 1.55e-6),
        (50.0, "ns", "s", 5e-8),
        (5e-8, "s", "ns", 50.0),
        (1.0, "kHz", "Hz", 1000.0),
        (1.0, "KHZ", "Hz", 1000.0),
        (25.0, "km", "m", 25000.0),
        (2.0, "min", "s", 120.0),
        (1.0, "mW", "W", 1e-3),
        (1.0, "W", "µW", 1e6),
        (1.0, "uW", "nW", 1e3),
        (12.0, "V", "mV", 12000.0),
        (50.0, "%", "", 0.5),
    ],
)
def test_linear_conversions(value: float, src: str, dst: str, expected: float) -> None:
    assert convert(value, src, dst) == pytest.approx(expected, rel=1e-12)


def test_dbm_mw_known_values() -> None:
    assert dbm_to_mw(0.0) == pytest.approx(1.0)
    assert dbm_to_mw(-30.0) == pytest.approx(1e-3)
    assert dbm_to_mw(10.0) == pytest.approx(10.0)
    assert mw_to_dbm(1.0) == pytest.approx(0.0)
    assert mw_to_dbm(1e-6) == pytest.approx(-60.0)
    assert mw_to_dbm(0.0) == -math.inf
    assert math.isnan(mw_to_dbm(-1.0))


def test_dbm_conversions_through_convert() -> None:
    assert convert(-30.0, "dBm", "µW") == pytest.approx(1.0)
    assert convert(1.0, "nW", "dBm") == pytest.approx(-60.0)
    assert convert(-45.0, "dBm", "dBm") == -45.0


def test_round_trip_dbm() -> None:
    for p in (-120.0, -63.68, -44.2, 0.0, 13.0):
        assert convert(convert(p, "dBm", "mW"), "mW", "dBm") == pytest.approx(p)


def test_incompatible_units_raise() -> None:
    with pytest.raises(UnitError):
        convert(1.0, "nm", "s")
    with pytest.raises(UnitError):
        convert(1.0, "dB", "dBm")
    with pytest.raises(UnitError):
        convert(1.0, "furlong", "m")


def test_normalize_and_dimension() -> None:
    assert normalize_unit("[nm]") == "nm"
    assert normalize_unit(" us ") == "µs"
    assert normalize_unit(None) == ""
    assert dimension_of("pm") == "length"
    assert dimension_of("dBm") == "power"


@pytest.mark.parametrize(
    ("text", "value", "unit", "approx"),
    [
        ("200040.2", 200040.2, "", False),
        ("200040.20000000004", 200040.20000000004, "", False),
        ("~10000", 10000.0, "", True),
        ("≈57.2", 57.2, "", True),
        ("1,2 m", 1.2, "m", False),
        ("50 km", 50.0, "km", False),
        ("1KHZ", 1.0, "kHz", False),
        ("1MHZ", 1.0, "MHz", False),
        ("-45.5 dBm", -45.5, "dBm", False),
        ("1e-9 s", 1e-9, "s", False),
        (12.0, 12.0, "", False),
        (7, 7.0, "", False),
    ],
)
def test_parse_number(text: object, value: float, unit: str, approx: bool) -> None:
    parsed = parse_number(text)
    assert parsed.value == pytest.approx(value)
    assert parsed.unit == unit
    assert parsed.approximate is approx


@pytest.mark.parametrize("text", ["-", "", None, "None", "nan", "OFF", float("nan"), True])
def test_parse_number_placeholders(text: object) -> None:
    assert parse_number(text).value is None
