"""Commands that are not accepted, and the control of the oscilloscope (simulated)."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest

from frsuite.acquisition import demo_instruments
from frsuite.core import project
from frsuite.core.model import Quantity
from frsuite.instruments.instrument import Instrument, InstrumentError
from frsuite.instruments.procedures import (
    SCOPE_CHANNEL_SETTINGS,
    SCOPE_SETTINGS,
    apply_each,
    read_scope_channel,
    read_settings,
)
from frsuite.instruments.simulation import SimLab


@pytest.fixture
def scope() -> Instrument:
    inst = demo_instruments(SimLab(seed=4)).get("scope")
    assert inst is not None
    return inst


@pytest.fixture
def gen() -> Instrument:
    inst = demo_instruments(SimLab(seed=4)).get("generator")
    assert inst is not None
    return inst


def device(inst: Instrument) -> Any:
    return inst.transport.device  # type: ignore[union-attr]


# ---------------------------------------------------------------- not accepted
def test_ignored_command_is_reported(gen: Instrument) -> None:
    device(gen).ignored.add("SOUR1:FREQ")
    before = gen.get("get_frequency").value
    with pytest.raises(InstrumentError) as err:
        gen.set("set_frequency", 123456.0)
    assert err.value.kind == "verify_failed"
    assert "command error" in str(err.value)  # what the instrument itself reports
    assert err.value.command is not None
    assert err.value.command.startswith("SOUR1:FREQ")
    assert err.value.actual is not None
    assert err.value.actual.value == before


def test_action_without_readback_is_checked(scope: Instrument) -> None:
    scope.run_checked("force_trigger")
    device(scope).ignored.add("TRIGGER")
    with pytest.raises(InstrumentError) as err:
        scope.run_checked("force_trigger")
    assert err.value.kind == "rejected"
    device(scope).ignored.clear()
    scope.run_checked("force_trigger")  # the old error is not reported again


def test_one_rejected_setting_does_not_stop_the_others(gen: Instrument) -> None:
    device(gen).ignored.add("SOUR1:FREQ")
    values, errors = apply_each(
        gen, {"frequency": 1000.0, "offset": 0.1, "amplitude": 1.0, "pulse_width": [90, "ns"]}
    )
    assert set(errors) == {"frequency"}
    assert set(values) == {"offset", "amplitude", "pulse_width"}
    assert values["pulse_width"].to("s") == pytest.approx(9e-8)


def test_reported_error_without_support_is_none(gen: Instrument) -> None:
    del gen.profile.actions["read_event_status"]
    device(gen).esr = 32
    assert gen.reported_error() is None
    assert gen.run_checked("set_output", 1) is None


# ---------------------------------------------------------------- oscilloscope
def test_every_scope_setting_is_set_and_read_back(scope: Instrument) -> None:
    values: dict[str, Any] = {
        "time_scale": (20, "ns"),
        "time_position": 30,
        "trigger_source": "CH3",
        "trigger_slope": "falling",
        "trigger_level": 0.25,
        "trigger_mode": "normal",
        "acquisition_mode": "average",
        "averages": 64,
    }
    assert set(values) == set(SCOPE_SETTINGS)
    ok, errors = apply_each(scope, values)
    assert errors == {}
    assert ok["time_scale"].to("s") == pytest.approx(2e-8)
    read = read_settings(scope, SCOPE_SETTINGS)
    assert read["trigger_slope"].value == "FALL"
    assert read["averages"].value == 64


def test_scope_channel_settings_are_separate(scope: Instrument) -> None:
    before = read_settings(scope, SCOPE_CHANNEL_SETTINGS, channel="CH2")
    ok, errors = apply_each(
        scope, {"channel_scale": 0.5, "channel_offset": 0.1, "channel_display": 0}, channel="CH3"
    )
    assert errors == {}
    assert ok["channel_scale"].value == pytest.approx(0.5)
    after = read_settings(scope, SCOPE_CHANNEL_SETTINGS, channel="CH2")
    assert {k: q.value for k, q in after.items()} == {k: q.value for k, q in before.items()}
    with pytest.raises(InstrumentError, match="channel is required"):
        scope.run("set_channel_scale", 0.5)


def test_time_scale_that_the_scope_rounds(scope: Instrument) -> None:
    _ok, errors = apply_each(scope, {"time_scale": (33, "ns")})
    actual = errors["time_scale"].actual
    assert isinstance(actual, Quantity)
    assert actual.to("s") == pytest.approx(4e-8)


def test_stopped_scope_keeps_its_trace(scope: Instrument) -> None:
    def trace() -> Any:
        return read_scope_channel(scope, "CH3")

    scope.run_checked("stop_acquisition")
    first, second = trace(), trace()
    assert (first.volts == second.volts).all()
    scope.run_checked("run_continuous")
    assert not (trace().volts == first.volts).all()  # noise of a new acquisition


# ---------------------------------------------------------------- report
def test_project_address_is_the_one_in_pyproject() -> None:
    data = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text("utf-8"))
    assert project.REPOSITORY_URL in data["project"]["urls"].values()


def test_report_text_and_address() -> None:
    text = project.report_text(["osa: Test (profile 1.0)"], "Error & <more>")
    assert "osa: Test" in text
    url = urlparse(project.new_issue_url(text))
    assert url.path.endswith("/issues/new")
    assert parse_qs(url.query)["body"] == [text]
