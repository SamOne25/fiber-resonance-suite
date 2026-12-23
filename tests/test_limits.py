"""Generator limits: calculation, every way that sets the generator, burst mode."""

from __future__ import annotations

import pytest

from frsuite.acquisition.engine import Engine, EngineConfig, InstrumentSet
from frsuite.acquisition.events import AutoInteraction, ErrorDecision, StepFailure
from frsuite.acquisition.plan import (
    AdaptiveScanPlan,
    FrequencyScanPlan,
    ParameterScanPlan,
    ParamRow,
    SingleSweepPlan,
)
from frsuite.acquisition.precheck import burst_problem, check_plans
from frsuite.acquisition.sequence import MeasureBlock, Sequence, SequenceRunner, SettingsBlock
from frsuite.core.settings import Settings
from frsuite.instruments.console import ScpiConsole
from frsuite.instruments.factory import open_instrument
from frsuite.instruments.instrument import Instrument, InstrumentError
from frsuite.instruments.limits import GeneratorGuard, GeneratorLimits
from frsuite.instruments.procedures import apply_each, apply_settings, osa_sweep
from frsuite.instruments.profile import load_profile
from frsuite.instruments.simulation import SimLab

CURRENT = GeneratorLimits(
    max_mean_current_a=1e-3, supply_voltage_v=11.0, series_resistance_ohm=20.0, voltage_drop_v=1.0
)
"""Peak current 0.5 A, so a mean current of 1 mA is a duty cycle of 0.2 %."""


def generator(limits: GeneratorLimits, **state: float) -> tuple[Instrument, SimLab]:
    lab = SimLab(**{"frequency_hz": 1000.0, "pulse_width_s": 100e-9, **state})  # type: ignore[arg-type]
    inst = open_instrument("keysight-33500b", lab=lab, guard=GeneratorGuard(limits))
    inst.timing["readback_delay_s"] = 0.0
    return inst, lab


def refused(inst: Instrument, name: str, value: object, unit: str | None = None) -> str:
    device = inst.transport.device  # type: ignore[attr-defined]
    device.history.clear()
    with pytest.raises(InstrumentError) as err:
        inst.set(name, value, unit)
    assert err.value.kind == "limit"
    assert all("?" in c for c in device.history), "nothing may be sent"
    return str(err.value)


def test_calculation() -> None:
    assert CURRENT.peak_current_a() == pytest.approx(0.5)
    assert CURRENT.peak_current_a(21.0) == pytest.approx(1.0)
    assert CURRENT.violations(20_000, 100e-9) == []  # exactly at the limit
    assert "mean current" in CURRENT.violations(20_100, 100e-9)[0]
    assert CURRENT.violations(20_100, None) == []
    assert not GeneratorLimits().active
    assert GeneratorLimits(max_peak_current_a=0.4).peak_warning() is None  # not computable
    limits = GeneratorLimits(max_peak_current_a=0.4, supply_voltage_v=12, series_resistance_ohm=20)
    assert "600 mA" in str(limits.peak_warning())
    assert limits.peak_warning(8.0) is None
    assert not limits.active  # only a warning


def test_settings_are_empty_by_default_and_converted() -> None:
    s = Settings()
    assert GeneratorLimits.from_settings(s) == GeneratorLimits()
    s.set("limits.max_duty_percent", 0.5)
    s.set("limits.max_mean_current_ma", 2)
    limits = GeneratorLimits.from_settings(s)
    assert limits.max_duty == pytest.approx(0.005)
    assert limits.max_mean_current_a == pytest.approx(0.002)
    s.set("limits.max_duty_percent", None)
    assert s.values == {"limits.max_mean_current_ma": 2.0}
    with pytest.raises(ValueError, match="below"):
        s.set("limits.max_duty_percent", -1)


def test_maximum_frequency_in_any_unit() -> None:
    inst, lab = generator(GeneratorLimits(max_frequency_hz=5000))
    inst.set("set_frequency", 5000)
    assert "above the limit 5000 Hz" in refused(inst, "set_frequency", 5.1, "kHz")
    refused(inst, "set_frequency", "6000")
    assert lab.frequency_hz == 5000


def test_duty_cycle_uses_the_other_value() -> None:
    inst, lab = generator(GeneratorLimits(max_duty=0.001))
    refused(inst, "set_frequency", 11_000)  # 100 ns
    refused(inst, "set_pulse_width", 1100, "ns")  # 1 kHz
    lab.pulse_width_s = 50e-9  # changed on the front panel
    inst.set("set_frequency", 11_000)


def test_order_never_exceeds_the_limit() -> None:
    inst, lab = generator(GeneratorLimits(max_duty=0.001), frequency_hz=1000, pulse_width_s=1e-6)
    apply_settings(inst, {"frequency": 10_000, "pulse_width": (100, "ns")})
    assert (lab.frequency_hz, lab.pulse_width_s) == (10_000, pytest.approx(100e-9))
    values, errors = apply_each(inst, {"pulse_width": (1000, "ns"), "frequency": 1000})
    assert not errors
    assert set(values) == {"pulse_width", "frequency"}


def test_output_on_and_state_after_connecting() -> None:
    inst, lab = generator(GeneratorLimits(max_frequency_hz=500), output_on=False)
    assert inst.guard is not None
    assert inst.guard.problems(inst) == []  # output off
    refused(inst, "set_output", True)
    inst.set("set_output", False)  # switching off is always possible
    lab.output_on = True
    assert "above the limit" in inst.guard.problems(inst)[0]
    inst.set("set_frequency", 400)  # the way back into the allowed range
    assert inst.guard.problems(inst) == []


def test_limit_that_cannot_be_checked_refuses() -> None:
    inst, _lab = generator(GeneratorLimits(max_duty=0.001))
    inst.transport.device.timeouts.add("SOUR1:PULS:WIDT")  # type: ignore[attr-defined]
    assert "cannot be checked" in refused(inst, "set_frequency", 10)
    inst, _lab = generator(GeneratorLimits(max_mean_current_a=1e-3))
    assert "needs the supply voltage" in refused(inst, "set_frequency", 10)


def test_console() -> None:
    inst, lab = generator(GeneratorLimits(max_frequency_hz=5000))
    con = ScpiConsole(inst, lab)
    assert con.execute("!set_frequency 6000")[0].startswith("ERROR (limit)")
    assert lab.frequency_hz == 1000
    lines = con.execute("SOUR1:FREQ 6000")  # raw: sent, but reported
    assert lines[0] == "(sent)"
    assert "WARNING: frequency 6000 Hz" in lines[1]
    assert len(con.execute("SOUR1:FREQ?")) == 1


# ---------------------------------------------------------------- measurements
class Abort(AutoInteraction):
    """Remember the failures and end the measurement."""

    def __init__(self) -> None:
        super().__init__()
        self.failures: list[StepFailure] = []

    def on_error(self, failure: StepFailure) -> ErrorDecision:
        self.failures.append(failure)
        return ErrorDecision.ABORT


def setup(limits: GeneratorLimits, **state: float) -> tuple[InstrumentSet, SimLab]:
    gen, lab = generator(limits, **state)
    osa = open_instrument("anritsu-ms9740a", lab=lab)
    return InstrumentSet(osa, gen, manual=load_profile("manual-power-supply")), lab


def test_plans_are_checked_before_the_start() -> None:
    limits = GeneratorLimits(max_frequency_hz=5000, max_duty=0.001)
    problems, _ = check_plans([FrequencyScanPlan(4000, 6000, 100)], limits)
    assert problems[0].startswith("step 12: frequency 5100 Hz")
    assert len(problems) == 3
    search = AdaptiveScanPlan(
        3000, 4900, 100, fine_step_hz=10, passes=1, pulse_start_s=500e-9, pulse_end_s=50e-9
    )
    problems, _ = check_plans([search], limits)
    assert "duty cycle" in problems[0]
    assert check_plans([FrequencyScanPlan(1000, 2000, 100)], limits) == ([], [])


def test_supply_voltage_of_a_parameter_scan() -> None:
    limits = GeneratorLimits(
        max_mean_current_a=1e-3, max_peak_current_a=0.6, series_resistance_ohm=20.0
    )
    frequency, supply = "generator.frequency", "manual.supply_voltage"
    rows = [ParamRow({frequency: 15_000.0, supply: volts}) for volts in (10.0, 20.0)]
    settings = {"generator": {"pulse_width": (100, "ns")}}
    plan = ParameterScanPlan([frequency, supply], rows, settings)
    problems, warnings = check_plans([plan], limits, 5.0)
    assert "mean current 1.5 mA" in problems[0]
    assert "at 20 V" in warnings[0]
    instruments, _lab = setup(limits)
    assert instruments.generator is not None
    assert instruments.generator.guard is not None
    instruments.generator.guard.supply_voltage_v = 5.0
    ask = Abort()
    result = Engine(instruments, EngineConfig(settle_after_frequency_s=0), interaction=ask).run(
        plan
    )
    assert result.sweeps == 1  # 20 V is refused before the user is asked to set it
    assert ask.failures[0].kind == "limit"
    assert instruments.generator.guard.supply_voltage_v == 10


def test_engine_checks_values_the_plan_does_not_set() -> None:
    instruments, _lab = setup(GeneratorLimits(max_frequency_hz=500))
    ask = Abort()
    result = Engine(instruments, EngineConfig(), interaction=ask).run(SingleSweepPlan({}, 1))
    assert result.sweeps == 0
    assert "above the limit" in ask.failures[0].message


def test_sequence_settings_block() -> None:
    instruments, lab = setup(GeneratorLimits(max_frequency_hz=5000))
    ask = Abort()
    seq = Sequence(
        "test",
        [SettingsBlock({"generator": {"frequency": 9000.0}}), MeasureBlock(SingleSweepPlan({}, 1))],
    )
    SequenceRunner(instruments, EngineConfig(), interaction=ask).run(seq)
    assert ask.failures[0].kind == "limit"
    assert lab.frequency_hz == 1000


# ---------------------------------------------------------------- burst mode, other units
def test_burst_mode() -> None:
    assert burst_problem({"frequency": 1000.0}) is None
    assert "needs the number" in str(burst_problem({"burst": 1}))
    burst = {"burst": 1, "burst_cycles": 100, "burst_period": (50, "ms"), "frequency": 2000.0}
    assert "do not fit" in str(burst_problem(burst))
    assert burst_problem({**burst, "burst_period": (60, "ms")}) is None
    instruments, lab = setup(GeneratorLimits(max_duty=0.001))
    settings = {"generator": {"burst": 1, "burst_cycles": 100, "burst_period": (200, "ms")}}
    plan = FrequencyScanPlan(1000, 1200, 100, settings)
    assert check_plans([plan], GeneratorLimits()) == ([], [])
    result = Engine(instruments, EngineConfig(settle_after_frequency_s=0)).run(plan)
    assert result.sweeps == 3
    assert (lab.burst_on, lab.burst_cycles, lab.burst_period_s) == (True, 100, 0.2)
    assert instruments.generator is not None
    sent = [c for c in instruments.generator.transport.device.history if "?" not in c]  # type: ignore[attr-defined]
    heads = [c.split(" ")[0] for c in sent if "BURS" in c]
    assert heads == ["SOUR1:BURS:NCYC", "SOUR1:BURS:INT:PER", "SOUR1:BURS:MODE", "SOUR1:BURS:STAT"]
    refused(instruments.generator, "set_frequency", 20_000)  # the pauses do not count


def test_osa_axis_in_metres() -> None:
    osa = open_instrument("anritsu-ms9740a", lab=SimLab())
    expected = osa_sweep(osa)[:, 0]
    returns = osa.profile.actions["read_axis"].returns
    assert returns is not None
    for f in returns["fields"][:2]:
        f["unit"] = "um"
    assert osa_sweep(osa)[:, 0] == pytest.approx(expected * 1000)


def test_channel_names_of_other_scopes() -> None:
    scope = open_instrument("tektronix-dpo7354", lab=SimLab())
    scope.profile.properties["channel_format"] = "CHAN{n}"
    command = scope.format_command("set_channel_scale", 0.1, channel="CH2")
    assert command.startswith("CHAN2")
