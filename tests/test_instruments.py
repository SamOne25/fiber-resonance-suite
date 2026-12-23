"""Tests for the instrument layer with simulated instruments (stage 3)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from frsuite.__main__ import main
from frsuite.core.model import Quantity, Source, Status
from frsuite.instruments.console import ScpiConsole
from frsuite.instruments.factory import open_instrument
from frsuite.instruments.instrument import Instrument, InstrumentError
from frsuite.instruments.procedures import (
    OSA_SETTINGS,
    apply_settings,
    osa_sweep,
    read_scope,
    read_settings,
    scope_table,
)
from frsuite.instruments.profile import load_profile, parse_profile
from frsuite.instruments.simulation import SimLab, SimOSA
from frsuite.instruments.transport import NullTransport, SimulatedTransport


@pytest.fixture
def lab() -> SimLab:
    return SimLab(seed=1)


@pytest.fixture
def osa(lab: SimLab) -> Instrument:
    return open_instrument("anritsu-ms9740a", lab=lab)


@pytest.fixture
def gen(lab: SimLab) -> Instrument:
    return open_instrument("keysight-33500b", lab=lab)


@pytest.fixture
def scope(lab: SimLab) -> Instrument:
    return open_instrument("tektronix-dpo7354", lab=lab)


# ---------------------------------------------------------------- connection, commands
def test_connect_reads_identification(osa: Instrument, gen: Instrument) -> None:
    assert osa.info.vendor == "ANRITSU"
    assert osa.info.model == "MS9740A"
    assert osa.info.simulated
    assert osa.info.profile_id == "anritsu-ms9740a"
    assert gen.info.model == "33522B"


def test_scope_init_commands_are_sent(lab: SimLab) -> None:
    scope = open_instrument("tektronix-dpo7354", lab=lab)
    assert isinstance(scope.transport, SimulatedTransport)
    assert scope.transport.device.history[:2] == ["HEADER OFF", "*IDN?"]


def test_wrong_profile_gives_warning(lab: SimLab) -> None:
    profile = load_profile("keysight-33500b")
    logs: list[tuple[str, str, str]] = []
    transport = SimulatedTransport(SimOSA(lab))
    Instrument(profile, transport, log=lambda *a: logs.append(a)).connect()
    assert any(level == "warning" and "wrong profile" in msg for level, _, msg in logs)


def test_format_command_with_units_choices_and_bool(osa: Instrument, gen: Instrument) -> None:
    assert osa.format_command("set_center_wavelength", 1550.12345) == "CNT 1550.123"
    assert osa.format_command("set_span", 2000, "pm") == "SPN 2"
    # display value, label and command all map to the instrument command (decision: 1 kHz → 1KHZ)
    assert osa.format_command("set_video_bandwidth", 1000) == "VBW 1KHZ"
    assert osa.format_command("set_video_bandwidth", "1 kHz") == "VBW 1KHZ"
    assert osa.format_command("set_video_bandwidth", "1khz") == "VBW 1KHZ"
    assert osa.format_command("set_video_bandwidth", 1, "kHz") == "VBW 1KHZ"
    assert osa.format_command("set_resolution", Quantity(30, "pm")) == "RES 0.03"
    assert gen.format_command("set_frequency", 200.032, "kHz") == "SOUR1:FREQ 200032.000000"
    assert gen.format_command("set_pulse_width", 45, "ns") == "SOUR1:PULS:WIDT 4.500000000e-08"
    assert gen.format_command("set_output", True) == "OUTP1 ON"
    assert gen.format_command("set_output", "off") == "OUTP1 OFF"


@pytest.mark.parametrize(
    ("action", "value", "unit"),
    [
        ("set_video_bandwidth", 5000, None),
        ("set_center_wavelength", 2000, None),
        ("set_center_wavelength", float("nan"), None),
        ("set_center_wavelength", "abc", None),
        ("set_center_wavelength", None, None),
        ("set_span", 2, "V"),
    ],
)
def test_invalid_values_are_rejected(
    osa: Instrument, action: str, value: Any, unit: str | None
) -> None:
    with pytest.raises(InstrumentError) as info:
        osa.format_command(action, value, unit)
    assert info.value.kind == "invalid_value"


def test_unknown_action_is_not_supported(gen: Instrument) -> None:
    with pytest.raises(InstrumentError) as info:
        gen.run("set_phase", 90)
    assert info.value.kind == "not_supported"


# ---------------------------------------------------------------- set, get, read-back
def test_set_with_readback(gen: Instrument, lab: SimLab) -> None:
    q = gen.set("set_frequency", 200.032, "kHz")
    assert q.source is Source.READBACK
    assert q.status is Status.OK
    assert q.unit == "Hz"
    assert q.value == pytest.approx(200032.0)
    assert q.setpoint is None
    assert lab.frequency_hz == pytest.approx(200032.0)
    q = gen.set("set_pulse_width", 45, "ns")
    assert q.value == pytest.approx(45e-9)


def test_set_choice_returns_display_value(osa: Instrument) -> None:
    assert osa.set("set_video_bandwidth", "100 Hz").value == 100
    assert osa.set("set_resolution", 0.05).value == pytest.approx(0.05)
    assert osa.set("set_smoothing", "OFF").value == "OFF"
    assert osa.set("set_sampling_points", 2001).value == 2001


def test_set_without_readback_is_setpoint(osa: Instrument) -> None:
    data = load_profile("anritsu-ms9740a").actions
    assert data["set_span"].readback == "get_span"
    profile = parse_profile(
        {
            "schema": "frsuite.device-profile",
            "schema_version": 1,
            "device": {"id": "osa-no-readback", "label": "OSA", "role": "osa"},
            "connection": {"interface": "visa"},
            "actions": {
                "set_span": {"write": "SPN {value:g}", "value": {"type": "float", "unit": "nm"}}
            },
        }
    )
    inst = Instrument(profile, osa.transport)
    q = inst.set("set_span", 500, "pm")
    assert q.source is Source.SETPOINT
    assert q.value == pytest.approx(0.5)


def test_verify_failure_with_unit_hint(gen: Instrument) -> None:
    # simulate an instrument that interprets the pulse width in µs instead of s
    sim = gen.transport.device  # type: ignore[attr-defined]
    original = sim._write

    def wrong_unit(head: str, arg: str) -> None:
        if head == "SOUR1:PULS:WIDT":
            arg = str(float(arg) * 1e6)
        original(head, arg)

    sim._write = wrong_unit
    with pytest.raises(InstrumentError) as info:
        gen.set("set_pulse_width", 45, "ns")
    assert info.value.kind == "verify_failed"
    assert "1e6" in str(info.value)
    assert "unit" in str(info.value)


def test_verify_tolerance(gen: Instrument) -> None:
    sim = gen.transport.device  # type: ignore[attr-defined]
    original = sim._write

    def rounding(head: str, arg: str) -> None:
        original(head, f"{float(arg) + 1e-6:.7f}" if head == "SOUR1:FREQ" else arg)

    sim._write = rounding
    assert gen.set("set_frequency", 1000.0).value == pytest.approx(1000.0, abs=2e-6)


def test_read_quantity_never_raises(gen: Instrument, osa: Instrument) -> None:
    q = gen.read_quantity("get_phase")
    assert q.status is Status.NOT_SUPPORTED
    assert q.value is None
    osa.transport.device.unsupported.add("RLV")  # type: ignore[attr-defined]
    q = osa.read_quantity("get_reference_level")
    assert q.status is Status.READ_FAILED
    assert q.unit == "dBm"
    assert "device_error" in (q.reason or "")


def test_timeout_is_reported(osa: Instrument) -> None:
    osa.transport.device.timeouts.add("*OPC")  # type: ignore[attr-defined]
    with pytest.raises(InstrumentError) as info:
        osa.run("wait_complete")
    assert info.value.kind == "timeout"
    assert info.value.command == "*OPC?"


def test_parse_types(osa: Instrument, gen: Instrument) -> None:
    axis = osa.run("read_axis")
    assert axis == {"start": 1549.0, "stop": 1551.0, "points": 1001}
    trace = osa.run("read_trace")
    assert isinstance(trace, np.ndarray)
    assert trace.size == 1001
    assert gen.run("get_output") is True
    assert gen.get("get_output").value == 1
    with pytest.raises(InstrumentError) as info:
        osa._parse(osa.action("get_span"), {"type": "float"}, "abc")
    assert info.value.kind == "parse_error"


def test_log_and_safe_state(lab: SimLab) -> None:
    logs: list[tuple[str, str, str]] = []
    osa = open_instrument("anritsu-ms9740a", lab=lab, log=lambda *a: logs.append(a))
    osa.run("read_trace")
    answers = [m for level, _, m in logs if level == "answer"]
    assert "characters" in answers[-1]  # long answers are only summarised
    assert osa.safe_state() == []
    assert osa.transport.device.history[-1] == "SST"  # type: ignore[attr-defined]


def test_manual_instrument_has_no_connection() -> None:
    manual = open_instrument("manual-power-supply")
    assert isinstance(manual.transport, NullTransport)
    assert manual.profile.manual_parameters[0]["name"] == "supply_voltage"


def test_real_instrument_needs_address() -> None:
    with pytest.raises(ValueError, match="address"):
        open_instrument("keysight-33500b", connect=False)


# ---------------------------------------------------------------- procedures
def test_apply_and_read_osa_settings(osa: Instrument) -> None:
    result = apply_settings(
        osa,
        {
            "center_wavelength": 1550.1,
            "span": (2000, "pm"),
            "resolution": 0.03,
            "video_bandwidth": "1 kHz",
            "sampling_points": 2001,
            "smoothing": None,  # empty cell = keep the previous value
        },
    )
    assert "smoothing" not in result
    assert result["span"].value == pytest.approx(2.0)
    settings = read_settings(osa, OSA_SETTINGS)
    assert list(settings) == list(OSA_SETTINGS)
    assert settings["sampling_points"].value == 2001
    assert all(q.status is Status.OK for q in settings.values())


def test_demo_osa_sweep_shows_resonance(osa: Instrument, gen: Instrument, lab: SimLab) -> None:
    apply_settings(osa, {"center_wavelength": 1550.1, "span": 2.0, "resolution": 0.03})
    gen.set("set_frequency", 100 * lab.gratings[1].f0_hz)
    spec = osa_sweep(osa)
    assert spec.shape == (1001, 3)
    assert np.allclose(spec[:, 2], 10 ** (spec[:, 1] / 10))
    peak = spec[np.argmax(spec[:, 1])]
    assert peak[0] == pytest.approx(1550.1, abs=0.01)
    on_resonance = peak[1]
    gen.set("set_frequency", 100 * lab.gratings[1].f0_hz + 30)
    off_resonance = osa_sweep(osa)[:, 1].max()
    assert on_resonance - off_resonance > 10
    lab.supply_voltage_v = 5.0  # below threshold: no lasing
    assert osa_sweep(osa)[:, 1].max() < -50
    assert osa_sweep(osa)[:, 1].min() >= -120.0  # detection limit of the OSA


def test_osa_sweep_axis_mismatch_is_logged(lab: SimLab) -> None:
    logs: list[tuple[str, str, str]] = []
    osa = open_instrument("anritsu-ms9740a", lab=lab, log=lambda *a: logs.append(a))
    sim = osa.transport.device  # type: ignore[attr-defined]
    original = sim._query
    sim._query = lambda head, arg: "1549.0,1551.0,999" if head == "DCA" else original(head, arg)
    spec = osa_sweep(osa)
    assert spec.shape[0] == 1001
    assert any("999" in m for level, _, m in logs if level == "warning")


@pytest.mark.parametrize("fmt", ["rp2", "ri2", "ascii"])
def test_scope_transfer_formats_give_same_volts(scope: Instrument, fmt: str) -> None:
    traces, settings = read_scope(scope, ["CH2"], transfer_format=fmt)
    tr = traces["CH2"]
    assert tr.volts.size == 5000
    assert tr.volts.max() == pytest.approx(1.7, abs=0.05)
    assert tr.volts.min() == pytest.approx(-0.45, abs=0.05)
    assert tr.time_s[0] == pytest.approx(-100e-9)
    assert np.diff(tr.time_s) == pytest.approx(np.full(4999, 1e-10))
    assert settings["time_scale"].value == pytest.approx(50e-9)
    assert tr.settings["channel_scale"].value == pytest.approx(0.5)


def test_scope_pulse_width_and_delay(scope: Instrument, gen: Instrument, lab: SimLab) -> None:
    gen.set("set_frequency", 100 * lab.gratings[1].f0_hz)
    gen.set("set_pulse_width", 60, "ns")
    traces, _ = read_scope(scope, ["CH2", "CH3"], single_acquisition=True)
    sim = scope.transport.device  # type: ignore[attr-defined]
    assert "ACQUIRE:STATE STOP" in sim.history
    assert sim.running
    ch2, ch3 = traces["CH2"], traces["CH3"]
    high = ch2.time_s[ch2.volts > 0.6]
    assert high[-1] - high[0] == pytest.approx(60e-9, abs=3e-9)
    assert ch3.time_s[np.argmax(ch3.volts)] > 30e-9
    table = scope_table(traces)
    assert table.shape == (5000, 5)
    assert np.isnan(table[:, 1]).all()
    assert np.isnan(table[:, 4]).all()
    assert np.allclose(table[:, 2], ch2.volts)


def test_scope_data_range_and_missing_xzero(scope: Instrument) -> None:
    traces, _ = read_scope(scope, ["CH3"], start=1001, stop=2000)
    tr = traces["CH3"]
    assert tr.volts.size == 1000
    assert tr.time_s[0] == pytest.approx(0.0, abs=1e-15)
    scope.transport.device.unsupported.add("WFMPRE:XZERO")  # type: ignore[attr-defined]
    traces, _ = read_scope(scope, ["CH3"])
    assert traces["CH3"].time_s[0] == 0.0
    assert traces["CH3"].settings["x_zero"].status is Status.READ_FAILED


# ---------------------------------------------------------------- console
def test_console_commands(gen: Instrument, lab: SimLab) -> None:
    con = ScpiConsole(gen, lab)
    assert con.execute("*IDN?") == [gen.info.idn_raw]
    assert con.execute("OUTP1 OFF") == ["(sent)"]
    assert con.execute("!get_output") == ["False"]
    assert con.execute("!set_frequency 200.032 kHz") == ["200032.0 Hz"]
    assert con.execute("!get_pulse_width")[0].endswith(" s")
    assert con.execute("demo supply 18") == ["simulated supply voltage: 18 V"]
    assert lab.supply_voltage_v == 18
    assert any("set_frequency" in line for line in con.execute("actions"))
    assert con.execute("info")[1].endswith("generator")
    assert con.execute("") == []
    assert con.execute("help")[0] == "Commands:"
    error = con.execute("FOO 1")[0]
    assert error.startswith("ERROR (device_error): -113")
    assert con.execute("!set_phase 1")[0].startswith("ERROR (not_supported)")
    assert con.execute("!set_frequency abc")[0].startswith("ERROR")
    con.execute("quit")
    assert con.finished


def test_console_cli(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(
            ["console", "--profile", "anritsu-ms9740a", "--demo", "-c", "CNT?", "-c", "!read_axis"]
        )
        == 0
    )
    out = capsys.readouterr().out.splitlines()
    assert out == ["1550.000", "start=1549.0, stop=1551.0, points=1001"]
    assert main(["console", "--profile", "anritsu-ms9740a", "--demo", "-c", "XYZ?"]) == 1
    assert main(["console", "--profile", "no-such-profile", "--demo", "-c", "*IDN?"]) == 1
